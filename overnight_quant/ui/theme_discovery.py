"""Browse exact historical labels, independently of any linked price evidence."""
from collections import Counter
from html import escape
import re

from overnight_quant.data import theme_strength as strength
from overnight_quant.data.theme_strength import names, percent


def sections(report):
    three = len(report.histories) == 3
    groups = {"扩大且有延续": [], "成员贯穿" if three else "成员延续": []}
    if three:
        groups["相邻成员接力"] = []
    groups.update({"末份新见": [], "收缩或成员更替": [], "数量与占比冲突": []})
    for theme in report.themes:  # load_group already sorts distinct labels by code point
        change = theme.changes[-1]
        if change and change.kept and change.movement == "提及范围扩大":
            groups["扩大且有延续"].append(theme)
        if theme.common:
            groups["成员贯穿" if three else "成员延续"].append(theme)
        if theme.relay:
            groups["相邻成员接力"].append(theme)
        if theme.first_seen == len(theme.members) - 1:
            groups["末份新见"].append(theme)
        if change and (change.movement == "提及范围收缩" or change.turnover):
            groups["收缩或成员更替"].append(theme)
        if theme.last_movement == "数量占比反向":
            groups["数量与占比冲突"].append(theme)
    return groups


def overview(report):
    comparable = [t for t in report.themes if t.changes[-1]]
    return {
        "末两份可比": len(comparable),
        "成员贯穿" if len(report.histories) == 3 else "成员延续": sum(bool(t.common) for t in comparable),
        "提及范围扩大": sum(t.last_movement == "提及范围扩大" for t in comparable),
        "提及范围收缩": sum(t.last_movement == "提及范围收缩" for t in comparable),
    }


def _people(keys):
    return escape("、".join(name for _, _, name in sorted(keys))) or "无"


def snapshot(theme):
    groups = theme.members
    counts = " → ".join(str(len(g)) if g else "未见" for g in groups)
    shares = " → ".join(percent(x) if x is not None else "未见" for x in theme.shares)
    last = theme.changes[-1]
    if last:
        text = last.movement + ("，成员有更替" if last.turnover else "")
        delta = percent(last.share_delta, delta=True)
    else:
        text = "末份未见" if not groups[-1] else "间隔后再现" if theme.first_seen == 0 else "本组首次见"
        delta = "缺少可比值"
    members = []
    if theme.relay:
        members.append("前段延续：" + _people(theme.changes[0].kept))
    if groups[-1]:
        members.append("末段延续：" + (_people(last.kept) if last else "不可比"))
        members.append("新见：" + _people(groups[-1] - frozenset.union(*groups[:-1])))
        if theme.returning:
            members.append("再次出现：" + _people(theme.returning))
    else:
        members.append("末份没有该标签，不能推断成员退出。")
    return (f'<div class="td-row"><b>{counts}</b>　{text} · {delta}<br>'
            f'占比　{shares}<br>{"　".join(members)}</div>')


_STRENGTH_STYLE = """
<style>
.ts-title {font-size:17px;font-weight:650;line-height:1.5}
.ts-title small {font-size:13px;font-weight:400;opacity:.8}
.ts-line,.ts-focus,.ts-metrics {overflow-wrap:anywhere;font-variant-numeric:tabular-nums;
    font-size:14px;line-height:1.65}
.ts-line {border-bottom:1px solid #87999240;padding:0 0 8px}
.ts-focus {border-left:3px solid var(--accent);padding:0 10px}
.ts-line b,.ts-focus b {color:var(--accent)}
.ts-price {font-size:13px;color:light-dark(#415d72,#c1d4e8)}
.ts-metrics {display:flex;gap:4px 20px;flex-wrap:wrap}
.st-key-strength_home {--accent:light-dark(#08736b,#70deca)}
.st-key-strength_caution,.ts-focus.caution {--accent:light-dark(#98431d,#ffb78c)}
.st-key-strength_home [data-testid="stVerticalBlock"] {gap:5px}
.st-key-strength_home [data-testid="stButton"] button {height:auto;min-height:28px;
    padding:2px 0;text-align:left;justify-content:flex-start;overflow-wrap:anywhere}
.st-key-strength_home [data-testid="stButton"] button p {font-weight:600}
.st-key-strength_home [data-testid="stButton"] button:hover {text-decoration:underline}
.st-key-strength_home [data-testid="stHorizontalBlock"] {gap:18px}
@media(max-width:640px){
 .st-key-strength_home [data-testid="stHorizontalBlock"] {gap:10px}
 .ts-line,.ts-focus {font-size:13px}
}
</style>
"""


def _link(st, item, open_theme, key):
    literal = re.sub(r"([\\\x60*_{}\[\]()<>$!~|])", r"\\\1", item.label)
    st.button(literal, key=f"strength:{key}:{item.label}", on_click=open_theme,
              args=(item.label,), type="tertiary", icon=":material/arrow_forward:")


