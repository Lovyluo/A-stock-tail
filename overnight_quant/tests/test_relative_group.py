"""Test-only histories and endpoint strings, never a real evidence adapter."""
from fractions import Fraction

import pytest

from overnight_quant.data.relative_group import Outcome, association, evaluate
from overnight_quant.data.theme_changes import load_group
from overnight_quant.tests.test_theme_changes import fixtures, rows


def cohort(monkeypatch, rates, groups=None):
    groups = groups or [range(len(rates))] * 3
    selection, catalog, _ = fixtures(monkeypatch, [rows(*ids) for ids in groups])
    theme, = load_group(selection, catalog).themes
    days = sorted(selection)
    identities = {"test." + k[1]: k for k in sorted(theme.members[0] | theme.members[1])}
    series = {}
    for code, rate in zip(identities, rates, strict=True):
        prices = (10000, 100 * (100 + rate), (100 + rate)**2)
        series[code] = [dict(code=code, date=d, close=str(p), adjustflag="2")
                        for d, p in zip(days, prices, strict=True)]
    return theme, days, identities, series


@pytest.mark.parametrize("size", [3, 4, 5, 8, 10])
def test_frozen_positive_group_and_reversed_inputs(monkeypatch, size):
    theme, dates, ids, series = cohort(monkeypatch, range(1, size + 1))
    result = evaluate(theme, dates, ids, series)
    assert result.price_complete and result.outcome is Outcome.MATCHED
    assert result.hits == tuple(list(ids)[(size + 1) // 2:])
    assert evaluate(theme, dates).outcome is Outcome.INSUFFICIENT
    for i, row in enumerate(result.observations.values()):
        assert row.first == row.second
        assert row.first.position == size - i
        assert row.first.midpoint == Fraction(size + 1, 2)
        assert row.direction == "两段均涨"
        if row.first.gap == 0:
            assert row.classification == "前段等于、后段等于中位数"
        if i == 0:
            assert row.first.gap < 0 and row.missing == ["前段未高于中位数", "后段未高于中位数"]
    reverse = {code: series[code][::-1] for code in reversed(ids)}
    assert result == evaluate(theme, dates, dict(reversed(ids.items())), reverse)


@pytest.mark.parametrize("rates", [(-5, -4, -3, -2, -1), (0, 0, 0), (1, 1, 1)])
def test_no_match_is_not_missing_evidence(monkeypatch, rates):
    result = evaluate(*cohort(monkeypatch, rates))
    assert result.price_complete and result.outcome is Outcome.NO_MATCH and not result.hits
    best = list(result.observations.values())[-1]
    if max(rates) < 0:
        assert best.direction == "两段均跌" and best.classification == "相对领先延续"
        assert best.missing == ["前段未上涨", "后段未上涨"]
    else:
        assert best.first.tied and best.first.position == 1 and best.second.gap == 0


def test_large_and_tied_changes(monkeypatch):
    result = evaluate(*cohort(monkeypatch, (100000, 100000, -99, -99)))
    assert len(result.hits) == 2
    assert [v.first.position for v in result.observations.values()] == [1, 1, 3, 3]
    assert all(r.second.midpoint == Fraction(99901, 2) for r in result.observations.values())


def test_no_overlap_and_late_members_do_not_redefine_group(monkeypatch):
    groups = [(0, 1), (2, 3), (0, 4)]
    theme, days, ids, prices = cohort(monkeypatch, [4, 3, 2, 1], groups)
    structure = evaluate(theme, days)
    assert structure.outcome is Outcome.NO_CONTINUITY and not structure.price_complete
    assert theme.changes[0].turnover
    assert association(theme, next(iter(theme.returning))) == "间隔后再次出现"
    assert association(theme, next(iter(theme.members[2] - set(ids.values())))) == "本组首次出现"
    result = evaluate(theme, days, ids, prices)
    assert result.outcome is Outcome.NO_MATCH and set(result.observations) == set(ids)
    assert all("未贯穿三份" in r.missing for r in result.observations.values())


def test_no_shrinking_or_relabeling(monkeypatch):
    theme, days, ids, series = cohort(monkeypatch, [1, 2, 3, 4])
    first, second, *_ = ids
    partial = {k: v for k, v in ids.items() if k != second}
    for args in [(theme, days, None, series), (theme, days, ids, None),
                 (theme, days, partial, {k: series[k] for k in partial}),
                 (theme, days, ids, {k: series[k] for k in partial}),
                 (theme, days[:2], ids, series), cohort(monkeypatch, [1, 2])]:
        result = evaluate(*args)
        assert result.outcome is Outcome.INSUFFICIENT and not result.observations
    for bad in ({first: ids[second]}, {first: ids[second], second: ids[first]}):
        assert evaluate(theme, days, ids | bad, series).outcome is Outcome.INVALID
    assert evaluate(theme, days[::-1], ids, series).outcome is Outcome.INVALID
    series[first].pop()
    result = evaluate(theme, days, ids, series)
    assert result.outcome is Outcome.INSUFFICIENT and not result.observations


@pytest.mark.parametrize("field,value", [
    ("close", "NaN"), ("close", "0"), ("close", "-1"), ("close", "inf"),
    ("adjustflag", "3"), ("code", "test.999999"), ("date", "2025-04-02"),
])
def test_failed_series_never_reuses_success(monkeypatch, field, value):
    theme, days, ids, series = cohort(monkeypatch, [1, 2, 3])
    assert evaluate(theme, days, ids, series).hits
    series[next(iter(ids))][0][field] = value
    result = evaluate(theme, days, ids, series)
    assert result.outcome is Outcome.INVALID and not result.observations and not result.hits
