"""TEST_ONLY: synthetic source records and sealed fixture responses. No SDK or real permits."""
from dataclasses import replace
from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path

import pytest

from overnight_quant.data import baostock_close_sample as sealed, private_history as history
from overnight_quant.data import six_close_research as six, theme_changes as themes
from overnight_quant.tests import test_baostock_close_sample as fixtures
from overnight_quant.ui import theme_changes as ui
from overnight_quant.ui.theme_price_strength import relative_gap


@pytest.fixture
def sample(tmp_path, monkeypatch):
    plan, fixture, dates = fixtures._fixed_fixture(
        tmp_path, monkeypatch, "SIX_CONTRACT", fixtures._six_test_evidence(tmp_path), ("pool", "a0", "a1"))
    review = json.loads((tmp_path / "six-source-check.json").read_bytes())
    docs = []
    for s in review["samples"]:
        day = s["date"]
        rows = [dict(m, tags=[m["theme"]], reason_raw=r["reason"], row_date_raw=day,
                     source_row=r["row0"], record_id=r["record_id"])
                for m in review["members"] for r in m["source_rows"][day]]
        rows.append(dict(market_raw=17, code_raw="999999", name_raw="TEST_ONLY",
                         row_date_raw=day, tags=["other"]))
        s.update(observed_at="TEST_ONLY", objects=len(rows), rows=len(rows))
        docs.append(dict(records=rows, batch_id=s["batch"], index_sha256=s["index_sha256"],
                         response_completed_at="TEST_ONLY", received_records=len(rows), request_target_date=day,
                         evidence_integrity_verified=True, capture_execution_result="PASSED"))
    return themes._compare(docs), review, fixture, dates


@pytest.mark.parametrize("wrong", ["batch_id", "request_target_date", "index_sha256", "response_completed_at",
                                   "synthetic_test_only", "record_id", "market_raw", "name_raw",
                                   "reason_raw", "source_row", "tags", "missing"])
def test_no_partial_join(sample, wrong):
    report, review, *_ = sample
    last = report.histories[-1]
    if wrong == "missing":
        last["records"].pop(-2)
    elif wrong in last or wrong == "synthetic_test_only":
        last[wrong] = "changed"
    else:
        last["records"][-2][wrong] = ["different"] if wrong == "tags" else "changed"
    with pytest.raises(ValueError):
        six._match(themes._compare(report.histories), review)


def test_two_independent_groups_and_background(sample):
    report, review, fixture, dates = sample
    scopes = six._match(report, review)

    class TestRows:
        batch = Path("TEST_ONLY")

        def json(self, file):
            raw = fixture["steps"][file.name.removesuffix("-return.json")]["returned"]
            return dict(raw, at="2027-01-15T12:00:00+08:00")

    for code, end in zip(sealed.SIX_CONTRACT["codes"], ("101", "100", "100", "104", "99", "101"), strict=True):
        rows = fixture["steps"][code]["returned"]["rows"]
        for row in rows:
            row[2] = "100"
        rows[1][2], rows[2][2], rows[4][2], rows[-1][2] = "110", "90", "90", end
    first, second = six._project(TestRows(), scopes, dates).values()
    assert first.interval.distribution == (2, 2, 0) and first.interval.midpoint == Fraction(1, 2)
    assert first.added_mean == Fraction(5, 3)
    assert [x.position for x in first.interval.ranks.values()].count(3) == 2
    assert second.interval.distribution == (1, 0, 1) and second.interval.midpoint == 0
    assert not first.stocks.keys() & second.stocks.keys()
    for stock in (*first.stocks.values(), *second.stocks.values()):
        assert len(stock["endpoints"]) == 21
        assert stock["path"]["maximum_drawdown"]["trough"]["date"] == dates[2]
    rows.pop(0)
    with pytest.raises(ValueError, match="series_mismatch"):
        six._project(TestRows(), scopes, dates)


def test_window_roll_and_whole_batch_failure(sample, tmp_path, monkeypatch):
    report, *_ = sample
    monkeypatch.setenv(six.CONFIG, str(tmp_path))
    assert not ui._studies(report, list(six.DAYS), "different")
    assert not ui._studies(report, list(six.DAYS[1:]), six.SERIES)
    assert not ui._studies(report, [*six.DAYS[1:], "2026-12-29"], six.SERIES)
    (tmp_path / "index.csv").write_bytes(b"TEST_ONLY")
    linked = ui._studies(report, list(six.DAYS), six.SERIES)
    assert tuple(linked) == six.LABELS
    assert all(not study.group and "失败" in study.headline for study in linked.values())
    with pytest.raises(ValueError, match="window_mismatch"):
        six.load(tmp_path, replace(report, histories=report.histories[1:]), six.SERIES)


def test_arbitrary_archive_rejected():
    with pytest.raises(ValueError, match="six_unregistered_archive"):
        sealed.verify("unused", history.SIX_CONFIRMATION, archive=object())
    with pytest.raises(ValueError, match="six_unregistered_archive"):
        sealed._validate(dict(sealed.SIX_CONTRACT), archive=object())


def test_catalogue_pins_and_no_fallback(tmp_path, monkeypatch):
    protected = tmp_path / "history"
    protected.mkdir()
    original = tmp_path / history.SIX_BATCH
    original.mkdir()
    (original / "intent.json").write_bytes(b"intact")
    intent = json.dumps({"plan": {"output": str(original), "evidence_dirs": {},
                                  "sdk_wheel": str(tmp_path / "test.whl")}}).encode()
    digest = sha256(intent).hexdigest()
    blob = protected / (digest + ".bin")
    blob.write_bytes(intent)
    index = ("path,bytes,sha256\n"
             f"{history.SIX_BATCH}/confirmation.json,1,{history.SIX_CONFIRMATION}\n"
             f"{history.SIX_BATCH}/intent.json,{len(intent)},{digest}\n").encode()
    (tmp_path / "index.csv").write_bytes(index)
    monkeypatch.setattr(history, "SIX_INDEX", sha256(index).hexdigest())
    blob.write_bytes(b"x" * len(intent))
    with pytest.raises(ValueError, match="catalogue_changed"):
        history.SixArchive(tmp_path)
    blob.unlink()
    with pytest.raises(ValueError, match="missing"):
        history.SixArchive(tmp_path)


def test_tiny_signed_differences_are_not_ties():
    delta = Fraction(2875, 654366)
    assert relative_gap(delta) == "略高 0.004394"
    assert relative_gap(-delta) == "略低 0.004394"
    assert relative_gap(0) == "等于中位数"
