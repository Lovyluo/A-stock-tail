"""Offline fixtures only: source combinations are not exchange identifiers."""
from copy import deepcopy
from fractions import Fraction
import json

import pytest

from overnight_quant.data import theme_changes as engine
from overnight_quant.tests.fixtures.apptest_network_guard import AppTestNetworkGuard
from overnight_quant.tests.test_ths_history_clues import explain, row
from overnight_quant.ui import theme_changes as ui


def fixtures(monkeypatch, samples, selection=None):
    selection = selection or {f"2025-04-0{i}": f"test-{i}" for i in range(1, len(samples) + 1)}
    histories, catalog = {}, {}
    for i, ((day, batch), records) in enumerate(zip(selection.items(), samples, strict=True)):
        digest = str(i) * 64
        h = explain([dict(r, date=day) for r in records])
        h.update(request_target_date=day, batch_id=batch, index_sha256=digest)
        histories[batch] = h
        catalog[batch] = (batch, digest)
    monkeypatch.setattr(engine, "load_history", lambda path, sha: deepcopy(histories[path]))
    return dict(reversed(selection.items())), catalog, histories


def rows(*codes):
    return [row(f"{i:06d}", reason="样本标签", name=f"测试{i}") for i in codes]


def test_exact_dedup_and_multi_attribution(monkeypatch):
    a = row(reason="A+A+甲")
    b = row(reason="A+甲类")
    sel, cat, _ = fixtures(monkeypatch, [[a, a, b], [a, dict(a, market=22), dict(a, name="另一名称")]])
    group = engine.load_group(sel, cat)
    assert group.totals == (1, 3)
    assert [t.label for t in group.themes] == ["A", "甲", "甲类"]
    theme = group.themes[0]
    assert [len(rows) for rows in theme.records] == [2, 3]
    assert theme.frequency == 2 and theme.shares == (1, 1) and not theme.relay
    assert theme.last_movement == "占比不变"
    assert len(theme.common) == 1 and len(theme.changes[0].new) == 2
    assert group.themes[-1].shares == (1, None) and group.themes[-1].changes == (None,)


@pytest.mark.parametrize("counts,expected", [
    ((1, 3, 2, 7), "数量占比反向"), ((2, 7, 1, 3), "数量占比反向"),
    ((1, 3, 2, 6), "占比不变"), ((1, 2, 1, 3), "数量不变"),
    ((1, 3, 2, 4), "提及范围扩大"), ((2, 4, 1, 3), "提及范围收缩"),
    ((1, 501, 2, 1001), "提及范围扩大"),
])
def test_exact_ratios(monkeypatch, counts, expected):
    a, n, b, m = counts
    def batch(size, total):
        return [dict(r, reason="A" if i < size else "B") for i, r in enumerate(rows(*range(total)))]
    sel, cat, _ = fixtures(monkeypatch, [batch(a, n), batch(b, m)])
    group = engine.load_group(sel, cat)
    assert group.themes[0].last_movement == expected
    assert group.themes[0].changes[0].share_delta == Fraction(b, m) - Fraction(a, n)


def test_relay_returning_and_no_overlap(monkeypatch):
    samples = [rows(1, 2), rows(2, 3), rows(1, 3, 4)]
    for i, extra in enumerate(["换人+隔份", "换人", "换人+隔份+新词"]):
        samples[i].append(row(str(100001 + i % 2), reason=extra))
    sel, cat, _ = fixtures(monkeypatch, samples)
    group = engine.load_group(sel, cat)
    themes = {t.label: t for t in group.themes}
    t = themes["样本标签"]
    assert t.relay and not t.common and t.changes[1].turnover
    assert t.changes[1].retention == Fraction(1, 2)
    assert len(t.returning) == 1 and len(t.changes[1].new - t.returning) == 1
    assert not themes["换人"].relay and not themes["换人"].changes[0].kept
    assert themes["隔份"].returning and themes["隔份"].changes == (None, None)
    assert themes["新词"].first_seen == 2 and themes["新词"].frequency == 1
    assert group.summary()["no_overlap"] == group.summary()["relay"] == 1
    assert group.summary()["fixed"] == 2 and group.summary()["repeated"] == 3


@pytest.mark.parametrize("fault", ["anchor", "missing", "duplicate", "date", "row", "batch", "empty",
                                   "code_raw", "market_raw", "name_raw", "tags"])
def test_incomplete_group_cannot_shrink(monkeypatch, fault):
    sel, cat, histories = fixtures(monkeypatch, [rows(1)] * 3)
    h = histories["test-2"]
    if fault == "missing":
        del cat["test-2"]
    elif fault == "duplicate":
        sel["2025-04-02"] = "test-1"
    elif fault == "empty":
        h["records"] = []
    elif fault == "row":
        h["records"][0]["row_date_raw"] = "2025-04-01"
    elif fault in ("anchor", "date", "batch"):
        h[dict(anchor="index_sha256", date="request_target_date", batch="batch_id")[fault]] = "wrong"
    else:
        h["records"][0][fault] = None
    with pytest.raises(ValueError):
        engine.load_group(sel, cat)


def test_scope_requires_price_records_not_just_label(monkeypatch):
    sel, cat, _ = fixtures(monkeypatch, [rows(1, 2, 3, 4), rows(2), rows(2, 5, 6, 7)])
    group = engine.load_group(sel, cat)
    t = group.themes[0]
    study = dict(label=t.label, securities=[
        dict(attribution=[dict(r, batch_id=h["batch_id"]) for h in group.histories[:2]
                          for r in h["records"] if r["name_raw"] == f"测试{i}"]) for i in range(1, 5)])
    assert ui._price_scope(study, t, group) == "已有价格研究覆盖固定4股，非完整7股集合。"
    study["securities"][0]["attribution"][0]["record_id"] = "wrong"
    with pytest.raises(ValueError):
        ui._price_scope(study, t, group)


def test_home_search_switch_invalidated_anchor_and_offline(monkeypatch, tmp_path):
    from streamlit.testing.v1 import AppTest
    from overnight_quant.ui import dashboard

    _, catalog, histories = fixtures(monkeypatch, [[row(reason="甲+乙"), row("000002", reason="乙")]] * 3,
                                      ui.DECEMBER)
    entries = [dict(batch_id=b, index_path=str(tmp_path / b), index_sha256=sha)
               for b, (_, sha) in catalog.items()]
    monkeypatch.setenv("THS_HISTORY_BATCHES", json.dumps(entries))
    monkeypatch.setattr(engine, "load_history", lambda path, sha: histories[next(
        b for b in catalog if path == str(tmp_path / b))])
    guard = AppTestNetworkGuard(monkeypatch)
    app = AppTest.from_file(str(dashboard.__file__), default_timeout=15).run()
    assert not app.exception and "题材变化观察" in app.get("html")[0].proto.body
    def content():
        return "".join(t.proto.body for t in app.get("html"))
    app.text_input[0].set_value("乙").run()
    assert "000002" in content() and "暂无可比材料" in "".join(c.value for c in app.caption)
    app.text_input[0].set_value("甲").run()
    assert "000002" not in content() and "000001" in content()
    app.selectbox[0].select(app.selectbox[0].options[1]).run()
    assert not app.exception and not app.text_input[0].value
    assert "相邻成员接力" not in app.selectbox[1].options
    histories[entries[0]["batch_id"]]["index_sha256"] = "broken"
    app.run()
    assert app.error and "000001" not in content() and not app.text_input
    assert not any(guard.business_attempts.values()) and not app.exception
