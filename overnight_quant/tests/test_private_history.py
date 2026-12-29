"""TEST_ONLY snapshots. No user references, network or SDK."""
from hashlib import sha256
import json
from pathlib import Path

import pytest

from overnight_quant.data import baostock_close_sample as prices, private_history as history
from overnight_quant.data import theme_registry as registry, ths_history_clues as clues
from overnight_quant.tests import test_baostock_close_sample as price_fixture
from overnight_quant.tests import test_theme_registry as themes, test_ths_single_sample as ths

dairy = price_fixture.dairy


def snapshot(root, paths, extra=()):
    rows = []
    (root / "versions").mkdir()
    (root / "history").mkdir()
    (root / "evidence").mkdir()
    for path in paths:
        raw = path.read_bytes()
        digest = sha256(raw).hexdigest()
        (root / "history" / (digest + ".bin")).write_bytes(raw)
        rows.append(dict(path=str(path), bytes=len(raw), sha256=digest, archive=True, section="TEST_ONLY"))
    raw = json.dumps(rows + list(extra)).encode()
    (root / "evidence/history-references.json").write_bytes(raw)
    return sha256(raw).hexdigest()


@pytest.fixture
def bound(tmp_path, monkeypatch):
    monkeypatch.setattr(history, "_archive", None)
    path = tmp_path / "original"
    path.write_bytes(b'{"value":1}')
    anchor = snapshot(tmp_path, [path, path])
    return history.bind(tmp_path, anchor, tmp_path / "versions"), path, anchor


def test_scope_and_independent_anchor(bound):
    archive, path, anchor = bound
    assert archive.json(path) == {"value": 1}
    assert history.for_index(path) is archive
    assert history.for_index(archive.versions / ("a" * 64 + ".index.json")) is None
    with pytest.raises(ValueError, match="unregistered"):
        history.for_index(path.parent / ("a" * 64 + ".index.json"))
    with pytest.raises(ValueError, match="anchor_mismatch"):
        archive.json(path, "a" * 64)
    with pytest.raises(ValueError, match="size_limit"):
        archive.read(path, 1)
    with pytest.raises(ValueError, match="already_bound"):
        history.bind(archive.root, anchor, archive.versions)
    with pytest.raises(ValueError, match="manifest_changed"):
        history.Archive(archive.root, "0" * 64, archive.versions)


@pytest.mark.parametrize("change", ["absent", "same-size", "length", "hardlink"])
def test_never_falls_back_to_an_intact_original(bound, change):
    archive, path, _ = bound
    file = archive.physical(path)
    if change == "absent":
        file.unlink()
    elif change == "hardlink":
        (file.parent / "alias").hardlink_to(file)
    else:
        file.write_bytes(b'{"value":2}' if change == "same-size" else b"x")
    with pytest.raises(ValueError):
        archive.read(path)
    assert path.read_bytes() == b'{"value":1}'


@pytest.mark.parametrize("path", [r"..\x", r"C:\x\..\y", r"C:\x:stream", r"\\host\share\x", "C:/x//y"])
def test_reject_unsafe_logical_paths(tmp_path, path):
    row = dict(path=path, bytes=0, sha256="0" * 64, archive=True, section="TEST_ONLY")
    with pytest.raises(ValueError, match="invalid_history_reference"):
        history.Archive(tmp_path, snapshot(tmp_path, [], [row]), tmp_path / "versions")


def test_no_ambiguous_reference(tmp_path):
    path = tmp_path / "original"
    path.write_bytes(b"x")
    row = dict(path=str(path).upper(), bytes=1, sha256="0" * 64, archive=True, section="TEST_ONLY")
    with pytest.raises(ValueError, match="conflicting_history_identity"):
        history.Archive(tmp_path, snapshot(tmp_path, [path], [row]), tmp_path / "versions")


def test_registered_series_without_original_directories(tmp_path, monkeypatch):
    monkeypatch.setattr(history, "_archive", None)
    origin = tmp_path / "TEST_ONLY"
    origin.mkdir()
    manifest, _, _ = themes.make_catalog(origin, monkeypatch, themes.DAYS[:3])
    samples = registry.read_registry(manifest)
    expected = registry.load_window(samples)[1]
    original_stub = clues.verify
    monkeypatch.setattr(clues, "verify", lambda *args, archive: original_stub(*args))
    anchor = snapshot(tmp_path, origin.rglob("*.json"))
    origin.rename(tmp_path / "unavailable-test-fixture")
    archive = history.bind(tmp_path, anchor, tmp_path / "versions")
    assert registry.load_window(samples)[1] == expected
    archive.physical(Path(samples[-1].path).parent / "returned.json").write_bytes(b"bad")
    with pytest.raises(ValueError, match="history_copy_changed"):
        registry.load_window(samples)


def test_ths_replay_preserves_synthetic_status(tmp_path):
    run, result, output, returned = ths.run_cli(tmp_path, ths.fixture_file(tmp_path))
    assert run.returncode == 0 and result["actual_http_requests"] == 0
    expected = ths.replay(result, output, returned)
    receipt = sha256(returned.read_bytes()).hexdigest()
    anchor = snapshot(tmp_path, [*output.glob("*.json"), returned])
    output.rename(tmp_path / "unavailable-test-fixture")
    archive = history.Archive(tmp_path, anchor, tmp_path / "versions")
    actual = ths.ths.verify(output, result["completion_sha256"], returned, receipt, archive=archive)
    assert actual == expected and actual["synthetic_test_only"] is True


def test_nested_price_identity_replay(dairy, tmp_path):
    root, result = price_fixture._run_dairy(dairy)
    anchor = snapshot(tmp_path, [p for p in tmp_path.rglob("*") if p.is_file()])
    archive = history.Archive(tmp_path, anchor, tmp_path / "versions")
    root.rename(tmp_path / "unavailable-test-fixture")
    replay = prices.verify(root, result["confirmation_sha256"], archive=archive)
    assert replay["status"] == "COMPLETE" and len(replay["trading_dates"]) == 21
    archive.physical(tmp_path / "official/600127.pdf").write_bytes(b"TEST_ONLY damaged")
    with pytest.raises(ValueError):
        prices.verify(root, result["confirmation_sha256"], archive=archive)
