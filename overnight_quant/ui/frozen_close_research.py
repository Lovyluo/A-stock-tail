"""A single offline research section on the existing homepage."""
from datetime import datetime
from html import escape
import json
import os

from overnight_quant.data import frozen_close_research as research

CONFIG = "FROZEN_PRICE_RESEARCH_INPUTS"
QUANTUM_CONFIG = "FROZEN_QUANTUM_RESEARCH_INPUTS"
QUANTUM_TITLE = "量子科技原文标签下的四股历史比较"
DISCLOSURES = {
    "sh.600280": "2026-11-27 公告披露 11-24 至 11-26 异常波动，不作当前风险判断。",
    "sh.603030": "2026-11-20 公告及交易所披露用于核对代码与简称，未逐日验证历史简称。",
    "sh.603960": "2026-11-27 公告称公司当时暂无人形机器人相关产品。原文标签不是公司产品事实。",
    "sh.600180": "2026-11-27、11-30 风险提示披露风险警示及可能终止上市；归因不是结果或当前判断。",
    "sz.002144": "2026-08-24 半年报及 11-27 公告核对身份；后者披露 11-24 至 11-26 异常波动。",
}


def _config(raw, *, quantum=False):
    value = json.loads(raw)
    fields = {"capture_dir", "analysis_path", "pool_path"}
    if quantum:
        fields.add("verification_path")
    if (not isinstance(value, dict) or set(value) != fields
            or any(not isinstance(p, str) or not p for p in value.values())):
        raise ValueError("frozen_research_config_invalid")
    return value


def _chart(st, code, points, normalized, *, batch=research.BATCH_ID):
    # Altair reads sys.modules directly. Wait for any concurrent first import
    # before it looks up pandas.Timestamp while serializing the chart.
    import pandas  # noqa: F401
    import altair as alt

    values = [{"date": row["date"][5:], "index": float(level), "close": row["close"],
               "status": row["tradestatus"]} for row, level in zip(points, normalized, strict=True)]
    axis_dates = [values[i]["date"] for i in (0, 5, 10, 15, 20)]
    # Include the identity in the spec: changing inline values alone can leave a stale Vega view.
    chart = alt.Chart(alt.Data(values=values)).mark_line(
        point=True, color="#16758a", strokeWidth=2.2).encode(
            x=alt.X("date:O", sort=None, title="收盘日期",
                    axis=alt.Axis(values=axis_dates, labelAngle=0)),
            y=alt.Y("index:Q", title="起点 = 100", scale=alt.Scale(zero=False)),
            tooltip=[alt.Tooltip("date:O", title="日期"), alt.Tooltip("index:Q", title="标准化值", format=".2f"),
                     alt.Tooltip("close:N", title="前复权收盘原值"), alt.Tooltip("status:N", title="状态原值")],
        ).properties(height=225, title=f"{code} · 21 个收盘点")
    st.altair_chart(chart, width="stretch", theme="streamlit", key=f"frozen_close_chart:{batch}:{code}")


