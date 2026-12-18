"""Synthetic unit inputs stay in tmp_path; real sample regression is separately indexed."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

import pytest

from overnight_quant.data import ths_history_clues as clues
from overnight_quant.tests.fixtures.apptest_network_guard import AppTestNetworkGuard


def row(code="000001", reason="题材甲+题材乙", **extra):
    return {"code": code, "name": "测试证券", "market": 99, "date": "2026-10-30", "reason": reason, **extra}


def sample(rows):
    return {"received_rows": len(rows), "source_time_raw": {"date": "2026-11-25"},
            "clues": [{"row": i, "source_values": values} for i, values in enumerate(rows)]}


def explain(rows, catalog=None):
    return clues.explain_sample(sample(rows), {"target_date": "2026-10-30", "started_at": "2026-11-25T09:53:58+08:00"},
                                {"response_completed_at": "2026-11-25T09:53:59+08:00"}, trusted_catalog=catalog)


@pytest.mark.parametrize("text,labels,mode", [
    ("题材甲+题材乙+“羊”字辈", ["题材甲", "题材乙", "“羊”字辈"], "ASCII_PLUS_DELIMITED"),
    (" 题材甲 + 题材乙 ", ["题材甲", "题材乙"], "ASCII_PLUS_DELIMITED"),
    ("C+++人工智能", ["C+++人工智能"], "WHOLE_TEXT"),
    ("题材甲+(题材乙+题材丙)", ["题材甲+(题材乙+题材丙)"], "WHOLE_TEXT"),
    ("题材甲+“题材乙+题材丙”", ["题材甲+“题材乙+题材丙”"], "WHOLE_TEXT"),
    ("题材甲/题材乙、题材丙", ["题材甲/题材乙、题材丙"], "WHOLE_TEXT"),
    ("甲+", ["甲+"], "WHOLE_TEXT"), ("甲+（乙", ["甲+（乙"], "WHOLE_TEXT"),
    (None, [], "NO_READABLE_TEXT"), ("", [], "NO_READABLE_TEXT"),
])
def test_split_is_conservative_and_offsets_preserve_original(text, labels, mode):
    split = clues.split_reason(text)
    assert split["mode"] == mode
    assert [part["label"] for part in split["segments"]] == labels
    assert all(text[part["start"]:part["end"]] == part["label"] for part in split["segments"])


def test_exact_record_duplicates_and_repeated_tags_not_double_counted():
    a = row(reason="三季报增长+三季报增长+PCB")
    b = row(reason="三季报大增+PCB")
    history = explain([a, deepcopy(a), b])
    assert history["received_records"] == 3 and history["unique_records"] == 2
    assert history["duplicate_records"] == 1
    assert {x["label"]: x["mention_records"] for x in history["tags"]} == {"PCB": 2, "三季报增长": 1, "三季报大增": 1}
    assert history["records"][0]["reason_raw"] == a["reason"]
    assert len(history["records"][0]["tag_trace"]["segments"]) == 3


def test_identity_only_from_explicit_trusted_directory_and_exact_name():
    catalog = {"000001": {"code": "000001", "name": "测试证券", "market": "sz", "updated_at": "2026-07-24"}}
    matched = explain([row()], catalog)["records"][0]["identity_check"]
    assert matched["canonical_identity"] == "SZ:000001"
    assert matched["source_market_semantics"] == matched["historical_name_as_of_row_date"] == "UNKNOWN"
    assert explain([row()])["records"][0]["identity_check"]["canonical_identity"] is None
    assert explain([row(name="其他名称")], catalog)["records"][0]["identity_check"]["status"] == "CATALOG_NAME_OR_CODE_MISMATCH"
    assert explain([row(code="not-code")], catalog)["records"][0]["identity_check"]["canonical_identity"] is None


def test_dates_and_unknowns_remain_independent():
    history = explain([row()])
    assert history["request_target_date"] == "2026-10-30"
    assert history["row_dates_raw"] == ["2026-10-30"]
    assert history["source_top_level_time_raw"] == {"date": "2026-11-25"}
    assert history["response_completed_at"] == "2026-11-25T09:53:59+08:00"
    assert history["coverage"] == history["source_time_semantics"] == history["source_use_basis"] == "UNKNOWN"
    assert history["risk_assessment"] == "NOT_ASSESSED"
    assert not history["hotspot_ranking"] and not history["core_stock_candidates"]
    assert history["data_ready"] is history["hard_gate_authorized"] is False


@pytest.fixture
def pack(tmp_path, monkeypatch):
    output = tmp_path / "synthetic-unit-pack"
    output.mkdir()
    documents = {"request.json": {"target_date": "2026-10-30", "started_at": "2026-11-25T09:53:58+08:00"},
                 "response.json": {"response_completed_at": "2026-11-25T09:53:59+08:00"},
                 "intent.json": {"batch_id": "test-only-pack"}, "completion.json": {"unit_test_only": True}}
    files = []
    for name, value in documents.items():
        path = output / name
        raw = json.dumps(value).encode()
        path.write_bytes(raw)
        files.append({"file": name, "path": str(path), "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()})
    returned = tmp_path / "returned.json"
    returned.write_bytes(b'{"unit_test_only":true}')
    index = tmp_path / "sample-file-anchors.json"
    index.write_text(json.dumps({"output": str(output), "files": files,
        "completion_sha256": next(x["sha256"] for x in files if x["file"] == "completion.json"),
        "returned_result": str(returned), "returned_sha256": hashlib.sha256(returned.read_bytes()).hexdigest()}), encoding="utf-8")
    verified = {"evidence_integrity_verified": True, "capture_execution_result": "PASSED", "execution_time_verified": True,
                "synthetic_test_only": False, "sample": sample([row(), row("600000", "题材丙")])}
    # Isolated reader unit seam only, not a real-source or real-verifier acceptance claim.
    monkeypatch.setattr(clues, "verify", lambda *args: deepcopy(verified))
    return index, hashlib.sha256(index.read_bytes()).hexdigest(), output, returned, verified


@pytest.mark.parametrize("target", ["index", "request.json", "response.json", "completion.json", "intent.json", "returned"])
def test_anchor_tampering_rejected_each_read(pack, target):
    index, sha, output, returned, _ = pack
    assert clues.load_history(index, sha)["unique_records"] == 2
    path = index if target == "index" else returned if target == "returned" else output / target
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError, match="anchor_changed"):
        clues.load_history(index, sha)


@pytest.mark.parametrize("key,value", [("capture_execution_result", "FAILED"), ("evidence_integrity_verified", False),
                                     ("execution_time_verified", False), ("synthetic_test_only", True)])
def test_reader_does_not_upgrade_failure_or_synthetic(pack, key, value):
    index, sha, _, _, verified = pack
    verified[key] = value
    with pytest.raises(ValueError, match="real_confirmed"):
        clues.load_history(index, sha)


def test_file_change_during_verification_rejected(pack, monkeypatch):
    index, sha, output, _, verified = pack
    def change(*args):
        path = output / "response.json"
        path.write_bytes(path.read_bytes() + b" ")
        return deepcopy(verified)
    monkeypatch.setattr(clues, "verify", change)
    with pytest.raises(ValueError, match="anchor_changed"):
        clues.load_history(index, sha)


def test_dashboard_tags_search_full_reason_and_invalidated_anchor(pack, monkeypatch, tmp_path):
    from streamlit.testing.v1 import AppTest
    from overnight_quant.ui import dashboard, offline_observation
    index, sha, output, _, _ = pack
    monkeypatch.setenv("THS_HISTORY_INDEX", str(index))
    monkeypatch.setenv("THS_HISTORY_INDEX_SHA256", sha)
    monkeypatch.delenv("THS_HISTORY_BATCHES", raising=False)
    monkeypatch.delenv("CONCEPT_BATCH_VERIFIED_INDEXES", raising=False)
    monkeypatch.setattr(offline_observation, "DEFAULT_STORE", tmp_path / "user-store")
    guard = AppTestNetworkGuard(monkeypatch)
    monkeypatch.setattr(dashboard, "load_dashboard_state", lambda *a: pytest.fail("legacy state"))
    monkeypatch.setattr(dashboard, "run_dashboard_action", lambda *a: pytest.fail("legacy action"))
    app = AppTest.from_file(str(Path(dashboard.__file__)), default_timeout=15).run()
    assert not app.exception
    assert app.title[0].value == "10月30日标记的历史题材线索"
    assert any("2条样本" in x.value for x in app.markdown)
    assert any("题材甲+题材乙" == x.value for x in app.text)
    next(x for x in app.selectbox if x.label == "查看题材关联记录").select("题材丙").run()
    assert not app.exception and app.dataframe[1].value["来源代码"].tolist() == ["600000"]
    next(x for x in app.text_input if x.label == "搜索代码、名称或归因原文").set_value("不存在").run()
    assert any("本次筛选没有" in x.value for x in app.info)
    assert not app.button and not (tmp_path / "user-store").exists()
    (output / "intent.json").write_bytes(b"{}")
    app.run()
    assert any("拒绝读取" in x.value for x in app.error)
    assert not app.dataframe and not any(guard.business_attempts.values())


@pytest.mark.parametrize("dates,title", [
    (["2026-11-25"], "11月25日标记的历史题材线索"),
    (["2026-10-30"], "10月30日标记的历史题材线索"),
    (["2026-11-25", "2026-10-30"], "日期不一致的历史题材线索"),
    ([], "日期未确认的历史题材线索"),
    (["20261125"], "日期未确认的历史题材线索"),
])
def test_title_uses_only_exact_row_date_label(dates, title):
    from overnight_quant.ui.ths_history_clues import _history_title
    assert _history_title({"row_dates_raw": dates}) == title


@pytest.mark.parametrize("value", ["not-json", "[]", "{}", '[{"batch_id":"x"}]',
    json.dumps([{"batch_id": "test-unc", "index_path": "//server/share/index.json", "index_sha256": "a" * 64}])])
def test_invalid_catalog_does_not_fall_back_to_other_material(monkeypatch, value):
    from overnight_quant.ui.ths_history_clues import _configured_batches
    monkeypatch.setenv("THS_HISTORY_BATCHES", value)
    with pytest.raises(ValueError):
        _configured_batches()


def test_batch_selection_scopes_widgets_and_rejects_mismatched_identity(monkeypatch, tmp_path):
    from streamlit.testing.v1 import AppTest
    from overnight_quant.ui import dashboard, offline_observation, ths_history_clues as ui
    histories, config = {}, []
    for letter, day, rows in [
        ("a", "2026-11-25", [row(), row("002122", "仅甲题材")]),
        ("b", "2026-11-26", [row("600000", "仅乙题材"), row("002122", "乙批另一条")]),
        ("c", "2026-11-27", [row("600519", "仅丙题材")]),
    ]:
        sha, batch_id = letter * 64, f"test-{letter}"
        history = explain([dict(item, date=day) for item in rows])
        history.update(batch_id=batch_id, request_target_date=day, index_sha256=sha)
        histories[sha] = history
        config.append({"batch_id": batch_id, "index_path": str(tmp_path / f"{letter}.json"), "index_sha256": sha})
    monkeypatch.setenv("THS_HISTORY_BATCHES", json.dumps(config))
    monkeypatch.delenv("CONCEPT_BATCH_VERIFIED_INDEXES", raising=False)
    monkeypatch.setattr(offline_observation, "DEFAULT_STORE", tmp_path / "user-store")
    monkeypatch.setattr(ui, "load_history", lambda path, sha: deepcopy(histories[sha]))
    guard = AppTestNetworkGuard(monkeypatch)
    app = AppTest.from_file(str(Path(dashboard.__file__)), default_timeout=15).run()
    assert not app.exception and not app.dataframe

    def selectbox(label):
        return next(x for x in app.selectbox if x.label == label)

    def search_box():
        return next(x for x in app.text_input if x.label == "搜索代码、名称或归因原文")

    def open_batch(letter, day, codes, tag_count):
        selectbox("历史归因批次").select(f"test-{letter}").run()
        assert not app.exception and app.title[0].value == f"11月{day}日标记的历史题材线索"
        assert any(f"{tag_count}个不同原文标签｜{tag_count}次标签—记录关联" in x.value for x in app.markdown)
        assert any(f"请求目标日期：2026-11-{day}｜行内date：2026-11-{day}" in x.value for x in app.markdown)
        assert any("顶层日期原值" in x.value and "采集时间" in x.value for x in app.markdown)
        assert search_box().value == "" and selectbox("查看题材关联记录").value == "全部标签"
        assert app.dataframe[1].value["来源代码"].tolist() == codes

    open_batch("a", 25, ["000001", "002122"], 3)
    # Reused IDs let the browser keep old values even when AppTest sees the callback clear them.
    first_search_id = search_box().id
    selectbox("查看题材关联记录").select("仅甲题材").run()
    search_box().set_value("002122").run()
    app.run()
    assert search_box().id == first_search_id and search_box().value == "002122"
    assert app.dataframe[1].value["来源代码"].tolist() == ["002122"]
    first_record_id = selectbox("查看完整原文与日期依据").value

    open_batch("b", 26, ["600000", "002122"], 2)
    assert search_box().id != first_search_id
    assert "仅甲题材" not in selectbox("查看题材关联记录").options
    assert selectbox("查看完整原文与日期依据").value != first_record_id
    second_search_id = search_box().id
    search_box().set_value("002122").run()
    open_batch("c", 27, ["600519"], 1)
    assert search_box().id != second_search_id

    open_batch("b", 26, ["600000", "002122"], 2)  # No search on C.
    search_box().set_value("不存在").run()
    assert any("本次筛选没有" in x.value for x in app.info) and len(app.dataframe) == 1
    open_batch("c", 27, ["600519"], 1)
    histories["c" * 64]["batch_id"] = "different"
    app.run()
    assert not app.dataframe and any("selected_batch_identity" in x.value for x in app.error)
    assert not (tmp_path / "user-store").exists() and not any(guard.business_attempts.values())


def test_duplicate_batch_ids_rejected(monkeypatch, tmp_path):
    from overnight_quant.ui.ths_history_clues import _configured_batches
    entry = {"batch_id": "test-duplicate", "index_path": str(tmp_path / "index.json"), "index_sha256": "a" * 64}
    monkeypatch.setenv("THS_HISTORY_BATCHES", json.dumps([entry, entry]))
    with pytest.raises(ValueError, match="duplicate"):
        _configured_batches()


def test_multi_day_dashboard_exact_groups_trace_and_changed_anchor(monkeypatch, tmp_path):
    from streamlit.testing.v1 import AppTest
    from overnight_quant.ui import dashboard, offline_observation
    from overnight_quant.ui.ths_history_clues import MULTI_DAY_BATCHES

    entries, verified_samples = [], {}
    for day, batch_id in {**MULTI_DAY_BATCHES, "2026-10-30": "old"}.items():
        dst = tmp_path / batch_id
        dst.mkdir()
        day_row = row(code=f"0000{day[-2:]}", date=day, reason="共同+共同+仅两份+特有" if day.endswith("25") else
                      "共同+仅两份" if day.endswith("26") else "共同+仅两份变体" if day.endswith("27") else "旧批题材")
        rows = [day_row, deepcopy(day_row)] if day.endswith("25") else [day_row]
        verified_samples[batch_id] = sample(rows)
        files = []
        for name, value in {
            "request.json": {"target_date": day, "started_at": "2026-12-02T12:10:00+08:00"},
            "response.json": {"response_completed_at": f"2026-12-02T12:10:{day[-2:]}+08:00"},
            "completion.json": {"fixture": batch_id}, "intent.json": {"batch_id": batch_id},
        }.items():
            path = dst / name
            raw = json.dumps(value).encode()
            path.write_bytes(raw)
            files.append({"file": name, "path": str(path), "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()})
        returned = dst / "returned.json"
        returned.write_bytes(b"{}")
        index = dst / "index.json"
        index.write_text(json.dumps({"output": str(dst), "files": files, "completion_sha256": files[2]["sha256"],
                                     "returned_result": str(returned), "returned_sha256": hashlib.sha256(b"{}").hexdigest()}),
                         encoding="utf-8")
        entries.append({"batch_id": batch_id, "index_path": str(index), "index_sha256": hashlib.sha256(index.read_bytes()).hexdigest()})

    # Real per-file anchors and UI reader, with only the capture verifier stubbed for fixtures.
    monkeypatch.setattr(clues, "verify", lambda directory, *args: {
        "evidence_integrity_verified": True, "capture_execution_result": "PASSED", "execution_time_verified": True,
        "synthetic_test_only": False, "sample": deepcopy(verified_samples[directory.name]),
    })
    monkeypatch.setenv("THS_HISTORY_BATCHES", json.dumps(entries))
    monkeypatch.delenv("CONCEPT_BATCH_VERIFIED_INDEXES", raising=False)
    monkeypatch.setattr(offline_observation, "DEFAULT_STORE", tmp_path / "user-store")
    guard = AppTestNetworkGuard(monkeypatch)
    app = AppTest.from_file(str(Path(dashboard.__file__)), default_timeout=15).run()
    view = next(x for x in app.radio if x.label == "历史研究")
    assert view.value == "题材发现"
    view.set_value("归因浏览").run()
    assert not app.exception and app.title[0].value == "多日题材线索"
    assert any("规模不一致、覆盖未知" in c.value for c in app.caption)
    assert next(x for x in app.selectbox if x.label == "查看题材的来源记录").options == ["共同"]
    assert sum("2026-11-" in s.value and "1条关联记录" in s.value for s in app.subheader) == 3
    assert any("000025 测试证券｜市场原值：99｜来源行号：0" == t.value for t in app.text)
    assert any(t.value == "共同+共同+仅两份+特有" for t in app.text)
    assert any("12:10:25" in c.value and MULTI_DAY_BATCHES["2026-11-25"] in c.value for c in app.caption)
    next(x for x in app.radio if x.label == "出现范围").set_value(2).run()
    assert not app.exception and next(x for x in app.selectbox if x.label == "查看题材的来源记录").options == ["仅两份"]
    assert any(s.value == "2026-11-27 · 本样本未出现" for s in app.subheader)
    assert all("000027" not in t.value and "旧批题材" not in t.value for t in app.text)

    # A correctly anchored index for the wrong batch is not a valid alias.
    wrong = [dict(e) for e in entries]
    wrong[2].update(index_path=entries[0]["index_path"], index_sha256=entries[0]["index_sha256"])
    monkeypatch.setenv("THS_HISTORY_BATCHES", json.dumps(wrong))
    app.run()
    assert any("multi_day_batch_identity_or_date_invalid" in e.value for e in app.error) and not app.text
    monkeypatch.setenv("THS_HISTORY_BATCHES", json.dumps(entries))
    (tmp_path / MULTI_DAY_BATCHES["2026-11-27"] / "response.json").write_bytes(b"{}")
    app.run()
    assert any("historical_file_anchor_changed" in e.value for e in app.error) and not app.text

    next(x for x in app.radio if x.label == "归因线索视图").set_value("单批历史线索").run()
    next(x for x in app.selectbox if x.label == "历史归因批次").select("old").run()
    assert not app.exception and not app.error and any(t.value == "旧批题材" for t in app.text)
    assert not app.button and not (tmp_path / "user-store").exists() and not any(guard.business_attempts.values())
