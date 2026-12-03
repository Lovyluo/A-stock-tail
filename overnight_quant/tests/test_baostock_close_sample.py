"""Fixture-only regressions; the archived wheel is never loaded."""
from datetime import timedelta
import json
import subprocess
import sys
import time

import pytest

from overnight_quant.data import baostock_close_sample as sample


@pytest.fixture
def example(tmp_path):
    now = sample._now()
    plan = {**sample.CONTRACT, "run_date": str(now.date()),
            "window_start": now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat(),
            "window_end": now.replace(hour=23, minute=59, second=59, microsecond=999999).isoformat(),
            "output": str(tmp_path / "unused"), "scope": "TEST_ONLY", "sdk_wheel": None,
            "approved_sha": "a" * 40, "identity_status": dict.fromkeys(sample.CODES, "SUPPORTED_STATIC")}
    start = now.date() - timedelta(days=120)
    calendar = [[str(start + timedelta(days=i)), "1" if (start + timedelta(days=i)).weekday() < 5 else "0"]
                for i in range(120)]
    dates = [d for d, flag in calendar if flag == "1"][-21:]
    steps = {
        stage: {"events": (["connect"] if stage == "login" else []) + [sample.MESSAGE[stage]],
                "returned": {"error_code": "0", "error_msg": "", "fields": [], "rows": []}}
        for stage in sample.STAGES
    }
    steps["calendar"]["returned"].update(fields=["calendar_date", "is_trading_day"], rows=calendar)
    for code in sample.CODES:
        steps[code]["returned"].update(fields=sample.FIELDS.split(","),
                                       rows=[[day, code, "3.12", "2", ""] for day in dates])
    return plan, {"scope": "TEST_ONLY", "steps": steps}, dates


