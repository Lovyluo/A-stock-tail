"""TEST_ONLY catalog and replay fixtures. No capture or live service."""
from copy import deepcopy
import hashlib
import json

import pytest
from streamlit.testing.v1 import AppTest

from overnight_quant.data import theme_registry as registry, ths_history_clues as clues
from overnight_quant.tests.fixtures.apptest_network_guard import AppTestNetworkGuard
from overnight_quant.tests.test_ths_history_clues import row, sample
from overnight_quant.ui import theme_changes as ui

DAYS = ("2025-05-09", "2025-05-12", "2025-05-14", "2025-05-19")


def write(path, value):
    raw = json.dumps(value, ensure_ascii=False).encode()
    path.write_bytes(raw)
    return dict(file=path.name, path=str(path), sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw))


def manifest(path, entries):
    write(path, {"version": "ths_observation_series_v1", "samples": list(reversed(entries))})


@pytest.fixture
def catalog(tmp_path, monkeypatch):
    return make_catalog(tmp_path, monkeypatch, DAYS)


def make_catalog(tmp_path, monkeypatch, days):
    path = tmp_path / "observations.json"
    entries, samples = [], {}
    for i, day in enumerate(days):
        batch = f"test-{i}"
        dst = tmp_path / batch
        dst.mkdir()
        reason = f"共同+第{i}份" + ("+新增标签" if i == 3 else "")
        samples[batch] = sample([row(name="测试甲", date=day, reason=reason),
                                 row(f"0001{i:02}", date=day, reason="共同+例一+例二+例三+例四+例五+例六")])
        obj = {"request.json": {"target_date": day, "started_at": day + "T12:00:00+08:00"},
               "response.json": {"response_completed_at": day + "T12:00:01+08:00"},
               "intent.json": {"target_date": day, "batch_id": batch, "output": str(dst),
                               "contract_hash": registry.CONTRACT, "synthetic_test_only": False},
               "completion.json": {"test_only": True}, "execution.json": {},
               "response-bytes.json": {}, "python-result.json": {}}
        files = [write(dst / key, value) for key, value in obj.items()]
        receipt = write(dst / "returned.json", {"test_only": True})
        anchor = write(dst / "index.json", {"output": str(dst), "files": files,
                       "completion_sha256": files[3]["sha256"], "returned_result": receipt["path"],
                       "returned_sha256": receipt["sha256"]})
        entries.append(dict(series="例组", date=day, batch_id=batch, index_path=anchor["path"],
                            index_sha256=anchor["sha256"]))
    # Only the external live replay result is stubbed. File checks and group logic run normally.
    monkeypatch.setattr(clues, "verify", lambda directory, *args: {
        "evidence_integrity_verified": True, "capture_execution_result": "PASSED", "execution_time_verified": True,
        "synthetic_test_only": False, "sample": deepcopy(samples[directory.name])})
    monkeypatch.setenv(registry.CONFIG, str(path))
    manifest(path, entries)
    return path, entries, samples


@pytest.mark.parametrize("n", [1, 2, 3, 4])
def test_rolling_history(catalog, n):
    path, entries, _ = catalog
    manifest(path, entries[:n])
    windows = list(registry.windows(registry.read_registry(path)).values())
    report, histories = registry.load_window(windows[0])
    assert tuple(h["request_target_date"] for h in histories) == DAYS[:n][-3:]
    assert (report is None) == (n == 1)
    assert sum(len(w) == 2 for w in windows) == n - 1
    assert sum(len(w) == 3 for w in windows) == max(0, n - 2)


def test_series_do_not_mix(catalog):
    path, entries, _ = catalog
    entries[2]["series"] = "另一组"
    manifest(path, entries)
    samples = registry.read_registry(path)
    windows = registry.windows(samples)
    assert all(len({s.series for s in w}) == 1 for w in windows.values())
    assert [s.day for s in next(iter(windows.values()))] == [DAYS[0], DAYS[1], DAYS[3]]
    with pytest.raises(ValueError):
        registry.load_window(samples[-3:])


@pytest.mark.parametrize("key,value", [("date", DAYS[0]), ("date", None), ("date", "2025-02-29"),
                                       ("batch_id", "test-1"), ("series", ""), ("index_sha256", "")])
def test_registry_conflicts(catalog, key, value):
    path, entries, _ = catalog
    entries[-1][key] = value
    manifest(path, entries)
    with pytest.raises(ValueError):
        registry.read_registry(path)


