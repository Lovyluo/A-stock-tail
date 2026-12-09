"""Fixture-only regressions; the archived wheel is never loaded."""
from datetime import timedelta
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import time

import pytest

from overnight_quant.data import baostock_close_sample as sample


def _example(tmp_path, contract):
    now = sample._now()
    codes = contract["codes"]
    messages = {"login": "00", "calendar": "33", **dict.fromkeys(codes, "95"), "logout": "02"}
    plan = {**contract, "run_date": str(now.date()),
            "window_start": now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat(),
            "window_end": now.replace(hour=23, minute=59, second=59, microsecond=999999).isoformat(),
            "output": str(tmp_path / "unused"), "scope": "TEST_ONLY", "sdk_wheel": None,
            "approved_sha": "a" * 40, "identity_status": dict.fromkeys(codes, "SUPPORTED_STATIC")}
    start = now.date() - timedelta(days=120)
    calendar = [[str(start + timedelta(days=i)), "1" if (start + timedelta(days=i)).weekday() < 5 else "0"]
                for i in range(120)]
    dates = [d for d, flag in calendar if flag == "1"][-21:]
    steps = {
        stage: {"events": (["connect"] if stage == "login" else []) + [message],
                "returned": {"error_code": "0", "error_msg": "", "fields": [], "rows": []}}
        for stage, message in messages.items()
    }
    steps["calendar"]["returned"].update(fields=["calendar_date", "is_trading_day"], rows=calendar)
    for code in codes:
        steps[code]["returned"].update(fields=sample.FIELDS.split(","),
                                       rows=[[day, code, "3.12", "2", ""] for day in dates])
    return plan, {"scope": "TEST_ONLY", "steps": steps}, dates


@pytest.fixture
def example(tmp_path):
    return _example(tmp_path, sample.CONTRACT)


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


def _ban_path_io(patch):
    def forbidden(path, *args, **kwargs):
        pytest.fail(f"path I/O before local classification: {path}")

    for method in ("open", "stat", "lstat", "resolve", "exists", "is_file", "is_dir", "read_bytes", "mkdir"):
        patch.setattr(Path, method, forbidden)


@pytest.mark.parametrize("path", [
    r"\\review.invalid\share\plan.json", "//review.invalid/share/plan.json",
    r"\\?\UNC\review.invalid\share\plan.json", r"\\?\D:\plan.json", r"\\.\D:\plan.json",
    "plan.json", "D:plan.json", r"\plan.json", r"D:\safe\..\plan.json",
    r"D:\plan.json:stream", r"D:\NUL.json", "D:\\folder.\\plan.json",
])
def test_validate_rejects_non_local_syntax_before_path_io(path, monkeypatch, capsys):
    def forbidden(value):
        pytest.fail(f"unexpected drive or attribute probe: {value}")

    with monkeypatch.context() as patch:
        _ban_path_io(patch)
        for method in ("_dos_device", "_drive_type", "_attributes"):
            patch.setattr(sample, method, forbidden)
        result = sample.main(["validate", "--plan", path, "--plan-sha", "0" * 64])

    assert result == 2
    assert json.loads(capsys.readouterr().out)["reason"].startswith("local_")


@pytest.mark.parametrize(("device", "drive_type", "probes"), [
    (r"\Device\LanmanRedirector\share", 4, ["mapping"]),
    ("", 0, ["mapping"]),
    (r"\??\C:\substituted", 3, ["mapping"]),
    (r"\Device\HarddiskVolume1", 4, ["mapping", "type"]),
    (r"\Device\HarddiskVolume1", 0, ["mapping", "type"]),
])
def test_validate_rejects_mapped_or_unknown_drive_before_entry_io(device, drive_type, probes, monkeypatch):
    visits = []

    def mapping(drive):
        assert drive == "R:"
        visits.append("mapping")
        return device

    def classify(root):
        assert root == "R:\\"
        visits.append("type")
        return drive_type

    def forbidden(path):
        pytest.fail(f"attribute probe on unverified drive: {path}")

    with monkeypatch.context() as patch:
        _ban_path_io(patch)
        patch.setattr(sample, "_dos_device", mapping)
        patch.setattr(sample, "_drive_type", classify)
        patch.setattr(sample, "_attributes", forbidden)
        assert sample.main(["validate", "--plan", r"R:\plan.json", "--plan-sha", "0" * 64]) == 2
    assert visits == probes


