from fractions import Fraction
from hashlib import sha256
import json

import pytest

from overnight_quant.data import frozen_close_research as research


def inputs(*values):
    return [f"2026-11-{i:02d}" for i in range(1, len(values) + 1)], list(values)


def _charts(app):
    return app.get("vega_lite_chart") + app.get("arrow_vega_lite_chart")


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
    monkeypatch.delenv(ui.QUANTUM_CONFIG, raising=False)
    code = "import streamlit as st\nfrom overnight_quant.ui.frozen_close_research import render\nrender(st)"
    app = AppTest.from_string(code).run()
    assert not app.exception and not _charts(app)
    assert any("不展示替代数据" in c.value for c in app.caption)
    monkeypatch.setenv(ui.CONFIG, '{"capture_dir":"relative"}')
    app.run()
    assert not app.exception and not _charts(app)
    assert "未通过核验" in app.info[0].value
    assert not any(guard.business_attempts.values())


def test_group_extrema_use_exact_values_and_include_all_ties():
    high = Fraction(51382, 1000)
    near = Fraction(51381, 1000)
    assert research.percent(high) == research.percent(near)
    data = [
        {"name": name, "metrics": dict(zip(research.GROUP_METRICS, (c5, c10, c20, dd, 0), strict=True))}
        for name, c5, c10, c20, dd in (("甲", near, 1, 4, 0), ("乙", high, 3, 4, 0), ("丙", high, 2, 1, 2))
    ]
    assert research.group_extrema(data) == {
        "C5": (high, ("乙", "丙")), "C10": (3, ("乙",)),
        "C20": (4, ("甲", "乙")), "max_close_drawdown": (0, ("甲", "乙")),
    }


@pytest.fixture
def quantum_materials(tmp_path, monkeypatch):
    """Small sealed UI fixture. The real batch is exercised separately."""
    from overnight_quant.data import ths_history_clues

    sealed = research.sealed
    capture = tmp_path / "capture"
    capture.mkdir()
    paths = {}

    def save(directory, filename, body):
        path = directory / filename
        data = json.dumps(body, ensure_ascii=True).encode("utf-8")
        path.write_bytes(data)
        return path, sha256(data).hexdigest()

    days, _ = inputs(*range(21))
    price_at = "2026-11-22T13:40:10+08:00"
    batch_at = "2026-11-22T12:00:00+08:00"
    confirmed = {"status": "COMPLETE", "scope": "LIMITED_LIVE", "trading_dates": days}
    members, results, checked, files, source_rows = [], [], [], {}, []
    good = {"batch_id": "fixture-ths", "request_target_date": days[-2], "response_completed_at": batch_at,
            "records": source_rows}
    for index, code in enumerate(sealed.QUANTUM_CODES):
        name = f"测试{index}"
        row = {"record_id": code, "source_row": index, "row_date_raw": days[-2], "reason_raw": "量子科技+示例"}
        source_rows.append(row)
        attribution = [{**row, "batch_id": good["batch_id"], "acquired_at": batch_at}]
        members.append({"sdk_code": code, "source_combination": {"name": name},
                        "source_records": attribution, "disclosure_note": "测试披露",
                        "identity_evidence_period": days[-2], "official_sources": []})
        fields = sealed.FIELDS.split(",")
        raw = {"fields": fields, "rows": [[day, code, str(100 + index * i), "2", "1"]
                                          for i, day in enumerate(days)], "at": price_at}
        raw_name = f"{code}-return.json"
        paths[raw_name], files[raw_name] = save(capture, raw_name, raw)
        computed = research.close_path(days, [row[2] for row in raw["rows"]])
        metrics = {f"C{n}": 100 * (computed["normalized"][-1] / computed["normalized"][-n-1] - 1)
                   for n in (5, 10, 20)}
        metrics["max_close_drawdown"] = computed["maximum_drawdown"]["pct"]
        metrics["D_relative_to_sample_high"] = computed["relative_to_high"]["pct"]
        results.append({"code": code, "source_sha256": files[raw_name], "captured_at_beijing": price_at,
                        "endpoints": [dict(zip(fields, r, strict=True)) for r in raw["rows"]],
                        "ths_source_records": attribution,
                        "metrics": {k: {"pct_exact": [v.numerator, v.denominator]} for k, v in metrics.items()}})
        checked.append({"requested_code": code, "returned_sha256": files[raw_name]})

    paths["ths"], ths = save(tmp_path, "ths.json", good)
    pool_path, pool_sha = save(tmp_path, "pool.json", {
        "objects": members, "selected_label": {"label": "量子科技"},
        "sample_batches": {days[-2]: {"anchor_index": str(paths["ths"]), "anchor_sha256": ths,
                                     "batch_id": good["batch_id"], "responded_at": batch_at}},
    })
    paths["report"], report = save(capture, "report.json", {"files": files})
    paths["confirmation"], anchor = save(capture, "confirmation.json", {"report_sha256": report})
    verification_path, proof = save(tmp_path, "proof.json", {
        "replay": confirmed, "confirmed_cleanup": True, "sealed_evidence_files": files,
        "confirmation_sha256": anchor, "report_sha256": report, "row_results": checked,
    })
    analysis_path, analysis = save(tmp_path, "analysis.json", {
        "D": days[-1], "common_trading_dates": days, "state_semantics": "UNKNOWN",
        "source_tag": "量子科技", "confirmation_sha256": anchor, "verification_sha256": proof,
        "pool_sha256": pool_sha, "results": results,
    })
    paths.update(pool=pool_path, analysis=analysis_path, proof=verification_path)
    monkeypatch.setattr(research, "QUANTUM_CONFIRMATION_SHA", anchor)
    monkeypatch.setattr(research, "QUANTUM_VERIFICATION_SHA", proof)
    monkeypatch.setattr(research, "QUANTUM_ANALYSIS_SHA", analysis)
    monkeypatch.setitem(sealed.QUANTUM_CONTRACT, "research_pool_sha256", pool_sha)
    monkeypatch.setattr(sealed, "verify", lambda path, digest: confirmed)
    monkeypatch.setattr(ths_history_clues, "load_history", sealed._read)
    config = {"capture_dir": str(capture), "analysis_path": str(analysis_path),
              "pool_path": str(pool_path), "verification_path": str(verification_path)}
    return config, paths


