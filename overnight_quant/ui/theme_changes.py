"""Historical label observation on the existing dashboard."""
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from hashlib import sha256
from html import escape
import os
import re
import sqlite3

from overnight_quant.data import theme_registry as registry
from overnight_quant.data import six_close_research as six, theme_update
from overnight_quant.data.market_calendar import CN_TZ
from overnight_quant.data.theme_changes import load_group, member
from overnight_quant.data.theme_strength import percent
from overnight_quant.data.theme_relative_strength import compare
from overnight_quant.data.theme_price_strength import frozen_intervals, original_pair, pool
from overnight_quant.ui import frozen_close_research as prices
from overnight_quant.ui import theme_discovery
from overnight_quant.ui import six_close_research as six_view
from overnight_quant.ui import theme_price_strength as price_view
from overnight_quant.ui import theme_relative_strength as relative
from overnight_quant.ui.ths_history_clues import MULTI_DAY_BATCHES, _configured_batches, render_sample

# Legacy environment catalogs have no series metadata. Keep their reviewed groups.
DECEMBER = {day: f"ths-date-{day.replace('-', '')}-01"
            for day in ("2026-12-07", "2026-12-08", "2026-12-09")}
DAIRY = {day: f"wp2b2-ths-{day.replace('-', '')}-01"
         for day in ("2026-12-10", "2026-12-11", "2026-12-14")}
GROUPS = (DAIRY, DECEMBER, MULTI_DAY_BATCHES)
MOVES = ("提及范围扩大", "提及范围收缩", "数量占比反向")


def configured():
    if registry.CONFIG in os.environ:
        return True
    try:
        batches = _configured_batches()
        return any(set(group.values()).intersection(batches) for group in GROUPS)
    except (TypeError, ValueError):
        return True  # Show a rejection, not a different successful study.


def _groups(batches):
    choices = {}
    for group in GROUPS:
        if not set(group.values()).intersection(batches):
            continue
        dates = list(group)
        for days in (dates, dates[:2], dates[1:]):
            name = f"{days[0]} 至 {days[-1]} · {len(days)} 份"
            choices[name] = {day: group[day] for day in days}
    return choices


def _names(people):
    return "、".join(f"{name} {code}" for _, code, name in sorted(people))


def _counts(theme):
    return " → ".join(str(len(group)) if group else "未见" for group in theme.members)


def _received(history):
    stamp = datetime.fromisoformat(history["response_completed_at"])
    return stamp.astimezone(CN_TZ) if stamp.tzinfo else None


def _freshness(histories, today):
    days = [date.fromisoformat(h["request_target_date"]) for h in histories]
    age = (today - days[-1]).days
    lag = f"距今 {age} 个自然日" if age >= 0 else "标记日晚于今天，请核对本机日期"
    received = _received(histories[-1])
    acquired = f"{received:%Y-%m-%d %H:%M:%S} 取得（北京）" if received else "取得时区不明"
    gaps = [(a + timedelta(days=1), b - timedelta(days=1))
            for a, b in zip(days, days[1:]) if (b - a).days > 1]
    missing = "、".join(f"{a:%m-%d}" if a == b else f"{a:%m-%d} 至 {b:%m-%d}" for a, b in gaps)
    return (f"末份标记 {days[-1]} · {lag}", acquired,
            f"{missing} 未纳入本窗口，不推定交易日连续。" if gaps else "")


def _samples(st, report):
    rows = []
    for history, total in zip(report.histories, report.totals):
        stamp = _received(history)
        received = stamp.strftime("%m/%d %H:%M:%S") if stamp else "时区不明"
        mark = "演练 · " if history.get("synthetic_test_only") else ""
        rows.append(f'<div><b>{mark}{history["request_target_date"]}</b>　{total} 个对象'
                    f'<small>{history["received_records"]} 条 · {received} 取得</small></div>')
    st.html('<div class="tc-samples">' + "".join(rows) + '</div>')
    origin = "含隔离演练材料，不代表真实更新" if any(
        h.get("synthetic_test_only") for h in report.histories) else "THS 历史样本"
    st.caption(f"{origin} · 北京时间，覆盖未知。样本变化不代表市场强弱。")


