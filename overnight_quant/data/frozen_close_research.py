"""Read-only projections of separately confirmed historical close batches."""
from datetime import date
from decimal import Decimal, InvalidOperation
from fractions import Fraction

from overnight_quant.data import baostock_close_sample as sealed, private_history

BATCH_ID = "live-five-close-20261208-1150"
CONFIRMATION_SHA = "ca8145e41a07ac4c96ec339afeb809ce4c5746258c61e482f3607908684c9f5a"
ANALYSIS_SHA = "965129adf03afb2aa3e936f89756158ca9a82f4612755ce54e955a163bae19fb"
WINDOWS = ("C5", "C10", "C20")
QUANTUM_BATCH = "quantum-four-close-live-20261210-1340"
DAIRY_BATCH = "dairy-20261214-pr80-01"
DAIRY_CONFIRMATION_SHA = "ec96f7698729d715d8ec730e2d6d0d8399fb8ec33de5f33316b0d1eb8d709df9"
QUANTUM_CONFIRMATION_SHA = "02cef1e9a2a21bd6aab4a7e175a688869f87bd65d6412eac58f42a877249f381"
QUANTUM_VERIFICATION_SHA = "4f636feeb94a3a64f8ddf366248a8191ffc4696367ffaf5012ebd7c610350ea5"
QUANTUM_ANALYSIS_SHA = "f47f0185d459b81cba1d627193a106a1f9ec4e045497e08b919cee8b16d0ee56"
GROUP_METRICS = (*WINDOWS, "max_close_drawdown", "D_relative_to_sample_high")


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


def _verify(path, anchor, archive):
    if archive is None:
        return sealed.verify(path, anchor)
    return sealed.verify(path, anchor, archive=archive)


def load_study(capture_dir, analysis_path, pool_path):
    """Verify independently anchored original, arithmetic and attribution inputs."""
    archive = private_history.current()
    local = archive.path if archive else sealed._local_path
    read = archive.json if archive else sealed._read
    capture = local(capture_dir, directory=True)
    replay = _verify(str(capture), CONFIRMATION_SHA, archive)
    dates = replay["trading_dates"]
    analysis = read(analysis_path, ANALYSIS_SHA)
    pool = read(pool_path, sealed.POOL_SHA, limit=16_000_000)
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
    confirmation = read(str(capture / "confirmation.json"), CONFIRMATION_SHA)
    report = read(str(capture / "report.json"), confirmation["report_sha256"])
    securities = []
    for (market, code, name, identity), analysed, selected in zip(
            sealed.IDENTITIES, analysis["results"], pool["selected_for_price_evidence"], strict=True):
        if (selected["source_combination"] != {"market": market, "code": code, "name": name}
                or selected["days_present"] != 3 or selected != analysed["selection_evidence"]
                or analysed["state_semantics"] != "UNKNOWN"):
            raise ValueError("frozen_research_membership_mismatch")
        raw_name = identity + "-return.json"
        raw_anchor = report["files"][raw_name]
        raw = read(str(capture / raw_name), raw_anchor)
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


def group_extrema(securities):
    """Compare exact values and retain every tied member in the frozen order."""
    result = {}
    for metric in GROUP_METRICS[:-1]:
        choose = min if metric == "max_close_drawdown" else max
        value = choose(row["metrics"][metric] for row in securities)
        result[metric] = (value, tuple(row["name"] for row in securities if row["metrics"][metric] == value))
    return result


def _metrics(computed):
    values = computed["normalized"]
    exact = {f"C{n}": 100 * (values[-1] / values[-n-1] - 1) for n in (5, 10, 20)}
    exact["max_close_drawdown"] = computed["maximum_drawdown"]["pct"]
    exact["D_relative_to_sample_high"] = computed["relative_to_high"]["pct"]
    return exact


def load_dairy_study(capture_dir, report, theme):
    """Replay the pinned live capture and bind all three selected THS indexes to A2."""
    archive = private_history.current()
    local = archive.path if archive else sealed._local_path
    read = archive.json if archive else sealed._read
    capture = local(capture_dir, directory=True)
    replay = _verify(capture, DAIRY_CONFIRMATION_SHA, archive)
    if replay["status"] != "COMPLETE" or replay["scope"] != "LIMITED_LIVE":
        raise ValueError("dairy_replay_incomplete")
    confirmation = read(capture / "confirmation.json", DAIRY_CONFIRMATION_SHA)
    files = read(capture / "report.json", confirmation["report_sha256"])["files"]
    plan = read(capture / "intent.json", files["intent.json"])["plan"]
    dates = replay["trading_dates"]
    if (capture.name != DAIRY_BATCH or plan["schema"] != sealed.DAIRY_VERSION
            or dates[-3:] != plan["last_three"] or theme.label != "乳业"):
        raise ValueError("dairy_contract_mismatch")

    folders = plan["evidence_dirs"]
    comparison = read(local(folders["a2"], directory=True) / "comparison.json",
                              plan["comparison_sha256"])
    for sample, history, folder in zip(comparison["samples"], report.histories, ("a1", "a1", "a2"), strict=True):
        directory = local(folders[folder], directory=True)
        stats = read(directory / (sample["batch"] + ".attribution.json"), sample["anchor"])["stats"]
        if (history["index_sha256"] != stats["index_sha256"] or history["batch_id"] != sample["batch"]
                or history["request_target_date"] != sample["date"]):
            raise ValueError("dairy_sample_mismatch")

    members = []
    for market, number, name, code, exchange, issuer in sealed.DAIRY_IDENTITIES:
        anchor = files[f"{code}-return.json"]
        raw = read(capture / f"{code}-return.json", anchor)
        sealed._check_daily(raw, code, dates, ordered=True)
        points = [dict(zip(raw["fields"], row, strict=True)) for row in raw["rows"]]
        computed = close_path(dates, [row["close"] for row in points])
        records = [dict(r, batch_id=h["batch_id"]) for h, rows in zip(report.histories[:2], theme.records[:2])
                   for r in rows if (r["market_raw"], r["code_raw"], r["name_raw"]) == (market, number, name)]
        members.append({
            "identity": code, "name": name, "received_at": raw["at"], "source_sha256": anchor,
            "endpoints": points, "path": computed, "metrics": _metrics(computed), "attribution": records,
            "disclosure_dates": f"静态身份适用范围：{plan['calendar_start']} 至 {plan['cutoff']}",
            "disclosure": f"{exchange} · {issuer}。仅核对证券身份，未据此确认乳业业务归属或交易风险。",
        })
    return {"batch": DAIRY_BATCH, "dates": dates, "D": dates[-1], "label": theme.label, "securities": members}


