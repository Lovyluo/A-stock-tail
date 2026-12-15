"""Failure-only diagnostics for the four local Phase99 workers."""
from __future__ import annotations

from contextlib import suppress
from datetime import datetime
import inspect
import json
import os
from pathlib import Path
import subprocess
import sys
from time import perf_counter
from uuid import uuid4

from overnight_quant.data.t25_bounded_executor import BoundedAuditExecutor


_IDS = ("0", "1", "2", "3")
_STAGES = ("executor", "execution_ok", "max_in_flight", "parse_starts", "wall_spacing",
           "offset_spacing", "queue_elapsed_ms", "worker_reaped", "residual_worker_count",
           "retry_fallback", "lock_cleanup", "safety")
_CODES = ("", "AUDIT_EXECUTOR_COMPLETE", "AUDIT_BATCH_DEADLINE_EXCEEDED",
          "AUDIT_BATCH_BUDGET_INSUFFICIENT", "AUDIT_EXECUTOR_ALREADY_RUNNING",
          "REQUEST_DEADLINE_EXCEEDED", "AUDIT_BATCH_CANCELLED", "WORKER_START_FAILED",
          "WORKER_FAILED", "WORKER_OUTPUT_INVALID", "AUDIT_WORKER_EXIT_INVALID",
          "AUDIT_RESPONSE_TIME_INVALID")
_SAMPLES = ("eligible_sample", "started", "last_host_before", "last_host_after")
_OBSERVATIONS = ("admitted_seen", "wall_before", "wall_after", "write_before",
                 "write_after", "popen_before", "popen_after", "post_spawn_seen",
                 "completed_seen", "child_returncode", "child_pid")


def _choice(value, allowed):
    return value if type(value) is str and value in allowed else None


def _number(value):
    return value if type(value) in (int, float) and -1e18 < value < 1e18 else None


def _fields(source, names):
    return {name: _number(source.get(name)) for name in names}


def _timestamp(value):
    if type(value) is str and len(value) <= 32:
        with suppress(ValueError):
            stamp = datetime.fromisoformat(value)
            if value in (stamp.isoformat(), stamp.isoformat(timespec="microseconds")):
                return value
    return None


def _dict(value):
    return value if type(value) is dict else {}


def _row(row):
    worker = _dict(row.get("response")) or _dict(row.get("captured_worker_response"))
    child = _dict(worker.get("response"))
    return {
        **_fields(row, ("request_started_offset_ms", "queue_elapsed_ms", "request_elapsed_ms",
                        "request_deadline_ms", "worker_pid", "worker_exit_code")),
        **{k: row[k] if type(row.get(k)) is bool else None
           for k in ("ok", "worker_reaped", "worker_terminated", "request_timed_out")},
        "error_code": _choice(row.get("error_code"), _CODES),
        "request_started_at": _timestamp(row.get("request_started_at")),
        "request_completed_at": _timestamp(row.get("request_completed_at")),
        "worker_wall_begin": _timestamp(child.get("request_started_at")),
        "worker_wall_end": _timestamp(child.get("request_completed_at")),
    }


def _delta(a, b, scale=1000):
    return (b - a) * scale if a is not None and b is not None else None


def _gaps(order, records):
    pairs = []
    for left, right in zip(order, order[1:]):
        if left is None or right is None:
            continue
        a, b = records[left], records[right]
        ra, rb = a["result"], b["result"]
        wall = None
        if ra["request_started_at"] and rb["request_started_at"]:
            with suppress(TypeError, OverflowError):
                wall = (datetime.fromisoformat(rb["request_started_at"]) -
                        datetime.fromisoformat(ra["request_started_at"])).total_seconds() * 1000
        pairs.append({
            "from": left, "to": right, "wall_gap_ms": wall,
            "offset_gap_ms": _delta(ra["request_started_offset_ms"], rb["request_started_offset_ms"], 1),
            "gate_minus_previous_started_ms": _delta(a["executor"]["started"], b["executor"]["eligible_sample"]),
            **{key + "_gap_ms": _delta(a[group][key], b[group][key])
               for group, keys in (("executor", ("eligible_sample", "started", "last_host_after")),
                                   ("observed", ("admitted_seen", "popen_before", "popen_after")))
               for key in keys},
        })
    return pairs


def _anchors(run):
    # Resolve before the test starts its deadline. Only look up selected lines in the hot loop.
    lines, first = inspect.getsourcelines(run)
    markers = {
        "if deadline.tzinfo": "validated",
        'row = {"request_id":': "admission",
        '"request_started_at": datetime.now(': "wall_before",
        "payload = {": "wall_after",
        "last_host[job.host] =": "write_before",
        "process = subprocess.Popen(": "write_after",
        "future = pool.submit(": "post_spawn_seen",
        "del running[key]": "completed_seen",
    }
    anchors = {n: label for n, line in enumerate(lines, first)
               for prefix, label in markers.items() if line.lstrip().startswith(prefix)}
    if set(anchors.values()) != set(markers.values()):
        raise ValueError("unavailable trace markers")
    return anchors