def _overview(st, report, days):
    stats = report.summary()
    n, fixed = stats["total"], stats["fixed"]
    moves = stats["movements"]
    metrics = [("至少两份出现", stats["repeated"], n)]
    if len(days) == 3:
        metrics.extend([("第三份再现", stats["all_dates"], fixed), ("同一成员贯穿", stats["common"], fixed),
                        ("相邻成员接力", stats["relay"], fixed)])
    else:
        metrics.append(("同一成员延续", stats["common"], fixed))
    metrics.extend((label, moves[label], fixed) for label in MOVES[:2])
    st.html('<div class="tc-summary">' + "".join(
        f'<div>{label}<strong>{v} <small>/ {base}</small></strong></div>'
        if base else f'<div>{label}<strong>无可比项</strong></div>' for label, v, base in metrics) + '</div>')
    st.caption(f"全部 {n} 个标签，前两份共有 {fixed} 个。扩大与收缩只看这些共有标签"
               f"（{days[-2]} → {days[-1]}）。")
    highlights = []
    for move in MOVES[:2]:
        labels = [t.label for t in report.fixed if t.last_movement == move]
        if labels:
            names = "、".join(labels[:5]) + (f" 等 {len(labels)} 个" if len(labels) > 5 else "")
            highlights.append(f'<div><b>{move[-2:]}</b>　{escape(names)}</div>')
    if highlights:
        st.html('<div class="tc-highlights">' + "".join(highlights) + '</div>')


def _filters(three):
    options = {
        "全部标签": lambda t: True,
        "提及范围扩大": lambda t: t.last_movement == MOVES[0],
        "提及范围收缩": lambda t: t.last_movement == MOVES[1],
        "同一成员贯穿" if three else "同一成员延续": lambda t: bool(t.common),
    }
    if three:
        options["相邻成员接力"] = lambda t: t.relay
    options.update({
        "成员更替": lambda t: bool(t.changes[-1] and t.changes[-1].turnover),
        "数量与占比冲突": lambda t: t.last_movement == MOVES[2],
        "本组首次出现": lambda t: t.first_seen > 0,
        "重复出现": lambda t: t.frequency > 1,
    })
    return options


def _order(theme):
    movement = theme.last_movement
    return (MOVES.index(movement) if movement in MOVES else len(MOVES), movement, theme.label)


def _picker(st, report, scope):
    options = _filters(len(report.histories) == 3)
    fixed = st.checkbox(f"仅看前两份共有的 {len(report.fixed)} 个标签", key=f"tc_fixed:{scope}")
    source = report.fixed if fixed else report.themes
    scope = f"{scope}:{fixed}"
    if fixed:
        options.pop("本组首次出现")
    kind = st.selectbox("观察范围", list(options), key=f"tc_filter:{scope}")
    query = st.text_input("搜索题材名称", key=f"tc_search:{scope}").strip().casefold()
    matches = [t for t in source if options[kind](t) and query in t.label.casefold()]
    if not matches:
        st.info("没有匹配的原文标签。")
        return None
    if kind == "全部标签":
        matches.sort(key=_order)
    token = sha256(repr((scope, kind, query)).encode()).hexdigest()
    size = 6
    start = 0
    if len(matches) > size:
        pages = (len(matches) + size - 1) // size
        page = st.number_input(f"{len(matches)} 个标签 · 页码（共 {pages} 页）", 1, pages, key=f"tc_page:{token}")
        start = (page - 1) * size
    visible = {t.label: t for t in matches[start:start + size]}

    def option(label):
        literal = re.sub(r"([\\`*_{}\[\]()<>$!~|])", r"\\\1", label)
        return f"**{literal}**　{_counts(visible[label])}"

    label = st.radio(f"题材 · 各份关联数（{len(matches)} / {len(source)}）", list(visible),
                     format_func=option, key=f"tc_pick:{token}:{start}")
    st.caption("范围变化与更替看末两份；首次出现不含组首。同类按原文字序，不按热度排序。")
    return visible[label]


