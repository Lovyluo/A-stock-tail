"""Read-only projections of the separately confirmed five-stock close batch."""
from datetime import date
from decimal import Decimal, InvalidOperation
from fractions import Fraction

from overnight_quant.data import baostock_close_sample as sealed

BATCH_ID = "live-five-close-20261208-1150"
CONFIRMATION_SHA = "ca8145e41a07ac4c96ec339afeb809ce4c5746258c61e482f3607908684c9f5a"
ANALYSIS_SHA = "965129adf03afb2aa3e936f89756158ca9a82f4612755ce54e955a163bae19fb"
WINDOWS = ("C5", "C10", "C20")


def percent(pct):
    """Format an exact percentage (already multiplied by 100), half up."""
    units = 100 * abs(pct)
    rounded, tail = divmod(units.numerator, units.denominator)
    rounded += 2 * tail >= units.denominator
    return f"{'-' if rounded and pct < 0 else ''}{rounded // 100}.{rounded % 100:02d}%"


def close_path(dates, raw_closes):
    """Later trough after an earlier running peak; ties keep the earliest date."""
    if len(dates) != len(raw_closes) or not dates:
        raise ValueError("missing_close_endpoints")
    if (any(date.fromisoformat(d).isoformat() != d for d in dates)
            or list(dates) != sorted(set(dates))):
        raise ValueError("invalid_close_date_order")
    values = []
    for raw in raw_closes:
        if not isinstance(raw, str):
            raise ValueError("close_must_be_sdk_string")
        try:
            value = Decimal(raw)
        except InvalidOperation as exc:
            raise ValueError("invalid_close") from exc
        if not value.is_finite() or value <= 0:
            raise ValueError("nonpositive_or_nonfinite_close")
        values.append(Fraction(value))

    def point(i):
        return {"date": dates[i], "close": raw_closes[i]}

    running_peak = 0
    maximum_drawdown = Fraction(0)
    peak = trough = None
    for j, close in enumerate(values):
        decline = 100 * (1 - close / values[running_peak])
        if decline > maximum_drawdown:
            maximum_drawdown, peak, trough = decline, point(running_peak), point(j)
        if close > values[running_peak]:
            running_peak = j
    # Running peak is also the earliest date of the sample maximum.
    return {
        "maximum_drawdown": {"pct": maximum_drawdown, "peak": peak, "trough": trough},
        "relative_to_high": {"pct": 100 * (values[-1] / values[running_peak] - 1),
                             "high": point(running_peak), "end": point(len(values) - 1)},
        "normalized": [100 * close / values[0] for close in values],
    }


def load_study(capture_dir, analysis_path, pool_path):
    """Verify independently anchored original, arithmetic and attribution inputs."""
    capture = sealed._local_path(capture_dir, directory=True)
    replay = sealed.verify(str(capture), CONFIRMATION_SHA)
    dates = replay["trading_dates"]
    analysis = sealed._read(analysis_path, ANALYSIS_SHA)
    pool = sealed._read(pool_path, sealed.POOL_SHA, limit=16_000_000)
    if (replay["scope"] != "LIMITED_LIVE" or replay["status"] != "COMPLETE"
            or len(dates) != 21 or dates[0] != "2026-11-09" or dates[-1] != "2026-12-07"
            or analysis["confirmation_sha256"] != CONFIRMATION_SHA
            or analysis["common_trading_dates"] != dates or analysis["state_semantics"] != "UNKNOWN"
            or analysis["pool_sha256"] != sealed.POOL_SHA
            or tuple(r["code"] for r in analysis["results"]) != sealed.CODES):
        raise ValueError("frozen_research_identity_mismatch")
    batch_times = {entry["batch_id"]: entry["response_completed_at"] for entry in pool["batches"]}
    if len(batch_times) != 3:
        raise ValueError("frozen_attribution_batches_mismatch")
    objects = {(obj["source_combination"]["market"], obj["source_combination"]["code"],
                obj["source_combination"]["name"]): obj for obj in pool["objects"]}
    confirmation = sealed._read(str(capture / "confirmation.json"), CONFIRMATION_SHA)
    report = sealed._read(str(capture / "report.json"), confirmation["report_sha256"])
    securities = []
    for (market, code, name, identity), analysed, selected in zip(
            sealed.IDENTITIES, analysis["results"], pool["selected_for_price_evidence"], strict=True):
        if (selected["source_combination"] != {"market": market, "code": code, "name": name}
                or selected["days_present"] != 3 or selected != analysed["selection_evidence"]
                or analysed["state_semantics"] != "UNKNOWN"):
            raise ValueError("frozen_research_membership_mismatch")
        raw_name = identity + "-return.json"
        raw_anchor = report["files"][raw_name]
        raw = sealed._read(str(capture / raw_name), raw_anchor)
        sealed._check_daily(raw, identity, dates)
        endpoints = [dict(zip(raw["fields"], row, strict=True))
                     for row in sorted(raw["rows"], key=lambda row: row[0])]
        if (endpoints != analysed["endpoints"] or raw_anchor != analysed["source_sha256"]
                or raw["at"] != analysed["received_at"]):
            raise ValueError("frozen_research_endpoints_mismatch")
        attribution = [{**row, "obtained_at": batch_times[row["batch_id"]]}
                       for row in objects[(market, code, name)]["source_records"]]
        securities.append({
            "identity": identity, "name": name, "received_at": raw["at"], "endpoints": endpoints,
            "labels": selected["labels"], "state_semantics": "UNKNOWN", "source_sha256": raw_anchor,
            "attribution": attribution, "changes": {key: analysed["metrics"][key]["display"] for key in WINDOWS},
            "path": close_path(dates, [row["close"] for row in endpoints]),
        })
    return {"batch": BATCH_ID, "D": dates[-1], "dates": dates,
            "obtained_at": analysis["obtained_at_beijing"], "batch_times": batch_times, "securities": securities}
