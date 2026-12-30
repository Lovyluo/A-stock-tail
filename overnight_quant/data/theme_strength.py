"""Sample attention v1. Operates only on the selected, verified observation window."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from fractions import Fraction

from overnight_quant.data.theme_changes import Comparison, Members, Theme, _compare


@dataclass(frozen=True)
class Strength:
    theme: Theme
    features: tuple[str, ...]
    limits: tuple[str, ...]
    breadth: int | None
    share: Fraction | None
    count_delta: int | None
    share_delta: Fraction | None
    retention: Fraction | None
    added_ratio: Fraction | None
    frequency: Fraction
    through: Members | None
    through_ratio: Fraction | None

    @property
    def label(self):
        return self.theme.label

    @property
    def last(self):
        return self.theme.changes[-1] if self.theme.changes else None


@dataclass(frozen=True)
class Findings:
    items: dict[str, Strength]
    expansion: list[Strength]
    breadth: list[Strength]
    new: list[Strength]
    caution: list[Strength]

    def overlaps(self, item):
        """Only compare observed latest sets. Do not equate two absent labels."""
        current = item.theme.members[-1]
        rows = []
        for other in self.items.values():
            if other.label == item.label:
                continue
            members = other.theme.members[-1]
            shared = current & members
            if shared:
                rows.append((other.label, shared, Fraction(len(shared), len(current | members))))
        return sorted(rows, key=lambda r: (-r[2], -len(r[1]), r[0]))


def single(history):
    """Use the same identity and deduplication rules for an admitted single sample."""
    return analyze(_compare([history]))


def _measure(theme, gap):
    groups = theme.members
    n = len(groups)
    latest = groups[-1]
    last = theme.changes[-1] if n > 1 else None
    through = theme.common if n > 1 else None
    features, limits = [], []
    if last:
        if last.movement == "提及范围扩大":
            features.append("扩大且延续" if last.kept else "扩大但成员更替")
        elif last.movement == "提及范围收缩":
            features.append("范围收缩")
        elif last.movement == "数量占比反向":
            features.append("方向冲突")
    elif n == 1:
        limits.append("只有一份样本")
    elif not latest:
        limits.append("末份未见")
    else:
        limits.append("前份未见")
        if theme.first_seen < n - 1:
            features.append("间隔后再现")
        elif len(latest) >= 2:
            features.append("多成员首次出现")
    if through:
        features.append("持续关联")
    if len(latest) == 1:
        limits.append("末份仅一个对象")
    if gap:
        limits.append("观察日期有空档")
    if limits:
        features.append("证据不足")
    return Strength(
        theme, tuple(features), tuple(limits), len(latest) or None, theme.shares[-1],
        last.count_delta if last else None, last.share_delta if last else None,
        last.retention if last else None, Fraction(len(last.new), len(latest)) if last else None,
        Fraction(theme.frequency, n), through,
        Fraction(len(through), len(frozenset.union(*groups))) if n > 1 else None,
    )


def analyze(report: Comparison) -> Findings:
    dates = [date.fromisoformat(h["request_target_date"]) for h in report.histories]
    if (not 1 <= len(dates) <= 3 or dates != sorted(set(dates)) or not report.themes
            or len(report.totals) != len(dates) or min(report.totals) < 1):
        raise ValueError("invalid_strength_window")
    gap = any((b - a).days > 1 for a, b in zip(dates, dates[1:]))
    items = {}
    for theme in report.themes:
        if (not theme.label.strip() or theme.label in items or len(theme.members) != len(dates)
                or not any(theme.members) or len(theme.changes) != len(dates) - 1):
            raise ValueError("invalid_strength_theme")
        items[theme.label] = _measure(theme, gap)
    expansion = sorted((x for x in items.values() if "扩大且延续" in x.features),
                       key=lambda x: (-x.share_delta, -x.breadth, -x.retention, -len(x.last.kept), x.label))
    breadth = sorted((x for x in items.values() if x.breadth is not None and x.breadth >= 2),
                     key=lambda x: (-x.breadth, not (x.last and x.last.kept), -x.theme.frequency, x.label))
    new = sorted((x for x in breadth if "多成员首次出现" in x.features),
                 key=lambda x: (-x.breadth, x.label))
    caution = sorted((x for x in items.values() if "范围收缩" in x.features or "方向冲突" in x.features),
                     key=lambda x: ("方向冲突" in x.features, x.label))
    return Findings(items, expansion, breadth, new, caution)


def percent(value, *, delta=False):
    if value is None:
        return "不适用"
    hundredths = int(abs(value) * 10000 + Fraction(1, 2))
    sign = "−" if value < 0 else "+" if delta and value else ""
    return f"{sign}{hundredths // 100}.{hundredths % 100:02d}" + (" 个百分点" if delta else "%")


def names(members):
    return "、".join(name for _, _, name in sorted(members)) or "无"


def explain(item: Strength):
    theme, last = item.theme, item.last
    parts = []
    if item.through:
        parts.append(f"{names(item.through)}贯穿{len(theme.members)}份。")
    elif theme.relay:
        parts.append("相邻成员接力，没有同一成员贯穿三份。")
    if last:
        parts.append(f"关联对象 {len(theme.members[-2])} → {item.breadth}（{item.count_delta:+d}），"
                     f"占比 {percent(theme.shares[-2])} → {percent(item.share)}"
                     f"（{percent(item.share_delta, delta=True)}）。{last.movement}。")
        parts.append(f"延续：{names(last.kept)}；相对前份新增：{names(last.new)}；本次未见：{names(last.missing)}。")
    elif item.breadth:
        parts.append(f"末份关联 {item.breadth} 个，占 {percent(item.share)}：{names(theme.members[-1])}。")
        if len(theme.members) > 1:
            parts.append("窗口内首次出现。" if theme.frequency == 1 else "间隔后再现，不算新题材。")
    else:
        parts.append("末份未见，不能推断退出或收缩。")
    if theme.returning:
        parts.append(f"间隔后再次出现的成员：{names(theme.returning)}。")
    if item.breadth and item.breadth >= 2:
        parts.append("末份至少两个对象，纳入广度榜。")
    if item.limits:
        parts.append("局限：" + "、".join(item.limits) + "。")
    return "".join(parts)