def explanation(theme, days):
    parts = [f"{theme.frequency} 份出现，关联对象 {_counts(theme)}。"]
    if theme.first_seen:
        parts.append(f"本组首次观察到：{days[theme.first_seen]}。")
    if theme.common:
        parts.append(f"{_names(theme.common)} 贯穿本组。")
    elif theme.relay:
        parts.append("相邻成员接力，两段延续的对象不同，没有成员贯穿三份。")
    elif all(theme.members):
        parts.append("各相邻样本均无相同成员。" if not any(c.kept for c in theme.changes)
                     else "标签重复出现，但没有成员贯穿本组。")
    if theme.returning:
        parts.append(f"{_names(theme.returning)} 在中间一份未见后再次出现。")
    if not theme.changes[-1]:
        parts.append("末两份数据不足，未见不能解释为退出。")
    elif theme.last_movement == "数量占比反向":
        parts.append("末两份数量与占比方向相反，不判扩大或收缩。")
    else:
        parts.append(f"末两份{theme.last_movement}。")
    return "".join(parts)


def _detail(st, theme, report, days, *, without_prices=False, summarized=False):
    if not summarized:
        st.html(f'<h2 class="tc-label">{escape(theme.label)}</h2>')
        st.html(f'<div class="tc-fact">{escape(explanation(theme, days))}</div>')
    if without_prices and len(days) == 3:
        relative.structure(st, theme, [h["request_target_date"] for h in report.histories])
    rows = []
    for day, group, share, total in zip(days, theme.members, theme.shares, report.totals):
        value = f"{len(group)} / {total}" if group else "未见"
        ratio = percent(share) if share is not None else "不计算"
        rows.append(f"<tr><td>{day}</td><td>{value}</td><td>{ratio}</td></tr>")
    st.html('<table class="tc-table"><thead><tr><th>标记日</th><th>关联 / 样本</th><th>样本内占比</th></tr>'
            '</thead><tbody>' + "".join(rows) + '</tbody></table>')
    for i, change in enumerate(theme.changes):
        period = f"{days[i]} → {days[i+1]}"
        if not change:
            st.markdown(f"**{period} · 数据不足**")
            st.caption("至少一份未见，数量变化、留存和占比变化不计算。")
            continue
        st.markdown(f"**{period} · {change.movement}**")
        st.caption(f"关联 {change.count_delta:+d} 个　占比 {percent(change.share_delta, delta=True)}　"
                   f"留存 {len(change.kept)}/{len(theme.members[i])}（{percent(change.retention)}）")
        groups = [("延续", change.kept), ("相对前份新见", change.new), ("本次未见", change.missing)]
        if i == 1 and theme.returning:
            groups = [("延续", change.kept), ("本组首次见", change.new - theme.returning),
                      ("再次出现", theme.returning), ("本次未见", change.missing)]
        if change.turnover:
            st.caption("成员更替" if change.kept else "成员更替 · 两份无相同成员")
        for title, people in groups:
            if people:
                st.html(f'<div class="tc-line"><b>{title}</b>　{escape(_names(people))}</div>')
    st.caption("成员按来源市场原值、代码、名称精确匹配。未见不代表退出，重复提及不证明持续上涨。")
    with st.expander("关联对象与完整来源理由"):
        if summarized:
            st.html(f'<div class="tc-line">{escape(explanation(theme, days))}</div>')
        for history, rows in zip(report.histories, theme.records):
            st.caption(f"{history['request_target_date']} · {history['batch_id']} · 来源行号从 0 起")
            if not rows:
                st.write("本份未见")
            for row in rows:
                market, code, name = member(row)
                st.html(f'<div class="tc-line"><b>{escape(name)} {code}</b> · 市场原值 {market} · 行 {row["source_row"]}'
                        f'<br>{escape(row["reason_raw"])}</div>')


def _price_scope(study, theme, report):
    attributed = {(row["batch_id"], row["record_id"]) for item in study["securities"]
                  for row in item["attribution"]}
    selected = {(h["batch_id"], row["record_id"])
                for h, rows in zip(report.histories[:2], theme.records[:2]) for row in rows}
    if study["label"] != theme.label or selected != attributed:
        raise ValueError("price_attribution_scope_changed")
    count = len(study["securities"])
    total = len(frozenset.union(*theme.members))
    return (f"已有价格研究覆盖固定{count}股，非完整{total}股集合。" if total > count
            else f"已有价格研究覆盖固定{count}股，仅代表本次研究对象。")