@pytest.mark.parametrize("name", ["analysis", "proof", "pool", "report", "confirmation", "ths", "sz.000555-return.json"])
def test_quantum_required_anchors_are_read_again_and_fail_closed(quantum_materials, name):
    config, paths = quantum_materials
    study = research.load_quantum_study(**config)
    assert tuple(s["identity"] for s in study["securities"]) == research.sealed.QUANTUM_CODES
    assert study["attribution_dates"] == [("2026-11-20", "2026-11-22T12:00:00+08:00")]
    assert study["D"] == "2026-11-21"
    paths[name].write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="anchor_mismatch"):
        research.load_quantum_study(**config)


def test_homepage_quantum_group_switch_and_anchor_invalidation(quantum_materials, monkeypatch):
    from streamlit.testing.v1 import AppTest
    from overnight_quant.tests.fixtures.apptest_network_guard import AppTestNetworkGuard
    from overnight_quant.ui import frozen_close_research as ui

    config, paths = quantum_materials
    guard = AppTestNetworkGuard(monkeypatch)
    monkeypatch.setenv(ui.QUANTUM_CONFIG, json.dumps(config))
    monkeypatch.delenv(ui.CONFIG, raising=False)
    app = AppTest.from_string("import streamlit as st\n"
                              "from overnight_quant.ui.frozen_close_research import render\nrender(st)").run()
    assert not app.exception
    assert app.subheader[0].value == ui.QUANTUM_TITLE
    assert any("C5 最高" in m.value and "测试3" in m.value for m in app.markdown)
    assert any("2026-11-20" in c.value and "2026-11-22" in c.value for c in app.caption)
    assert all(name in app.get("html")[0].proto.body for name in ("测试0", "测试1", "测试2", "测试3"))
    assert len(_charts(app)) == 1
    first = _charts(app)[0].proto.spec
    app.selectbox[0].select("sz.002076").run()
    assert "sz.002076" in _charts(app)[0].proto.spec
    assert _charts(app)[0].proto.spec != first
    app.radio[0].set_value("旧五股历史").run()
    assert "旧五股" in app.subheader[0].value and not _charts(app)
    assert not any("C5 最高" in m.value for m in app.markdown)
    app.radio[0].set_value("四股同组").run()
    assert _charts(app)
    paths["proof"].write_text("{}", encoding="utf-8")
    app.run()
    assert "不显示本组摘要" in app.info[0].value
    assert not _charts(app) and not app.get("html")
    assert not any(guard.business_attempts.values())
