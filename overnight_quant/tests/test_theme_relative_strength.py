"""Synthetic histories and closes only. No SDK, market services or real user settings."""
from copy import deepcopy
from datetime import date, timedelta
from fractions import Fraction
import json

import pytest

from overnight_quant.data import frozen_close_research as prices
from overnight_quant.data import theme_changes as themes
from overnight_quant.data.theme_relative_strength import association, compare
from overnight_quant.tests.fixtures.apptest_network_guard import AppTestNetworkGuard
from overnight_quant.tests.test_frozen_close_research import _charts
from overnight_quant.tests.test_theme_changes import fixtures, row
from overnight_quant.ui import theme_changes as ui

CODES = prices.sealed.QUANTUM_CODES
DAYS = list(ui.DECEMBER)


def sample(monkeypatch, changes=(4, 3, 2, 1), *, alternate=False):
    people = [row(k[3:], name=f"样本{i}", reason="量子科技+另一主题") for i, k in enumerate(CODES)]
    extra = [row(f"99900{i}", name=f"未覆盖{i}", reason="量子科技") for i in range(3)]
    samples = [people, people[:2], people[1:] + extra] if alternate else [people, people, people + extra]
    sel, catalog, histories = fixtures(monkeypatch, samples, ui.DECEMBER)
    group = themes.load_group(sel, catalog)
    theme = next(t for t in group.themes if t.label == "量子科技")
    dates = [(date.fromisoformat(DAYS[-1]) - timedelta(days=i)).isoformat() for i in range(20, -1, -1)]
    stocks = []
    for i, (code, rate) in enumerate(zip(CODES, changes, strict=True)):
        raw = ["10000"] * 19 + [str(100 * (100 + rate)), str((100 + rate)**2)]
        path = prices.close_path(dates, raw)
        stocks.append(dict(identity=code, name=people[i]["name"], path=path,
                           received_at="2026-12-10T12:00:00+08:00", source_sha256="test",
                           disclosure="示例披露", disclosure_dates=DAYS[0],
                           metrics=dict.fromkeys(prices.GROUP_METRICS, Fraction(1)),
                           endpoints=[dict(date=d, code=code, adjustflag="2", close=p, tradestatus="1")
                                      for d, p in zip(dates, raw, strict=True)],
                           attribution=[dict(r, batch_id=h["batch_id"]) for h in group.histories[:2]
                                        for r in h["records"] if r["code_raw"] == code[3:]]))
    return theme, dict(securities=stocks, dates=dates, D=DAYS[-1], label=theme.label,
                       batch=prices.QUANTUM_BATCH), catalog, histories


def test_tied_leaders_no_row_order_tiebreak(monkeypatch):
    theme, study, *_ = sample(monkeypatch, (2, 2, 1, -1))
    observations = compare(theme, study, DAYS)
    assert [k for k, v in observations.items() if not v.missing] == list(CODES[:2])
    assert [v.first.position for v in observations.values()] == [1, 1, 3, 4]
    assert observations[CODES[1]].second.tied
    study["securities"].reverse()
    for s in study["securities"]:
        s["endpoints"].reverse()
    assert compare(theme, study, DAYS) == observations


def test_median_equality_and_no_hits(monkeypatch):
    theme, study, *_ = sample(monkeypatch, (-1, -2, -2, -4))
    obs = compare(theme, study, DAYS)
    assert all(v.missing for v in obs.values())
    assert obs[CODES[1]].classification == "前段等于、后段等于中位数"
    assert obs[CODES[0]].classification == "相对领先延续"
    assert obs[CODES[0]].direction == "两段均跌"


def test_do_not_compare_rounded_values(monkeypatch):
    theme, study, *_ = sample(monkeypatch, (3, 2, 2, 1))
    study["securities"][1]["endpoints"][-1]["close"] = "10404.000001"
    obs = compare(theme, study, DAYS)
    v = obs[CODES[1]]
    assert prices.percent(v.second.change) == prices.percent(v.second.midpoint)
    assert v.second.gap > 0 and v.classification == "前段等于、后段高于中位数"
    assert v.missing == ["前段未高于中位数"]


