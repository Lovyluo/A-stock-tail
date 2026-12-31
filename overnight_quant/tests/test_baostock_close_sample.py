"""Fixture-only regressions; the archived wheel is never loaded."""
import csv
from datetime import timedelta
from fractions import Fraction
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
    start = (sample._day(contract["calendar_start"]) if contract["schema"] in sample.FIXED_WINDOWS
             else now.date() - timedelta(days=120))
    if contract["schema"] == sample.SIX_VERSION:
        # Artificial flags deliberately include two sessions between the comparison dates.
        calendar = [[str(start + timedelta(days=i)), str(int(i % 5 != 0))] for i in range(120)]
    else:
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


def _test_only_evidence(root):
    """Synthetic A1/A2/A3 chain. No original documents or user approvals."""
    contract = sample.DAIRY_CONTRACT
    dates = contract["last_three"]
    sources = [dict(market=m, code=c, name=n) for m, c, n, *_ in sample.DAIRY_IDENTITIES]
    samples = []
    for day, members in zip(dates, (sources[1:2], sources, sources[1:2]), strict=True):
        batch = f"wp2b2-ths-{day.replace('-', '')}-01"
        receipt = root / f"{batch}.json"
        digest = _write(receipt, {"scope": "TEST_ONLY", "day": day})
        index = {"batch": batch, "target": day, "exit": 0, "completion_sha256": digest,
                 "returned_result": str(receipt), "returned_sha256": digest,
                 "files": [{"file": "completion.json", "path": str(receipt), "sha256": digest}]}
        stats = {"batch": batch, "requested": day, "replay": "PASSED", "completion_sha256": digest,
                 "index_sha256": _write(root / f"{batch}.anchors.json", index)}
        rows = [{**member, "date": day, "labels": ["乳业"]} for member in members]
        anchor = _write(root / f"{batch}.attribution.json", {"stats": stats, "rows": rows})
        samples.append({"batch": batch, "date": day, "members": members, "anchor": anchor})

    pool = {"status": "FROZEN", "selected_label": "乳业", "members": sources,
            "rules": {"approved_head": contract["evidence_sha"], "tree": contract["evidence_tree"],
                      "inputs": [s["anchor"] for s in samples[:2]]},
            "eligible_sha256": _write(root / "eligible.json", ["TEST_ONLY"]),
            "shared_sha256": _write(root / "shared-labels.json", ["TEST_ONLY"])}
    pool_hash = _write(root / "research-universe.json", pool)
    comparison = {"topic": "乳业", "decision": "A", "through_necessary_condition": True, "frozen": sources,
                  "samples": samples, "all_three": sources[1:2], "frozen_pool_sha256": pool_hash}
    comparison_hash = _write(root / "comparison.json", comparison)
    official = root / "official"
    official.mkdir()
    entries, pdfs, locators, periods = [], [], [], []
    for source, (_, code, name, sdk, exchange, issuer) in zip(sources, sample.DAIRY_IDENTITIES, strict=True):
        filename = f"{code}.pdf"
        digest = _write(official / filename, ["TEST_ONLY", code])
        proof = {"id": code, "sha256": digest}
        pdfs.append({**proof, "code": code, "file": filename})
        locators.append({"code": code, "name": name, "file": code + ".json",
                         "sha256": _write(official / (code + ".json"), ["TEST_ONLY", name])})
        periods.append({"code": code, "period": "2026-08-17~2026-12-17"})
        entries.append({"source": source, "id": sdk, "issuer": issuer, "exchange": exchange,
                        "proof": [code], "evidence": [proof], "range_status": "VERIFIED_STATIC_IDENTITY_ONLY",
                        "applicable_on": [{"date": d, "status": "VERIFIED"} for d in dates]})
    identity = {"scope": "WP2-B2-A3_STATIC_IDENTITY_ONLY", "authorized_for_capture": False,
                "sha": contract["evidence_sha"], "tree": contract["evidence_tree"],
                "natural_range": ["2026-08-17", "2026-12-14"], "identities": entries,
                "pool_sha256": pool_hash, "a2_comparison_sha256": comparison_hash,
                "pdf_evidence_sha256": _write(root / "pdf-evidence.json", pdfs),
                "locator_receipts_sha256": _write(root / "locator-receipts.json", locators),
                "period_sha256": _write(root / "period.json", {"items": periods})}
    return {"research_pool_sha256": pool_hash, "comparison_sha256": comparison_hash,
            "identity_sha256": _write(root / "identity.json", identity)}