@pytest.mark.parametrize("field", ["sdk_wheel", "output"])
@pytest.mark.parametrize("location", ["unc", "mapped", "unknown", "reparse", "unreadable"])
def test_embedded_paths_are_guarded_before_io(field, location, example, monkeypatch):
    plan, _, _ = example
    unsafe = {
        "unc": "//review.invalid/share/unprobed",
        "mapped": r"R:\unprobed",
        "unknown": r"S:\unprobed",
        "reparse": r"D:\local-to-network\unprobed",
        "unreadable": r"D:\not-confirmed\unprobed",
    }
    plan.update(scope="LIMITED_LIVE", sdk_wheel=r"D:\must-not-open.whl")
    plan[field] = unsafe[location]
    mapping = {"R:": r"\Device\LanmanRedirector\share", "S:": ""}
    visited = []

    def attrs(path):
        visited.append(path.name)
        assert path.name not in ("unprobed", "must-not-open.whl")
        if path.name == "local-to-network":
            return sample.FILE_ATTRIBUTE_DIRECTORY | sample.FILE_ATTRIBUTE_REPARSE_POINT
        if path.name == "not-confirmed":
            raise PermissionError("simulated metadata error")
        return None if path.name in ("unused", ".git") else sample.FILE_ATTRIBUTE_DIRECTORY

    with monkeypatch.context() as patch:
        _ban_path_io(patch)
        patch.setattr(sample, "_dos_device", lambda drive: mapping.get(drive, r"\Device\HarddiskVolume1"))
        patch.setattr(sample, "_drive_type", lambda root: 3)
        patch.setattr(sample, "_attributes", attrs)
        with pytest.raises((ValueError, PermissionError)):
            sample._validate(plan)

    if location in ("reparse", "unreadable"):
        assert visited[-1] == ("local-to-network" if location == "reparse" else "not-confirmed")


def test_plan_and_replay_do_not_traverse_reparse_ancestor(monkeypatch):
    seen = []

    def attrs(path):
        seen.append(path.name)
        assert path.name == "local-to-network"
        return sample.FILE_ATTRIBUTE_DIRECTORY | sample.FILE_ATTRIBUTE_REPARSE_POINT

    with monkeypatch.context() as patch:
        _ban_path_io(patch)
        patch.setattr(sample, "_dos_device", lambda drive: r"\Device\HarddiskVolume1")
        patch.setattr(sample, "_drive_type", lambda root: 3)
        patch.setattr(sample, "_attributes", attrs)
        assert sample.main(["validate", "--plan", r"D:\local-to-network\deep\plan.json",
                            "--plan-sha", "0" * 64]) == 2
        assert sample.main(["verify", "--output", r"D:\local-to-network\deep",
                            "--confirmation-sha", "0" * 64]) == 2
    assert seen == ["local-to-network", "local-to-network"]


def test_validate_accepts_local_plan_wheel_and_fresh_output(tmp_path, example, monkeypatch, capsys):
    plan, _, _ = example
    wheel = tmp_path / "test-only.whl"
    wheel.write_bytes(b"TEST_ONLY; validate hashes without importing SDK")
    monkeypatch.setattr(sample, "WHEEL_SHA", sha256(wheel.read_bytes()).hexdigest())
    plan.update(scope="LIMITED_LIVE", sdk_wheel=wheel.as_posix(), output=Path(plan["output"]).as_posix())
    plan_file = tmp_path / "plan.json"
    anchor = _write(plan_file, plan)
    assert sample.main(["validate", "--plan", plan_file.as_posix(), "--plan-sha", anchor]) == 0
    assert json.loads(capsys.readouterr().out)["logical_calls"] == 0
    assert not Path(plan["output"]).exists()
    (tmp_path / ".git").write_text("TEST_ONLY worktree marker", encoding="utf-8")
    assert sample.main(["validate", "--plan", plan_file.as_posix(), "--plan-sha", anchor]) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "output_must_be_outside_repository"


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