def test_member_paths_independent_of_price(monkeypatch):
    theme, study, *_ = sample(monkeypatch, alternate=True)
    obs = compare(theme, study, DAYS)
    assert [association(theme, v.source) for v in obs.values()] == [
        "相邻两份延续 · 末份未见", "三份均有关联", "间隔后再次出现", "间隔后再次出现"]
    assert [k for k, v in obs.items() if not v.missing] == [CODES[1]]
    others = frozenset.union(*theme.members) - {v.source for v in obs.values()}
    assert len(others) == 3 and all(association(theme, key) == "本组首次出现" for key in others)
    for stock, end in zip(study["securities"], ("9900", "10500", "10900", "10800"), strict=True):
        stock["endpoints"][-1]["close"] = end
    changed = compare(theme, study, DAYS)
    assert changed[CODES[0]].classification == "相对表现减弱"
    assert changed[CODES[0]].direction == "由涨转跌"
    assert changed[CODES[2]].classification == "相对表现改善"


@pytest.mark.parametrize("fault", ["short", "duplicate", "missing", "close", "code", "adjustflag", "market", "date"])
def test_whole_group_required(monkeypatch, fault):
    theme, study, *_ = sample(monkeypatch)
    stocks = study["securities"]
    if fault == "short":
        stocks.pop()
    elif fault == "duplicate":
        stocks[1] = stocks[0]
    elif fault == "missing":
        stocks[0]["endpoints"].pop(0)
    elif fault == "market":
        stocks[0]["attribution"][0]["market_raw"] = 0
    else:
        stocks[0]["endpoints"][-1][fault] = "0"
    with pytest.raises(ValueError):
        compare(theme, study, DAYS)


def test_switch_and_failure_never_reuse_price_results(monkeypatch, tmp_path):
    from streamlit.testing.v1 import AppTest
    theme, study, catalog, histories = sample(monkeypatch, alternate=True)
    monkeypatch.setenv("THS_HISTORY_BATCHES", json.dumps([
        dict(batch_id=b, index_path=str(tmp_path / b), index_sha256=sha) for b, (_, sha) in catalog.items()]))
    monkeypatch.setattr(themes, "load_history", lambda p, sha: deepcopy(histories[next(
        key for key in catalog if p == str(tmp_path / key))]))
    monkeypatch.setenv(ui.prices.QUANTUM_CONFIG, "synthetic")
    monkeypatch.setattr(ui.prices, "load_quantum", lambda raw: deepcopy(study))
    guard = AppTestNetworkGuard(monkeypatch)
    app = AppTest.from_string("import streamlit as st\nfrom overnight_quant.ui.theme_changes import render\nrender(st)",
                              default_timeout=15).run()
    app.text_input[0].set_value(theme.label).run()
    assert not app.exception and len(_charts(app)) == 1
    assert sum("尚无本组可比价格材料" in e.label for e in app.expander) == 3
    assert any("状态语义 UNKNOWN" in c.value for c in app.caption)
    app.radio[-1].set_value(CODES[2]).run()
    assert CODES[2] in _charts(app)[0].proto.spec
    app.text_input[0].set_value("另一主题").run()
    assert not _charts(app) and not app.exception
    assert any("价格证据不足" in el.proto.body for el in app.get("html"))
    app.text_input[0].set_value(theme.label).run()
    assert CODES[0] in _charts(app)[0].proto.spec
    study["securities"][0]["endpoints"].pop()
    app.run()
    assert not _charts(app) and "未通过核对" in app.info[0].value
    assert not any("rs-row" in el.proto.body for el in app.get("html"))
    assert not app.exception and not any(guard.business_attempts.values())


def test_structure_without_prices_and_no_hits(monkeypatch):
    from streamlit.testing.v1 import AppTest
    theme, study, *_ = sample(monkeypatch, changes=(-4, -3, -2, -1))
    assert not any(not r.missing for r in compare(theme, study, DAYS).values())
    samples = [[row(f"{i:06d}", reason="换人") for i in pair]
               for pair in ((1, 2), (3, 4), (2, 4))]
    selection, catalog, _ = fixtures(monkeypatch, samples, ui.DECEMBER)
    changed, = themes.load_group(selection, catalog).themes
    guard = AppTestNetworkGuard(monkeypatch)
    app = AppTest.from_string("""
import streamlit as st
from overnight_quant.ui import theme_relative_strength as view
from overnight_quant.data.theme_relative_strength import compare
t, days, study, changed = st.session_state.inputs
if st.checkbox("切换"):
    view.structure(st, changed, days)
else:
    view.summary(st, t, days, compare(t, study, days), "示例")
""", default_timeout=15)
    app.session_state.inputs = (theme, DAYS, study, changed)
    app.run()
    assert any("完整比较后，暂无符合条件" in el.proto.body for el in app.get("html"))
    app.checkbox[0].check().run()
    output = "".join(el.proto.body for el in app.get("html"))
    assert "成员缺乏延续" in output and "未做价格比较" in output and "完整比较后" not in output
    assert not app.exception and not any(guard.business_attempts.values())
