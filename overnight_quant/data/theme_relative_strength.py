"""Compatibility adapter for the original, strictly bound price study."""
from fractions import Fraction

from overnight_quant.data import frozen_close_research as prices
from overnight_quant.data.relative_group import association, evaluate
from overnight_quant.data.theme_changes import Theme, member

__all__ = ["association", "compare"]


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

    sources, series = {}, {}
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
        series[code] = points[-3:]
    result = evaluate(theme, days, {code: sources[code] for code in codes}, series)
    if not result.price_complete:
        raise ValueError("incomplete_relative_group")
    return result.observations