def _fixed_fixture(tmp_path, monkeypatch, attribute, anchors, folders):
    # Pin only fixture wall time and synthetic file hashes in the two test processes.
    # The real bounded worker, monotonic clock, evidence checks and SDK denial remain active.
    now = "2027-01-15T12:00:00+08:00"
    monkeypatch.setattr(sample, "_now", lambda: sample._stamp(now))
    contract = {**getattr(sample, attribute), **anchors}
    monkeypatch.setattr(sample, attribute, contract)
    runner = sample.run_probe_worker_process

    def run_fixture(task, *args, **kwargs):
        assert task["fixture"] and not task["approval"]
        code = ("from overnight_quant.data import baostock_close_sample as m\n"
                f"m.{attribute}.update({anchors!r})\n"
                f"m._now = lambda: m._stamp({now!r})\n"
                "raise SystemExit(m.main(['_worker']))")
        return runner(task, *args, **{**kwargs, "worker_command": [sys.executable, "-B", "-c", code]})

    monkeypatch.setattr(sample, "run_probe_worker_process", run_fixture)
    plan, fixture, dates = _example(tmp_path, contract)
    plan["evidence_dirs"] = dict.fromkeys(folders, str(tmp_path))
    return plan, fixture, dates


@pytest.fixture
def dairy(tmp_path, monkeypatch):
    return _fixed_fixture(tmp_path, monkeypatch, "DAIRY_CONTRACT", _test_only_evidence(tmp_path), ("a1", "a2", "a3"))


def _run_dairy(dairy):
    return _run_fixed(dairy)


def _run_fixed(example):
    plan, fixture, _ = example
    root = Path(plan["output"])
    plan_sha = _write(root.parent / "plan.json", plan)
    path = root.parent / "fixture.json"
    _write(path, fixture)
    result = sample.execute(plan, plan_sha, fixture=str(path))
    replay = sample.verify(root, result["confirmation_sha256"])
    assert replay["status"] == result["status"] and replay["counts"] == result["counts"]
    return root, result


def test_dairy_describe_and_no_authorization(dairy, monkeypatch):
    rc, description = _cli("describe", "--contract", sample.DAIRY_VERSION)
    assert rc == description["logical_calls"] == 0 and description["status"] == "NOT_AUTHORIZED"
    assert description["codes"] == ["sh.600127", "sh.605179", "sz.300313"]
    plan, _, _ = dairy
    monkeypatch.setattr(sample, "run_probe_worker_process", lambda *a, **kw: pytest.fail("worker started"))
    with pytest.raises(ValueError, match="separate_approval_required"):
        sample.execute(plan, "0" * 64)
    assert not Path(plan["output"]).exists()


def test_dairy_static_evidence_cannot_authorize_capture(dairy, tmp_path, monkeypatch):
    wheel = tmp_path / "test-only.whl"
    wheel.write_bytes(b"TEST_ONLY")
    monkeypatch.setattr(sample, "WHEEL_SHA", sample._sha(wheel))
    monkeypatch.setattr(sample, "run_probe_worker_process", lambda *a, **kw: pytest.fail("worker started"))
    plan = dict(dairy[0], scope="LIMITED_LIVE", sdk_wheel=str(wheel))
    path = tmp_path / "test-only-plan.json"
    with pytest.raises(ValueError, match="separate_user_approval_required"):
        sample.execute(plan, _write(path, plan), plan_path=str(path))
    assert not Path(plan["output"]).exists()


def test_dairy_fixed_dates_and_bounded_replay(dairy):
    plan, fixture, dates = dairy
    assert sample._calendar_parameters(plan) == {"start_date": "2026-08-17", "end_date": "2026-12-14"}
    assert len(dates) == 21 and dates[-3:] == ["2026-12-10", "2026-12-11", "2026-12-14"]
    fixture["steps"]["sh.605179"]["returned"]["rows"][-1][-1] = "0"
    root, result = _run_dairy(dairy)
    assert result["status"] == "COMPLETE" and result["cleanup_complete"] is True
    assert result["scope"] == "TEST_ONLY" and result["trading_dates"] == dates
    assert [result["counts"][key] for key in ("logical_calls", "observed_messages", "observed_connections")] == [6, 6, 1]
    for code in plan["codes"]:
        assert sample._read(root / f"{code}-return.json")["rows"] == fixture["steps"][code]["returned"]["rows"]
    (root.parent / "official" / "600127.pdf").write_bytes(b"TEST_ONLY changed")
    with pytest.raises(ValueError, match="execution_and_replay_disagree"):
        sample.verify(root, result["confirmation_sha256"])