def _line(item):
    change = item.last
    counts = " → ".join(str(len(g)) if g else "未见" for g in item.theme.members)
    text = f"{counts} 个 · {percent(item.share)}"
    if change:
        text += f" · {percent(item.share_delta, delta=True)}"
    return text


def _price_line(item, linked):
    if len(item.theme.members) < 2:
        return ""
    if linked and item.label in linked:
        text = linked[item.label].headline
    else:
        n = len(item.theme.members[-2] | item.theme.members[-1])
        text = f"末两份并集 {n} 个 · 缺同段价格" if n else "末两份未见"
    return f'<div class="ts-price">{text}</div>'


def _board(st, title, items, scope, open_theme, *, expansion=False, ranked=True, linked=None):
    st.html(f'<div class="ts-title">{title} <small>共 {len(items)} 项</small></div>')
    if not items:
        st.caption("本窗口无符合项")
        return
    key = f"{scope}:{title}"
    show_all = len(items) > 5 and st.toggle("查看全部", key="all:" + key)
    ties = Counter(x.share_delta if expansion else x.breadth for x in items)
    for x in items if show_all else items[:5]:
        _link(st, x, open_theme, key)
        tie = ranked and ties[x.share_delta if expansion else x.breadth] > 1
        note = " · 并列" if tie else ""
        if ranked:
            metric = percent(x.share_delta, delta=True) if expansion else f"{x.breadth} 个"
            detail = (f"{x.breadth} 个 · 留存 {percent(x.retention)}" if expansion else
                      f"{percent(x.share)} · {x.theme.frequency} 份出现")
        else:
            metric = x.theme.last_movement
            detail = _line(x)
        st.html(f'<div class="ts-line"><b>{metric}{note}</b>　{detail}{_price_line(x, linked)}</div>')


def highlights(st, findings, scope, open_theme, *, single=False, linked=None):
    st.html(_STRENGTH_STYLE)
    with st.container(key="strength_home"):
        if single:
            _board(st, "题材广度榜", findings.breadth, scope, open_theme)
            return
        st.html('<div class="ts-title">本期重点发现 <small>样本内题材关注强度</small></div>')
        found = False
        for title, group in (("扩大且延续", findings.expansion), ("多成员新见", findings.new),
                             ("收缩与分歧", findings.caution)):
            if not group:
                continue
            item = group[0]
            found = True
            left, right = st.columns([1, 4], vertical_alignment="center")
            _link(left, item, open_theme, scope + ":focus")
            change = item.last
            people = ("延续：" + names(change.kept) if change and change.kept else
                      "末份：" + names(item.theme.members[-1]))
            tone = "caution" if group is findings.caution else ""
            right.html(f'<div class="ts-focus {tone}"><b>{title}</b>　{_line(item)}'
                       f'　<span style="display:inline-block">{escape(people)}</span>{_price_line(item, linked)}</div>')
        if not found:
            st.caption("本期没有扩大且延续、多成员新见、收缩或方向冲突的题材。")
        st.caption("扩张看占比增量，广度和新见看末份对象数。主指标相同标并列；同一对象可关联多题材，不是独立确认。")
        a, b, c = st.columns(3)
        with a:
            _board(st, "扩张延续榜", findings.expansion, scope, open_theme, expansion=True, linked=linked)
        with b:
            _board(st, "题材广度榜", findings.breadth, scope, open_theme, linked=linked)
        with c:
            _board(st, "新见题材榜", findings.new, scope, open_theme, linked=linked)
        with st.container(key="strength_caution"):
            _board(st, "收缩与分歧", findings.caution, scope, open_theme, ranked=False, linked=linked)


def evidence(st, item, findings):
    st.html(_STRENGTH_STYLE)
    tags = [f for f in item.features if f != "证据不足"]
    st.html(f'<div class="ts-title">{escape(item.label)} <small>{" · ".join(tags)}</small></div>'
            f'<div class="tc-fact">{escape(strength.explain(item))}</div>')
    n = len(item.theme.members)
    if n > 1:
        union = len(frozenset.union(*item.theme.members))
        st.html('<div class="ts-metrics">'
                f'<span>留存 {percent(item.retention)}</span><span>新增 {percent(item.added_ratio)}</span>'
                f'<span>出现 {item.theme.frequency}/{n} · {percent(item.frequency)}</span>'
                f'<span>贯穿 {len(item.through)}/{union} · {percent(item.through_ratio)}</span></div>')
    overlap = findings.overlaps(item)
    if overlap:
        identical = sum(score == 1 for _, _, score in overlap)
        with st.expander(f"末份与 {len(overlap)} 个其他标签共用成员 · {identical} 个集合完全相同"):
            st.caption("同一对象多次归因不是独立确认。Jaccard 为共同成员数除以两题材成员并集数，不合并标签。")
            for label, shared, score in overlap:
                note = " · 成员完全相同" if score == 1 else ""
                st.html(f'<div class="tc-line"><b>{escape(label)}</b>　共同 {len(shared)} 个 · '
                        f'Jaccard {percent(score)}{note}　{_people(shared)}</div>')
    elif item.breadth:
        st.caption("末份未发现与其他标签共用的成员。")