@pytest.mark.parametrize("fault", ["anchor", "missing", "tamper", "date", "name", "market", "replay", "receipt"])
def test_no_silent_skip(catalog, fault, monkeypatch):
    path, entries, samples = catalog
    last = entries[-1]
    dst = path.parent / last["batch_id"]
    if fault == "anchor":
        last["index_sha256"] = "0"*64
    elif fault == "missing":
        last["index_path"] = str(path.parent / "missing.json")
    elif fault in ("tamper", "receipt"):
        write(dst / ("response.json" if fault == "tamper" else "returned.json"), {})
    elif fault == "replay":
        monkeypatch.setattr(clues, "verify", lambda *args: {"evidence_integrity_verified": False})
    else:
        samples[last["batch_id"]]["clues"][0]["source_values"][fault] = "冲突" if fault != "market" else 17
    manifest(path, entries)
    window = next(iter(registry.windows(registry.read_registry(path)).values()))
    with pytest.raises((OSError, ValueError)):
        registry.load_window(window)


def test_no_remote_access(monkeypatch):
    def denied(*args):
        pytest.fail("network path probed")
    monkeypatch.setattr("overnight_quant.data.baostock_close_sample._attributes", denied)
    with pytest.raises(ValueError):
        registry.read_registry("//server/share/observations.json")


def page():
    return AppTest.from_string("import streamlit as st\nfrom overnight_quant.ui.theme_changes import render\n"
                               "render(st, discovery=True)", default_timeout=15).run()


def content(app):
    assert not app.exception
    return "".join(x.proto.body for x in app.get("html"))


def test_update_reset_historical_recheck_and_no_network(catalog, monkeypatch):
    path, entries, _ = catalog
    guard = AppTestNetworkGuard(monkeypatch)
    manifest(path, entries[:1])
    app = page()
    assert any("缺少比较依据" in x.value for x in app.info) and app.dataframe
    manifest(path, entries[:2])
    app.button[0].click().run()
    assert "成员延续" in content(app) and "已更新" in content(app)
    manifest(path, entries[:3])
    app.button[0].click().run()
    assert "成员贯穿" in content(app) and DAYS[0] in content(app)
    assert "/ 10</small>" in content(app)
    old_window_key = app.selectbox[0].key
    app.selectbox[1].set_value("全部标签").run()
    app.number_input[0].set_value(2).run()
    app.text_input[0].set_value("第0份").run()
    assert "第0份" in content(app)
    manifest(path, entries)
    app.button[0].click().run()
    assert app.selectbox[0].key != old_window_key and DAYS[3] in app.selectbox[0].value
    assert DAYS[3] in content(app) and DAYS[0] not in content(app) and not app.text_input[0].value
    assert "/ 11</small>" in content(app)
    assert not app.number_input and app.selectbox[1].value == "发现概览"
    app.text_input[0].set_value("第3份").run()
    assert "第3份" in content(app)
    write(path.parent / "test-3" / "response.json", {})
    app.button[0].click().run()
    assert app.error and not app.text_input and "第3份" not in content(app)
    old = next(k for k in app.selectbox[0].options if DAYS[0] in k and DAYS[2] in k)
    app.selectbox[0].set_value(old.removeprefix("历史 · ")).run()
    assert "历史窗口" in content(app) and not app.error
    app.button[0].click().run()
    assert app.error and not app.text_input
    assert not any(guard.business_attempts.values())


def test_registry_rollback_only_explicit_history(catalog):
    path, entries, _ = catalog
    app = page()
    manifest(path, entries[:2])
    app.button[0].click().run()
    assert app.error and not app.text_input and not app.selectbox
    app.toggle[0].set_value(True).run()
    assert "仅历史回看" in content(app) and "最新登记" not in content(app)
    write(path.parent / "test-3" / "response.json", {})
    app.run()
    assert not app.text_input and "末两份可比" not in content(app)


def test_wrong_batch_cannot_offer_prices(monkeypatch):
    monkeypatch.setenv("FROZEN_DAIRY_CAPTURE", "unused")
    monkeypatch.setenv(ui.prices.QUANTUM_CONFIG, "unused")
    for group in (ui.DAIRY, ui.DECEMBER):
        assert not ui._study_label(list(group), ["unrelated"] * 3)


def test_incomplete_or_misdirected_replay(catalog, monkeypatch):
    path, entries, _ = catalog
    guard = AppTestNetworkGuard(monkeypatch)
    entry = entries[-1]
    index = path.parent / entry["batch_id"] / "index.json"
    original = json.loads(index.read_text(encoding="utf-8"))
    for change in ("returned", "unregistered_file", "partial", "rebound"):
        idx = deepcopy(original)
        if change == "returned":
            idx["returned_result"] = "//server/share/receipt.json"
        elif change == "unregistered_file":
            idx["files"] = [e for e in idx["files"] if e["file"] != "python-result.json"]
        elif change == "partial":
            execution = write(index.parent / "execution.json", {"partial_artifacts": [{"file": "received-0000001.json"}]})
            idx["files"] = [execution if e["file"] == "execution.json" else e for e in idx["files"]]
        else:
            entry["date"] = "2025-05-20"
        entry["index_sha256"] = write(index, idx)["sha256"]
        manifest(path, entries)
        with pytest.raises(ValueError):
            registry.load_window(registry.read_registry(path)[-3:])
    assert not any(guard.business_attempts.values())