def _render_legacy(st):
    st.subheader("历史价格表现研究 · 旧五股")
    raw = os.environ.get(CONFIG)
    if not raw:
        st.caption("尚未配置已封存的五股价格批次，不展示替代数据。")
        return
    try:
        if len(raw) > 8192:
            raise ValueError("frozen_research_config_too_large")
        study = research.load_study(**_config(raw))
    except (KeyError, OSError, TypeError, ValueError) as exc:
        st.info("封存价格资料未通过核验，不显示数字或曲线。")
        with st.expander("价格证据与维护详情"):
            st.text(str(exc))
        return

    st.caption(f"共同 21 个收盘点：{study['dates'][0]} 至 {study['D']} · 前复权参数 2 · 非当前行情")
    codebook = {item["identity"]: item for item in study["securities"]}
    code = st.selectbox("冻结研究证券", tuple(codebook),
                        format_func=lambda identity: f"{codebook[identity]['name']} · {identity}",
                        key=f"frozen_close:{study['batch']}")
    stock = codebook[code]
    st.markdown("　".join(f"**{name}** {value}" for name, value in stock["changes"].items()))
    st.caption("共同截止 D；C5、C10、C20 分别从 11-30、11-23、11-09 的收盘端点比较。")
    _chart(st, code, stock["endpoints"], stock["path"]["normalized"])
    st.caption("本批前复权收盘值，首点标准化为 100。只连接每日收盘点，不是盘中路径。")
    zeros = [p["date"] for p in stock["endpoints"] if p["tradestatus"] == "0"]
    if zeros:
        st.write("**状态原值 0（保留在曲线中）**：" + "、".join(zeros))
    st.caption("五股状态语义 UNKNOWN。0 不解释为停牌或填充，1 不代表正常交易、可成交或风险通过。")

    drawdown = stock["path"]["maximum_drawdown"]
    relative = stock["path"]["relative_to_high"]
    st.markdown(f"**样本内最大收盘回撤：{research.percent(drawdown['pct'])}**")
    if drawdown["peak"] is not None:
        peak, trough = drawdown["peak"], drawdown["trough"]
        st.write(f"{peak['date']} 峰值 {peak['close']} → {trough['date']} 谷值 {trough['close']}")
    else:
        st.write("本批没有先峰后谷的正回撤。")
    st.markdown(f"**D 相对样本最高收盘：{research.percent(relative['pct'])}**")
    high, end = relative["high"], relative["end"]
    st.write(f"{high['date']} 样本最高收盘 {high['close']}；D 收盘 {end['close']}")
    st.caption("两项均限本样本，不是盘中回撤、实际持仓损益或相对历史最高价。")

    st.caption(f"价格取得：{stock['received_at']}（北京时间）。与下方历史题材来源分别标时，不是当日热点快照。")

    st.markdown("**为何纳入研究**")
    st.write("三份已核验题材样本均出现；按出现日数及冻结字典序截取，未使用价格。")
    st.caption("精确命中标签：" + "、".join(stock["labels"]))
    with st.expander("题材归因原文"):
        for row in stock["attribution"]:
            st.caption(f"源行日期 {row['date']} · 实际取得 {row['obtained_at']} · 源行 {row['source_row']}")
            st.markdown('<p style="white-space:pre-wrap;overflow-wrap:anywhere">'
                        + escape(row["reason_raw"]) + "</p>", unsafe_allow_html=True)
    st.markdown("**已有公司披露**")
    st.write(DISCLOSURES[code])
    st.caption("来源原文不等于经营或受益事实。这里只描述五股各自序列，不是完整板块、行业超额或买卖建议。")
    with st.expander("价格证据与维护详情"):
        st.caption("并列最高收盘取最早日期；并列最大回撤取最早谷值，其对应并列峰值取最早日期。")
        st.json({"价格批次": study["batch"], "价格取得起止": study["obtained_at"],
                 "价格确认SHA-256": research.CONFIRMATION_SHA, "原收盘材料SHA-256": stock["source_sha256"],
                 "已核验区间变化SHA-256": research.ANALYSIS_SHA, "题材池SHA-256": research.sealed.POOL_SHA})


def _time(value):
    return datetime.fromisoformat(value).strftime("%Y-%m-%d %H:%M:%S")


def _group_table(st, securities):
    headers = ("证券", "C5", "C10", "C20", "最大回撤", "较样本高点")
    rows = []
    for stock in securities:
        identity = escape(stock["identity"].split(".")[-1])
        metrics = "".join(f"<td>{research.percent(stock['metrics'][key])}</td>" for key in research.GROUP_METRICS)
        rows.append(f"<tr><th scope='row'>{escape(stock['name'])}<small>{identity}</small></th>{metrics}</tr>")
    headings = "".join(f"<th scope='col'>{name}</th>" for name in headers)
    st.html("""
      <style>
      .oq-close-group {width:100%; table-layout:fixed; font-size:0.875rem; margin:0; border-collapse:collapse;}
      .oq-close-group th, .oq-close-group td {text-align:right; padding:0.42rem 0.35rem;
        border-bottom:1px solid #8885; overflow-wrap:anywhere;}
      .oq-close-group th:first-child {text-align:left; width:25%;}
      .oq-close-group small {display:block; font-weight:normal;}
      .oq-close-group td {font-variant-numeric:tabular-nums;}
      @media (max-width:550px) {
        .oq-close-group {font-size:0.72rem;}
        .oq-close-group th, .oq-close-group td {padding:0.4rem 0.14rem;}
        .oq-close-group th:first-child {width:24%;}
      }
      </style>
    """ + f"<table class='oq-close-group' aria-label='四股历史收盘比较'><thead><tr>{headings}</tr></thead>"
          + f"<tbody>{''.join(rows)}</tbody></table>")