def single_sample(st, history):
    findings = strength.single(history)
    scope = history["index_sha256"]

    def select(label):
        st.session_state.discovery_detail = scope, label

    saved, label = st.session_state.get("discovery_detail", (None, None))
    if saved == scope and label in findings.items:
        st.button("返回题材列表", on_click=clear_selection)
        item = findings.items[label]
        evidence(st, item, findings)
        for row in item.theme.records[0]:
            st.text(f'{row["name_raw"]} {row["code_raw"]} · 行 {row["source_row"]}：{row["reason_raw"]}')
    else:
        highlights(st, findings, scope, select, single=True)


def clear_selection():
    import streamlit as st
    st.session_state.pop("discovery_detail", None)


def pick(st, report, scope, linked):
    stats = overview(report)
    total = len(report.themes)
    st.html("""<style>
    .td-stats {display:grid;grid-template-columns:repeat(4,1fr);border-block:1px solid #87999255;
               padding:12px 0;font-size:14px;gap:8px}
    .td-stats strong {display:block;font-size:24px;font-variant-numeric:tabular-nums}
    .td-stats small {font-size:14px;font-weight:400;opacity:.75}
    .td-stats div:nth-child(3) strong {color:light-dark(#08736b,#70deca)}
    .td-stats div:nth-child(4) strong {color:light-dark(#98431d,#ffb78c)}
    .td-row {font-size:14px;line-height:1.75;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
    .td-row b {color:light-dark(#08736b,#70deca)}
    @media(max-width:640px){.td-stats{grid-template-columns:1fr 1fr;padding:8px 0}
    .td-stats strong{display:inline;font-size:17px;margin-left:6px}.td-stats small{font-size:12px}
    .st-key-discovery_controls [data-testid="stHorizontalBlock"] {flex-wrap:nowrap;gap:8px}
    .st-key-discovery_controls [data-testid="stColumn"] {min-width:0!important;flex:1 1 0!important}}
    </style>""" + '<div class="td-stats">' + "".join(
        f'<div>{name}<strong>{value}<small> / {total if i == 0 else stats["末两份可比"]}</small></strong></div>'
        if i == 0 or stats["末两份可比"] else f'<div>{name}<strong><small>无可比项</small></strong></div>'
        for i, (name, value) in enumerate(stats.items())) + "</div>")
    findings = strength.analyze(report)
    groups = sections(report)
    for feature in ("多成员首次出现", "间隔后再现", "扩大但成员更替", "证据不足"):
        groups[feature] = [x.theme for x in findings.items.values() if feature in x.features]
    groups["全部标签"] = report.themes
    left, right = st.container(key="discovery_controls").columns(2)
    category = left.selectbox("观察分类", ["发现概览", *groups], key="discovery_filter:" + scope,
                              format_func=lambda k: f"{k} · {len(groups[k])}" if k in groups else k,
                              on_change=clear_selection, label_visibility="collapsed")
    query = right.text_input("搜索题材名称", key="discovery_query:" + scope, on_change=clear_selection,
                             placeholder="搜索题材名称", label_visibility="collapsed").strip().casefold()
    matches = {t.label: t for t in groups.get(category, report.themes) if query in t.label.casefold()}
    if not matches:
        st.info("该分类下没有匹配的题材。")
        return None
    context = (scope, category, query)

    def open_theme(label):
        st.session_state.discovery_detail = context, label

    saved, current = st.session_state.get("discovery_detail", (None, None))
    if context == saved and current in matches:
        st.button("返回题材列表", icon=":material/arrow_back:", on_click=clear_selection)
        evidence(st, findings.items[current], findings)
        return matches[current]
    if len(matches) == 1 and (query or category != "发现概览"):
        item = findings.items[next(iter(matches))]
        evidence(st, item, findings)
        return item.theme

    visible = [s for label, s in (linked or {}).items() if label in matches]
    if visible:
        for col, study in zip(st.columns(len(visible)), visible):
            action = "查看组内价格比较" if study.data or study.group else "查看核验缺口"
            col.button(f"{study.label} · {action}", icon=":material/show_chart:", on_click=open_theme,
                       args=(study.label,), key=f"td_prices:{scope}:{study.label}")
            col.caption(study.headline)
    if category == "发现概览" and not query:
        highlights(st, findings, scope, open_theme, linked=linked)
        return None
    st.caption("按原文字序，分类可重叠。变化看末两份，新见仅指本组。")
    pages = (len(matches) + 5) // 6
    page = st.number_input(f"{len(matches)} 个标签 · 共 {pages} 页", 1, pages,
                           key=f"td_page:{context}", on_change=clear_selection) if pages > 1 else 1
    items = list(matches.values())[6 * (page-1):6 * page]
    for index in range(0, len(items), 2):
        for col, theme in zip(st.columns(2), items[index:index+2]):
            _link(col, findings.items[theme.label], open_theme, str(context))
            col.html(snapshot(theme) + _price_line(findings.items[theme.label], linked))
    return None