@pytest.mark.parametrize("codes", [
    ["sh.600127", "sh.605179"], ["sh.600127", "sh.600127", "sz.300313"],
    ["sh.600127", "sh.605179", "sz.300313", "sz.000555"], ["sz.600127", "sh.605179", "sz.300313"],
    ["sh.605179", "sh.600127", "sz.300313"],
])
def test_dairy_refuses_changed_universe(dairy, codes):
    plan = dict(dairy[0], codes=codes, identity_status=dict.fromkeys(codes, "SUPPORTED_STATIC"))
    with pytest.raises(ValueError, match="plan_contract_mismatch"):
        sample._validate(plan)


@pytest.mark.parametrize("file", ["research-universe.json", "comparison.json", "identity.json",
                                  "period.json", "official/605179.json", "wp2b2-ths-20261214-01.json"])
@pytest.mark.parametrize("missing", [False, True])
def test_dairy_missing_or_modified_evidence(dairy, tmp_path, file, missing):
    path = tmp_path / file
    if missing:
        path.unlink()
    else:
        path.write_bytes(b"{}")
    with pytest.raises((ValueError, OSError)):
        sample._validate(dairy[0])


@pytest.mark.parametrize("bad", ["pool", "a2", "proof", "market", "exchange", "order", "range", "capture", "baseline"])
def test_dairy_rejects_inconsistent_identity_even_with_reanchored_bytes(dairy, tmp_path, bad):
    path = tmp_path / "identity.json"
    doc = sample._read(path)
    first = doc["identities"][0]
    if bad == "pool":
        doc["pool_sha256"] = sample.POOL_SHA
    elif bad == "a2":
        doc["a2_comparison_sha256"] = "0" * 64
    elif bad == "proof":
        first["evidence"][0]["sha256"] = "0" * 64
    elif bad == "market":
        first["source"]["market"] = "17"
    elif bad == "exchange":
        first["exchange"] = "深圳证券交易所"
    elif bad == "order":
        doc["identities"].reverse()
    elif bad == "range":
        doc["natural_range"][0] = "2026-12-10"
    elif bad == "capture":
        doc["authorized_for_capture"] = True
    else:
        doc["sha"] = dairy[0]["approved_sha"]
    dairy[0]["identity_sha256"] = sample.DAIRY_CONTRACT["identity_sha256"] = _write(path, doc)
    with pytest.raises(ValueError):
        sample._validate(dairy[0])


@pytest.mark.parametrize("old", [sample.CONTRACT, sample.QUANTUM_CONTRACT])
def test_dairy_refuses_old_pool_and_approval(dairy, old, tmp_path):
    plan = dairy[0]
    with pytest.raises(ValueError, match="plan_contract_mismatch"):
        sample._validate(dict(plan, research_pool_sha256=old["research_pool_sha256"]))
    with pytest.raises(ValueError, match="historical_sha_not_executable"):
        sample._validate(dict(plan, approved_sha=plan["evidence_sha"]))
    path = tmp_path / "test-only.json"
    anchor = _write(path, {"schema": old["schema"], "status": "TEST_ONLY"})
    with pytest.raises(ValueError, match="approval_scope_mismatch"):
        sample._approval(plan, "a" * 64, path, anchor)


@pytest.mark.parametrize("day", ["2026-12-13", "2026-12-14"])
def test_dairy_run_date_must_follow_cutoff(dairy, day):
    with pytest.raises(ValueError, match="run_must_follow_cutoff"):
        sample._validate(dict(dairy[0], run_date=day, window_start=day + "T10:00:00+08:00",
                              window_end=day + "T11:00:00+08:00"))


