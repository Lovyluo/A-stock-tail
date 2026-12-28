"""Server-side personal confirmation. No source access or authorization on startup."""
from dataclasses import dataclass
from datetime import date, datetime, timedelta
import json
import math
import os
import secrets
import sys

from overnight_quant.data import theme_update as update, ths_single_sample as ths
from overnight_quant.data.baostock_close_sample import _local_path
from overnight_quant.data.theme_publication import Request, encode, immutable, require
from overnight_quant.data.ths_history_clues import _read

DAY = timedelta(days=1)


@dataclass(frozen=True)
class Dates:
    latest: date
    today: date
    sessions: tuple
    coverage: date | None

    @property
    def automatic(self):
        if self.coverage and self.coverage >= self.today - DAY:
            return max((d for d, flag in self.sessions if flag == "1" and d < self.today), default=None)

    @property
    def current(self):
        if self.latest >= self.today - DAY:
            return True
        last_open = self.automatic
        if last_open is not None:
            return self.latest >= last_open
        # A suffix of closed days alone cannot rule out an earlier, uncovered session.
        return bool(self.sessions and self.sessions[0][0] <= self.latest + DAY
                    and self.coverage >= self.today - DAY)

    def accepts(self, target):
        return (type(target) is date and self.latest < target < self.today
                and (self.automatic is None or target == self.automatic)
                and dict(self.sessions).get(target) != "0")


def dates(latest, today, calendar, *, synthetic=False):
    """Use a pinned local calendar only; weekends and date gaps imply nothing."""
    latest = date.fromisoformat(latest)
    if calendar is None:
        return Dates(latest, today, (), None)
    path, anchor = calendar
    doc = json.loads(_read(_local_path(path), anchor, 1048576), object_pairs_hook=update.registry._unique)
    require(isinstance(doc, dict) and type(synthetic) is bool
            and doc.get("synthetic_test_only", False) is synthetic, "calendar_mode_mismatch")
    keys = {"parameters", "fields", "error_code", "rows"}
    if not synthetic:
        keys.update(("at", "clock", "error_msg", "representation"))
        require(doc.get("representation") == "SDK_RETURNED_UNMODIFIED"
                and doc.get("error_msg") == "success" and isinstance(doc.get("at"), str)
                and type(doc.get("clock")) in (int, float) and math.isfinite(doc["clock"]),
                "calendar_source_mismatch")
        ths.stamp(doc["at"])
    require(set(doc) - {"synthetic_test_only"} == keys
            and isinstance(doc["parameters"], dict)
            and set(doc["parameters"]) == {"start_date", "end_date"}
            and all(isinstance(d, str) for d in doc["parameters"].values()), "invalid_calendar_identity")
    rows = doc["rows"]
    first = date.fromisoformat(doc["parameters"]["start_date"])
    end = date.fromisoformat(doc["parameters"]["end_date"])
    require(doc["error_code"] == "0" and doc["fields"] == ["calendar_date", "is_trading_day"]
            and doc["parameters"] == {"start_date": first.isoformat(), "end_date": end.isoformat()}
            and isinstance(rows, list) and rows and len(rows) == (end - first).days + 1
            and all(isinstance(row, list) and len(row) == 2 and row[0] == (first + i * DAY).isoformat()
                    and row[1] in ("0", "1") for i, row in enumerate(rows)), "invalid_calendar")
    return Dates(latest, today, tuple((date.fromisoformat(d), flag) for d, flag in rows), end)


@dataclass(frozen=True)
class Review:
    launch: str
    parent: str
    choices: Dates
    opened: datetime
    nonce: str


class Personal:
    def __init__(self, service, head, calendar):
        self.service = service
        self.head = head
        self.calendar = calendar
        self.launch = secrets.token_hex(16)

    def choices(self, version, now):
        require(not version.pending and len(version.samples) < 256, "registration_unavailable")
        return dates(version.samples[-1].day, now.date(), self.calendar, synthetic=self.service.synthetic)

    def review(self, version, now):
        choices = self.choices(version, now)
        require(not choices.current, "already_current")
        return Review(self.launch, version.anchor, choices, now, secrets.token_hex(16))

    def valid(self, review, version, now):
        return (review.launch == self.launch and review.parent == version.anchor
                and timedelta() <= now - review.opened < timedelta(seconds=120)
                and review.choices == self.choices(version, now))

    def confirm(self, review, version, target):
        service = self.service
        store = service.store
        require(review.choices.accepts(target) and store.current() == version, "target_or_registration_changed")
        require(update.configured(store.base) is service and update._git("rev-parse", "HEAD") == self.head
                and not update._git("status", "--porcelain"), "launch_changed")
        require(update._shell().name.lower() == "pwsh.exe"
                and _local_path(sys.executable).name.lower() == "python.exe", "unexpected_runtime")
        _local_path(update.LAUNCHER)
        update._ready(service.state)
        _local_path(service.state / "intents", directory=True)
        day = target.isoformat()
        test = service.synthetic
        prefix = "test-only" if test else "personal"
        batch = f"{prefix}-{day}-{review.nonce}"
        output = service.state / batch
        for path in (output, service.state / "intents" / (batch + ".json")):
            require(not _local_path(path, allow_missing_leaf=True).exists(), "batch_in_use")

        start = datetime.now(ths.CN)
        require(self.valid(review, version, start), "confirmation_expired")
        end = min(start + timedelta(seconds=120), start.replace(hour=23, minute=59, second=59, microsecond=999999))
        require((end - start).total_seconds() >= ths.PLAN["execution_seconds"], "near_midnight")
        series = version.samples[-1].series
        proof = secrets.token_hex(32)
        doc = ths.permission_scope(day, self.head, output, batch)
        doc.update(schema=ths.PERSONAL, status="TEST_ONLY" if test else "USER_APPROVED",
                   user_approved=not test, synthetic_test_only=test, acknowledges_plain_http=True,
                   date_basis="local_calendar" if review.choices.automatic else "user_checked",
                   window_start=start.isoformat(), window_end=end.isoformat(), series=series,
                   parent=version.anchor, proof_sha256=ths.digest(proof.encode()))
        path = store.files / (batch + ".consent.json")
        req = Request(day, batch, series, self.head, immutable(path, encode(doc)))
        args = service._arguments(req) if test else ["-Execute"]
        args.extend(["-Approval", str(path), "-ApprovalSha", req.approval])
        return service._dispatch(version, req, args, dict(os.environ, THS_CONFIRM_PROOF=proof))
