"""Offline, synthetic samples. No source or platform connection."""
from dataclasses import replace
from fractions import Fraction

import pytest

from overnight_quant.data import theme_changes as changes, theme_strength as strength
from overnight_quant.tests.test_theme_registry import content, make_catalog, manifest, page


DAYS = ("2026-01-30", "2026-01-31", "2026-02-03")


def sample(day, *labels):
    return dict(request_target_date=day, records=[
        dict(market_raw=1, code_raw=f"{i:06d}", name_raw=f"成员{i}", row_date_raw=day,
             tags=tags.split("+")) for i, tags in enumerate(labels, 1)])


def labels(rows):
    return [x.label for x in rows]


def test_single_breadth_dedup_and_evidence_overlap():
    result = strength.single(sample(DAYS[0], "甲+甲+乙+丙", "乙+甲", "丁"))
    x = result.items["甲"]
    assert x.breadth == 2 and x.share == Fraction(2, 3)
    assert x.frequency == 1 and x.through is x.through_ratio is None
    assert x.retention is x.added_ratio is x.count_delta is x.share_delta is None
    assert not result.new and not result.expansion and not result.caution
    assert labels(result.breadth) == sorted(["甲", "乙"])
    assert [(tag, len(shared), score) for tag, shared, score in result.overlaps(x)] == [
        ("乙", 2, 1), ("丙", 1, Fraction(1, 2))]
    assert "首次" not in strength.explain(x)


def test_exact_change_expansion_turnover_and_absence():
    before = sample(DAYS[0], "A+E", "A", "旧", "旁")
    after = sample(DAYS[1], "A", "新+E", "新+E+A", "A")
    result = strength.analyze(changes._compare([before, after]))
    assert labels(result.expansion) == ["A"] and labels(result.new) == ["新"]
    assert "扩大但成员更替" in result.items["E"].features
    x = result.items["A"]
    assert x.count_delta == 1 and x.share_delta == Fraction(1, 4)
    assert x.retention == Fraction(1, 2) and x.added_ratio == Fraction(2, 3)
    assert x.through_ratio == Fraction(1, 4)
    assert "成员2" in strength.explain(x) and x.last.turnover
    old = result.items["旧"]
    assert old.breadth is old.share is old.count_delta is old.retention is None
    assert not result.overlaps(old) and "末份未见" in old.limits
    assert "证据不足" in result.items["新"].features


def test_conflict_gap_return_and_persistent_contraction():
    histories = [sample(DAYS[0], "隔+续"), sample(DAYS[1], "续+反", "续"),
                 sample(DAYS[2], "续+反+隔", "反+隔", "旁甲", "旁乙", "旁丙")]
    result = strength.analyze(changes._compare(histories))
    assert not result.expansion and not result.new
    assert labels(result.caution) == ["续", "反"]
    x = result.items["续"]
    assert "持续关联" in x.features and "范围收缩" in x.features
    assert x.through_ratio == Fraction(1, 2) and "观察日期有空档" in x.limits
    assert result.items["反"].share_delta == Fraction(-1, 10)
    assert result.items["反"].count_delta == 1 and "方向冲突" in result.items["反"].features
    y = result.items["隔"]
    assert "间隔后再现" in y.features and y.theme.returning and y.frequency == Fraction(2, 3)
    assert y.last is None and y.added_ratio is None


def test_equal_main_keys_tiebreak_and_order_independence():
    histories = [sample(DAYS[0], "B"), sample(DAYS[1], "B+C+D", "D", "旧", "旧"),
                 sample(DAYS[2], "B+C+D", "B+C+D+Z+A", "D+A+Z", "旁")]
    for reverse in (False, True):
        if reverse:
            for history in histories:
                history["records"].reverse()
        report = changes._compare(histories)
        result = strength.analyze(replace(report, themes=tuple(reversed(report.themes))))
        assert labels(result.breadth) == ["D", "B", "C", "A", "Z"]
        assert labels(result.expansion) == ["D", "B", "C"]
        assert labels(result.new) == ["A", "Z"]
        assert result.items["C"].share_delta == result.items["D"].share_delta
        assert len(result.items) == 7


def test_equal_display_values_do_not_tie():
    a = sample(DAYS[0], "A", "B", "A", *(["旁"] * 297))
    b = sample(DAYS[1], "A", "B", "A+B", "A", *(["旁"] * 297))
    result = strength.analyze(changes._compare([a, b]))
    first, second = result.expansion
    assert first.label == "B" and first.share_delta > second.share_delta
    assert strength.percent(first.share_delta) == strength.percent(second.share_delta)
    assert strength.percent(Fraction(1, 32)) == "3.13%"


def test_empty_invalid_or_missing_identity():
    with pytest.raises(ValueError):
        strength.single(sample(DAYS[0]))
    with pytest.raises(ValueError):
        strength.single(sample(DAYS[0], " "))
    history = sample(DAYS[0], "A")
    history["records"][0].pop("name_raw")
    with pytest.raises(KeyError):
        strength.single(history)
    with pytest.raises(ValueError):
        strength.analyze(changes._compare([sample(d, "A") for d in reversed(DAYS)]))


def test_roll_forward_rebuilds_lists_and_clears_details(tmp_path, monkeypatch):
    path, entries, samples = make_catalog(tmp_path, monkeypatch, (*DAYS, "2026-02-04"))
    for i in (2, 3):
        for clue in samples[f"test-{i}"]["clues"]:
            clue["source_values"]["reason"] += f"+题材{i}"
    manifest(path, entries[:3])
    app = page()
    assert "新见题材榜" in content(app) and "并列" in content(app)
    next(b for b in app.button if b.label == "题材2").click().run()
    assert "窗口内首次出现" in content(app) and "成员完全相同" in content(app)
    app.selectbox[1].set_value("全部标签").run()
    app.text_input[0].set_value("题材2").run()
    manifest(path, entries)
    app.button[0].click().run()
    assert not app.exception and not app.text_input[0].value and app.selectbox[1].value == "发现概览"
    assert "题材3" in [b.label for b in app.button] and "题材2" not in [b.label for b in app.button]
    assert "窗口内首次出现" not in content(app)
