"""Offline discovery fixtures. No private source files or live SDK."""
from datetime import date, timedelta

import pytest

from overnight_quant.data import frozen_close_research as research
from overnight_quant.data import theme_changes as engine
from overnight_quant.tests.fixtures.apptest_network_guard import AppTestNetworkGuard
from overnight_quant.tests.test_frozen_close_research import _charts
from overnight_quant.tests.test_theme_changes import fixtures, row
from overnight_quant.ui import theme_changes as ui
from overnight_quant.ui import theme_discovery as discovery


def test_overlap_and_denominators(monkeypatch):
    a = row(reason="甲+甲+乙+隔")
    b = row("000002", "乙")
    c = row("000003", "甲+丙+乙")
    selection, batches, _ = fixtures(monkeypatch, [
        [a], [row(reason="甲+乙"), b, row("000004", "丁")], [row(reason="甲+隔"), c, b],
    ])
    report = engine.load_group(selection, batches)
    groups = discovery.sections(report)
    assert {k: {t.label for t in v} for k, v in groups.items()} == {
        "扩大且有延续": {"甲"}, "成员贯穿": {"甲"}, "相邻成员接力": {"乙"}, "末份新见": {"丙"},
        "收缩或成员更替": {"乙"}, "数量与占比冲突": set(),
    }
    assert list(discovery.overview(report).values()) == [2, 1, 1, 0]
    text = {t.label: discovery.snapshot(t) for t in report.themes}
    assert "再次出现" in text["隔"] and "末份未见" in text["丁"]
    assert "本组首次见" in text["丙"] and "缺少可比值" in text["丙"]


def test_conflict_not_expansion(monkeypatch):
    a = row(reason="甲")
    selection, batches, _ = fixtures(monkeypatch, [[a], [a, row("000002", "甲"), row("000003", "乙")]])
    report = engine.load_group(selection, batches)
    assert [t.label for t in discovery.sections(report)["数量与占比冲突"]] == ["甲"]
    assert list(discovery.overview(report).values()) == [1, 1, 0, 0]


def dairy(monkeypatch, tmp_path):
    sealed = research.sealed
    people = [row(number, "乳业+其他", market=m, name=n) for m, number, n, *_ in sealed.DAIRY_IDENTITIES]
    _, catalog, histories = fixtures(monkeypatch, [[people[1]], people, [people[1]]], ui.DAIRY)
    monkeypatch.setattr(ui, "_configured_batches", lambda: catalog)
    (tmp_path / research.DAIRY_BATCH).mkdir()
    monkeypatch.setenv("FROZEN_DAIRY_CAPTURE", str(tmp_path / research.DAIRY_BATCH))
    dates = [(date(2026, 11, 22) + timedelta(days=i)).isoformat() for i in range(18)] + list(ui.DAIRY)
    files = {"intent.json": "test"}
    evidence = {"confirmation.json": {"report_sha256": "test"}, "report.json": {"files": files},
                "intent.json": {"plan": dict(sealed.DAIRY_CONTRACT, evidence_dirs={"a1": tmp_path, "a2": tmp_path})},
                "comparison.json": {"samples": []}}
    for day, batch in ui.DAIRY.items():
        evidence["comparison.json"]["samples"].append(dict(date=day, batch=batch, anchor="test"))
        evidence[batch + ".attribution.json"] = {"stats": histories[batch].copy()}
    for code, prices in zip(sealed.DAIRY_CONTRACT["codes"], [(101, 103), (102, 106), (103, 104)], strict=True):
        key = code + "-return.json"
        files[key] = "test"
        evidence[key] = dict(fields=["date", "code", "close", "adjustflag", "tradestatus"],
                             at="2026-12-18T08:55:00+08:00",
                             rows=[[d, code, str(p), "2", "0"] for d, p in zip(dates, [100]*19 + list(prices))])

    def replay(directory, digest):
        assert directory.name == research.DAIRY_BATCH and digest == research.DAIRY_CONFIRMATION_SHA
        return dict(status="COMPLETE", scope="LIMITED_LIVE", trading_dates=dates)

    monkeypatch.setattr(sealed, "verify", replay)
    monkeypatch.setattr(sealed, "_read", lambda path, digest: evidence[path.name])
    return evidence


def test_open_without_query_equality_and_recheck(monkeypatch, tmp_path):
    from streamlit.testing.v1 import AppTest

    evidence = dairy(monkeypatch, tmp_path)
    guard = AppTestNetworkGuard(monkeypatch)
    app = AppTest.from_string("import streamlit as st\nfrom overnight_quant.ui.theme_changes import render\n"
                              "render(st, discovery=True)", default_timeout=15).run()
    next(b for b in app.button if "查看组内" in b.label).click().run()
    text = "".join(e.proto.body for e in app.get("html"))
    assert not app.exception and "完整比较后，暂无符合条件" in text and "0 / 3" in text
    assert "排名 2 → 1" in text and "前段等于中位数" in text and len(_charts(app)) == 1
    app.text_input[0].set_value("其他").run()
    assert not _charts(app) and any("暂无可比材料" in c.value for c in app.caption)
    app.text_input[0].set_value("乳业").run()
    assert len(_charts(app)) == 1
    evidence[list(ui.DAIRY.values())[-1] + ".attribution.json"]["stats"]["index_sha256"] = "broken"
    app.run()
    assert not app.exception and not _charts(app) and any("停止整组" in i.value for i in app.info)
    assert not any(guard.business_attempts.values())


def test_replay_required_before_reading_prices(monkeypatch, tmp_path):
    def reject(directory, digest):
        raise ValueError("bad_confirmation")

    monkeypatch.setattr(research.sealed, "verify", reject)
    with pytest.raises(ValueError, match="bad_confirmation"):
        research.load_dairy_study(str(tmp_path), None, None)