def load_quantum_study(capture_dir, analysis_path, pool_path, verification_path):
    from overnight_quant.data.ths_history_clues import load_history

    archive = private_history.current()
    local = archive.path if archive else sealed._local_path
    read = archive.json if archive else sealed._read
    capture = local(capture_dir, directory=True)
    replay = _verify(str(capture), QUANTUM_CONFIRMATION_SHA, archive)
    date_series = replay["trading_dates"]
    confirmation = read(capture / "confirmation.json", QUANTUM_CONFIRMATION_SHA)
    report = read(capture / "report.json", confirmation["report_sha256"])
    proof = read(verification_path, QUANTUM_VERIFICATION_SHA)
    pool_sha = sealed.QUANTUM_CONTRACT["research_pool_sha256"]
    pool = read(pool_path, pool_sha)
    analysis = read(analysis_path, QUANTUM_ANALYSIS_SHA)
    codes = sealed.QUANTUM_CODES
    if (replay["status"] != "COMPLETE" or replay["scope"] != "LIMITED_LIVE"
            or len(date_series) != 21 or proof["replay"] != replay
            or proof["confirmed_cleanup"] is not True or proof["sealed_evidence_files"] != report["files"]
            or proof["confirmation_sha256"] != QUANTUM_CONFIRMATION_SHA
            or proof["report_sha256"] != confirmation["report_sha256"]
            or analysis["confirmation_sha256"] != QUANTUM_CONFIRMATION_SHA
            or analysis["verification_sha256"] != QUANTUM_VERIFICATION_SHA
            or analysis["pool_sha256"] != pool_sha or analysis["common_trading_dates"] != date_series
            or analysis["D"] != date_series[-1] or analysis["state_semantics"] != "UNKNOWN"
            or analysis["source_tag"] != pool["selected_label"]["label"]
            or tuple(row["sdk_code"] for row in pool["objects"]) != codes
            or tuple(row["code"] for row in analysis["results"]) != codes
            or tuple(row["requested_code"] for row in proof["row_results"]) != codes):
        raise ValueError("quantum_study_identity_mismatch")
    batches = {}
    for day, source in pool["sample_batches"].items():
        history = load_history(local(source["anchor_index"]), source["anchor_sha256"])
        if (history["batch_id"] != source["batch_id"] or history["request_target_date"] != day
                or history["response_completed_at"] != source["responded_at"]):
            raise ValueError("quantum_attribution_batch_mismatch")
        batches[history["batch_id"]] = (day, history["response_completed_at"],
                                        {row["record_id"]: row for row in history["records"]})

    members = []
    for obj, checked, learned in zip(pool["objects"], proof["row_results"], analysis["results"], strict=True):
        code = obj["sdk_code"]
        path = f"{code}-return.json"
        anchor = report["files"][path]
        raw = read(capture / path, anchor)
        sealed._check_daily(raw, code, date_series)
        points = [dict(zip(raw["fields"], row, strict=True)) for row in sorted(raw["rows"], key=lambda r: r[0])]
        if (points != learned["endpoints"] or anchor != checked["returned_sha256"]
                or anchor != learned["source_sha256"] or raw["at"] != learned["captured_at_beijing"]
                or obj["source_records"] != learned["ths_source_records"]):
            raise ValueError("quantum_study_evidence_mismatch")
        for row in obj["source_records"]:
            day, at, records = batches[row["batch_id"]]
            original = records[row["record_id"]]
            if (any(row[key] != value for key, value in original.items())
                    or row["row_date_raw"] != day or row["acquired_at"] != at):
                raise ValueError("quantum_attribution_record_mismatch")
        computed = close_path(date_series, [row["close"] for row in points])
        exact = _metrics(computed)
        if any(Fraction(*map(int, learned["metrics"][key]["pct_exact"])) != value for key, value in exact.items()):
            raise ValueError("quantum_study_arithmetic_mismatch")
        members.append({
            "identity": code, "name": obj["source_combination"]["name"], "received_at": raw["at"],
            "endpoints": points, "path": computed, "metrics": exact, "attribution": obj["source_records"],
            "disclosure": obj["disclosure_note"], "disclosure_dates": obj["identity_evidence_period"],
            "disclosure_sources": obj["official_sources"], "source_sha256": anchor,
        })
    return {"batch": QUANTUM_BATCH, "dates": date_series, "D": date_series[-1],
            "label": pool["selected_label"]["label"], "securities": members,
            "attribution_dates": [(day, at) for day, at, _ in batches.values()]}