def _study_label(dates, batches):
    expected = {**DECEMBER, **DAIRY}
    if any(expected.get(day) != batch for day, batch in zip(dates, batches, strict=True)):
        return None
    if dates == list(DAIRY) and os.environ.get("FROZEN_DAIRY_CAPTURE"):
        return "乳业"
    if dates[:2] == list(DECEMBER)[:2] and os.environ.get(prices.QUANTUM_CONFIG):
        return "量子科技"


@dataclass(frozen=True)
class _Study:
    label: str
    data: dict | None = None
    note: str = ""
    observations: dict | None = None
    segments: tuple = ()
    group: six.Group | None = None

    @property
    def headline(self):
        if self.group:
            return price_view.group_headline(self.group.interval)
        if not self.data:
            return "价格材料核验失败"
        return ("末段 · " if len(self.segments) > 1 else "") + price_view.headline(self.segments[-1])


def _study(report, dates):
    # Only this render shares the verified result between lists and detail.
    label = _study_label(dates, [h["batch_id"] for h in report.histories])
    theme = next((t for t in report.themes if t.label == label), None)
    if not theme:
        return None
    try:
        pair = pool(theme, dates) if len(dates) == 2 else None
        if dates == list(DAIRY):
            study = prices.research.load_dairy_study(os.environ["FROZEN_DAIRY_CAPTURE"], report, theme)
        else:
            study = prices.load_quantum(os.environ[prices.QUANTUM_CONFIG])
        note = _price_scope(study, theme, report)
        observations = compare(theme, study, dates) if len(dates) == 3 else None
        segments = (original_pair(pair, study),) if pair else frozen_intervals(theme, dates, observations)
        return _Study(label, study, note, observations, segments)
    except (OSError, ValueError, KeyError, TypeError, ArithmeticError, IndexError, AttributeError):
        return _Study(label)


def _studies(report, dates, series):
    if tuple(dates) != six.DAYS or series != six.SERIES or not os.environ.get(six.CONFIG):
        legacy = _study(report, dates)
        return {legacy.label: legacy} if legacy else {}
    try:
        groups = six.load(os.environ[six.CONFIG], report, series)
    except (OSError, ValueError, KeyError, TypeError, ArithmeticError, IndexError, AttributeError):
        # Both groups share one receipt. Never publish only the first valid group.
        return {label: _Study(label) for label in six.LABELS}
    return {label: _Study(label, group=group) for label, group in groups.items()}


def _prices(st, theme, report, scope, days, linked, *, summarized=False):
    dates = [h["request_target_date"] for h in report.histories]
    if not linked or theme.label != linked.label:
        if summarized:
            price_view.unavailable(st, theme, dates)
        _detail(st, theme, report, days, without_prices=True, summarized=summarized)
        st.caption("价格研究 · 暂无可比材料")
        return
    if linked.group:
        six_view.members(st, linked.group, theme, report, scope)
        with st.expander("题材提及范围与成员变化"):
            _detail(st, theme, report, days)
        return
    if not linked.data:
        st.info("独立价格材料未通过核对，已停止整组价格比较。以下仅展示来源归因。")
        _detail(st, theme, report, days, summarized=summarized)
        return
    study, note = linked.data, linked.note
    if summarized:
        price_view.summary(st, linked.segments, note)
    if linked.observations:
        relative.summary(st, theme, dates, linked.observations, "" if summarized else note)
        return study, linked.observations, linked.segments if summarized else ()
    if summarized:
        price_view.pair_table(st, linked.segments[0])
        price_view.contrast(st, linked.segments)
    _detail(st, theme, report, days, summarized=summarized)
    if not summarized:
        st.write(note)
    st.caption("价格统计不代表整个题材，归因也不代表公司确认。")
    if st.toggle("查看独立四股历史价格研究", key=f"tc_prices:{scope}"):
        prices.render_quantum_study(st, study)


