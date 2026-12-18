"""Historical source content, with no security action or passive network path."""
import os
import json
from datetime import date
from pathlib import Path
import re

from overnight_quant.data.ths_history_clues import load_history

MULTI_DAY_BATCHES = {
    "2026-11-25": "ths-date-20261125-01",
    "2026-11-26": "ths-date-20261126-01",
    "2026-11-27": "ths-date-20261127-01",
}


def _configured_batches():
    raw = os.environ.get("THS_HISTORY_BATCHES", "")
    if not raw:
        return {}
    if len(raw.encode("utf-8", "strict")) > 65536:
        raise ValueError("batch_configuration_too_large")
    items = json.loads(raw)
    if not isinstance(items, list) or not 1 <= len(items) <= 16:
        raise ValueError("batch_configuration_invalid")
    entries = {}
    for item in items:
        if (not isinstance(item, dict) or set(item) != {"batch_id", "index_path", "index_sha256"}
                or any(not isinstance(value, str) for value in item.values())
                or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", item["batch_id"])
                or item["batch_id"] in entries or not Path(item["index_path"]).is_absolute()
                or Path(item["index_path"]).as_posix().startswith("//")
                or not re.fullmatch(r"[a-f0-9]{64}", item["index_sha256"])):
            raise ValueError("batch_configuration_invalid_or_duplicate")
        entries[item["batch_id"]] = (item["index_path"], item["index_sha256"])
    return entries


def _history_title(history):
    values = history["row_dates_raw"]
    if len(values) > 1:
        return "日期不一致的历史题材线索"
    try:
        value = date.fromisoformat(values[0])
        if value.isoformat() != values[0]:
            raise ValueError("noncanonical_date")
    except (ValueError, TypeError, IndexError):
        return "日期未确认的历史题材线索"
    return f"{value.month}月{value.day}日标记的历史题材线索"


def _render_multi_day(st, batches):
    st.title("多日题材线索")
    histories = {}
    try:
        for day, batch_id in MULTI_DAY_BATCHES.items():
            history = load_history(*batches[batch_id])
            if (history["batch_id"] != batch_id or history["request_target_date"] != day
                    or history["row_dates_raw"] != [day] or not history["received_records"]):
                raise ValueError("multi_day_batch_identity_or_date_invalid")
            histories[day] = history
        current = _configured_batches()
        if any(current.get(batch_id) != batches[batch_id] for batch_id in MULTI_DAY_BATCHES.values()):
            raise ValueError("multi_day_batch_configuration_changed")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        st.error(f"多日线索拒绝读取：{type(exc).__name__}: {exc}")
        return

    st.caption("历史返回，样本规模不一致、覆盖未知。三份出现不等于连续交易日持续走强；未出现不代表退出或退潮。")
    st.write("样本行数：" + "｜".join(f"{day}：{h['received_records']}条" for day, h in histories.items()))
    matches = {}
    for day, history in histories.items():
        for record in history["records"]:
            for label in record["tags"]:
                matches.setdefault(label, {}).setdefault(day, []).append(record)
    groups = {n: sorted(label for label, days in matches.items() if len(days) == n) for n in (3, 2)}
    scope = st.radio("出现范围", (3, 2), format_func=lambda n: f"{'三份均出现' if n == 3 else '仅两份出现'}（{len(groups[n])}）",
                     horizontal=True, key="ths_multi_day_scope")
    st.caption("仅匹配拆分后的精确原文标签，每批内完整记录去重；按文字排序，不合并近义词，不是热度排名。")
    if groups[scope]:
        selected = st.selectbox("查看题材的来源记录", groups[scope], key=f"ths_multi_day_label_{scope}")
        if selected is not None:
            for day, history in histories.items():
                rows = matches[selected].get(day)
                st.subheader(f"{day} · {len(rows)}条关联记录" if rows else f"{day} · 本样本未出现")
                st.caption(f"实际取得：{history['response_completed_at']}｜批次：{history['batch_id']}")
                for record in rows or ():
                    st.text(f"{record['code_raw']} {record['name_raw']}｜市场原值：{record['market_raw']}｜来源行号：{record['source_row']}")
                    st.text(record["reason_raw"])
    else:
        st.info("本范围没有符合的精确标签。")
    st.caption("来源行号从0起。代码、名称和市场仅为来源原值，规范身份未确认，不提供证券操作。")
    with st.expander("多日样本与维护详情"):
        st.caption("用途依据 UNKNOWN；明文 HTTP 非 TLS 认证原件。行内日期不证明事件时间或当时可见。")
        st.json([{"batch_id": h["batch_id"], "target_date": h["request_target_date"],
                  "row_dates": h["row_dates_raw"], "source_top_level_time_raw": h["source_top_level_time_raw"],
                  "response_completed_at": h["response_completed_at"], "index_sha256": h["index_sha256"]}
                 for h in histories.values()])


