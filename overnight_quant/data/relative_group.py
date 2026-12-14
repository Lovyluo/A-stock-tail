"""Historical relative strength v1: pure arithmetic on one already admitted cohort."""
from dataclasses import dataclass, field
from datetime import date
from enum import Enum
from fractions import Fraction
from statistics import median

from overnight_quant.data.theme_changes import Member, Theme, member


@dataclass(frozen=True)
class Leg:
    change: Fraction  # percent
    midpoint: Fraction
    position: int
    tied: bool

    @property
    def gap(self):
        return self.change - self.midpoint  # percentage points


@dataclass(frozen=True)
class Observation:
    source: Member
    first: Leg
    second: Leg
    continuous: bool

    @property
    def classification(self):
        a, b = self.first.gap, self.second.gap
        if not a or not b:
            def relation(value):
                return "高于" if value > 0 else "低于" if value < 0 else "等于"
            return f"前段{relation(a)}、后段{relation(b)}中位数"
        if a > 0:
            return "相对领先延续" if b > 0 else "相对表现减弱"
        return "相对表现改善" if b > 0 else "持续低于组内中位数"

    @property
    def direction(self):
        def sign(x):
            return "涨" if x > 0 else "跌" if x < 0 else "平"
        a, b = sign(self.first.change), sign(self.second.change)
        return f"两段均{a}" if a == b else f"由{a}转{b}"

    @property
    def missing(self):
        reasons = []
        if not self.continuous:
            reasons.append("未贯穿三份")
        for period, leg in (("前段", self.first), ("后段", self.second)):
            if leg.change <= 0:
                reasons.append(period + "未上涨")
            if leg.gap <= 0:
                reasons.append(period + "未高于中位数")
        return reasons


def association(theme: Theme, key: Member):
    if key in theme.common:
        return "三份均有关联"
    if key in theme.returning:
        return "间隔后再次出现"
    seen = [key in group for group in theme.members]
    parts = []
    if sum(seen) == 2:
        parts.append("相邻两份延续")
    elif seen[-1]:
        parts.append("本组首次出现")
    if not seen[-1]:
        parts.append("末份未见")
    return " · ".join(parts)


class Outcome(Enum):
    MATCHED = "matched"
    NO_MATCH = "no_match"
    NO_CONTINUITY = "no_continuity"
    INSUFFICIENT = "insufficient"
    INVALID = "invalid"


@dataclass(frozen=True)
class Result:
    outcome: Outcome
    observations: dict[str, Observation] = field(default_factory=dict)

    @property
    def hits(self):
        return tuple(code for code, row in self.observations.items() if not row.missing)

    @property
    def price_complete(self):
        return bool(self.observations)


def _legs(changes):
    values = sorted(changes.values(), reverse=True)
    midpoint = median(values)
    return {code: Leg(change, midpoint, values.index(change) + 1, values.count(change) > 1)
            for code, change in changes.items()}


def evaluate(theme: Theme, days, identities=None, series=None) -> Result:
    """Identity map: verified ID -> exact source key. Series: same-batch rows for just these dates.

    Callers authenticate evidence and select the source label. No exchange inference,
    calendar assumptions, or search for an alternate cohort when inputs are incomplete.
    """
    if len(days) != 3 or len(theme.members) != 3 or len(theme.records) != 3:
        return Result(Outcome.INSUFFICIENT)
    try:
        dates = tuple(date.fromisoformat(day).isoformat() for day in days)
        if dates != tuple(days) or sorted(set(dates)) != list(dates):
            return Result(Outcome.INVALID)
        for day, rows, group in zip(dates, theme.records, theme.members, strict=True):
            if (any(r["row_date_raw"] != day or theme.label not in r["tags"] for r in rows)
                    or frozenset(map(member, rows)) != group):
                return Result(Outcome.INVALID)
        first, second, last = theme.members
        frozen = first | second
        if not first or not second:
            return Result(Outcome.INSUFFICIENT)
        if identities is None and series is None:
            if not first & second or (last and not theme.common):
                return Result(Outcome.NO_CONTINUITY)
            return Result(Outcome.INSUFFICIENT)
        if identities is None or series is None:
            return Result(Outcome.INSUFFICIENT)
        keys = set(identities.values())
        if (len(keys) != len(identities) or keys - frozen or set(series) - set(identities)
                or any(not isinstance(code, str) or not code.partition(".")[0]
                       or code.partition(".")[2] != source[1] for code, source in identities.items())):
            return Result(Outcome.INVALID)
        if len(frozen) < 3 or keys != frozen or set(series) != set(identities):
            return Result(Outcome.INSUFFICIENT)

        rates = [{}, {}]
        for code, rows in series.items():
            ordered = sorted(rows, key=lambda row: row["date"])
            if len(ordered) < 3:
                return Result(Outcome.INSUFFICIENT)
            if (tuple(row["date"] for row in ordered) != dates
                    or any(row["code"] != code or row["adjustflag"] != "2"
                           or not isinstance(row["close"], str) for row in ordered)):
                return Result(Outcome.INVALID)
            closes = [Fraction(row["close"]) for row in ordered]
            if min(closes) <= 0:
                return Result(Outcome.INVALID)
            for segment, a, b in zip(rates, closes[:-1], closes[1:], strict=True):
                segment[code] = 100 * (b / a - 1)
    except (KeyError, TypeError, ValueError, ArithmeticError):
        return Result(Outcome.INVALID)

    a, b = map(_legs, rates)
    observations = {code: Observation(key, a[code], b[code], key in theme.common)
                    for code, key in identities.items()}
    matched = any(not row.missing for row in observations.values())
    return Result(Outcome.MATCHED if matched else Outcome.NO_MATCH, observations)
