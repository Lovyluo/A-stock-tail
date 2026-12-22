"""Historical THS sample sets. No quotes, exchange mapping or inferred absences."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
from fractions import Fraction
import re

from overnight_quant.data.ths_history_clues import load_history

Member = tuple[int, str, str]
Members = frozenset[Member]


@dataclass(frozen=True)
class Change:
    movement: str
    kept: Members
    new: Members
    missing: Members
    retention: Fraction
    count_delta: int
    share_delta: Fraction

    @property
    def turnover(self):
        return bool(self.new and self.missing)


@dataclass(frozen=True)
class Theme:
    label: str
    members: tuple[Members, ...]
    shares: tuple[Fraction | None, ...]
    changes: tuple[Change | None, ...]
    records: tuple[list[dict], ...]

    @property
    def frequency(self):
        return sum(bool(group) for group in self.members)

    @property
    def common(self):
        return frozenset.intersection(*self.members)

    @property
    def relay(self):
        return (len(self.members) == 3 and not self.common
                and all(change and change.kept for change in self.changes))

    @property
    def returning(self):
        # Even when the middle sample lacks the label, the outer match is observable.
        if len(self.members) < 3:
            return frozenset()
        a, b, c = self.members
        return (a & c) - b

    @property
    def first_seen(self):
        return next(i for i, group in enumerate(self.members) if group)

    @property
    def last_movement(self):
        if self.changes[-1]:
            return self.changes[-1].movement
        return "单侧未见" if any(self.members[-2:]) else "两份未见"


@dataclass(frozen=True)
class Comparison:
    histories: tuple[dict, ...]
    totals: tuple[int, ...]
    themes: tuple[Theme, ...]

    @property
    def fixed(self):
        return tuple(t for t in self.themes if all(t.members[:2]))

    def summary(self):
        fixed = self.fixed
        return {
            "total": len(self.themes),
            "repeated": sum(t.frequency > 1 for t in self.themes),
            "fixed": len(fixed),
            "all_dates": sum(all(t.members) for t in fixed),
            "common": sum(bool(t.common) for t in fixed),
            "relay": sum(t.relay for t in fixed),
            "no_overlap": sum(all(t.members) and not t.common and not t.relay for t in fixed),
            "last_missing": sum(not t.members[-1] for t in fixed),
            "movements": Counter(t.last_movement for t in fixed),
        }


def _change(before, after, left, right):
    if not before or not after:
        return None
    count = len(after) - len(before)
    share = right - left
    if not count:
        movement = "数量不变"
    elif not share:
        movement = "占比不变"
    elif count * share < 0:
        movement = "数量占比反向"
    else:
        movement = "提及范围扩大" if count > 0 else "提及范围收缩"
    kept = before & after
    return Change(movement, kept, after - before, before - after,
                  Fraction(len(kept), len(before)), count, share)


def member(record):
    market, code, name = record["market_raw"], record["code_raw"], record["name_raw"]
    if (type(market) is not int or not isinstance(code, str) or not re.fullmatch("[0-9]{6}", code)
            or not isinstance(name, str) or not name.strip()):
        raise ValueError("incomplete_source_identity")
    return market, code, name


def load_group(selection, batches):
    """Read the entire explicit date/batch selection each time; never infer a shorter group."""
    if len(selection) not in (2, 3) or len(set(selection.values())) != len(selection):
        raise ValueError("invalid_sample_group")
    histories = []
    for day, batch in sorted(selection.items()):
        if date.fromisoformat(day).isoformat() != day or batch not in batches:
            raise ValueError("sample_missing_or_date_invalid")
        path, anchor = batches[batch]
        history = load_history(path, anchor)
        if (history["batch_id"] != batch or history["index_sha256"] != anchor
                or history["request_target_date"] != day or history["row_dates_raw"] != [day]
                or not history["records"] or history["received_records"] < len(history["records"])
                or history["unique_records"] != len(history["records"])):
            raise ValueError("sample_identity_or_date_invalid")
        histories.append(history)
    return _compare(histories)


def _compare(histories):
    """Pure arithmetic on the supplied rows, separate from real-evidence admission."""
    totals, by_day = [], []
    for history in histories:
        day = history["request_target_date"]
        objects, rows = set(), defaultdict(list)
        for row in history["records"]:
            if row["row_date_raw"] != day or not row["tags"]:
                raise ValueError("incompatible_attribution")
            objects.add(member(row))
            for label in row["tags"]:
                rows[label].append(row)
        totals.append(len(objects))
        by_day.append(rows)

    themes = []
    for label in sorted(set().union(*by_day)):
        records = tuple(day.get(label, []) for day in by_day)
        members = tuple(frozenset(map(member, rows)) for rows in records)
        shares = tuple(Fraction(len(group), n) if group else None for group, n in zip(members, totals))
        changes = tuple(_change(a, b, x, y) for a, b, x, y in
                        zip(members, members[1:], shares, shares[1:]))
        themes.append(Theme(label, members, shares, changes, records))
    return Comparison(tuple(histories), tuple(totals), tuple(themes))
