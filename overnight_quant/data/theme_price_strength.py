"""Price breadth v1. Pure projections, never a source of evidence or authorisation."""
from dataclasses import dataclass
from datetime import date
from fractions import Fraction
import re

from overnight_quant.data.relative_group import Leg, _legs
from overnight_quant.data.theme_changes import Member, Members, Theme, member


@dataclass(frozen=True)
class Pool:
    label: str
    dates: tuple[str, str]
    before: Members
    after: Members
    movement: str

    @property
    def members(self):
        return self.before | self.after

    @property
    def groups(self):
        return (("延续", self.before & self.after), ("相对新增", self.after - self.before),
                ("末份未见", self.before - self.after))


def pool(theme: Theme, days) -> Pool:
    """Freeze the last pair from attribution only, including members absent at the end."""
    if len(days) != len(theme.members) or len(days) not in (2, 3):
        raise ValueError("window_mismatch")
    a, b = days[-2:]
    if sorted(set(days)) != list(days) or any(date.fromisoformat(d).isoformat() != d for d in days):
        raise ValueError("date_mismatch")
    for d, rows, group in zip((a, b), theme.records[-2:], theme.members[-2:], strict=True):
        if (frozenset(map(member, rows)) != group or
                any(r["row_date_raw"] != d or theme.label not in r["tags"] for r in rows)):
            raise ValueError("attribution_mismatch")
    return Pool(theme.label, (a, b), *theme.members[-2:], theme.last_movement)


@dataclass(frozen=True)
class Interval:
    pool: Pool
    # One member has an individual return only, not a relative rank.
    returns: dict[Member, Fraction]
    ranks: dict[Member, Leg]

    @property
    def midpoint(self):
        return next(iter(self.ranks.values())).midpoint if self.ranks else None

    @property
    def mean(self):
        return sum(self.returns.values()) / len(self.returns) if self.ranks else None

    @property
    def distribution(self):
        if not self.ranks:
            return None
        values = self.returns.values()
        up, down = sum(v > 0 for v in values), sum(v < 0 for v in values)
        return up, len(values) - up - down, down

    @property
    def breadth(self):
        return Fraction(self.distribution[0], len(self.returns)) if self.ranks else None

    @property
    def dispersion(self):
        if not self.ranks:
            return None
        high, low = max(self.returns.values()), min(self.returns.values())
        return high, low, high - low, high - self.midpoint

    @property
    def description(self):
        if not self.ranks:
            return "单成员，仅展示个体变化"
        up, _, down = self.distribution
        if self.midpoint > 0 and 2 * up > len(self.returns):
            return "多数上涨"
        if self.midpoint < 0 and 2 * down > len(self.returns):
            return "多数下跌"
        return "涨跌分化或持平"

    @property
    def contrast(self):
        movement = self.pool.movement
        if not self.pool.before or not self.pool.after:
            movement = "提及变化不可比"
        elif movement == "数量占比反向":
            movement = "数量与占比冲突"
        return f"{movement}，{self.description}"


def _validate(group):
    if not group or len({k[1] for k in group}) != len(group):
        raise ValueError("empty_or_conflicting_members")


def frozen_intervals(theme, days, observations):
    """Use only compare()'s fully admitted legs, not the union of the last pair."""
    if len(days) != 3 or len(theme.members) != 3:
        raise ValueError("frozen_scope_mismatch")
    fixed = theme.members[0] | theme.members[1]
    _validate(fixed)
    if len(observations) != len(fixed) or {r.source for r in observations.values()} != fixed:
        raise ValueError("frozen_scope_mismatch")
    results = []
    for i, field in enumerate(("first", "second")):
        change = theme.changes[i]
        scope = Pool(theme.label, tuple(days[i:i+2]), *theme.members[i:i+2],
                     change.movement if change else "提及变化不可比")
        legs = {r.source: getattr(r, field) for r in observations.values()}
        results.append(Interval(scope, {k: leg.change for k, leg in legs.items()}, legs))
    return tuple(results)


def observe(scope: Pool, identities, rows, *, batch):
    """Arithmetic for a complete, independently admitted two-date slice.

    Callers supply the verified security -> source identity map and the batch
    ID, never inferred from rows. This function cannot admit new captures.
    """
    _validate(scope.members)
    if (len(scope.dates) != 2 or scope.dates[0] >= scope.dates[1]
            or any(date.fromisoformat(d).isoformat() != d for d in scope.dates)):
        raise ValueError("date_mismatch")
    if not isinstance(batch, str) or not batch.strip():
        raise ValueError("missing_batch")
    if (len(identities) != len(scope.members) or set(identities.values()) != scope.members
            or any(not re.fullmatch(r"(?:sh|sz|bj)\.[0-9]{6}", code) or code.split(".")[1] != key[1]
                   for code, key in identities.items())):
        raise ValueError("unverified_identity")
    points = {}
    for row in rows:
        key = row["code"], row["date"]
        if (row["batch"] != batch or row["source"] != "BaoStock" or row["frequency"] != "d"
                or row["adjustflag"] != "2" or key in points or key[0] not in identities
                or key[1] not in scope.dates):
            raise ValueError("incompatible_endpoint")
        value = row["close"]
        if not isinstance(value, str) or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value):
            raise ValueError("invalid_close")
        points[key] = Fraction(value)
        if points[key] <= 0:
            raise ValueError("invalid_close")
    if len(points) != 2 * len(scope.members):
        raise ValueError("incomplete_group")
    a, b = scope.dates
    changes = {identities[c]: 100 * (points[c, b] / points[c, a] - 1) for c in sorted(identities)}
    return Interval(scope, changes, _legs(changes) if len(changes) > 1 else {})


def original_pair(scope, study):
    """Project the first leg only when its two original sample batches were matched."""
    from overnight_quant.data import frozen_close_research as research

    if (study["batch"] != research.QUANTUM_BATCH or study["label"] != scope.label
            or len(study["dates"]) != 21 or tuple(study["dates"][-3:-1]) != scope.dates):
        raise ValueError("wrong_original_pair")
    identities, rows = {}, []
    for stock in study["securities"]:
        code = stock["identity"]
        key, = {member(row) for row in stock["attribution"]}
        if code in identities or key[2] != stock["name"]:
            raise ValueError("identity_mismatch")
        identities[code] = key
        for point in stock["endpoints"]:
            if point["date"] in scope.dates:
                if point["code"] != code:
                    raise ValueError("endpoint_identity_mismatch")
                rows.append({"source": "BaoStock", "frequency": "d", "batch": study["batch"], **point})
    if set(identities) != set(research.sealed.QUANTUM_CODES):
        raise ValueError("incomplete_original_pair")
    return observe(scope, identities, rows, batch=study["batch"])
