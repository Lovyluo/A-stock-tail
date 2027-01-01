"""Join one pinned six-stock replay to its two exact THS pools, never to a rolling peer."""
from dataclasses import dataclass
from pathlib import Path

from overnight_quant.data import baostock_close_sample as sealed
from overnight_quant.data import frozen_close_research as research
from overnight_quant.data import private_history as history
from overnight_quant.data import theme_price_strength as price
from overnight_quant.data.theme_changes import member

CONFIG = "FROZEN_SIX_ROOT"
SERIES = "十二月中旬"
DAYS = ("2026-12-16", *sealed.SIX_CONTRACT["comparison_dates"])
LABELS = tuple(dict.fromkeys(row[0] for row in sealed.SIX_IDENTITIES))


@dataclass(frozen=True)
class Group:
    interval: price.Interval
    stocks: dict

    @property
    def added_mean(self):
        added = self.interval.pool.after - self.interval.pool.before
        return sum(self.interval.returns[key] for key in added) / len(added)


def _match(report, review):
    for sample, h, total in zip(review["samples"], report.histories, report.totals, strict=True):
        if (h.get("synthetic_test_only") or h["evidence_integrity_verified"] is not True
                or h["capture_execution_result"] != "PASSED"
                or (h["request_target_date"], h["batch_id"], h["index_sha256"], h["response_completed_at"],
                    h["received_records"], total) != (sample["date"], sample["batch"], sample["index_sha256"],
                                                       sample["observed_at"], sample["rows"], sample["objects"])):
            raise ValueError("six_registration_mismatch")
    scopes = {}
    for label in LABELS:
        theme, = (t for t in report.themes if t.label == label)
        for day, rows in zip(DAYS, theme.records, strict=True):
            expected = sorted((member(m), r["row0"], r["record_id"], r["reason"])
                              for m in review["members"] if m["theme"] == label for r in m["source_rows"][day])
            actual = sorted((member(r), r["source_row"], r["record_id"], r["reason_raw"]) for r in rows)
            if actual != expected:
                raise ValueError("six_source_row_mismatch")
        scopes[label] = price.pool(theme, DAYS)
    return scopes


def load(root, report, series):
    if series != SERIES or tuple(h["request_target_date"] for h in report.histories) != DAYS:
        raise ValueError("six_window_mismatch")
    archive = history.SixArchive(root)
    batch = archive.batch
    receipt = sealed.verify(batch, history.SIX_CONFIRMATION, archive=archive)
    if receipt["scope"] != "LIMITED_LIVE" or receipt["status"] != "COMPLETE":
        raise ValueError("six_incomplete")
    plan = archive.json(batch / "intent.json")["plan"]
    review = archive.json(Path(plan["evidence_dirs"]["a0"]) / "six-source-check.json",
                          sealed.SIX_CONTRACT["source_review_sha256"])
    return _project(archive, _match(report, review), receipt["trading_dates"])


def _project(archive, scopes, dates):
    groups = {}
    for label, scope in scopes.items():
        identities = {row[5]: row[1:4] for row in sealed.SIX_IDENTITIES if row[0] == label}
        stocks, rows = {}, []
        for code, key in identities.items():
            response = archive.json(archive.batch / f"{code}-return.json")
            points = [dict(zip(response["fields"], row, strict=True)) for row in response["rows"]]
            if [r["date"] for r in points] != dates or any(r["code"] != code for r in points):
                raise ValueError("six_series_mismatch")
            path = research.close_path(dates, [r["close"] for r in points])
            stocks[key] = dict(identity=code, endpoints=points, path=path, metrics=research._metrics(path),
                               received_at=response["at"])
            rows.extend(dict(r, source="BaoStock", batch=history.SIX_BATCH, frequency="d")
                        for r in points if r["date"] in scope.dates)
        interval = price.observe(scope, identities, rows, batch=history.SIX_BATCH)
        groups[label] = Group(interval, stocks)
    return groups