def _group_summary(st, securities):
    summary = research.group_extrema(securities)
    labels = {"C5": "C5 最高", "C10": "C10 最高", "C20": "C20 最高",
              "max_close_drawdown": "样本内最大收盘回撤最小"}
    facts = [f"- {labels[metric]}：**{'、'.join(names)}** {research.percent(value)}"
             for metric, (value, names) in summary.items()]
    st.markdown("**本组 · 本窗口**\n\n" + "\n".join(facts))
    if len({frozenset(names) for _, names in summary.values()}) > 1:
        st.caption("本组不同指标指向的对象不完全相同，不合成排名。")


def load_quantum(raw):
    if len(raw) > 8192:
        raise ValueError("frozen_research_config_too_large")
    return research.load_quantum_study(**_config(raw, quantum=True))


def _render_quantum(st, raw):
    try:
        study = load_quantum(raw)
    except (KeyError, OSError, TypeError, ValueError, ArithmeticError) as exc:
        st.info("四股封存资料未通过核验，不显示本组摘要、比较或曲线。")
        with st.expander("四股证据与维护详情"):
            st.text(str(exc))
        return
    render_quantum_study(st, study)


def render_quantum_study(st, study):
    st.subheader(QUANTUM_TITLE)
    stocks = study["securities"]
    dates = study["dates"]
    received = sorted(stock["received_at"] for stock in stocks)
    st.markdown(f"**价格截至 {study['D']}（D）** · 共同 21 个收盘点 · 前复权参数 2")
    st.caption(f"价格实际取得（北京时间）：{_time(received[0])} 至 {_time(received[-1])}")
    st.markdown("**四股范围**：" + "、".join(stock["name"] for stock in stocks))
    st.caption(f"来源依据：THS 两份历史样本中精确原文标签「{study['label']}」的来源组合并集。"
               "覆盖未知，不是完整概念成分或实时热点。")
    st.caption("归因标记日期与实际取得（北京时间）："
               + "；".join(f"{day} → {_time(at)}" for day, at in study["attribution_dates"]))
    _group_summary(st, stocks)
    _group_table(st, stocks)
    st.caption(f"C5/C10/C20 分别自 {dates[-6]}、{dates[-11]}、{dates[0]} 至 D。"
               "回撤及样本高点仅按这 21 个收盘点，不是盘中回撤或历史最高价。")

    codebook = {stock["identity"]: stock for stock in stocks}
    code = st.selectbox("收盘曲线证券", tuple(codebook),
                        format_func=lambda key: f"{codebook[key]['name']} · {key}",
                        key=f"frozen_close:{study['batch']}")
    stock = codebook[code]
    _chart(st, code, stock["endpoints"], stock["path"]["normalized"], batch=study["batch"])
    st.caption("首点 = 100；只连接本批前复权收盘点，不表示盘中路径或实际交易价。")
    st.markdown("**逐股归因与公司披露**")
    for item in stocks:
        with st.expander(f"{item['name']} · {item['identity']}"):
            st.markdown("**来源归因原文**")
            for row in item["attribution"]:
                st.caption(f"归因标记 {row['row_date_raw']} · 实际取得 {_time(row['acquired_at'])} · 源行 {row['source_row']}")
                st.markdown('<p style="white-space:pre-wrap;overflow-wrap:anywhere">'
                            + escape(row["reason_raw"]) + "</p>", unsafe_allow_html=True)
            st.markdown("**已有公司披露**")
            st.caption("披露及适用日期：" + item["disclosure_dates"].replace(" effective", "（生效）"))
            st.write(item["disclosure"])
            st.markdown(" · ".join(f"[披露 {i}]({url})" for i, url in enumerate(item["disclosure_sources"], 1)))
    st.caption("样本未提及不等于退潮；价格变化不证明相关业务受益。"
               "四股状态语义 UNKNOWN；当前风险与可交易性未核验。")
    with st.expander("四股证据与维护详情"):
        st.json({"价格批次": study["batch"], "确认SHA-256": research.QUANTUM_CONFIRMATION_SHA,
                 "独立核验SHA-256": research.QUANTUM_VERIFICATION_SHA,
                 "比较SHA-256": research.QUANTUM_ANALYSIS_SHA,
                 "题材池SHA-256": research.sealed.QUANTUM_CONTRACT["research_pool_sha256"],
                 "原收盘材料SHA-256": {item["identity"]: item["source_sha256"] for item in stocks}})


def render(st):
    quantum = os.environ.get(QUANTUM_CONFIG)
    if quantum is not None:
        selected = st.radio("价格研究批次", ["四股同组", "旧五股历史"], horizontal=True, key="frozen_price_batch")
        if selected == "四股同组":
            _render_quantum(st, quantum)
            return
    _render_legacy(st)