_STYLE = """
<style>
.tc-samples,.tc-summary {display:grid;gap:8px;grid-template-columns:repeat(3,1fr);font-size:14px}
.tc-samples small,.tc-summary strong {display:block}
.tc-samples small,.tc-summary small {font-size:13px;opacity:.8;font-weight:400}
.tc-summary {grid-template-columns:repeat(auto-fit,minmax(112px,1fr));
    border-block:1px solid #89979855;padding:14px 0}
.tc-summary strong {font-size:23px;font-variant-numeric:tabular-nums}
.tc-fact,.tc-line,.tc-label,.tc-highlights {overflow-wrap:anywhere;white-space:pre-wrap}
.tc-highlights {line-height:1.75;font-size:15px}
.tc-highlights b {color:light-dark(#08786b,#5ed6bb)}
.tc-label {font-size:23px!important;margin:0!important;padding:0!important}
.tc-fact {border-left:3px solid #169282;background:#16928210;padding:10px 14px;line-height:1.65}
.tc-table {width:100%;font-variant-numeric:tabular-nums;font-size:15px}
.tc-table td,.tc-table th {text-align:right;padding:6px 4px;border:0;border-bottom:1px solid #89979844}
.tc-table :first-child:is(td,th) {text-align:left}
@media(max-width:640px){
  .tc-samples {grid-template-columns:1fr;gap:4px;font-size:13px}
  .tc-samples small {display:inline-block;margin-left:10px;font-size:12px}
  .tc-summary {grid-template-columns:repeat(3,1fr);font-size:12px}
  .tc-summary strong {font-size:18px}
  .tc-table {font-size:13px}
}
</style>
"""


def _latest_header(st):
    st.html("""<style>
    .st-key-tc_toolbar [data-testid="stHorizontalBlock"] {flex-wrap:nowrap;align-items:center;gap:6px}
    .stMainBlockContainer [data-testid="stVerticalBlock"]:has(.st-key-tc_toolbar) {gap:8px}
    .st-key-tc_toolbar [data-testid="stColumn"] {min-width:0!important}
    .st-key-tc_toolbar [data-testid="stColumn"]:last-child {flex:0 0 auto!important;width:auto!important}
    .tc-current {display:flex;align-items:baseline;gap:3px 16px;flex-wrap:wrap;
                 color:light-dark(#076957,#6ae0cb);font-size:14px;font-weight:600}
    .tc-current b {color:light-dark(#202f3b,#edf3f8);font-size:16px}
    .tc-current small {color:light-dark(#52616c,#c0cbd5);font-weight:400;font-size:13px}
    .st-key-tc_update [data-testid="stHorizontalBlock"] {gap:6px}
    .st-key-tc_update [data-testid="stButton"] button {width:100%}
    @media(max-width:640px){
      .tc-current {gap:2px 8px;font-size:12px}
      .tc-current b {width:100%;font-size:14px}
      .tc-current small {font-size:12px}
      .st-key-tc_update [data-testid="stHorizontalBlock"] {gap:1px}
    }
    </style>""")
    title, action = st.container(key="tc_toolbar").columns([3, 1])
    title.html('<h1 style="font-size:1.6rem;padding:0;margin:0">题材发现</h1>')
    return action.button("检查本地材料", icon=":material/refresh:",
                         help="仅核验本机已登记的封存样本，不联网。")


