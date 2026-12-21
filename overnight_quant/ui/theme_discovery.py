"""Browse exact historical labels, independently of any linked price evidence."""
from html import escape
import re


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
    shares = " → ".join(f"{float(x * 100):.2f}%" if x is not None else "未见" for x in theme.shares)
    last = theme.changes[-1]
    if last:
        text = last.movement + ("，成员有更替" if last.turnover else "")
        delta = f"{float(last.share_delta * 100):+.2f} 个百分点"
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


def clear_selection():
    import streamlit as st
    st.session_state.pop("discovery_detail", None)


def pick(st, report, scope, price_label):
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
    groups = sections(report)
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
        return matches[current]
    if len(matches) == 1:
        return next(iter(matches.values()))

    if price_label in matches:
        st.button(f"{price_label} · 查看组内价格比较", icon=":material/show_chart:",
                  on_click=open_theme, args=(price_label,), key="td_prices:" + scope)
    st.caption("按原文字序，分类可重叠。变化看末两份，新见仅指本组。")
    items = []
    if category == "发现概览" and not query:
        for name, themes in groups.items():
            if name != "全部标签":
                heading = f"{name} · {len(themes)}" + ("　首条" if len(themes) > 1 else "")
                items.append((heading, themes[0] if themes else None))
    else:
        pages = (len(matches) + 5) // 6
        page = st.number_input(f"{len(matches)} 个标签 · 共 {pages} 页", 1, pages,
                               key=f"td_page:{context}", on_change=clear_selection) if pages > 1 else 1
        items = [("", t) for t in list(matches.values())[6 * (page-1):6 * page]]
    for index in range(0, len(items), 2):
        for col, (heading, theme) in zip(st.columns(2), items[index:index+2]):
            if heading:
                col.markdown(f"**{heading}**")
            if theme is None:
                col.caption("本组暂无此类题材")
                continue
            label = re.sub(r"([\\\x60*_{}\[\]()<>$!~|])", r"\\\1", theme.label)
            col.button(label, key=f"td:{context}:{heading}:{theme.label}", on_click=open_theme,
                       args=(theme.label,), icon=":material/arrow_forward:", width="stretch")
            col.html(snapshot(theme))
    return None