def render(st):
    try:
        batches = _configured_batches()
    except (UnicodeError, ValueError, TypeError) as exc:
        st.error(f"历史批次配置拒绝：{type(exc).__name__}: {exc}")
        return
    if all(batch_id in batches for batch_id in MULTI_DAY_BATCHES.values()):
        view = st.radio("归因线索视图", ("多日题材线索", "单批历史线索"), horizontal=True, key="ths_history_view")
        if view == "多日题材线索":
            _render_multi_day(st, batches)
            return

    heading = st.empty()
    heading.title("历史题材归因线索")
    selected = None
    choice = None
    if batches:
        selected = st.selectbox("历史归因批次", list(batches), index=None, placeholder="明确选择一个历史批次",
                                key="ths_history_batch")
        choice = batches.get(selected)
    with st.expander("线索材料与维护详情"):
        if batches:
            path, anchor = choice or ("", "")
            st.caption("仅列出显式配置的独立批次；不扫描目录、不按文件时间选择最新、不拼接材料。")
            if choice:
                st.json({"batch_id": selected, "index_path": path, "index_sha256": anchor})
        else:
            path = st.text_input("已封存线索索引", value=os.environ.get("THS_HISTORY_INDEX", ""), key="ths_history_index")
            anchor = st.text_input("索引外部SHA-256", value=os.environ.get("THS_HISTORY_INDEX_SHA256", ""), key="ths_history_sha")
        st.caption("只读本地已核验材料；索引来自收样时的外部锚点，不以当前自算哈希代替来源证明。")
    if not path and not anchor:
        st.info("尚未选择封存的历史归因线索；在维护详情配置已有索引。不会联网补齐。")
        return
    try:
        history = load_history(path, anchor)
        if selected is not None and (history["batch_id"] != selected or _configured_batches().get(selected) != choice):
            raise ValueError("selected_batch_identity_or_configuration_changed")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        st.error(f"历史线索拒绝读取：{type(exc).__name__}: {exc}")
        return

    render_sample(st, history, heading)


def render_sample(st, history, heading):
    # A different verified batch must remount its controls in the browser.
    batch_scope = f"{history['batch_id']}:{history['index_sha256']}"
    heading.title(_history_title(history))
    st.caption(f"所选独立批次：{history['batch_id']}；不会混入其他日期或批次。")
    st.caption("不同日期仅是不同捕获样本；覆盖未知，未出现不证明题材消失，也不据此判断升温、退潮或持续性。")
    st.subheader("题材标签与来源记录")
    st.write(f"来源行内日期：{'、'.join(history['row_dates_raw'])}｜实际采集：{history['response_completed_at']}")
    st.write(f"{history['received_records']}条样本｜去重后{history['unique_records']}条｜总覆盖未知")
    st.caption("仅展示来源提到的题材和股票，不是当前热点、市场排名或推荐。身份未核对不提供证券操作。")
    st.caption("原文中的‘龙头’等措辞仅为来源引用，不是系统确认。")
    tags = history["tags"]
    st.write(f"样本提及统计：{len(tags)}个不同原文标签｜{sum(item['mention_records'] for item in tags)}次标签—记录关联")
    st.dataframe([{"题材原文标签": item["label"], "本样本提及记录数": item["mention_records"]} for item in tags],
                 hide_index=True, use_container_width=True)
    st.caption("完整原始记录完全一致才去重；每条记录对同一标签只计一次。不同标签可能对应同一记录，"
               "计数不能相加当作股票总数；不合并近义词，不按涨幅或成交额排序。")
    labels = [item["label"] for item in tags]
    chosen = st.selectbox("查看题材关联记录", ["全部标签", *labels], key=f"ths_history_tag:{batch_scope}")
    search = st.text_input("搜索代码、名称或归因原文", key=f"ths_history_search:{batch_scope}").strip().casefold()
    records = [item for item in history["records"] if (chosen == "全部标签" or chosen in item["tags"])
               and (not search or search in " ".join(str(item.get(key) or "") for key in
                    ("code_raw", "name_raw", "reason_raw")).casefold())]
    if not records:
        st.info("本次筛选没有关联记录；不是市场没有相关题材。")
        return
    st.dataframe([{"来源代码": item["code_raw"], "来源名称": item["name_raw"], "行内日期原值": item["row_date_raw"],
                   "身份核对": "未核对（UNKNOWN）" if item["identity_check"]["status"] == "UNKNOWN" else item["identity_check"]["status"],
                   "完整归因原文": item["reason_raw"]} for item in records], hide_index=True, use_container_width=True)
    selected = st.selectbox("查看完整原文与日期依据", [item["record_id"] for item in records],
                            format_func=lambda value: next(f"{item['code_raw']} · {item['name_raw']}" for item in records
                                                           if item["record_id"] == value), key=f"ths_history_record:{batch_scope}")
    record = next(item for item in records if item["record_id"] == selected)
    st.text(record["reason_raw"] if isinstance(record["reason_raw"], str) else "归因原值不是文本")
    st.write(f"来源代码 {record['code_raw']}｜来源名称 {record['name_raw']}｜market原值 {record['market_raw']}")
    st.write(f"身份核对：{record['identity_check']['status']}；规范市场/代码："
             f"{record['identity_check']['canonical_identity'] or 'UNKNOWN'}")
    st.caption("来源market枚举含义未证明；本机目录缓存未有可信锚点，不作为身份确认依据。")
    st.write(f"请求目标日期：{history['request_target_date']}｜行内date：{record['row_date_raw']}")
    st.write(f"顶层日期原值：{history['source_top_level_time_raw']}｜采集时间：{history['response_completed_at']}")
    st.caption("顶层日期不作为事件发生日；本版本是之后采集的历史返回，不证明目标日当时已经可见。"
               "来源时间、覆盖、单位及归因真实性仍有未知；风险和可交易性未评估。")
    with st.expander("标签拆分与证据详情"):
        st.json({"batch_id": history["batch_id"], "record_id": record["record_id"], "source_row": record["source_row"],
                 "tag_trace": record["tag_trace"], "source_use_basis": "UNKNOWN",
                 "transport": "明文HTTP，非TLS认证原件", "index_sha256": history["index_sha256"]})