def test_quantum_description_and_four_code_replay(tmp_path):
    codes = ("sh.603038", "sz.000521", "sz.000555", "sz.002076")
    described, draft = _cli("describe", "--contract", sample.QUANTUM_VERSION)
    assert described == 0 and draft["logical_calls"] == 0 and draft["status"] == "NOT_AUTHORIZED"
    assert draft["codes"] == list(codes) and draft["max_sdk_calls"] == draft["max_sdk_messages"] == 7
    fixture = _example(tmp_path, sample.QUANTUM_CONTRACT)
    plan, response, dates = fixture
    response["steps"][codes[-1]]["returned"]["rows"][0][-1] = "0"
    response["steps"][sample.CODES[0]] = response["steps"][codes[0]]
    rc, result = _run(tmp_path, fixture)
    assert rc == 0 and result["status"] == "COMPLETE" and result["cleanup_complete"] is True
    assert result["trading_dates"] == dates and len(dates) == 21
    assert [result["counts"][k] for k in ("logical_calls", "observed_messages", "observed_connections")] == [7, 7, 1]
    root = Path(plan["output"])
    assert {p.name[:-12] for p in root.glob("*.*-return.json")} == set(codes)
    assert sample._read(root / f"{codes[-1]}-return.json")["rows"][0] == [dates[0], codes[-1], "3.12", "2", "0"]
    rc, replay = _cli("verify", "--output", root, "--confirmation-sha", result["confirmation_sha256"])
    assert rc == 0 and replay["scope"] == "TEST_ONLY" and replay["counts"] == result["counts"]
    assert replay["trading_dates"] == dates


@pytest.mark.parametrize("field", ["substitution", "extra", "legacy_schema", "pool_anchor", "identity", "call_limit"])
def test_quantum_plan_rejects_scope_changes_before_dispatch(tmp_path, field):
    fixture = _example(tmp_path, sample.QUANTUM_CONTRACT)
    plan, _, _ = fixture
    if field == "substitution":
        plan["codes"] = [*sample.QUANTUM_CODES[:-1], sample.CODES[0]]
    elif field == "extra":
        plan["codes"] = [*sample.QUANTUM_CODES, sample.CODES[0]]
    elif field == "legacy_schema":
        plan["schema"] = sample.VERSION
    elif field == "pool_anchor":
        plan["research_pool_sha256"] = sample.POOL_SHA
    elif field == "identity":
        plan["identity_status"][sample.QUANTUM_CODES[-1]] = "UNKNOWN"
    else:
        plan["max_sdk_calls"] = 8
    assert _run(tmp_path, fixture)[0] == 2
    assert not Path(plan["output"]).exists()


def test_quantum_rejects_legacy_approval_even_if_plan_sha_matches(monkeypatch):
    legacy = {
        "schema": sample.VERSION, "status": "USER_APPROVED", "plan_sha256": "a" * 64,
        "purpose": "PERSONAL_INTERNAL_HISTORICAL_CLOSE_EVIDENCE",
        "source_use_basis": "UNKNOWN", "known_use_constraint": "NO_KNOWN_PROHIBITION",
        "acknowledges_unknown_basis": True, "non_public": True, "single_use": True,
        "no_access_control_bypass": True, "approval_reference": {},
    }
    monkeypatch.setattr(sample, "_read", lambda *args, **kwargs: legacy)
    with pytest.raises(ValueError, match="approval_scope_mismatch"):
        sample._approval(sample.QUANTUM_CONTRACT, "a" * 64, "test-only", "b" * 64)


@pytest.mark.parametrize("bad", ["missing_date", "extra_page", "reconnect"])
def test_quantum_fourth_response_failure_never_replays_complete(tmp_path, bad):
    fixture = _example(tmp_path, sample.QUANTUM_CONTRACT)
    plan, response, _ = fixture
    last = sample.QUANTUM_CODES[-1]
    step = response["steps"][last]
    if bad == "missing_date":
        step["returned"]["rows"].pop()
    else:
        step["events"].append("95" if bad == "extra_page" else "connect")
    rc, result = _run(tmp_path, fixture)
    assert rc == 2 and result["status"] == "FAILED" and result["cleanup_complete"] is True
    assert result["counts"]["observed_connections"] == 1
    root = Path(plan["output"])
    if bad == "missing_date":
        assert len(sample._read(root / f"{last}-return.json")["rows"]) == 20
    else:
        assert result["counts"]["observed_messages"] == 6
        assert not (root / "logout-call.json").exists()
    rc, replay = _cli("verify", "--output", root, "--confirmation-sha", result["confirmation_sha256"])
    assert rc == 2 and replay["status"] == "FAILED" and replay["counts"] == result["counts"]
