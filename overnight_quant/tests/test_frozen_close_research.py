from fractions import Fraction

import pytest

from overnight_quant.data import frozen_close_research as research


def inputs(*values):
    return [f"2026-11-{i:02d}" for i in range(1, len(values) + 1)], list(values)


def test_rising_series_has_no_drawdown_pair():
    result = research.close_path(*inputs("7", "8", "11"))
    assert result["maximum_drawdown"] == {"pct": 0, "peak": None, "trough": None}
    assert result["relative_to_high"]["pct"] == 0
    assert result["normalized"] == [100, Fraction(800, 7), Fraction(1100, 7)]


def test_falling_series_keeps_first_peak_and_last_trough():
    result = research.close_path(*inputs("7.000", "6.2", "3.500"))
    assert result["maximum_drawdown"] == {
        "pct": 50, "peak": {"date": "2026-11-01", "close": "7.000"},
        "trough": {"date": "2026-11-03", "close": "3.500"},
    }
    assert result["relative_to_high"]["pct"] == -50


def test_peak_must_precede_trough_not_use_future_high():
    result = research.close_path(*inputs("4", "3", "20", "17"))
    assert result["maximum_drawdown"]["pct"] == 25
    assert result["maximum_drawdown"]["trough"]["date"] == "2026-11-02"
    assert result["relative_to_high"]["pct"] == -15
    assert result["relative_to_high"]["high"]["date"] == "2026-11-03"


def test_tied_extrema_select_earliest_dates():
    result = research.close_path(*inputs("10", "10.0", "6", "6.0", "10.00", "6"))
    assert result["maximum_drawdown"] == {
        "pct": 40, "peak": {"date": "2026-11-01", "close": "10"},
        "trough": {"date": "2026-11-03", "close": "6"},
    }
    assert result["relative_to_high"]["high"] == {"date": "2026-11-01", "close": "10"}


def test_equal_series_has_no_drawdown():
    result = research.close_path(*inputs("10", "10.0", "10"))
    assert result["maximum_drawdown"]["peak"] is None
    assert result["relative_to_high"]["high"]["date"] == "2026-11-01"


@pytest.mark.parametrize("dates,prices", [
    ([], []), (["2026-11-01"], ["1", "2"]), (["2026-11-01"], [1]),
    (["2026-11-01"], ["NaN"]), (["2026-11-01"], ["Infinity"]),
    (["2026-11-01"], ["0"]), (["2026-11-01"], ["-1"]), (["2026-11-01"], ["bad"]),
    (["2026-11-31"], ["1"]), (["20261101"], ["1"]),
    (["2026-11-01", "2026-11-01"], ["1", "1"]),
    (["2026-11-02", "2026-11-01"], ["1", "1"]),
])
def test_invalid_endpoints_fail_closed(dates, prices):
    with pytest.raises(ValueError):
        research.close_path(dates, prices)


def test_formatting_retains_exact_half_up_semantics():
    assert research.percent(Fraction(6501, 200)) == "32.51%"
    assert research.percent(Fraction(-6501, 200)) == "-32.51%"
    assert research.percent(Fraction(-1, 1000)) == "0.00%"


def test_chart_spec_distinguishes_securities_to_prevent_stale_view():
    from overnight_quant.ui import frozen_close_research as ui

    class ChartSink:
        def altair_chart(self, chart, **options):
            self.spec = chart.to_dict()
            self.key = options["key"]

    sink = ChartSink()
    dates, closes = inputs(*["1"] * 21)
    points = [{"date": day, "close": value, "tradestatus": "1"} for day, value in zip(dates, closes)]
    ui._chart(sink, "sh.600280", points, [100] * 21)
    first_title, first_key = sink.spec["title"], sink.key
    ui._chart(sink, "sh.603030", points, [100] * 21)
    assert sink.spec["title"] != first_title and sink.key != first_key


def test_default_and_invalid_config_cannot_render_unverified_curves(monkeypatch):
    from streamlit.testing.v1 import AppTest
    from overnight_quant.tests.fixtures.apptest_network_guard import AppTestNetworkGuard
    from overnight_quant.ui import frozen_close_research as ui

    guard = AppTestNetworkGuard(monkeypatch)
    monkeypatch.delenv(ui.CONFIG, raising=False)
    code = "import streamlit as st\nfrom overnight_quant.ui.frozen_close_research import render\nrender(st)"
    app = AppTest.from_string(code).run()
    assert not app.exception and not app.get("arrow_vega_lite_chart")
    assert any("不展示替代数据" in c.value for c in app.caption)
    monkeypatch.setenv(ui.CONFIG, '{"capture_dir":"relative"}')
    app.run()
    assert not app.exception and not app.get("arrow_vega_lite_chart")
    assert "未通过核验" in app.info[0].value
    assert not any(guard.business_attempts.values())
