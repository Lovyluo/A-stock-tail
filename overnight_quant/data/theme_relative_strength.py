"""Two historical close-to-close intervals, conditional on one intact frozen group."""
from dataclasses import dataclass
from fractions import Fraction
from statistics import median

from overnight_quant.data import frozen_close_research as prices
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


def compare(theme: Theme, study, days):
    """Consume the verified loader result, never reselect by return or infer an exchange."""
    codes = prices.sealed.QUANTUM_CODES
    stocks = study["securities"]
    dates = study["dates"]
    if (study["batch"] != prices.QUANTUM_BATCH or theme.label != study["label"]
            or len(days) != 3 or len(theme.members) != 3 or len(dates) != 21
            or list(days) != dates[-3:] or study["D"] != days[-1]
            or dates != sorted(set(dates)) or len(stocks) != len(codes)
            or {s["identity"] for s in stocks} != set(codes)):
        raise ValueError("incomplete_relative_group")

    sources, changes = {}, {}
    for stock in stocks:
        code = stock["identity"]
        keys = {member(row) for row in stock["attribution"]}
        if len(keys) != 1:
            raise ValueError("ambiguous_attribution")
        key = keys.pop()
        if key[1:] != (code.split(".")[1], stock["name"]):
            raise ValueError("identity_mismatch")
        sources[code] = key
        points = sorted(stock["endpoints"], key=lambda p: p["date"])
        if ([p["date"] for p in points] != dates or
                any(p["code"] != code or p["adjustflag"] != "2" for p in points)):
            raise ValueError("incompatible_relative_series")
        closes = [Fraction(p["close"]) for p in points]
        if min(closes) <= 0:
            raise ValueError("invalid_close")
        changes[code] = tuple(100 * (b / a - 1) for a, b in zip(closes[-3:-1], closes[-2:]))
    if set(sources.values()) != theme.members[0] | theme.members[1]:
        raise ValueError("source_group_changed")

    def leg(code, segment):
        values = [pair[segment] for pair in changes.values()]
        change = changes[code][segment]
        return Leg(change, median(values), 1 + sum(v > change for v in values), values.count(change) > 1)

    return {code: Observation(sources[code], leg(code, 0), leg(code, 1), sources[code] in theme.common)
            for code in codes}