@pytest.mark.parametrize("bad", ["gap", "duplicate", "reverse", "flag", "cutoff", "tail", "short"])
def test_dairy_invalid_calendar_stops_before_prices(dairy, bad):
    rows = dairy[1]["steps"]["calendar"]["returned"]["rows"]
    if bad == "gap":
        rows.pop(0)
    elif bad == "duplicate":
        rows[0] = rows[1]
    elif bad == "reverse":
        rows.reverse()
    elif bad == "flag":
        rows[0][1] = "2"
    elif bad == "short":
        for row in rows[:-20]:
            row[1] = "0"
    else:
        rows[-1 if bad == "cutoff" else -4][1] = "0"
    root, result = _run_dairy(dairy)
    assert result["status"] == "FAILED" and "calendar_" in sample._read(root / "worker-result.json")["errors"][0]
    assert (root / "calendar-return.json").exists() and not (root / "sh.600127-call.json").exists()


@pytest.mark.parametrize("bad", ["missing", "duplicate", "order", "code", "adjust", "0", "-1", "NaN",
                                   "Infinity", "", "page", "reconnect"])
def test_dairy_bad_daily_or_extra_dispatch_stops(dairy, bad):
    step = dairy[1]["steps"]["sh.605179"]
    rows = step["returned"]["rows"]
    if bad == "missing":
        rows.pop()
    elif bad == "duplicate":
        rows[0] = rows[1]
    elif bad == "order":
        rows.reverse()
    elif bad == "code":
        rows[0][1] = "sh.600127"
    elif bad == "adjust":
        rows[0][3] = "3"
    elif bad in ("page", "reconnect"):
        step["events"].append("95" if bad == "page" else "connect")
    else:
        rows[0][2] = bad
    root, result = _run_dairy(dairy)
    assert result["status"] == "FAILED" and not (root / "sz.300313-call.json").exists()
    assert result["counts"]["observed_connections"] == 1
    if bad in ("page", "reconnect"):
        assert result["counts"]["observed_messages"] == 4 and not (root / "logout-call.json").exists()
    else:
        assert sample._read(root / "sh.605179-return.json")["rows"] == rows


@pytest.mark.parametrize("bad", ["missing", "corrupt", "deadline", "cleanup", "daily", "tail"])
def test_dairy_replay_cannot_certify_invalid_evidence(dairy, bad):
    root, result = _run_dairy(dairy)
    assert result["status"] == "COMPLETE"
    path = root / "confirmation.json"
    confirmation = sample._read(path)
    anchor = result["confirmation_sha256"]
    if bad == "missing":
        path.unlink()
    elif bad == "corrupt":
        path.write_bytes(b"{}")
    else:
        report = sample._read(root / "report.json")
        if bad == "deadline":
            confirmation["observed_clock"] = sample._read(root / "intent.json")["hard_deadline"]
        elif bad == "cleanup":
            report["process"]["cleanup_complete"] = None
        else:
            name = "sh.605179-return.json" if bad == "daily" else "calendar-return.json"
            returned = sample._read(root / name)
            if bad == "daily":
                returned["rows"].reverse()
            else:
                returned["rows"][-1][1] = "0"
            report["files"][name] = _write(root / name, returned)
        confirmation["report_sha256"] = _write(root / "report.json", report)
        anchor = _write(path, confirmation)
    with pytest.raises((ValueError, OSError)):
        sample.verify(root, anchor)


