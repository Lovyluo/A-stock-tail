"""Historical member interval and selectable 21-close background."""
from html import escape

from overnight_quant.data.frozen_close_research import WINDOWS, percent
from overnight_quant.ui import frozen_close_research as prices
from overnight_quant.ui import theme_relative_strength as relative
from overnight_quant.ui.theme_price_strength import contrast, relative_gap, signed, summary


def members(st, group, theme, report, scope):
    segment = group.interval
    start, end = segment.pool.dates
    stocks = group.stocks
    token = f"{scope}:{theme.label}"
    summary(st, (segment,), f"标记日 {start} → {end} · 固定 {len(stocks)} 股 · 价格截止 {end}")
    retained = [f"{k[2]} {signed(segment.returns[k])}（组内第 {segment.ranks[k].position}）"
                for k in stocks if k in segment.pool.before]
    st.write("延续成员 " + "、".join(retained) + f"；新增成员等权平均 {signed(group.added_mean)}。")
    st.markdown("**成员表现**")
    by_rank = st.toggle("按区间涨幅排序", key="six_order:" + token)
    ordered = sorted(stocks, key=lambda k: segment.ranks[k].position) if by_rank else list(stocks)
    st.caption("名次仅按组内涨幅计算，差值相对中位数，单位为百分点。冻结序号与原研究名单一致。")
    lines = []
    for key in ordered:
        stock = stocks[key]
        leg = segment.ranks[key]
        number = list(stocks).index(key) + 1
        closes = [row["close"].rstrip("0").rstrip(".") if "." in row["close"] else row["close"]
                  for row in stock["endpoints"] if row["date"] in segment.pool.dates]
        relation = "延续" if key in segment.pool.before else "新增"
        metrics = stock["metrics"]
        context = "　".join(f"{k} {signed(metrics[k])}" for k in WINDOWS)
        lines.append(f'<div class="six-row"><div><b>{escape(key[2])}</b>　{key[1]} · {relation}'
                     f'<small>冻结序号 {number}　{" → ".join(closes)}</small></div>'
                     f'<div><b>{signed(leg.change)}</b>　{"并列" if leg.tied else ""}第 {leg.position}'
                     f'<small>相对中位 {relative_gap(leg.gap)}</small></div>'
                     f'<div>{context}<small>最大收盘回撤 {percent(metrics["max_close_drawdown"])}</small></div></div>')
    st.html("""<style>
    .six-row {display:grid;grid-template-columns:1fr 1fr 1.6fr;gap:6px 12px;align-items:center;
              font-size:14px;font-variant-numeric:tabular-nums;border-bottom:1px solid #87999244;padding:10px 0}
    .six-row small {display:block;font-size:13px;opacity:.82}
    @media(max-width:800px){.six-row{grid-template-columns:1fr auto;font-size:13px}
    .six-row div:last-child{grid-column:1/-1}.six-row small{font-size:12px}}
    </style>""" + "".join(lines))
    key = st.radio("查看 21 点价格与归因", list(stocks), format_func=lambda k: k[2],
                   horizontal=True, key="six_chart:" + token)
    stock = stocks[key]
    path, metrics = stock["path"], stock["metrics"]
    dd = path["maximum_drawdown"]
    span = f"（{dd['peak']['date']} → {dd['trough']['date']}）" if dd["peak"] else ""
    st.markdown(f"**{key[2]} · {stock['identity']}**　区间 {signed(segment.returns[key])}"
                f"　C20 {signed(metrics['C20'])}")
    if segment.returns[key] * metrics["C20"] < 0:
        st.write("本段与 C20 涨跌方向相反。")
    prices._chart(st, stock["identity"], stock["endpoints"], path["normalized"], batch="six:" + token)
    st.write(f"最大收盘回撤 {percent(dd['pct'])}{span}　截止日较样本最高收盘 "
             f"{signed(metrics['D_relative_to_sample_high'])}（最高日 {path['relative_to_high']['high']['date']}）")
    st.caption(f"BaoStock · 同批前复权，首点 = 100。{prices._time(stock['received_at'])} 取得（北京）。"
               "状态原值见曲线，语义 UNKNOWN；各窗口重叠，不作独立证据。")
    contrast(st, (segment,))
    st.markdown("**所选成员归因原文**")
    relative._evidence(st, theme, report, key)