def _personal_action(st, updater, version, success, refresh):
    personal = updater.personal
    latest = version.samples[-1].day
    review = st.session_state.get("tc_review")
    error = st.session_state.pop("tc_update_error", None)
    if error:
        st.warning("更新失败 · 执行前核对未通过，原有历史仍可查看。本次不会自动重试。")
        with st.expander("更新维护详情"):
            st.text(error)
    now = datetime.now(CN_TZ)
    try:
        # Streamlit hides loopback peer addresses. Require the launcher's exact origin instead.
        host = f"127.0.0.1:{st.get_option('server.port')}"
        if (st.get_option("server.address") != "127.0.0.1" or st.context.headers.get("Host") != host
                or st.context.headers.get("Origin") != "http://" + host or st.context.is_embedded
                or not st.get_option("server.enableCORS") or not st.get_option("server.enableXsrfProtection")):
            raise ValueError("protected_loopback_required")
        dates = personal.choices(version, now)
        if review and (refresh or not personal.valid(review, version, now)):
            st.session_state.pop("tc_review", None)
            review = None
            st.caption("上次确认已失效，请重新核对。")
    except Exception as exc:
        st.session_state.pop("tc_review", None)
        st.warning("本机环境或日历核验未通过，更新已关闭。仍可查看历史。")
        with st.expander("更新维护详情"):
            st.text(type(exc).__name__)
        return

    auto = dates.automatic
    if updater.synthetic:
        st.info("隔离演练 · 新增日期与响应仅供测试，不代表真实交易日或市场数据。")
    if not review:
        with st.container(key="tc_update"):
            button, note = st.columns([2, 3], vertical_alignment="center")
            label = "更新题材数据" + (f" · {auto}" if auto and not dates.current else "")
            if button.button(label, icon=":material/cloud_download:", disabled=dates.current,
                             type="secondary" if dates.current else "primary", key="tc_open:" + version.anchor):
                st.session_state.tc_review = personal.review(version, now)
                st.rerun()
            if dates.current:
                message = "暂无新的已完成交易日，无需更新"
            elif auto:
                message = f"最近可更新 {auto} · 依据本地交易日历"
            else:
                coverage = (f"日历仅至 {dates.coverage}" if dates.coverage and dates.coverage < dates.today - timedelta(days=1)
                            else "日历依据不足")
                message = coverage + "，请自行核对已完成交易日"
            note.caption(f"最新登记 {latest}" + ("" if success else f" · {message}"))
        return

    with st.container(border=True):
        target = auto or st.date_input("选择已自行核对的交易日（不含今日）", value=None,
                                      min_value=dates.latest + timedelta(days=1),
                                      max_value=dates.today - timedelta(days=1),
                                      key="tc_day:" + review.nonce, format="YYYY-MM-DD")
        valid = dates.accepts(target)
        if valid:
            st.markdown(f"即将更新 **{target}** 的题材数据，仅请求一次，取得后保存在本机。")
            if (target - dates.latest).days > 1:
                st.caption(f"距最新登记间隔 {(target - dates.latest).days} 个自然日，不补采中间日期。")
        elif target:
            st.warning("日期不可用，请检查本地日历或已有登记。")
        basis = "日期依据本地交易日历。" if auto else "确认即表示本人已核对该日为已完成交易日。"
        st.caption(basis + "仅限本人内部研究，不公开传播。上游用途依据未知，个人确认不代表上游授权。"
                   "明文 HTTP 无 TLS 来源认证；如有禁止或需登录，请取消。失败不重试。")
        cancel, confirm = st.columns(2)
        if cancel.button("取消", key="tc_cancel:" + review.nonce):
            st.session_state.pop("tc_review")
            st.rerun()
        if confirm.button("确认更新", type="primary", disabled=not valid,
                          key=f"tc_confirm:{review.nonce}:{target}") and valid:
            st.session_state.pop("tc_review")
            with st.spinner("更新中 · 正在封存、核验并登记"):
                try:
                    result = personal.confirm(review, version, target)
                except Exception as exc:
                    st.session_state.tc_update_error = type(exc).__name__
                else:
                    st.session_state.tc_update_success = result.anchor
            st.rerun()


def _update_action(st, updater, version, success=False, refresh=False):
    if updater and updater.personal and not version.pending:
        return _personal_action(st, updater, version, success, refresh)
    st.session_state.pop("tc_review", None)
    error = st.session_state.pop("tc_update_error", None)
    diagnostic = error
    offer = theme_update.Offer("未配置单次许可，仅可查看本地历史。")
    if updater:
        try:
            offer = updater.offer(version)
            if offer.request and not updater.synthetic and st.get_option("server.address") != "127.0.0.1":
                offer = theme_update.Offer("仅限本机专用实例，来源更新已关闭。", offer.day)
        except Exception as exc:
            offer = theme_update.Offer("许可或执行环境未通过核对，来源更新已关闭。")
            diagnostic = type(exc).__name__
    enabled = offer.request is not None
    demo = updater and updater.synthetic
    label = ("演练 · " if demo else "") + "更新题材数据" + (" · " + offer.day if offer.day else "")
    token = sha256(repr((version.anchor if version else None, offer)).encode()).hexdigest()
    with st.container(key="tc_update"):
        button, note = st.columns([2, 3], vertical_alignment="center")
        launch = button.button(label, icon=":material/cloud_download:", disabled=not enabled,
                               type="primary" if enabled else "secondary", key="tc_launch:" + token)
        if not success:
            note.caption(("隔离演练，非真实数据更新。 " if demo else "") + offer.text)
    if error:
        reason = "已封存，离线复核或登记未完成" if offer.recover else "执行或回收结果未确认"
        st.warning(f"更新失败 · {reason}，不会自动重试。可回看已核验的历史。")
    if diagnostic:
        with st.expander("更新维护详情"):
            st.text(diagnostic)
    recover = offer.recover and st.button("离线复核并恢复登记", icon=":material/restore:", key="tc_restore:" + token)
    if (enabled and launch) or recover:
        st.info("材料待核验 · 正在离线恢复登记" if recover else "更新中 · 正在取得、封存并核验指定日期材料")
        try:
            result = updater.recover(version) if recover else updater.start(version, offer.request)
        except Exception as exc:
            st.session_state.tc_update_error = type(exc).__name__
        else:
            st.session_state.tc_update_success = result.anchor
        st.rerun()


