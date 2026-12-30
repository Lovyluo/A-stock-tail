"""Read-only view over the selected source label and its frozen price group."""
from html import escape

from overnight_quant.data import frozen_close_research as research
from overnight_quant.data.relative_group import Outcome, association, evaluate
from overnight_quant.data.theme_changes import member
from overnight_quant.ui import frozen_close_research as prices
from overnight_quant.ui.theme_price_strength import contrast, signed


def structure(st, theme, days):
    result = evaluate(theme, days)
    a, b, c = theme.members
    count = len(a | b)
    if result.outcome == Outcome.NO_CONTINUITY:
        title = "成员缺乏延续"
        detail = (f"前两份合计 {count} 个来源对象，重合 {len(a & b)} 个。"
                  "没有同一成员贯穿三份，无人满足关联延续这一必要条件。未做价格比较。")
    elif result.outcome == Outcome.INVALID:
        title, detail = "材料核验失败", "不进行组内比较。"
    elif not a or not b or not c:
        title, detail = "关联证据不足", "部分样本未见该标签，不能据此判断成员退出。"
    elif count < 3:
        title, detail = "比较对象不足", f"前两份合计 {count} 个来源对象，不足 3 个，不判定核心股历史观察条件。"
    else:
        title = "价格证据不足"
        detail = (f"前两份合计 {count} 个来源对象，贯穿三份："
                  + "、".join(f"{name} {code}" for _, code, name in sorted(theme.common))
                  + "。缺少经身份核对的整组可比价格，暂不能判断是否符合历史条件。")
    st.html(f'<div class="tc-line rs-structure"><b>核心股观察 · {title}</b><br>{escape(detail)}</div>')


def summary(st, theme, days, observations, note):
    rows = list(observations.values())
    st.html(_STYLE)
    st.html(f'<h2 class="tc-label">{escape(theme.label)}</h2>')
    st.subheader("核心股观察 · 历史样本")
    st.html(f'<div class="rs-scope">{days[0]} 至 {days[-1]} · THS 标记日<br>{note}</div>')

    def names(items):
        return "、".join(escape(row.source[2]) for row in items) or "无"

    hits = [row for row in rows if not row.missing]
    selected = names(hits) if hits else "完整比较后，暂无符合条件的对象"
    st.html(f'<div class="tc-fact">关联与相对表现均延续 · {len(hits)} / {len(rows)}<br>'
            f'<strong style="font-size:20px">{selected}</strong>'
            '<br>条件：三份均有关联，两段均上涨且严格高于各段组内中位数。</div>')
    for label in dict.fromkeys(row.classification for row in rows):
        st.html(f'<div class="tc-line"><b>{label}</b>　{names(r for r in rows if r.classification == label)}</div>')
    st.caption("事后历史比较。组内位置变化不等于绝对涨跌，也不代表市场或行业表现。")


_STYLE = """
<style>
.rs-scope,.rs-medians {font-size:14px;line-height:1.65;color:light-dark(#42546b,#c0cbd5)}
.rs-medians {display:grid;grid-template-columns:1fr 1fr;gap:8px}
.rs-medians span {border-left:2px solid #16758a;padding-left:10px}
.rs-medians b {display:block;color:light-dark(#164d64,#b2e4ef);font-size:18px}
.rs-row {display:grid;grid-template-columns:1.1fr 1fr 1fr 1.65fr .65fr;gap:12px;
         border-bottom:1px solid #80969644;padding:13px 0;align-items:center;
         font-size:15px;font-variant-numeric:tabular-nums;line-height:1.6;overflow-wrap:anywhere}
.rs-row small {display:block;font-size:13px;color:light-dark(#52616c,#c0cbd5)}
.rs-row strong {color:light-dark(#08685e,#67d4bf)}
.rs-row .rs-mobile {display:none}
.rs-head {font-size:13px;padding:8px 0;border-top:1px solid #80969655}
@media(max-width:800px){
 .rs-head {display:none}
 .rs-row:not(.rs-head) {grid-template-columns:1fr 1fr;gap:8px;font-size:14px}
 .rs-row .rs-mobile {display:block}
 .rs-row .rs-why {grid-column:span 2}
 .rs-row .rs-risk {grid-area:1 / 2;text-align:right}
 .rs-row .rs-who {grid-area:1 / 1}
}
</style>
"""