def _six_test_evidence(root):
    """Synthetic local chain only; no real PDFs, receipts, authorizations or data."""
    contract = sample.SIX_CONTRACT
    days = ["2026-12-16", *contract["comparison_dates"]]
    samples = [dict(date=d, batch=f"TEST_ONLY-{i}", rows=6, index_sha256=str(i) * 64)
               for i, d in enumerate(days)]
    pool = dict(dates=days, anchors=[s["index_sha256"] for s in samples], ledger="e" * 64, priority={})
    sources, entries, index = [], [], []
    for subdir in ("official", "receipts", "panels"):
        (root / subdir).mkdir()

    def indexed(path, payload):
        digest = _write(root / path, payload)
        index.append([path, (root / path).stat().st_size, digest])
        return digest

    for i, (theme, market, code, name, relation, security, exchange, company) in enumerate(sample.SIX_IDENTITIES):
        key = [market, code, name]
        pool["priority"].setdefault(theme, []).append(key)
        active = days[1:] if relation == "retained" else days[2:]
        row = dict(row0=i, reason=theme, record_id=str(i) * 64)
        sources.append(dict(theme=theme, market_raw=market, code_raw=code, name_raw=name,
                            candidate=security, relation=relation,
                            source_rows={d: [row] if d in active else [] for d in days}))
        org = "TEST_ONLY-" + code
        catalog, docs = [], []
        links = [dict(secCode=code, secName=name, orgId=org, adjunctUrl=f"TEST_ONLY/{code}-{kind}")
                 for kind in ("half", "late")]
        payloads = [[dict(code=code, zwjc=name, orgId=org)], dict(announcements=links), "TEST_ONLY", "TEST_ONLY"]
        for j, kind in enumerate(("locator", "period", "half", "late")):
            n = 4 * i + j + 1
            path, receipt = f"official/{code}-{kind}.json", f"receipts/{n:02}.json"
            digest = indexed(path, payloads[j])
            ref = dict(local=path, sha256=digest, request_number=n)
            url = f"https://static.cninfo.com.cn/TEST_ONLY/{code}-{kind}"
            indexed(receipt, dict(n=n, file=Path(path).name, code=code, status=200, kind=kind,
                                  sha256=digest, bytes=(root / path).stat().st_size, url=url))
            if j < 2:
                catalog.append(dict(ref, receipt=receipt))
            else:
                docs.append(dict(ref, issuer_code=code, role=kind, url=url, identity_pages=[1], pdf_pages=1))
        panel = f"panels/{code}.png"
        indexed(panel, "TEST_ONLY")
        docs[0].update(exchange_page=1, rendered_table=panel)
        entries.append(dict(theme=theme, source=key, relation=relation, source_days=active, identity=security,
                            exchange=exchange, company=company, code=code, name=name, cninfo_org_id=org,
                            scope="STATIC_IDENTITY_ONLY", status="VERIFIED", name_change_effective_date=None,
                            change_assessment="NO_TARGET_IDENTITY_CHANGE_IDENTIFIED_IN_REVIEWED_SCOPE",
                            supported_calendar_span=["2026-08-31", "2026-12-28"], catalog_entries=2,
                            catalog_files=catalog, evidence=docs))
    with (root / "index.csv").open("w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows([["path", "bytes", "sha256"], *index])
    pool_sha = _write(root / "pools.json", pool)
    review_sha = _write(root / "six-source-check.json", dict(
        baseline=contract["evidence_sha"], pool_sha256=pool_sha, ledger_sha256=pool["ledger"],
        samples=samples, real_dispatch_authorized=False, members=sources))
    identity = dict(schema="wp4b2_a1_static_identity_v1", installed_sha=contract["evidence_sha"],
                    frozen_pool_sha256=pool_sha, source_review_sha256=review_sha, ledger_sha256=pool["ledger"],
                    source_samples=samples, authorization="NOT_AUTHORIZED_FOR_PRICES", calendar_verified=False,
                    endpoint_dates=None, price_interval_requested=days[1:], ths_market_enum="UNKNOWN",
                    trade_status="UNKNOWN", members=entries)
    return dict(research_pool_sha256=pool_sha, source_review_sha256=review_sha,
                identity_sha256=_write(root / "identity.json", identity),
                identity_table_sha256=_write(root / "身份核对与证据表.md", "TEST_ONLY table"),
                design_sha256=_write(root / "WP4-B2-B.md", "TEST_ONLY design"),
                identity_index_sha256=sample._sha(root / "index.csv"))


@pytest.fixture
def six(tmp_path, monkeypatch):
    return _fixed_fixture(tmp_path, monkeypatch, "SIX_CONTRACT", _six_test_evidence(tmp_path), ("pool", "a0", "a1"))


def test_six_describe_and_no_permission(six, monkeypatch, tmp_path):
    rc, description = _cli("describe", "--contract", sample.SIX_VERSION)
    assert rc == description["logical_calls"] == 0 and description["status"] == "NOT_AUTHORIZED"
    assert description["codes"] == ["sh.603169", "sz.002645", "sz.003036", "sz.301053", "sh.600120", "sz.000555"]
    assert description["tradestatus_semantics"] == "UNKNOWN"
    monkeypatch.setattr(sample, "run_probe_worker_process", lambda *a, **kw: pytest.fail("worker started"))
    plan = six[0]
    with pytest.raises(ValueError, match="separate_approval_required"):
        sample.execute(plan, "0" * 64)
    with pytest.raises(ValueError, match="separate_user_approval_required"):
        sample._approval(plan, "0" * 64, None, None)
    other = tmp_path / "wrong-contract.json"
    with pytest.raises(ValueError, match="approval_scope_mismatch"):
        sample._approval(plan, "0" * 64, other, _write(other, {"schema": sample.DAIRY_VERSION}))
    assert not Path(plan["output"]).exists()


def test_six_bounded_replay_and_independent_pools(six):
    from overnight_quant.data import theme_price_strength as price

    plan, fixture, dates = six
    assert sample._calendar_parameters(plan) == {"start_date": "2026-08-31", "end_date": "2026-12-28"}
    assert len(dates) == 21 and dates[-4] == "2026-12-25" and dates[-1] == "2026-12-28"
    for code, end in zip(plan["codes"], ("102", "102", "99", "100", "101", "101"), strict=True):
        rows = fixture["steps"][code]["returned"]["rows"]
        rows[-4][2], rows[-1][2], rows[-1][4] = "100.00", end, "0"
    root, result = _run_fixed(six)
    assert result["status"] == "COMPLETE" and result["cleanup_complete"] is True
    assert result["scope"] == "TEST_ONLY" and result["trading_dates"] == dates
    assert [result["counts"][key] for key in ("logical_calls", "observed_messages", "observed_connections")] == [9, 9, 1]
    batch = result["confirmation_sha256"]
    points = {}
    for code in plan["codes"]:
        data = sample._read(root / f"{code}-return.json")
        assert data["rows"] == fixture["steps"][code]["returned"]["rows"]
        points[code] = [dict(zip(data["fields"], row), source="BaoStock", batch=batch, frequency="d")
                        for row in data["rows"]]
    assert sum(map(len, points.values())) == 126
    assert sample._read(root / "sz.000555-return.json")["intent_sha256"] == sample._sha(root / "intent.json")
    for label, expected in (("机器人", [1, 1, 4, 3]), ("量子科技", [1, 1])):
        group = [r for r in sample.SIX_IDENTITIES if r[0] == label]
        identities = {r[5]: r[1:4] for r in group}
        scope = price.Pool(label, tuple(plan["comparison_dates"]),
                           frozenset(r[1:4] for r in group if r[4] == "retained"),
                           frozenset(identities.values()), "提及范围扩大")
        subset = [row for c in identities for row in points[c] if row["date"] in scope.dates]
        interval = price.observe(scope, identities, subset, batch=batch)
        legs = [interval.ranks[key] for key in identities.values()]
        assert [leg.position for leg in legs] == expected
        assert legs[0].tied and legs[1].tied
        assert interval.midpoint == Fraction(1)
        if label == "机器人":
            assert interval.distribution == (2, 1, 1) and interval.breadth == Fraction(1, 2)
        else:
            assert all(leg.gap == 0 for leg in legs) and interval.distribution == (2, 0, 0)
        with pytest.raises(ValueError, match="incompatible_endpoint"):
            price.observe(scope, identities, [dict(subset[0], batch="other"), *subset[1:]], batch=batch)
    (root.parent / "receipts/01.json").write_bytes(b"{}")
    with pytest.raises(ValueError, match="execution_and_replay_disagree"):
        sample.verify(root, batch)


@pytest.mark.parametrize("bad", ["missing", "extra", "duplicate", "order", "wrong", "digest", "v3",
                                 "cutoff", "run_date", "baseline", "budget"])
def test_six_frozen_plan(six, bad):
    plan = six[0]
    codes = list(plan["codes"])
    if bad == "missing":
        codes.pop()
    elif bad == "extra":
        codes.append("sh.600127")
    elif bad == "duplicate":
        codes[0] = codes[1]
    elif bad == "order":
        codes.reverse()
    elif bad == "wrong":
        codes[0] = "sz.603169"
    elif bad == "digest":
        plan["identity_sha256"] = "0" * 64
    elif bad == "v3":
        plan["schema"] = sample.DAIRY_VERSION
    elif bad == "cutoff":
        plan["cutoff"] = "2026-12-25"
    elif bad == "run_date":
        for key in ("run_date", "window_start", "window_end"):
            plan[key] = plan[key].replace("2027-01-15", plan["cutoff"])
    elif bad == "baseline":
        plan["approved_sha"] = plan["evidence_sha"]
    else:
        plan["max_sdk_messages"] += 1
    with pytest.raises(ValueError, match="plan_|run_must_follow|historical_sha"):
        sample._validate(dict(plan, codes=codes, identity_status=dict.fromkeys(codes, "SUPPORTED_STATIC")))


@pytest.mark.parametrize("file", ["pools.json", "six-source-check.json", "identity.json", "身份核对与证据表.md",
                                  "WP4-B2-B.md", "index.csv", "receipts/01.json", "official/603169-half.json",
                                  "panels/603169.png"])
@pytest.mark.parametrize("missing", [False, True])
def test_six_hash_chain(six, tmp_path, file, missing):
    path = tmp_path / file
    if missing:
        path.unlink()
    else:
        path.write_bytes(b"{}")
    with pytest.raises((ValueError, OSError)):
        sample._validate(six[0])


@pytest.mark.parametrize("bad", ["batch", "source", "order", "issuer", "receipt", "range", "change", "role"])
def test_six_cross_checks_inside_test_identity(six, tmp_path, bad):
    path = tmp_path / "identity.json"
    doc = sample._read(path)
    first = doc["members"][0]
    if bad == "batch":
        doc["source_samples"][1]["batch"] = "other"
    elif bad == "source":
        first["source"][0] = 33
    elif bad == "order":
        doc["members"].reverse()
    elif bad == "issuer":
        first["company"] = "other"
    elif bad == "receipt":
        first["catalog_files"][0]["request_number"] += 1
    elif bad == "range":
        first["supported_calendar_span"][1] = "2026-12-27"
    elif bad == "change":
        first["name_change_effective_date"] = "2026-12-26"
    else:
        first["evidence"].pop()
    # Only this test's independent fixture contract is changed, never the real anchors.
    sample.SIX_CONTRACT["identity_sha256"] = six[0]["identity_sha256"] = _write(path, doc)
    with pytest.raises(ValueError, match="six_|identity_|issuer_"):
        sample._validate(six[0])


@pytest.mark.parametrize("bad", ["missing", "order", "cutoff", "comparison", "flag", "short"])
def test_six_stops_before_daily(six, bad):
    rows = six[1]["steps"]["calendar"]["returned"]["rows"]
    if bad == "missing":
        rows.pop(0)
    elif bad == "order":
        rows.reverse()
    elif bad == "short":
        for row in rows[:-20]:
            row[1] = "0"
    elif bad == "flag":
        rows[0][1] = "2"
    else:
        rows[-1 if bad == "cutoff" else -4][1] = "0"
    root, result = _run_fixed(six)
    assert result["status"] == "FAILED" and not (root / "sh.603169-call.json").exists()
    assert sample._read(root / "calendar-return.json")["rows"] == rows


@pytest.mark.parametrize("bad", ["code", "missing", "duplicate", "order", "old", "adjust", "page", "reconnect",
                                 "-1", "0", "Infinity", "NaN", ""])
def test_six_no_partial_results(six, bad):
    step = six[1]["steps"]["sh.600120"]
    rows = step["returned"]["rows"]
    if bad == "code":
        rows[0][1] = "sz.000555"
    elif bad == "missing":
        rows.pop()
    elif bad == "duplicate":
        rows[0] = rows[1]
    elif bad == "order":
        rows.reverse()
    elif bad == "old":
        rows[-1][0] = "2026-12-09"
    elif bad == "adjust":
        rows[0][3] = "3"
    elif bad in ("page", "reconnect"):
        step["events"].append("95" if bad == "page" else "connect")
    else:
        rows[0][2] = bad
    root, result = _run_fixed(six)
    assert result["status"] == "FAILED" and "trading_dates" not in result
    assert not (root / "sz.000555-call.json").exists()
    assert result["counts"]["observed_connections"] == 1
    if bad in ("page", "reconnect"):
        assert result["counts"]["observed_messages"] == 7 and not (root / "logout-call.json").exists()
    else:
        assert sample._read(root / "sh.600120-return.json")["rows"] == rows


_NONCANONICAL_CLOSES = ("1_0", "1e1", "+10", " 10", "10 ", "10.", ".5", "１０")


@pytest.mark.parametrize("code,index", [("sh.603169", -4), ("sh.600120", 0)])
@pytest.mark.parametrize("raw", _NONCANONICAL_CLOSES)
def test_six_rejects_raw_close_before_next_stock(six, code, index, raw):
    plan, fixture, _ = six
    rows = fixture["steps"][code]["returned"]["rows"]
    rows[index][2] = raw
    root, result = _run_fixed(six)
    assert result["status"] == "FAILED" and "trading_dates" not in result
    assert sample._read(root / f"{code}-return.json")["rows"] == rows
    worker = sample._read(root / "worker-result.json")
    assert worker["errors"] == [f"{code}:ValueError:daily_close_invalid"]
    for later in plan["codes"][plan["codes"].index(code) + 1:]:
        assert worker["calls_by_stage"][later] == 0 and not (root / f"{later}-call.json").exists()
    assert worker["calls_by_stage"]["logout"] == 1 and result["cleanup_complete"] is True


@pytest.mark.parametrize("code,index", [("sh.603169", 1), ("sh.600120", -1)])
def test_six_replay_rechecks_raw_close_even_with_complete_dispatch(six, code, index):
    root, result = _run_fixed(six)
    assert result["status"] == "COMPLETE"
    intent = sample._read(root / "intent.json")
    report = sample._read(root / "report.json")
    path = root / f"{code}-return.json"
    data = sample._read(path)
    # Exercise semantic replay itself, not merely detection of a changed file hash.
    for raw in (*_NONCANONICAL_CLOSES, "0.00", "-1", "NaN", "Infinity"):
        data["rows"][index][2] = raw
        report["files"][path.name] = _write(path, data)
        with pytest.raises(ValueError, match="^daily_close_invalid$"):
            sample._replay(root, intent, report)


@pytest.mark.parametrize("contract", [sample.CONTRACT, sample.QUANTUM_CONTRACT, sample.DAIRY_CONTRACT])
def test_legacy_daily_preserves_decimal_syntax(tmp_path, contract):
    plan, fixture, dates = _example(tmp_path, contract)
    code = plan["codes"][0]
    data = fixture["steps"][code]["returned"]
    for row, raw in zip(data["rows"], _NONCANONICAL_CLOSES):
        row[2] = raw
    sample._check_daily(data, code, dates, schema=plan["schema"])


@pytest.mark.parametrize("bad", ["missing", "corrupt", "changed_file", "hard", "work", "cleanup", "pipes",
                                 "tree", "count", "retcode", "order", "calendar", "other_batch"])
def test_six_replay_requires_full_confirmation(six, bad):
    root, result = _run_fixed(six)
    assert result["status"] == "COMPLETE"
    path = root / "confirmation.json"
    anchor = result["confirmation_sha256"]
    confirmation = sample._read(path)
    if bad == "missing":
        path.unlink()
    elif bad == "corrupt":
        path.write_bytes(b"{}")
    elif bad == "changed_file":
        (root / "sz.000555-return.json").write_bytes(b"{}")
    else:
        report = sample._read(root / "report.json")
        if bad == "hard":
            confirmation["observed_clock"] = sample._read(root / "intent.json")["hard_deadline"]
        elif bad == "work":
            worker = sample._read(root / "worker-result.json")
            worker["clock"] = sample._read(root / "intent.json")["work_deadline"]
            report["files"]["worker-result.json"] = _write(root / "worker-result.json", worker)
        elif bad == "count":
            report["counts"]["observed_messages"] += 1
        elif bad in ("order", "calendar", "other_batch"):
            name = "calendar-return.json" if bad == "calendar" else "sh.603169-return.json"
            data = sample._read(root / name)
            if bad == "other_batch":
                data["intent_sha256"] = "0" * 64
            elif bad == "order":
                data["rows"].reverse()
            else:
                data["rows"][-4][1] = "0"
            report["files"][name] = _write(root / name, data)
        else:
            report["process"].update({"cleanup": {"cleanup_complete": None}, "pipes": {"stdout_eof": False},
                                      "tree": {"tree_empty_observed": False}, "retcode": {"returncode": 1}}[bad])
        confirmation["report_sha256"] = _write(root / "report.json", report)
        anchor = _write(path, confirmation)
    with pytest.raises((ValueError, OSError)):
        sample.verify(root, anchor)