def _registered(st, path, discovery):
    refresh = _latest_header(st) if discovery else False
    if not discovery:
        st.title("题材变化观察")
    previous = st.session_state.get("tc_registration", ())
    history_only = False
    updater = version = None
    success = st.session_state.pop("tc_update_success", None)
    try:
        updater = theme_update.configured(path)
        version = updater.store.current() if updater else None
        samples = version.samples if version else registry.read_registry(path)
        if not set(previous).issubset(samples):
            raise ValueError("registration_removed_or_replaced")
    except (OSError, ValueError, TypeError, KeyError, RecursionError, sqlite3.Error) as exc:
        st.error("本地登记清单未通过核对。请检查文件、日期、重复批次及原有登记。无法确认最新结果。")
        with st.expander("维护详情"):
            st.text(str(exc) if type(exc) is ValueError else type(exc).__name__)
        if refresh:
            st.session_state.pop("tc_review_only", None)
        if not previous and updater:
            try:
                previous = updater.store.baseline()
            except (ValueError, OSError, TypeError, KeyError, RecursionError):
                return
        if not previous or not st.toggle("仅回看上次登记的历史窗口", key="tc_review_only"):
            theme_discovery.clear_selection()
            return
        samples = previous
        history_only = True
    else:
        if discovery:
            _update_action(st, updater, version, bool(version and success == version.anchor), refresh)
        if version and version.pending:
            st.warning(f"{version.pending.day} 更新尚未确认，不作为最新结果展示。")
            if not st.toggle("回看已核验的历史窗口", key="tc_pending:" + version.anchor):
                theme_discovery.clear_selection()
                return
            history_only = True
    updated = bool(version and success == version.anchor and not history_only)
    refresh = refresh or updated

    changed = samples != previous
    # Keep the window selector stable while inspecting a rejected candidate.
    # This is UI state only; rollback checks always use tc_registration.
    if refresh or samples != st.session_state.get("tc_candidate"):
        # Clearing the server value alone leaves the previous option in the browser.
        st.session_state.tc_revision = st.session_state.get("tc_revision", 0) + 1
        theme_discovery.clear_selection()
    st.session_state.tc_candidate = samples
    choices = registry.windows(samples)
    latest = None if history_only else next(iter(choices))
    window_key = f"tc_recent_group:{st.session_state.tc_revision}:{history_only}"
    def display_window(key):
        span = key.rsplit(" · ", 1)[0] if updater and updater.personal else key
        return ("最近 · " if key == latest else "历史 · ") + span

    group = st.selectbox("观察窗口", list(choices), key=window_key, label_visibility="collapsed",
                         format_func=display_window,
                         on_change=theme_discovery.clear_selection)
    window = choices[group]
    try:
        load = updater.window if updater else registry.load_window
        report, histories = load(window)
        if changed and group == latest:
            # A first load or bulk append can include entries outside the latest window.
            for sample in samples:
                if sample not in previous and sample not in window:
                    load((sample,))
        if not history_only and (updater.store.current() != version if updater else registry.read_registry(path) != samples):
            raise ValueError("registration_changed_during_read")
    except (ValueError, OSError, TypeError, KeyError, IndexError, OverflowError, AttributeError, RecursionError,
            sqlite3.Error) as exc:
        theme_discovery.clear_selection()
        st.error(f"{window[-1].day} 截止的窗口或新增登记材料缺失、身份冲突或核验失败，已停止展示。"
                 "没有跳过样本，可在上方明确选择其他历史窗口。")
        with st.expander("维护详情"):
            st.text(type(exc).__name__)
            st.json([{"日期": x.day, "批次": x.batch, "外部锚点": x.anchor} for x in window])
        return
    if group == latest:
        st.session_state.tc_registration = samples
    if history_only:
        status = "仅历史回看 · 已重新核验原件"
    elif updated:
        status = "更新成功 · 已核验并登记"
    elif group != latest:
        status = "历史窗口 · 新登记尚未确认" if changed else f"历史窗口 · 最新登记 {samples[-1].day}"
    elif changed and previous:
        status = "已更新 · 本地核验通过"
    else:
        status = "已检查 · 无新增材料" if refresh else "最新登记 · 核验通过"
    label, acquired, gap = _freshness(histories, datetime.now(CN_TZ).date())
    st.html(f'<div class="tc-current"><b>{label}</b><small>{acquired}</small>{status}</div>')
    if gap:
        st.caption(gap)
    if report is None:
        st.info("本窗口仅有一份历史样本，缺少比较依据。来源覆盖未知，不判断变化。")
        if discovery:
            theme_discovery.single_sample(st, histories[0])
        render_sample(st, histories[0], st.empty())
        return
    _render_report(st, report, discovery, prefix=window_key + ":", series=window[0].series)


