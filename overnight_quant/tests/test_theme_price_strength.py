"""TEST_ONLY: isolated attribution and price fixtures, no capture authority."""
from dataclasses import replace
from fractions import Fraction as F

import pytest

from overnight_quant.data import theme_changes as themes, theme_price_strength as prices
from overnight_quant.data.theme_relative_strength import compare
from overnight_quant.tests.fixtures.apptest_network_guard import AppTestNetworkGuard
from overnight_quant.tests.test_frozen_close_research import _charts
from overnight_quant.tests.test_theme_discovery import dairy
from overnight_quant.tests.test_theme_relative_strength import DAYS as ORIGINAL, sample as frozen
from overnight_quant.tests.test_theme_strength import DAYS, sample
from overnight_quant.ui import theme_changes as ui


def selected(*labels):
    histories = [sample(d, *tags) for d, tags in zip(DAYS[-len(labels):], labels, strict=True)]
    return next(t for t in themes._compare(histories).themes if t.label == "甲")


def fixture(changes, theme=None):
    theme = theme or selected(*([["甲"] * len(changes)] * 2))
    scope = prices.pool(theme, DAYS[-len(theme.members):])
    mapping = {"sh." + m[1]: m for m in sorted(scope.members)}
    rows = [dict(source="BaoStock", batch="TEST_ONLY", date=day, code=code, frequency="d",
                 adjustflag="2", close=str(value), tradestatus="0")
            for code, change in zip(mapping, changes, strict=True)
            for day, value in zip(scope.dates, (100, 100 + change))]
    return scope, mapping, rows


def run(changes, theme=None):
    scope, mapping, rows = fixture(changes, theme)
    result = prices.observe(scope, mapping, rows, batch="TEST_ONLY")
    assert result == prices.observe(scope, dict(reversed(mapping.items())), rows[::-1], batch="TEST_ONLY")
    return result


@pytest.mark.parametrize("n", [1, 2, 3, 4, 5, 8, 10])
def test_size_and_no_inferred_single_rank(n):
    r = run(list(range(1, n + 1)))
    assert len(r.returns) == n
    if n == 1:
        assert not r.ranks and r.mean is r.midpoint is r.distribution is r.breadth is r.dispersion is None
        assert "单成员" in r.description
    else:
        assert r.midpoint == r.mean == F(n + 1, 2)
        assert r.description == "多数上涨" and r.breadth == 1
        assert r.dispersion == (n, 1, n-1, F(n-1, 2))


@pytest.mark.parametrize("rates,kind,breadth", [
    ([-3, -1, -2], "多数下跌", 0), ([0, 0], "涨跌分化或持平", 0),
    ([5, -1], "涨跌分化或持平", F(1, 2)), ([2, 3, -4, -5], "涨跌分化或持平", F(1, 2)),
    ([-1, -2, 500], "多数下跌", F(1, 3)), ([0, -1, 0, 4], "涨跌分化或持平", F(1, 4)),
])
def test_majority_not_mean(rates, kind, breadth):
    r = run(rates)
    assert r.description == kind and r.breadth == breadth
    assert r.mean == F(sum(rates), len(rates))


def test_exact_competition_rank():
    r = run([2, 2, 1, -1])
    assert [(leg.position, leg.tied) for leg in r.ranks.values()] == [(1, True), (1, True), (3, False), (4, False)]
    assert r.midpoint == F(3, 2)
    scope, ids, rows = fixture([2, 2, 2])
    rows[1]["close"] = "102.000000000001"
    legs = list(prices.observe(scope, ids, rows, batch="TEST_ONLY").ranks.values())
    assert not legs[0].tied and legs[0].gap == F(1, 10**12)
    assert legs[1].tied and legs[1].gap == 0


@pytest.mark.parametrize("field,value", [
    ("source", "other"), ("batch", "other"), ("code", "sz.000001"), ("date", DAYS[0]),
    ("adjustflag", "1"), ("frequency", "w"), ("close", 1), ("close", "-5"), ("close", "0"),
    ("close", "NaN"), ("close", "inf"), ("close", "1/2"), ("close", None),
])
def test_incompatible_endpoint(field, value):
    scope, ids, rows = fixture([1, 2, 3])
    rows[0][field] = value
    with pytest.raises(ValueError):
        prices.observe(scope, ids, rows, batch="TEST_ONLY")