class Phase99Diagnostics:
    def __init__(self, jobs, lock):
        self.jobs = jobs
        self.lock = lock
        self.directory = os.environ.get("PHASE99_DIAGNOSTICS")
        self.stage = "executor"
        self.result = {}
        self.trace_status = "disabled"
        self.batch_start = None
        self.inputs = [j.request_id for j in jobs]
        self.validated = []
        self.admission = []
        self.dispatch = []
        self.popen = []
        self.events = {key: {} for key in _IDS}
        self._hook = None
        self._parent = None

    def __enter__(self):
        if self.directory:
            try:
                if sys.gettrace() is not None:
                    self.trace_status = "existing_tracer"
                else:
                    run = BoundedAuditExecutor._run
                    self._lines = _anchors(run)
                    self._run_code = run.__code__
                    self._popen_code = subprocess.Popen.__init__.__code__
                    self._hook = self._call
                    sys.settrace(self._hook)
                    self.trace_status = "enabled"
            except Exception:
                self.trace_status = "unavailable"
        return self

    def finish(self, result):
        self.result = result
        if self._hook is not None:
            with suppress(Exception):
                if sys.gettrace() is self._hook:
                    sys.settrace(None)
            self._hook = self._parent = None

    def __exit__(self, exc_type, exc, tb):
        self.finish(self.result)
        if exc_type is not None and self.directory:
            with suppress(Exception):
                data = json.dumps(self._report(), indent=2, allow_nan=False)
                directory = Path(self.directory)
                directory.mkdir(parents=True, exist_ok=True)
                with (directory / f"phase99-{uuid4().hex}.json").open("x", encoding="utf-8") as output:
                    output.write(data)

    def _call(self, frame, event, arg):
        try:
            if frame.f_code is self._run_code and frame.f_locals["jobs"] is self.jobs:
                self._parent = frame
                return self._line
            if frame.f_code is self._popen_code and frame.f_back is self._parent:
                tick = perf_counter()
                key = self._parent.f_locals["job"].request_id
                self.events[key]["popen_before"] = tick
                self.popen.append(key)
                frame.f_trace_lines = False
                return self._popen_return
        except Exception:
            self.trace_status = "partial"

    def _popen_return(self, frame, event, arg):
        if event == "return":
            try:
                tick = perf_counter()
                entry = self.events[self.popen[-1]]
                entry["popen_after"] = tick
                entry["child_pid"] = getattr(frame.f_locals["self"], "pid", None)
            except Exception:
                self.trace_status = "partial"
        return self._popen_return

    def _line(self, frame, event, arg):
        if event == "line" and (label := self._lines.get(frame.f_lineno)):
            try:
                self._record(label, perf_counter(), frame.f_locals)
            except Exception:
                self.trace_status = "partial"
        return self._line

    def _record(self, label, tick, values):
        if label == "validated":
            self.validated = [j.request_id for j in values["pending"]]
            return
        key = values["job"].request_id
        entry = self.events[key]
        # Multiline expressions may revisit their first line.
        if label == "admission":
            if "admitted_seen" not in entry:
                self.admission.append(key)
                self.batch_start = values["batch_start"]
                entry.update(eligible_sample=values["now"], admitted_seen=tick)
            return
        if label in entry:
            return
        entry[label] = tick
        if label == "write_before":
            row = values["row"]
            entry.update(started=values["started"], last_host_before=values["last_host"].get(row["host"]),
                         request_started_at=row["request_started_at"],
                         request_started_offset_ms=row["request_started_offset_ms"])
        elif label == "write_after":
            self.dispatch.append(key)
            entry["last_host_after"] = values["last_host"].get(values["row"]["host"])
        elif label == "completed_seen":
            entry["child_returncode"] = values["process"].returncode

    def _report(self):
        result = _dict(self.result)
        rows = [_dict(row) for row in result.get("results") or []]
        orders = {
            name: [_choice(key, _IDS) for key in keys]
            for name, keys in (("input", self.inputs), ("validated", self.validated),
                               ("admission", self.admission), ("dispatch", self.dispatch),
                               ("popen", self.popen), ("result", [r.get("request_id") for r in rows]))
        }
        records = {}
        for key in _IDS:
            entry = self.events[key]
            indices = {name: order.index(key) if key in order else None for name, order in orders.items()}
            index = indices["result"]
            records[key] = {
                "indices": indices,
                "result": _row(rows[index] if index is not None else {}),
                "executor": {
                    **_fields(entry, _SAMPLES + ("request_started_offset_ms",)),
                    "request_started_at": _timestamp(entry.get("request_started_at")),
                    "gate_minus_last_host_ms": _delta(_number(entry.get("last_host_before")),
                                                      _number(entry.get("eligible_sample"))),
                },
                "observed": _fields(entry, _OBSERVATIONS),
            }
        lock_exists = None
        with suppress(OSError):
            lock_exists = self.lock.exists()
        return {
            "failure_stage": _choice(self.stage, _STAGES),
            "trace_status": _choice(self.trace_status, ("enabled", "partial", "existing_tracer", "unavailable")),
            "provenance": {
                "result": "raw executor output; worker wall times from nested worker response",
                "executor": "raw executor locals; eligible_sample is now; monotonic seconds",
                "observed": "parent perf_counter seconds and child attributes; write bounds and Popen init "
                            "events are observations, not exact write or OS process creation times",
                "dispatch": "observed after last_host update, before Popen; not inferred from results",
                "gaps": "derived adjacent differences in milliseconds; null means unavailable",
            },
            "batch_start": _number(self.batch_start),
            "lock_exists_after_failure": lock_exists,
            "result": {
                "status": _choice(result.get("status"), _CODES),
                "execution_ok": result.get("execution_ok") if type(result.get("execution_ok")) is bool else None,
                **_fields(result, ("dispatched_count", "max_in_flight", "residual_worker_count",
                                   "retry_count", "fallback_count", "network_requests_made", "batch_elapsed_ms")),
            },
            "orders": orders,
            "requests": records,
            "dispatch_gaps": _gaps(orders["dispatch"], records),
            "result_gaps": _gaps(orders["result"], records),
        }