def render(st, *, discovery=False):
    if registry.CONFIG in os.environ:
        return _registered(st, os.environ[registry.CONFIG], discovery)
    title = '题材发现 <small style="font-size:14px;font-weight:400">历史题材变化观察</small>' if discovery else "题材变化观察"
    st.html(f'<h1 style="font-size:1.7rem;padding:0;margin:0">{title}</h1>')
    try:
        batches = _configured_batches()
        groups = _groups(batches)
        group = st.selectbox("历史样本组", list(groups), key="tc_group", label_visibility="collapsed",
                             on_change=theme_discovery.clear_selection)
        selection = groups[group]
        report = load_group(selection, batches)
        current = _configured_batches()
        if any(current.get(key) != batches[key] for key in selection.values()):
            raise ValueError("catalog_changed")
    except (ValueError, OSError, TypeError, KeyError, IndexError, OverflowError):
        st.error("所选样本缺失或核验未通过，已停止整组比较。未替换日期或沿用旧结果。")
        return
    _render_report(st, report, discovery)


def _render_report(st, report, discovery, prefix="", series=None):
    dates = [h["request_target_date"] for h in report.histories]
    days = [d[5:] for d in dates]
    scope = prefix + ":".join(h["index_sha256"] for h in report.histories)
    st.html(_STYLE)
    _samples(st, report)
    linked = _studies(report, dates, series)
    if discovery:
        theme = theme_discovery.pick(st, report, scope, linked)
        right = st
    else:
        _overview(st, report, days)
        left, right = st.columns([2, 3], gap="large")
        with left:
            theme = _picker(st, report, scope)
    if theme:
        comparison = _prices(right, theme, report, scope, days, linked.get(theme.label), summarized=discovery)
        if comparison:
            relative.render(st, theme, report, scope, *comparison)
            with st.expander("题材提及范围与成员变化"):
                _detail(st, theme, report, days)
    with st.expander("统计口径与核验详情"):
        if discovery:
            st.caption("扩张延续：占比增量、末份广度、留存率、末段共同人数依次降序。"
                       "广度：末份人数、末段有无延续、出现份数依次降序。新见：末份人数降序。"
                       "后两榜至少两人。最终按原文字序，按未舍入值判断并列。"
                       "贯穿比例以各份成员并集为分母，新增比例以末份成员为分母。")
        st.caption("同一份同一标签按来源组合去重，保留完整原文。相对前份新见包括再次出现。"
                   "登记次序不代表连续交易日。数量和占比严格同向才判扩大或收缩。未见不补零。"
                   "用途依据 UNKNOWN，明文 HTTP，行内日期不证明当时已知。")
        st.json([{field: h[field] for field in ("batch_id", "index_sha256", "request_target_date",
                  "row_dates_raw", "source_top_level_time_raw", "response_completed_at")}
                 for h in report.histories])