def test_no_duplicate_substitution_or_smaller_denominator():
    scope, ids, rows = fixture([1, 2, 3])
    for bad in (rows[:-1], rows[2:], rows[1:] + [rows[1]], rows + rows):
        with pytest.raises(ValueError):
            prices.observe(scope, ids, bad, batch="TEST_ONLY")
    for bad in ({}, dict(ids, other=next(iter(ids.values()))), dict.fromkeys(ids, next(iter(ids.values())))):
        with pytest.raises(ValueError):
            prices.observe(scope, bad, rows, batch="TEST_ONLY")
    conflict = replace(scope, after=scope.after | {(2, "000001", "异名")})
    with pytest.raises(ValueError, match="conflicting"):
        prices.observe(conflict, ids, rows, batch="TEST_ONLY")


@pytest.mark.parametrize("before,after,move", [
    (["甲", "乙"], ["甲", "甲"], "提及范围扩大"),
    (["甲", "甲"], ["乙", "甲"], "提及范围收缩"),
])
@pytest.mark.parametrize("rates,desc", [([3, 1], "多数上涨"), ([-1, -3], "多数下跌"), ([1, -2], "涨跌分化")])
def test_cross_not_causal(before, after, move, rates, desc):
    result = run(rates, selected(before, after))
    assert result.contrast.startswith(f"{move}，{desc}")


def test_turnover_conflict_absence_and_wrong_window():
    swapped = selected(["甲", "甲"], ["乙", "乙", "甲"])
    scope = prices.pool(swapped, DAYS[-2:])
    assert [len(g) for _, g in scope.groups] == [0, 1, 2]
    assert "冲突" in run([1, -1], selected(["甲"], ["甲", "甲", "乙"])).contrast
    back = selected(["甲"], ["乙"], ["甲", "甲"])
    assert "不可比" in run([0, 0], back).contrast
    assert back.returning and len(prices.pool(back, DAYS).members) == 2
    with pytest.raises(ValueError):
        prices.pool(back, (DAYS[0], DAYS[1], "2026-02-04"))


def test_two_samples_do_not_trigger_core_and_frozen_scope_does_not_drift(monkeypatch):
    t, study, *_ = frozen(monkeypatch, alternate=True)
    both = prices.frozen_intervals(t, ORIGINAL, compare(t, study, ORIGINAL))
    assert len(both[1].pool.members) == 7 and all(len(i.returns) == 4 for i in both)
    original = replace(t, records=t.records[:2], members=t.members[:2], changes=t.changes[:1])
    scope = prices.pool(original, ORIGINAL[:2])
    assert prices.original_pair(scope, study) == both[0]
    assert prices.original_pair(scope, study).distribution == (4, 0, 0)
    with pytest.raises(ValueError):
        prices.original_pair(prices.pool(t, ORIGINAL), study)
    with pytest.raises(ValueError):
        prices.original_pair(scope, dict(study, batch="other"))
    study["securities"][0]["endpoints"][-2]["batch"] = "other"
    with pytest.raises(ValueError):
        prices.original_pair(scope, study)


def test_exact_label_different_registration_cannot_reuse_prices(monkeypatch, tmp_path):
    dairy(monkeypatch, tmp_path)
    dates = list(ui.DAIRY)
    report = themes.load_group(ui.DAIRY, ui._configured_batches())
    assert ui._study(report, dates).segments
    changed = dict(report.histories[-1], batch_id="different")
    assert ui._study(replace(report, histories=(*report.histories[:-1], changed)), dates) is None
    assert ui._study(report, [*dates[:-1], "2026-12-15"]) is None


def test_dashboard_complete_then_missing_then_invalid(monkeypatch, tmp_path):
    from streamlit.testing.v1 import AppTest
    evidence = dairy(monkeypatch, tmp_path)
    guard = AppTestNetworkGuard(monkeypatch)
    app = AppTest.from_string("import streamlit as st\nfrom overnight_quant.ui.theme_changes import render\n"
                              "render(st, discovery=True)", default_timeout=15).run()

    def body():
        assert not app.exception
        return "".join(e.proto.body for e in app.get("html"))

    assert "固定 3 股 · 多数上涨" in "".join(c.value for c in app.caption)
    next(b for b in app.button if "查看组内" in b.label).click().run()
    assert "涨 3" in body() and "0 / 3" in body() and "100.00%" in body() and _charts(app)
    app.text_input[0].set_value("其他").run()
    assert "多数上涨" not in body() and "tp-period" not in body() and not _charts(app)
    app.text_input[0].set_value("乳业").run()
    evidence["sh.605179-return.json"]["rows"][-1][2] = "0"
    app.run()
    assert "tp-period" not in body() and not _charts(app) and "停止整组" in app.info[0].value
    assert not any(guard.business_attempts.values())