def _write(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")
    return sample._sha(path)


def _cli(*args):
    executed = subprocess.run([sys.executable, "-B", "-m", sample.__name__, *map(str, args)],
                              capture_output=True, encoding="utf-8", check=False, timeout=25)
    return executed.returncode, json.loads(executed.stdout)


def _run(tmp_path, example):
    plan, fixture, _ = example
    plan_file, fixture_file = tmp_path / "plan.json", tmp_path / "fixture.json"
    digest = _write(plan_file, plan)
    _write(fixture_file, fixture)
    return _cli("fixture", "--plan", plan_file, "--plan-sha", digest, "--fixture", fixture_file)


def test_default_and_validate_do_not_enter_worker(tmp_path, example):
    plan, _, _ = example
    assert _cli()[1]["logical_calls"] == 0
    plan_file = tmp_path / "plan.json"
    exitcode, result = _cli("validate", "--plan", plan_file, "--plan-sha", _write(plan_file, plan))
    assert exitcode == 0
    assert result == {"status": "PLAN_VALID_NOT_AUTHORIZED", "logical_calls": 0}
    assert not (tmp_path / "unused").exists()
    exitcode, _ = _cli("execute", "--plan", plan_file, "--plan-sha", sample._sha(plan_file))
    assert exitcode == 2
    assert not (tmp_path / "unused").exists()


@pytest.mark.parametrize("bad", ["identity", "pool", "window", "date", "sdk", "budget"])
def test_invalid_plan_refused_before_worker(tmp_path, example, bad):
    plan, _, _ = example
    if bad == "identity":
        plan["identity_status"][sample.CODES[-1]] = "UNKNOWN"
    elif bad == "pool":
        plan["codes"] = list(plan["codes"][:-1])
    elif bad == "window":
        plan["window_end"] = plan["window_start"]
    elif bad == "date":
        plan["run_date"] = str(sample._now().date() - timedelta(days=1))
    elif bad == "sdk":
        plan["sdk_version"] = "0.9.5"
    else:
        plan["work_seconds"] = 116
    assert _run(tmp_path, example)[0] == 2
    assert not (tmp_path / "unused").exists()


def test_success_independent_replay_preserves_all_sdk_values(tmp_path, example):
    _, _, dates = example
    exitcode, result = _run(tmp_path, example)
    assert exitcode == 0, result
    assert result["status"] == "COMPLETE" and result["trading_dates"] == dates
    assert result["cleanup_complete"] is True
    assert [result["counts"][k] for k in ("logical_calls", "observed_messages", "observed_connections")] == [8, 8, 1]
    root = tmp_path / "unused"
    name = root / (sample.CODES[0] + "-return.json")
    assert sample._read(name)["rows"][0] == [dates[0], sample.CODES[0], "3.12", "2", ""]
    code, replay = _cli("verify", "--output", root, "--confirmation-sha", result["confirmation_sha256"])
    assert code == 0 and replay["trading_dates"] == dates and replay["scope"] == "TEST_ONLY"
    assert _run(tmp_path, example)[0] == 2
    name.write_text("{}", encoding="utf-8")
    assert _cli("verify", "--output", root, "--confirmation-sha", result["confirmation_sha256"])[0] == 2


@pytest.mark.parametrize("bad", ["missing", "duplicate", "wrong_code", "wrong_adjust", "nan", "sdk_error",
                                 "next_page", "reconnect", "calendar_duplicate"])
def test_failure_preserves_evidence_and_blocks_continuation(tmp_path, example, bad):
    _, fixture, _ = example
    first = sample.CODES[0]
    value = fixture["steps"][first]["returned"]
    if bad == "missing":
        value["rows"].pop()
    elif bad == "duplicate":
        value["rows"][-1] = value["rows"][0]
    elif bad == "wrong_code":
        value["rows"][0][1] = "sz.000001"
    elif bad == "wrong_adjust":
        value["rows"][0][3] = "1"
    elif bad == "nan":
        value["rows"][0][2] = "NaN"
    elif bad == "sdk_error":
        value["error_code"] = "ERROR"
    elif bad == "next_page":
        fixture["steps"][first]["events"].append("95")
    elif bad == "reconnect":
        fixture["steps"][first]["events"].append("connect")
    else:
        calendar = fixture["steps"]["calendar"]["returned"]["rows"]
        calendar[-1] = calendar[0]
    exitcode, result = _run(tmp_path, example)
    assert exitcode == 2 and result["status"] == "FAILED" and result["cleanup_complete"] is True
    root = tmp_path / "unused"
    assert not (root / (sample.CODES[1] + "-call.json")).exists()
    if bad in ("next_page", "reconnect"):
        assert result["counts"]["observed_messages"] == 3
        assert result["counts"]["observed_connections"] == 1
        assert not (root / "logout-call.json").exists()
    elif bad == "calendar_duplicate":
        assert not (root / (first + "-call.json")).exists()
        assert (root / "calendar-return.json").exists()
    else:
        assert sample._read(root / (first + "-return.json"))["rows"] == value["rows"]
    code, replay = _cli("verify", "--output", root, "--confirmation-sha", result["confirmation_sha256"])
    assert code == 2 and replay["status"] == "FAILED" and replay["counts"] == result["counts"]


def test_seal_failure_keeps_actual_count_and_stops(tmp_path, example):
    plan, fixture, _ = example
    root = tmp_path / "unused"
    root.mkdir()
    first = sample.CODES[0]

    def write(path, value):
        if path.name == f"{first}-return.json":
            raise OSError("injected full disk")
        sample.seal(path, value)

    result = sample._capture(root, {"plan": plan, "work_deadline": time.perf_counter() + 5},
                             lambda gate: sample._fixture(fixture, gate), write=write)
    assert result["logical_calls"] == result["observed_messages"] == 4  # Includes cleanup logout.
    assert "injected full disk" in result["errors"][0]
    assert (root / f"{first}-message.json").is_file()
    assert not (root / f"{sample.CODES[1]}-call.json").exists()


def test_work_deadline_blocks_next_sdk_message(tmp_path, example, monkeypatch):
    plan, fixture, _ = example
    now = time.perf_counter()
    clock = [now]
    monkeypatch.setattr(sample.time, "perf_counter", lambda: clock[0])
    root = tmp_path / "unused"
    root.mkdir()

    def factory(gate):
        io, close = sample._fixture(fixture, gate)
        daily = io["daily"]

        def expire(**params):
            value = daily(**params)
            clock[0] = now + 115
            return value

        io["daily"] = expire
        return io, close

    result = sample._capture(root, {"plan": plan, "work_deadline": now + 115}, factory)
    assert "work_deadline" in result["errors"][0]
    assert result["logical_calls"] == result["observed_messages"] == 3
    assert (root / (sample.CODES[0] + "-return.json")).exists()
    assert not (root / "logout-call.json").exists()


def test_unconfirmed_cleanup_is_failed_and_dispatch_is_unknown(tmp_path, example, monkeypatch):
    plan, fixture, _ = example
    fixture_file = tmp_path / "fixture.json"
    _write(fixture_file, fixture)

    def runner(*args, **kwargs):
        assert kwargs["bounded_cleanup_ms"] == 5000
        assert kwargs["hard_deadline_monotonic"] > time.perf_counter()
        return {"ok": False, "pid": 999, "cleanup_complete": False, "tree_empty_observed": None}

    monkeypatch.setattr(sample, "run_probe_worker_process", runner)
    result = sample.execute(plan, "a" * 64, fixture=str(fixture_file))
    assert result["status"] == "FAILED" and result["cleanup_complete"] is False
    assert result["counts"]["observed_messages"] is None
    replay = sample.verify(plan["output"], result["confirmation_sha256"])
    assert replay["status"] == "FAILED" and replay["counts"]["logical_calls"] is None
    with pytest.raises(FileExistsError):
        sample.execute(plan, "a" * 64, fixture=str(fixture_file))


def test_replay_rejects_over_budget_confirmation_even_if_reanchored(tmp_path, example):
    _, result = _run(tmp_path, example)
    assert result["status"] == "COMPLETE", result
    root = tmp_path / "unused"
    confirmation = sample._read(root / "confirmation.json")
    confirmation["observed_clock"] = sample._read(root / "intent.json")["hard_deadline"]
    anchor = _write(root / "confirmation.json", confirmation)
    with pytest.raises(ValueError, match="execution_and_replay_disagree"):
        sample.verify(root, anchor)
