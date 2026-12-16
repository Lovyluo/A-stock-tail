"""Failure-only, allowlisted evidence for the three in-memory clients."""
from contextlib import contextmanager, suppress
import json
import math
import os
from pathlib import Path
import re
from uuid import uuid4


def _number(value):
    return value if type(value) in (int, float) and math.isfinite(value) else None


def _clocks(raw):
    if not isinstance(raw, dict):
        return {}
    fields = {key: _number(raw.get(key)) for key in (
        "mono_start", "mono_end", "wall_ms", "mono_ms", "gap_ms", "coordination_wait_ms", "deadline")}
    for key in ("wall_start", "wall_end"):
        stamp = raw.get(key)
        if isinstance(stamp, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{7}\+08:00", stamp):
            fields[key] = stamp
    for key in ("deadline_reached", "backwards", "over_2000", "gap_over_25"):
        fields[key] = raw.get(key) if isinstance(raw.get(key), bool) else None
    return fields


_WALL_ERROR = "http_wall_clock_order_invalid"
_ERRORS = (_WALL_ERROR, "http_start_budget_exhausted", "http_body_deadline_exceeded",
           "http_start_coordination_invalid", "http_start_coordination_uncertain",
           "http_start_coordination_journal_full")
_CANCELLED = ("System.OperationCanceledException", "System.Threading.Tasks.TaskCanceledException")
_READ_ERRORS = ("System.IO.IOException", "System.Net.Http.HttpRequestException", "System.IO.EndOfStreamException")
_EXCEPTIONS = _CANCELLED + _READ_ERRORS + (
    "System.Management.Automation.RuntimeException", "System.Management.Automation.MethodInvocationException",
    "System.TimeoutException", "System.ArgumentException", "System.UnauthorizedAccessException")
_CHECKPOINTS = ("runtime_initialization", "fixture_assembly_load", "fixture_compile", "fixture_initialized",
                "fixture_cold_delay", "coordination_wait", "response_read", "response_read_complete",
                "failed", "disposed")
_SELFTEST = ("setup", "client_start", "client_result", "cleanup", "local_export",
             "expected_wall_rejection", "diagnostic_assertions")


def _choice(value, allowed):
    return value if isinstance(value, str) and value in allowed else "UNKNOWN"


def _bool(value):
    return value if type(value) is bool else None


def _client(process, directory, key, details):
    row = {"client": key, "pid": process.pid, "returncode": process.returncode,
           "reaped": True if process.returncode is not None else None,
           "terminated_at_teardown": _bool(details.get("terminated_at_teardown")),
           "cleanup_complete": _bool(details.get("cleanup_complete")),
           "handler_marker": None, "phases": {}, "last_stage": "UNKNOWN"}
    with suppress(OSError, ValueError):
        row["handler_marker"] = _number(float((directory / f"{key}.call").read_text()))
    checkpoints = details.get("phases")
    stages = checkpoints.get("phases") if isinstance(checkpoints, dict) else None
    for phase in stages if isinstance(stages, list) else ():
        if isinstance(phase, dict) and phase.get("stage") in _CHECKPOINTS:
            row["phases"][phase["stage"]] = _number(phase.get("monotonic_seconds"))
            if phase["stage"] not in ("failed", "disposed"):
                row["last_stage"] = phase["stage"]
    result = {}
    with suppress(ValueError, TypeError):
        parsed = json.loads(details.get("stdout", ""))
        if isinstance(parsed, dict):
            result = parsed
    for field in ("ok", "http_call_made", "deadline_timer_cancelled", "wall_sampled", "wall_injected"):
        row[field] = _bool(result.get(field))
    row["last_completed"] = _choice(result.get("last_completed"),
                                    ("fixture_initialized", "send_returned", "body_read", "clock_checked"))
    if row["wall_sampled"] and row["last_completed"] != "clock_checked":
        row["last_stage"] = "wall_sample"
    code = _choice(result.get("error_code"), _ERRORS)
    kind = _choice(result.get("raw_error_type"), _EXCEPTIONS)
    row["error_code"] = code
    row["exception_type"] = kind
    if row["ok"] is True:
        category = "success"
    elif code in _ERRORS[:3]:
        category = code
    elif code in _ERRORS:
        category = "other_known_rejection"
    elif kind in _CANCELLED:
        category = "cancelled"
    elif kind in _READ_ERRORS:
        category = "read_error"
    else:
        category = "UNKNOWN"
    row["category"] = category
    row["wall_rejected"] = None if category == "UNKNOWN" else category == _WALL_ERROR
    clocks = row["clocks"] = _clocks(result.get("clocks"))
    row["dual_clock_complete"] = None if not clocks and row["wall_sampled"] is None else all(
        clocks.get(k) is not None for k in
        ("wall_start", "wall_end", "mono_start", "mono_end", "mono_ms", "wall_ms", "gap_ms"))
    return row


def write_group(target, processes, details):
    # Rebuild from in-memory observations; never forward a pytest temporary file.
    clients = []
    for process, directory, key, _ in processes:
        if key not in ("0", "1", "2"):
            continue
        try:
            clients.append(_client(process, directory, key, details.get(key, {})))
        except Exception:
            clients.append({"client": key, "pid": process.pid, "returncode": process.returncode})
    report = {"test_only": True, "clients": clients,
              "timing": "monotonic seconds; *_ms in milliseconds; coordination wait includes "
                        "lock and spacing, not exact acquisition; handler_marker is handler entry"}
    if "selftest_stage" in details:
        report["selftest_stage"] = _choice(details["selftest_stage"], _SELFTEST)
    path = Path(target)
    path.mkdir(parents=True, exist_ok=True)
    artifact = path / f"phase101-group-{uuid4().hex}.json"
    with artifact.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, allow_nan=False, indent=2)
    return artifact


@contextmanager
def capture_competition(processes):
    target = os.environ.get("PHASE101_GROUP_DIAGNOSTICS") or os.environ.get("PHASE101_DIAGNOSTICS")
    details = {}
    try:
        yield details
    except BaseException:
        if target:
            with suppress(Exception):
                write_group(target, processes, details)
        raise