def _table(st, theme, observations, stocks, dates):
    periods = [f"{a[5:]} → {b[5:]}" for a, b in zip(dates, dates[1:])]
    first = next(iter(observations.values()))
    st.markdown(f"**固定 {len(stocks)} 股对照**　·　按冻结名单顺序")
    st.html('<div class="rs-medians">' + "".join(
        f"<span>{period}<b>中位数 {signed(leg.midpoint)}</b></span>"
        for period, leg in zip(periods, (first.first, first.second))) + "</div>")
    headers = ["来源成员", *periods, "绝对方向与相对表现", "最大回撤"]
    html = ['<div class="rs-row rs-head">' + "".join(f"<b>{h}</b>" for h in headers) + "</div>"]
    for code, row in observations.items():
        _, number, name = row.source
        cells = [f'<div class="rs-who"><b>{escape(name)} {number}</b>'
                 f'<small>{association(theme, row.source)} · 排名 {row.first.position} → {row.second.position}</small></div>']
        for period, leg in zip(periods, (row.first, row.second)):
            rank = ("并列" if leg.tied else "") + f"第 {leg.position}"
            gap = signed(leg.gap).removesuffix("%")
            cells.append(f'<div><small class="rs-mobile">{period}</small><b>{signed(leg.change)}</b> · {rank}'
                         f'<small>差 {gap} 个百分点</small></div>')
        reason = "未入选：" + "、".join(row.missing) if row.missing else "符合全部延续条件"
        if row.first.position > row.second.position and not row.first.gap:
            reason += "；名次改善，但前段等于中位数，不满足两段严格高于中位数"
        cells.append(f'<div class="rs-why"><strong>{row.direction} · {row.classification}</strong>'
                     f'<small>{reason}</small></div>')
        drawdown = research.percent(stocks[code]["metrics"]["max_close_drawdown"])
        cells.append(f'<div class="rs-risk"><small class="rs-mobile">最大收盘回撤</small>{drawdown}</div>')
        html.append('<div class="rs-row">' + "".join(cells) + "</div>")
    st.html("".join(html))
    middle = "中间两项的均值" if len(stocks) % 2 == 0 else "排序后的中间值"
    st.caption(f"差 = 个股变化 − 同段中位数（{middle}）。每段由高到低，同值并列；"
               "按未舍入值比较。回撤仅指 21 点样本内最大收盘回撤。")


def _evidence(st, theme, report, key):
    for history, rows in zip(report.histories, theme.records):
        for row in rows:
            if member(row) == key:
                st.caption(f"THS 标记 {history['request_target_date']} · 来源行 {row['source_row']}（从 0 起）"
                           f" · 取得 {prices._time(history['response_completed_at'])}")
                st.html(f'<div class="tc-line">{escape(row["reason_raw"])}</div>')


def render(st, theme, report, scope, study, observations, segments=()):
    stocks = {s["identity"]: s for s in study["securities"]}
    dates = study["dates"]
    _table(st, theme, observations, stocks, dates[-3:])
    code = st.radio("逐股依据", list(observations), horizontal=True,
                    format_func=lambda k: stocks[k]["name"], key=f"rs:{scope}:{study['batch']}")
    stock = stocks[code]
    row = observations[code]
    metrics = stock["metrics"]
    st.markdown(f"**{stock['name']} · {code}**　{row.direction}，{row.classification}")
    st.caption(f"组内位置：第 {row.first.position} → 第 {row.second.position}。"
               f"两段相对中位数差：{signed(row.first.gap)[:-1]} → {signed(row.second.gap)[:-1]} 个百分点。")
    st.write("　".join(f"{k} {signed(metrics[k])}" for k in research.WINDOWS))
    st.caption(f"最大收盘回撤 {research.percent(metrics['max_close_drawdown'])}　"
               f"期末较样本高点 {signed(metrics['D_relative_to_sample_high'])}")
    recent = row.second.change
    contrary = [k for k in research.WINDOWS if metrics[k] * recent < 0]
    if contrary:
        st.write("与后一段涨跌方向相反的区间：" + "、".join(contrary))
    st.caption("窗口重叠，不能作为多份独立证据。")
    prices._chart(st, code, stock["endpoints"], stock["path"]["normalized"], batch="relative:" + scope)
    st.caption(f"BaoStock · {dates[0]} 至 {study['D']} 前复权收盘，首点 = 100。"
               f"取得 {prices._time(stock['received_at'])}（北京）。状态语义 UNKNOWN，可交易性未核验。")
    if segments:
        contrast(st, segments)
    st.markdown("**证券身份与风险**" if study["batch"] == research.DAIRY_BATCH else "**公司披露与风险**")
    st.caption(stock["disclosure_dates"].replace(" effective", "（生效）"))
    st.text(stock["disclosure"])
    st.markdown("**题材归因原文**")
    _evidence(st, theme, report, row.source)
    st.caption("来源归因不代表公司确认或业务受益。价格和归因事后分别取得，不证明当时可见。")

    union = frozenset.union(*theme.members)
    st.markdown(f"**全部 {len(union)} 个来源对象**")
    st.caption("按市场原值、代码、名称关联，不推断市场枚举。")
    covered = {r.source for r in observations.values()}
    for key in sorted(union):
        market, number, name = key
        seen = "、".join(d[5:] for d, group in zip(dates[-3:], theme.members) if key in group)
        status = "固定组内" if key in covered else "尚无本组可比价格材料"
        with st.expander(f"{name} {number} · {association(theme, key)} · {status}"):
            st.caption(f"市场原值 {market} · 提及日期 {seen}")
            _evidence(st, theme, report, key)
    st.caption("未见不等于退出，未覆盖的对象不按零计算。")
    with st.expander("价格核验详情"):
        anchors = ({"确认": research.DAIRY_CONFIRMATION_SHA} if study["batch"] == research.DAIRY_BATCH
                   else {"确认": research.QUANTUM_CONFIRMATION_SHA, "核验": research.QUANTUM_VERIFICATION_SHA})
        st.json({"批次": study["batch"], **anchors, "收盘材料": {
                     k: s["source_sha256"] for k, s in stocks.items()}})
