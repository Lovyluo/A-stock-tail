"""Presentation of exact price intervals, separate from the observation rule."""
from html import escape

from overnight_quant.data.frozen_close_research import percent
from overnight_quant.data.theme_price_strength import pool


def signed(value):
    text = percent(value)
    return "+" + text if value > 0 and text != "0.00%" else text


def _span(scope):
    return " → ".join(d[5:] for d in scope.dates)


def unavailable(st, theme, dates):
    try:
        scope = pool(theme, dates)
    except (KeyError, ValueError, TypeError):
        st.info("来源身份或日期不一致，无法确定价格观察组。")
        return
    n = len(scope.members)
    if not n:
        st.caption("末两份均未见此标签，无可确定的价格观察组。")
        return
    st.markdown(f"**价格证据不足**　{_span(scope)} · 末两份并集 {n} 个对象")
    st.caption("未接入匹配本区间的整组身份依据与同批前复权收盘价。不能从提及变化推断涨跌。")
    if len({key[1] for key in scope.members}) != n:
        st.warning("同代码来源身份冲突，不进行价格比较。")
    if n == 1:
        st.caption("单成员仅可观察个体，不判题材强弱或组内领先。")
    elif n == 2:
        st.caption("两人小样本，仅可作描述性比较。")
    if not scope.before or not scope.after:
        st.caption("一侧未见，提及变化不可比。以下仅描述来源出现情况。")
    for label, members in scope.groups:
        if members:
            names = "、".join(f"{name} {code}" for _, code, name in sorted(members))
            st.html(f'<div class="tc-line"><b>{label}</b>　{escape(names)}</div>')


def headline(segment):
    n = len(segment.returns)
    if n == 1:
        return "单成员 · " + signed(next(iter(segment.returns.values())))
    return f"固定 {n} 股 · {segment.description} · 中位数 {signed(segment.midpoint)}"


def _points(value):
    return percent(value).removesuffix("%")


def group_headline(segment):
    up = segment.distribution[0]
    return (f"固定 {len(segment.returns)} 股 · {up} 股上涨（{percent(100 * segment.breadth)}）"
            f" · 中位数 {signed(segment.midpoint)} · 极差 {_points(segment.dispersion[2])} 个百分点")


def relative_gap(value):
    if not value:
        return "等于中位数"
    if _points(value) == "0.00":
        direction = "略高" if value > 0 else "略低"
        units, tail = divmod(abs(value.numerator) * 10**6, value.denominator)
        units += 2 * tail >= value.denominator
        return f"{direction} 0.{units:06d}" if units else direction
    return signed(value)[:-1]


def summary(st, segments, note):
    st.subheader("题材价格表现")
    st.write(note)
    st.caption("按前两份并集冻结，两个区间使用同一名单。成员按各段起止样本分别标注。"
               if len(segments) > 1 else "按两份并集固定，仅描述本段，不判定三份贯穿或核心股命中。")
    st.html("""<style>
    .tp-period{font-size:14px;line-height:1.65;font-variant-numeric:tabular-nums;
        border-top:1px solid #87999260;padding:9px 0;overflow-wrap:anywhere}
    .tp-period strong{font-size:20px}
    .tp-bar{display:flex;height:6px;gap:2px;margin:9px 0 4px}
    .tp-period small{font-size:13px;opacity:.85}
    .tp-members{margin-top:7px;border-top:1px solid #87999233;padding-top:6px}
    </style>""")
    for col, seg in zip(st.columns(len(segments)), segments):
        if len(seg.returns) == 1:
            key, value = next(iter(seg.returns.items()))
            col.write(f"{_span(seg.pool)} · {key[2]} {key[1]} · {signed(value)}")
            col.caption("仅一个成员，不提供组内排名或题材判断。")
            continue
        if len(seg.returns) == 2:
            col.caption("两人小样本，仅作描述性比较。")
        up, flat, down = seg.distribution
        hi, lo, spread, distance = seg.dispersion
        bars = "".join(f'<span style="flex:{count};background:{color}"></span>'
                       for count, color in zip((up, flat, down), ("#d66b52", "#929aa2", "#179887")) if count)
        people = []
        for label, members in seg.pool.groups:
            names = "、".join(f"{escape(key[2])} {signed(seg.returns[key])}"
                             for key in sorted(members & seg.returns.keys()))
            if names:
                people.append(f"<b>{label}</b>　{names}")
        col.html(f'<div class="tp-period"><b>{_span(seg.pool)} · {seg.description}</b><br>'
                 f'中位数 <strong>{signed(seg.midpoint)}</strong>　均值 {signed(seg.mean)}'
                 f'<div class="tp-bar" aria-hidden="true">{bars}</div>'
                 f'涨 {up}　平 {flat}　跌 {down}　上涨占比 {percent(100 * seg.breadth)}<br>'
                 f'<small>最高 {signed(hi)}　最低 {signed(lo)}<br>'
                 f'极差 {_points(spread)}，最高与中位数差 {_points(distance)} 个百分点</small>'
                 f'<div class="tp-members">{"<br>".join(people)}</div></div>')
    st.caption("只比较固定组，不对成员类别作强弱排名。多数上涨不等于有人符合核心股观察条件。")


def pair_table(st, segment):
    st.markdown("**区间变化与组内位置**")
    for (_, code, name), leg in segment.ranks.items():
        rank = ("并列" if leg.tied else "") + f"第 {leg.position}"
        relation = "高于" if leg.gap > 0 else "低于" if leg.gap < 0 else "等于"
        st.html(f'<div class="tc-line"><b>{escape(name)} {code}</b>　{signed(leg.change)} · {rank}<br>'
                f'{relation}中位数 · 差 {signed(leg.gap)[:-1]} 个百分点</div>')
    st.caption("前复权收盘价；状态语义未知。独立历史研究包含区间以后的端点，不用于本段计算。")


def contrast(st, segments):
    st.markdown("**提及变化与价格表现**")
    for seg in segments:
        st.write(f"{_span(seg.pool)}　{seg.contrast}")
    st.caption("提及看该标签全部来源对象，价格仅看冻结组。两者没有因果推论，不代表行业或连续交易日趋势。")
    with st.expander("价格统计口径"):
        st.write("区间变化 =（末收盘 / 初收盘 − 1）× 100%。均值等权；中位数取中间值，偶数取中间两项均值。"
                 "上涨占比按固定全组计算。中位数为正且严格过半上涨才称多数上涨，下跌对称，否则为涨跌分化或持平。"
                 "极差为最高减最低，所有差值单位为百分点。比较使用未舍入值，状态语义未知。")