def test_changed_during_read_is_rejected(catalog, monkeypatch):
    path, entries, _ = catalog
    original = registry.load_window

    def change(window):
        result = original(window)
        manifest(path, entries[:3])
        return result

    monkeypatch.setattr(registry, "load_window", change)
    app = page()
    assert not app.exception and app.error and not app.text_input and "末两份可比" not in content(app)
    assert "tc_registration" not in app.session_state


@pytest.mark.parametrize("fault", ["short", "wrong", "missing", "corrupt"])
def test_repair_ninth_registration_in_same_session(tmp_path, monkeypatch, fault):
    days = tuple(f"2025-06-{n:02}" for n in range(1, 10))
    path, entries, _ = make_catalog(tmp_path, monkeypatch, days)
    for i, entry in enumerate(entries):
        entry["series"] = f"分组{i // 3}"
    manifest(path, entries[:8])
    app = page()
    assert days[7] in content(app)
    confirmed = registry.read_registry(path)
    damaged = deepcopy(entries)
    body = tmp_path / "test-8" / "response.json"
    intact = body.read_bytes()
    if fault == "missing":
        damaged[-1]["index_path"] = str(tmp_path / "missing.json")
    elif fault == "corrupt":
        body.write_bytes(b"broken")
    else:
        damaged[-1]["index_sha256"] = "0" * (63 if fault == "short" else 64)
    manifest(path, damaged)
    app.button[0].click().run()
    assert app.error and not app.text_input and "末两份可比" not in content(app)
    after_failure = app.session_state.tc_registration
    body.write_bytes(intact)
    manifest(path, entries)
    app.button[0].click().run()
    assert not app.error and days[8] in content(app) and "已更新" in content(app)
    assert after_failure == confirmed
    assert app.session_state.tc_registration == registry.read_registry(path)


@pytest.mark.parametrize("change", ["remove", "rebind", "replace"])
def test_confirmed_registration_is_immutable(catalog, change):
    path, entries, _ = catalog
    app = page()
    confirmed = registry.read_registry(path)
    if change == "remove":
        entries.pop(0)
    elif change == "rebind":
        entries[0]["series"] = "替代"
    else:
        entries[0]["index_sha256"] = "a" * 64
    manifest(path, entries)
    app.button[0].click().run()
    assert app.error and app.toggle and not app.selectbox and not app.exception
    assert app.session_state.tc_registration == confirmed


def test_failed_append_explicit_history_then_repair(catalog):
    path, entries, _ = catalog
    manifest(path, entries[:3])
    app = page()
    confirmed = registry.read_registry(path)
    bad = deepcopy(entries)
    bad[-1]["index_sha256"] = "0" * 64
    manifest(path, bad)
    app.button[0].click().run()
    assert app.error and not app.text_input
    old = next(x for x in app.selectbox[0].options if DAYS[0] in x and DAYS[2] in x)
    app.selectbox[0].set_value(old.removeprefix("历史 · ")).run()
    assert not app.error and "历史窗口" in content(app) and "最新登记 · 核验通过" not in content(app)
    app.text_input[0].set_value("第0份").run()
    assert app.session_state.tc_registration == confirmed and "第0份" in content(app)
    manifest(path, entries)
    app.button[0].click().run()
    assert "已更新" in content(app) and DAYS[3] in content(app) and DAYS[0] not in content(app)
    assert not app.text_input[0].value and "第0份" not in content(app)


def test_manifest_race_preserves_confirmed_entries(catalog, monkeypatch):
    path, entries, _ = catalog
    manifest(path, entries[:3])
    app = page()
    previous = registry.read_registry(path)
    original = registry.load_window

    def change(window):
        result = original(window)
        manifest(path, entries[:3])
        return result

    manifest(path, entries)
    with monkeypatch.context() as patch:
        patch.setattr(registry, "load_window", change)
        app.button[0].click().run()
    assert app.error and not app.exception and app.session_state.tc_registration == previous
    app.button[0].click().run()
    assert not app.error and DAYS[2] in content(app) and DAYS[3] not in content(app)


def test_unverified_entry_outside_latest_window_is_not_latched(catalog):
    path, entries, _ = catalog
    bad = deepcopy(entries)
    bad[0]["index_sha256"] = "0" * 64
    manifest(path, bad)
    app = page()
    assert app.error and not app.exception and "tc_registration" not in app.session_state
    manifest(path, entries)
    app.button[0].click().run()
    assert not app.error and app.session_state.tc_registration == registry.read_registry(path)
