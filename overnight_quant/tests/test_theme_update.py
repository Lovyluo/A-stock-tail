"""Offline only. The real launcher always receives -Fixture, never -Execute."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
import shutil
from threading import Barrier

import pytest

from overnight_quant.data import theme_registry as registry, theme_update as update, ths_single_sample as ths
from overnight_quant.data.theme_publication import Store
from overnight_quant.tests.fixtures.theme_update_demo import Demo, fixture
from overnight_quant.tests.test_theme_registry import make_catalog, DAYS, page, content


@pytest.fixture
def demo(tmp_path, monkeypatch):
    monkeypatch.setenv("THS_UPDATE_PWSH", shutil.which("pwsh") or shutil.which("powershell"))
    base, _, _ = make_catalog(tmp_path, monkeypatch, DAYS[:3])
    root = tmp_path / "work"
    root.mkdir()
    store = Store(base, ths.digest(base.read_bytes()), root)
    store.install()
    source = tmp_path / "test-only.json"
    fixture(source, DAYS[-1])
    return Demo(store, source, DAYS[-1], update._git("rev-parse", "HEAD"))


def launch(demo):
    version = demo.store.current()
    return demo.start(version, demo.offer(version).request)


def test_one_click_restart_and_real_admission_rejects_fixture(demo, monkeypatch):
    monkeypatch.setattr(update, "configured", lambda _: demo)
    app = page()
    assert DAYS[-1] not in content(app)
    app.text_input[0].set_value("第0份").run()
    app.button[1].click().run()
    assert "更新成功" in content(app) and DAYS[-1] in content(app) and app.text_input[0].value == ""
    assert app.button[1].disabled
    reopened = page()
    reopened.text_input[0].set_value("演练新线索").run()
    assert "演练新线索" in content(reopened) and "演练甲" in content(reopened)
    st = demo.store
    version = Store(st.base, st.anchor, st.directory).current()
    assert len(version.samples) == 4 and version.pending is None
    with pytest.raises(ValueError, match="invalid_sample_binding"):
        registry.load_window(version.samples[-3:])
    assert len(list((demo.state / "intents").iterdir())) == 1
    assert json.loads(next(st.files.glob("*.returned.json")).read_bytes())["actual_http_requests"] == 0
    snapshot = st.files / (version.anchor + ".json")
    snapshot.write_bytes(st.base.read_bytes())
    with pytest.raises(ValueError, match="anchor"):
        st.current()


def test_two_clicks_one_dispatch(demo):
    original = demo.store.current()
    req = demo.offer(original).request
    barrier = Barrier(2)

    def click(_):
        barrier.wait(timeout=5)
        try:
            return demo.start(original, req)
        except ValueError as exc:
            assert str(exc) == "already_claimed"
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(click, range(2)))
    assert sum(bool(x) for x in results) == 1
    assert len(list((demo.state / "intents").iterdir())) == 1
    with pytest.raises(ValueError, match="already_claimed"):
        demo.start(original, req)


@pytest.mark.parametrize("fault", ["empty", "date", "missing_identity", "bad_response", "oversize"])
def test_reject_invalid_without_publishing(demo, fault):
    if fault == "empty":
        fixture(demo.source, demo.day, [])
    if fault == "date":
        fixture(demo.source, DAYS[0])
    if fault == "missing_identity":
        fixture(demo.source, demo.day, [{"reason": "TEST_ONLY", "date": demo.day}])
    if fault == "bad_response":
        demo.source.write_bytes(b"{}")
    if fault == "oversize":
        fixture(demo.source, demo.day, [{"reason": "x" * 1048577}])
    original = demo.store.current()
    with pytest.raises((ValueError, KeyError)):
        launch(demo)
    after = demo.store.current()
    assert after.samples == original.samples and after.pending and demo.offer(after).request is None
    assert not list(demo.store.files.glob("*.tmp"))


@pytest.mark.parametrize("stage", ["replay", "publish"])
def test_restart_offline_only_after_failure(demo, monkeypatch, stage):
    def interrupted(*args):
        raise OSError("interrupted")
    store = demo.store
    with monkeypatch.context() as patch:
        if stage == "replay":
            patch.setattr(update, "_replay", interrupted)
        else:
            patch.setattr(store, "publish", interrupted)
        with pytest.raises(OSError, match="interrupted"):
            launch(demo)
    pending = store.current()
    assert pending.seal and len(pending.samples) == 3 and demo.offer(pending).recover
    monkeypatch.setattr(demo, "_arguments", lambda *_: pytest.fail("no second dispatch"))
    demo.store = Store(store.base, store.anchor, store.directory)
    assert demo.recover(pending).samples[-1].day == demo.day
    with pytest.raises(ValueError):
        demo.recover(pending)


def test_interrupted_and_tampered_evidence_no_retry(demo, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(update, "_replay", lambda *_: (_ for _ in ()).throw(ValueError("interrupted")))
        with pytest.raises(ValueError, match="interrupted"):
            launch(demo)
    pending = demo.store.current()
    (demo.state / pending.pending.batch / "response.json").write_bytes(b"{}")
    with pytest.raises(ValueError, match="evidence_changed"):
        demo.recover(pending)
    assert demo.store.current() == pending


def test_lost_receipt_cleanup_blocks_and_ui_disabled(demo, monkeypatch):
    version = demo.store.current()
    req = demo.offer(version).request
    demo.store.claim(version, req)
    assert not demo.offer(demo.store.current()).request
    with pytest.raises(ValueError, match="no_confirmed_receipt"):
        demo.recover(demo.store.current())
    result = {"supervisor_process": dict(ok=True, cleanup_complete=False)}
    with pytest.raises(ValueError, match="cleanup_unknown"):
        update._check_result(result, req, demo.state / req.batch, True)
    demo.state.mkdir()
    (demo.state / "cleanup-incomplete.json").touch()
    with pytest.raises(ValueError, match="cleanup_blocked"):
        update._ready(demo.state)


def test_old_ledger_cannot_hide_publication_on_restart(demo):
    store = demo.store
    initial = store.db.read_bytes()
    launch(demo)
    store.db.write_bytes(initial)
    with pytest.raises(ValueError, match="stale_ledger"):
        Store(store.base, store.anchor, store.directory).current()


def test_crash_after_checkpoint_requires_explicit_recovery(demo, monkeypatch):
    real = demo.window

    def crash(samples):
        if list(demo.store.directory.glob("*.next")):
            raise OSError("reload interrupted")
        return real(samples)

    with monkeypatch.context() as patch:
        patch.setattr(demo, "window", crash)
        with pytest.raises(OSError, match="reload interrupted"):
            launch(demo)
    pending = demo.store.current()
    assert pending.seal and len(pending.samples) == 3
    assert len(demo.recover(pending).samples) == 4


def test_registry_changed_during_publish_rolls_back(demo, monkeypatch):
    original = demo.store.base.read_bytes()
    load = demo.window

    def interfere(window):
        if window[-1].day == demo.day:
            demo.store.base.write_bytes(b"{}")
        return load(window)

    monkeypatch.setattr(demo, "window", interfere)
    with pytest.raises(ValueError, match="anchor"):
        launch(demo)
    demo.store.base.write_bytes(original)
    assert len(demo.store.current().samples) == 3


def test_default_no_approval_expired_used_wrong_identity(demo, monkeypatch):
    service = update.Update(demo.store)
    service.state = demo.state
    version = demo.store.current()
    monkeypatch.delenv("THS_UPDATE_ENABLED", raising=False)
    assert not service.offer(version).request
    monkeypatch.setenv("THS_UPDATE_ENABLED", "1")
    monkeypatch.delenv("THS_UPDATE_PERMISSION", raising=False)
    assert "没有" in service.offer(version).text
    monkeypatch.setenv("THS_UPDATE_SERIES", version.samples[-1].series)
    monkeypatch.setenv("THS_UPDATE_PERMISSION", str(demo.source))
    # Incomplete metadata, never a permit. No PowerShell or live requests.
    meta = dict(target_date=demo.day, batch_id="test-only", approved_sha=demo.head,
                window_start="2000-01-01T12:00:00+08:00", window_end="2000-01-01T12:01:00+08:00")

    def set_meta():
        demo.source.write_bytes(json.dumps(meta).encode())
        monkeypatch.setenv("THS_UPDATE_PERMISSION_SHA256", ths.digest(demo.source.read_bytes()))

    set_meta()
    assert "过期" in service.offer(version).text
    meta.update(window_start="2000-01-01T12:00:00+08:00", window_end="9999-01-01T12:01:00+08:00",
                approval_reference=dict(local_original_path=str(demo.source)))
    set_meta()
    with pytest.raises(ValueError, match="identity_or_scope"):
        service.offer(version)
    monkeypatch.setattr(ths, "check_permission", lambda *a, **kw: None)
    (service.state / "intents").mkdir(parents=True)
    (service.state / "intents/test-only.json").touch()
    assert "已使用" in service.offer(version).text
    with pytest.raises(ValueError):
        demo.store.claim(version, replace(demo.offer(version).request, day=DAYS[0]))
    monkeypatch.setenv("THS_UPDATE_PWSH", str(demo.source))
    with pytest.raises(ValueError, match="unexpected_shell"):
        update._shell()


def test_conflicting_existing_window_stops_before_dispatch(demo, monkeypatch):
    original = demo.window

    def conflict(window):
        if len(window) > 1:
            raise ValueError("conflicting_source_record")
        return original(window)

    monkeypatch.setattr(demo, "window", conflict)
    with pytest.raises(ValueError, match="conflicting_source_record"):
        launch(demo)
    assert demo.store.current().pending is None and not demo.state.exists()
