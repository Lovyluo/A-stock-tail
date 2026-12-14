"""Test-only ready_timeout breadcrumbs. Never copy the worker task, streams or argv."""
import json
import os
import sys
import time


def _symbol(value):
    if (isinstance(value, str) and 0 < len(value) <= 96
            and all(c.isalnum() or c in "._-<>" for c in value)):
        return value
    return "<redacted>"


class ReadyTrace:
    def __init__(self, directory):
        self.path = directory / "ready-stages.jsonl"
        self.stage = "worker.start"
        self.seen_popen = False

    def _write(self, entry):
        # The parent normally kills this worker during sleep. Flush each complete event.
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(entry) + "\n")

    def mark(self, stage):
        self.stage = stage
        try:
            self._write({"stage": stage, "monotonic": time.perf_counter()})
        except Exception:
            pass

    def observe(self, worker):
        self.mark("worker.start")
        try:
            # Only these code objects in this disposable worker; no global profiling.
            monitor = sys.monitoring
            tool = 3
            monitor.use_tool_id(tool, "phase112-ready")
            start, end = monitor.events.PY_START, monitor.events.PY_RETURN
            monitor.register_callback(tool, start, lambda code, offset: self.mark(code.co_name + ".enter"))
            monitor.register_callback(tool, end, lambda code, offset, value: self.mark(code.co_name + ".done"))
            for function in (worker.contract.check_task, worker.parent_chain,
                             worker.contract.worker_file_sha256, worker.prepare_local):
                monitor.set_local_events(tool, function.__code__, start | end)
        except Exception:
            self.mark("monitor.unavailable")

    def audit(self, delegate, guard, event, args):
        if event == "subprocess.Popen" and not self.seen_popen:
            self.seen_popen = True
            try:
                at = time.perf_counter()
                stack = []
                frame = sys._getframe(1)
                while frame and len(stack) < 32:
                    code = frame.f_code
                    stack.append({"module": _symbol(frame.f_globals.get("__name__")),
                                  "function": _symbol(code.co_name),
                                  "file": _symbol(os.path.basename(code.co_filename)),
                                  "line": frame.f_lineno})
                    frame = frame.f_back
                self._write({"stage": self.stage, "monotonic": at, "first_popen": stack})
            except Exception:
                pass
        # Outside the diagnostic exception handler, including when writing failed.
        return delegate(guard, event, args)


def _number(value):
    return value if type(value) in (int, float, bool) and -1e18 < value < 1e18 else None


def _timeline(directory):
    events = []
    try:
        with (directory / "ready-stages.jsonl").open("rb") as stream:
            for line in stream.read(32768).splitlines()[:32]:
                try:
                    item = json.loads(line)
                    event = {"stage": _symbol(item["stage"]), "monotonic": _number(item["monotonic"])}
                    if "first_popen" in item:
                        event["first_popen"] = [
                            {"module": _symbol(f["module"]), "file": _symbol(f["file"]),
                             "function": _symbol(f["function"]), "line": _number(f["line"])}
                            for f in item["first_popen"][:32]]
                    events.append(event)
                except (ValueError, KeyError, TypeError, RecursionError):
                    break  # A kill can interrupt the last append.
    except OSError:
        pass
    return events


def _stream_summary(text):
    sample = text[:16384]
    stages = []
    for line in sample.splitlines()[:32]:
        try:
            item = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(item, dict):
            continue
        if (item.get("kind") == "client_stage"
                and item.get("stage") in ("local_dependency_imports", "local_config_and_parser_validation")
                and item.get("state") in ("started", "completed", "failed")
                and _number(item.get("monotonic")) is not None):
            stages.append({key: item[key] for key in ("stage", "state", "monotonic")})
    return {"characters": len(text), "truncated": len(sample) < len(text) or len(sample.splitlines()) > 32,
            "stages": stages, "popen_boundary_error": "boundary_violation:subprocess.Popen" in sample}


def _versions():
    # Parent only, after failure. Do not import any vendor code for diagnostics.
    from importlib.metadata import version
    versions = {"python": sys.version.split()[0]}
    for package in ("pytest", "mootdx", "tdxpy", "pandas", "numpy", "tqdm", "tenacity"):
        try:
            versions[package] = _symbol(version(package))
        except Exception:
            versions[package] = None
    return versions


def save_failure(directory, result):
    destination = os.environ.get("PHASE112_DIAGNOSTICS")
    if not destination:
        return
    from pathlib import Path
    fields = ("ok", "pid", "returncode", "request_timed_out", "controller_entered_monotonic",
              "process_startup_and_scope_ms", "ready_checked_monotonic", "ready_pid_in_owned_job",
              "go_sent_monotonic", "normal_exit_checked_monotonic", "finished_monotonic",
              "cleanup_deadline_monotonic", "cleanup_complete", "cleanup_budget_exhausted",
              "cleanup_ms", "worker_terminated", "tree_empty_observed", "pipes_closed",
              "stdout_eof", "stderr_eof")
    deadlines = ("preparation_started_monotonic", "preparation_work_deadline", "preparation_hard_deadline",
                 "target_monotonic", "io_deadline_monotonic", "hard_deadline_monotonic")
    errors = ("prepared_READY_timeout", "prepared_child_rejected", "prepared_parent_identity_mismatch",
              "prepared_worker_file_identity_mismatch", "prepared_dependency_version_mismatch",
              "prepared_network_or_helper_boundary_violation:subprocess.Popen",
              "prepared_boundary_attempt_recorded_even_if_swallowed", "prepared_cleanup_incomplete_no_next_worker")
    report = {
        "result": {key: _number(result.get(key)) for key in fields},
        "error_code": "PREPARED_MINUTE_WAVE_FAILED" if result.get("error_code") == "PREPARED_MINUTE_WAVE_FAILED" else None,
        "phase": result.get("stage") if result.get("stage") in (
            "preparation", "ready_wait", "network_and_normal_exit") else None,
        "deadlines": {key: _number(result.get("task", {}).get(key)) for key in deadlines},
        "ready_received": result.get("ready") is not None if result else None,
        "errors": [token for token in errors if token in result.get("error", "")],
        "stdout": _stream_summary(result.get("stdout", "")),
        "stderr": _stream_summary(result.get("stderr", "")),
        "worker": _timeline(directory),
        "versions": _versions(),
    }
    output = Path(destination)
    output.mkdir(parents=True, exist_ok=True)
    with (output / "ready-timeout.json").open("x", encoding="utf-8") as stream:
        json.dump(report, stream, allow_nan=False, indent=2)
