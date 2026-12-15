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


def _client(process, directory, key, details):
    row = {"client": key, "pid": process.pid, "returncode": process.returncode,
           "reaped": process.returncode is not None, "terminated_at_teardown": details.get("terminated_at_teardown"),
           "handler_marker": None, "phases": {}, "clocks": {}}
    with suppress(OSError, ValueError):
        row["handler_marker"] = _number(float((directory / f"{key}.call").read_text()))
    checkpoints = details.get("phases", {}).get("phases", [])
    for phase in checkpoints:
        if phase["stage"] in ("fixture_initialized", "coordination_wait", "response_read",
                              "response_read_complete", "failed", "disposed"):
            row["phases"][phase["stage"]] = _number(phase.get("monotonic_seconds"))
    with suppress(ValueError, TypeError):
        result = json.loads(details.get("stdout", ""))
        if isinstance(result, dict):
            row["ok"] = result.get("ok") if isinstance(result.get("ok"), bool) else None
            row["wall_rejected"] = result.get("error_code") == "http_wall_clock_order_invalid"
            row["clocks"] = _clocks(result.get("clocks"))
    return row


@contextmanager
def capture_competition(processes):
    details = {}
    try:
        yield details
    except BaseException:
        target = os.environ.get("PHASE101_GROUP_DIAGNOSTICS") or os.environ.get("PHASE101_DIAGNOSTICS")
        if target:
            with suppress(Exception):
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
                path = Path(target)
                path.mkdir(parents=True, exist_ok=True)
                with (path / f"phase101-group-{uuid4().hex}.json").open("x", encoding="utf-8") as stream:
                    json.dump(report, stream, allow_nan=False, indent=2)
        raise
