"""Bounded BaoStock close evidence for the frozen THS research sample."""
from __future__ import annotations

import time

ENTRY_STARTED = time.perf_counter()

import argparse
import contextlib
import csv
import ctypes
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import importlib.metadata
import json
import math
import os
from pathlib import Path, PureWindowsPath
import re
from stat import FILE_ATTRIBUTE_DIRECTORY, FILE_ATTRIBUTE_REPARSE_POINT
import subprocess
import sys
from zipfile import ZipFile

from overnight_quant.data.mootdx_node_benchmark import write_benchmark_json_atomic as seal
from overnight_quant.data.probe_worker_process import (
    MAX_BOUNDED_WORKER_INPUT_BYTES,
    run_probe_worker_process,
)

VERSION = "baostock_research_close_sample_v1"
CN = timezone(timedelta(hours=8))
POOL_SHA = "b902b5cf0d7bc1fc2703e5d80f6863348ab26e58b19e58eb6cb6b9d04627f9b1"
# Each entry is a separate static disclosure match, not an interpretation of market.
IDENTITIES = (
    (17, "600280", "中央商场", "sh.600280"),
    (17, "603030", "全筑股份", "sh.603030"),
    (17, "603960", "克来机电", "sh.603960"),
    (22, "600180", "*ST瑞茂", "sh.600180"),
    (33, "002144", "宏达高科", "sz.002144"),
)
CODES = tuple(row[3] for row in IDENTITIES)
FIELDS = "date,code,close,adjustflag,tradestatus"
WHEEL_SHA = "0bf71c6069ab5890ff3596632f9c3f8f1fbc6bfcac582c2f9d6a5c11ab2cfaf8"
CONTRACT = {
    "schema": VERSION, "research_pool_sha256": POOL_SHA, "codes": list(CODES),
    "sdk_version": "0.9.4", "sdk_wheel_sha256": WHEEL_SHA,
    "calendar_rule": "LAST_21_TRADING_DATES_STRICTLY_BEFORE_RUN_DATE",
    "calendar_lookback_days": 120, "daily_fields": FIELDS, "frequency": "d",
    "adjustflag": "2", "work_seconds": 115, "cleanup_seconds": 5,
    "max_sdk_calls": 8, "max_sdk_messages": 8, "max_tcp_connect_attempts": 1,
}
QUANTUM_VERSION = "baostock_research_quantum_close_sample_v2"
QUANTUM_CODES = ("sh.603038", "sz.000521", "sz.000555", "sz.002076")
QUANTUM_CONTRACT = {
    **CONTRACT, "schema": QUANTUM_VERSION, "codes": list(QUANTUM_CODES),
    "research_pool_sha256": "ea9741b976e3431afb3e4fe478ba9b76f10bd99b69b9fca0f09c80a4f359cd67",
    "max_sdk_calls": 7, "max_sdk_messages": 7,
}


DAIRY_VERSION = "baostock_research_dairy_close_sample_v3"
DAIRY_IDENTITIES = (
    (17, "600127", "金健米业", "sh.600127", "上海证券交易所", "金健米业股份有限公司"),
    (17, "605179", "一鸣食品", "sh.605179", "上海证券交易所", "浙江一鸣食品股份有限公司"),
    (33, "300313", "天山生物", "sz.300313", "深圳证券交易所", "新疆天山畜牧生物工程股份有限公司"),
)
DAIRY_CONTRACT = {
    **CONTRACT, "schema": DAIRY_VERSION, "codes": [item[3] for item in DAIRY_IDENTITIES],
    "research_pool_sha256": "b2d3a27e4508044d75aa2982df3c40abb63fdf8fb6e9652575c6894523411e3c",
    "comparison_sha256": "2de9e06ed758c7e5eb0d3c0c060871d5b2a8aab90a10acd1f726feb0e60025ad",
    "identity_sha256": "ddf8bea8e4c572d716c56d5cdf1b91119d77f5841bc5af3382e4d31f0f6fece9",
    "evidence_sha": "89682b5c0377efa12117c1816ecb383342924c0c",
    "evidence_tree": "cc19ae3f63abbc3337a0ce99f6e8a52ceea32a29",
    "calendar_rule": "LAST_21_TRADING_DATES_THROUGH_FIXED_CUTOFF",
    "calendar_start": "2026-08-17", "cutoff": "2026-12-14",
    "last_three": ["2026-12-10", "2026-12-11", "2026-12-14"],
    "max_sdk_calls": 6, "max_sdk_messages": 6,
}


SIX_VERSION = "baostock_research_six_close_sample_v4"
# Source identities and the separate, reviewed security mappings, in dispatch order.
SIX_IDENTITIES = (
    ("机器人", 17, "603169", "兰石重装", "added", "sh.603169", "上海证券交易所", "兰州兰石重型装备股份有限公司"),
    ("机器人", 33, "002645", "华宏科技", "retained", "sz.002645", "深圳证券交易所", "江苏华宏科技股份有限公司"),
    ("机器人", 33, "003036", "泰坦股份", "added", "sz.003036", "深圳证券交易所", "浙江泰坦股份有限公司"),
    ("机器人", 33, "301053", "远信工业", "added", "sz.301053", "深圳证券交易所", "远信工业股份有限公司"),
    ("量子科技", 17, "600120", "浙江东方", "retained", "sh.600120", "上海证券交易所", "浙江东方控股集团股份有限公司"),
    ("量子科技", 33, "000555", "神州信息", "added", "sz.000555", "深圳证券交易所", "神州数码信息服务集团股份有限公司"),
)
SIX_CONTRACT = {
    **CONTRACT, "schema": SIX_VERSION, "codes": [row[5] for row in SIX_IDENTITIES],
    "research_pool_sha256": "d45b1e21d4853504bba624f25218e7a30a4d25445f850e37a9f796f4e8a255f1",
    "source_review_sha256": "c441250e11b3a3e757ad209dcdd251f7ef61a91d99499e71dc4dc79e4f7ccc2c",
    "identity_sha256": "964c9c4dcd480c495b435bb1cf6777a88a279904e1fcc24ded2db33552a9cf51",
    "identity_table_sha256": "b4ba189ddf57a73c864771473dd975e75af3ecc4b40cacf972caa39ece93831e",
    "design_sha256": "91a6da12419b41aacaaab14e8f35ec55933fdb420bd248dc6af9e796079964a0",
    "identity_index_sha256": "bacdd21d48f3a117ccf2ed15616370c295dbff35682b37dc9869d4456dffeeca",
    "evidence_sha": "55683d9b977627842c720f3ffc1c59d17931c573",
    "calendar_rule": "LAST_21_THROUGH_FIXED_CUTOFF_INCLUDING_BOTH_COMPARISON_DATES",
    "calendar_start": "2026-08-31", "cutoff": "2026-12-28",
    "comparison_dates": ["2026-12-25", "2026-12-28"],
    "endpoints_per_code": 21, "tradestatus_semantics": "UNKNOWN",
    "max_sdk_calls": 9, "max_sdk_messages": 9,
}
FIXED_WINDOWS = (DAIRY_VERSION, SIX_VERSION)


def _contract(version):
    if version == VERSION:
        return CONTRACT
    if version == QUANTUM_VERSION:
        return QUANTUM_CONTRACT
    if version == DAIRY_VERSION:
        return DAIRY_CONTRACT
    if version == SIX_VERSION:
        return SIX_CONTRACT
    raise ValueError("unknown_close_sample_contract")


def _messages(contract):
    return {"login": "00", "calendar": "33", **dict.fromkeys(contract["codes"], "95"), "logout": "02"}


def _require(condition, reason):
    if not condition:
        raise ValueError(reason)


def _dos_device(drive):
    target = ctypes.create_unicode_buffer(4096)
    if ctypes.windll.kernel32.QueryDosDeviceW(drive, target, len(target)):
        return target.value
    return ""


def _drive_type(root):
    return ctypes.windll.kernel32.GetDriveTypeW(root)


def _attributes(path):
    # GetFileAttributesW inspects the final entry, not the target of a link.
    get_attributes = ctypes.WinDLL("kernel32", use_last_error=True).GetFileAttributesW
    get_attributes.restype = ctypes.c_uint32
    value = get_attributes(str(path))
    if value == 0xffffffff:
        error = ctypes.get_last_error()
        if error == 2:  # ERROR_FILE_NOT_FOUND; missing parent is not an allowed leaf.
            return None
        raise ctypes.WinError(error)
    return value


def _local_path(value, *, directory=False, allow_missing_leaf=False):
    """Accept only absolute paths on direct, fixed Windows volumes."""
    _require(os.name == "nt", "local_path_not_supported_on_this_platform")
    parsed = re.fullmatch(r"([A-Za-z]:)[\\/](.+)", os.fspath(value))
    _require(parsed is not None, "local_absolute_drive_path_required")
    drive, tail = parsed.groups()
    parts = re.split(r"[\\/]", tail)
    _require(all(part and not part.endswith((".", " "))
                 and not re.search(r'[:*?"<>|\x00-\x1f]', part)
                 and not PureWindowsPath(part).is_reserved() for part in parts),
             "local_path_component_invalid")
    # Inspect the DOS device mapping before probing even the drive root.
    _require(re.fullmatch(r"\\Device\\HarddiskVolume[0-9]+", _dos_device(drive), re.IGNORECASE),
             "local_direct_volume_required")
    _require(_drive_type(drive + "\\") == 3, "local_fixed_drive_required")

    path = Path(drive + "\\")
    for index, part in enumerate(parts):
        path /= part
        leaf = index == len(parts) - 1
        attrs = _attributes(path)
        if attrs is None and leaf and allow_missing_leaf:
            return path
        _require(attrs is not None, "local_path_component_missing")
        _require(not attrs & FILE_ATTRIBUTE_REPARSE_POINT, "local_reparse_point_rejected")
        _require(bool(attrs & FILE_ATTRIBUTE_DIRECTORY) == (directory or not leaf),
                 "local_path_type_mismatch")
    return path


def _sha(path):
    return sha256(_local_path(path).read_bytes()).hexdigest()


def _read(path, expected=None, *, limit=1_048_576):
    with _local_path(path).open("rb") as stream:
        raw = stream.read(limit + 1)
    _require(len(raw) <= limit, "evidence_byte_limit")
    if expected is not None:
        _require(sha256(raw).hexdigest() == expected, "anchor_mismatch")
    return json.loads(raw.decode("utf-8", "strict"))


def _day(value):
    parsed = date.fromisoformat(value)
    _require(parsed.isoformat() == value, "noncanonical_date")
    return parsed


def _stamp(value):
    parsed = datetime.fromisoformat(value)
    _require(parsed.utcoffset() == CN.utcoffset(None), "beijing_timestamp_required")
    return parsed


def _now():
    return datetime.now(CN)


def _window(plan, stamp):
    return _stamp(plan["window_start"]) <= stamp < _stamp(plan["window_end"])


def _source_key(row):
    _require(type(row["market"]) is int, "source_market_invalid")
    return row["market"], row["code"], row["name"]


def _dairy_attribution(folder, sample, day, archive=None):
    read = archive.json if archive else _read
    digest = archive.digest if archive else _sha
    batch = f"wp2b2-ths-{day.replace('-', '')}-01"
    _require((sample["date"], sample["batch"]) == (day, batch), "sample_date_or_batch_mismatch")
    attribution = read(folder / f"{batch}.attribution.json", sample["anchor"])
    stats = attribution["stats"]
    _require(stats["requested"] == day and stats["batch"] == batch and stats["replay"] == "PASSED",
             "attribution_provenance_mismatch")
    index = read(folder / f"{batch}.anchors.json", stats["index_sha256"])
    _require(index["batch"] == batch and index["target"] == day and index["exit"] == 0
             and index["completion_sha256"] == stats["completion_sha256"]
             and digest(index["returned_result"]) == index["returned_sha256"], "receipt_mismatch")
    files = index["files"]
    _require(any(f["file"] == "completion.json" and f["sha256"] == index["completion_sha256"]
                 for f in files) and all(digest(f["path"]) == f["sha256"] for f in files),
             "sample_files_mismatch")
    members = {_source_key(row) for row in attribution["rows"] if "乳业" in row["labels"]}
    _require(all(row["date"] == day for row in attribution["rows"])
             and members == {_source_key(row) for row in sample["members"]}, "sample_members_mismatch")
    return members


def _dairy_disclosures(folder, identity, dates, archive=None):
    read = archive.json if archive else _read
    digest = archive.digest if archive else _sha
    pdfs = read(folder / "pdf-evidence.json", identity["pdf_evidence_sha256"])
    locators = read(folder / "locator-receipts.json", identity["locator_receipts_sha256"])
    periods = read(folder / "period.json", identity["period_sha256"])["items"]
    for item in [*pdfs, *locators]:
        filename = item["file"]
        _require(PureWindowsPath(filename).name == filename and
                 digest(folder / "official" / filename) == item["sha256"], "official_file_mismatch")
    by_id = {doc["id"]: doc for doc in pdfs}
    _require(len(by_id) == len(pdfs), "ambiguous_disclosure_id")
    for expected, entry, locator, period in zip(
            DAIRY_IDENTITIES, identity["identities"], locators, periods, strict=True):
        actual = (*_source_key(entry["source"]), entry["id"], entry["exchange"], entry["issuer"])
        _require(actual == expected and (locator["code"], locator["name"]) == expected[1:3]
                 and period["code"] == expected[1], "static_identity_mismatch")
        first, last = map(_day, period["period"].split("~"))
        _require(first <= _day(identity["natural_range"][0]) <= _day(identity["natural_range"][1]) <= last
                 and entry["range_status"] == "VERIFIED_STATIC_IDENTITY_ONLY"
                 and entry["applicable_on"] == [{"date": d, "status": "VERIFIED"} for d in dates],
                 "identity_period_insufficient")
        proof = entry["proof"]
        _require(proof and all(by_id[key]["code"] == expected[1] for key in proof)
                 and entry["evidence"] == [{"id": key, "sha256": by_id[key]["sha256"]} for key in proof],
                 "identity_proof_mismatch")


def _dairy_evidence(paths, archive=None):
    read = archive.json if archive else _read
    digest = archive.digest if archive else _sha
    """Follow the pinned A1 -> A2 -> A3 links, never paths from an unverified document."""
    contract = DAIRY_CONTRACT
    _require(set(paths) == {"a1", "a2", "a3"}, "dairy_evidence_paths_required")
    local = archive.path if archive else _local_path
    a1, a2, a3 = (local(paths[k], directory=True) for k in ("a1", "a2", "a3"))
    pool = read(a1 / "research-universe.json", contract["research_pool_sha256"])
    comparison = read(a2 / "comparison.json", contract["comparison_sha256"])
    identity = read(a3 / "identity.json", contract["identity_sha256"])
    rules = pool["rules"]
    _require(rules["approved_head"] == identity["sha"] == contract["evidence_sha"]
             and rules["tree"] == identity["tree"] == contract["evidence_tree"]
             and comparison["frozen_pool_sha256"] == identity["pool_sha256"] == contract["research_pool_sha256"]
             and identity["a2_comparison_sha256"] == contract["comparison_sha256"], "evidence_link_mismatch")
    frozen = [item[:3] for item in DAIRY_IDENTITIES]
    _require(pool["status"] == "FROZEN" and pool["selected_label"] == comparison["topic"] == "乳业"
             and [_source_key(r) for r in pool["members"]] == frozen
             and [_source_key(r) for r in comparison["frozen"]] == frozen
             and digest(a1 / "eligible.json") == pool["eligible_sha256"]
             and digest(a1 / "shared-labels.json") == pool["shared_sha256"], "frozen_pool_mismatch")
    samples = comparison["samples"]
    _require([s["anchor"] for s in samples[:2]] == rules["inputs"], "attribution_link_mismatch")
    dates = contract["last_three"]
    first, second, third = [_dairy_attribution(folder, s, d, archive)
                            for folder, s, d in zip((a1, a1, a2), samples, dates, strict=True)]
    through = first & second & third
    _require(first | second == set(frozen) and through and through == {_source_key(r) for r in comparison["all_three"]}
             and comparison["decision"] == "A" and comparison["through_necessary_condition"] is True,
             "attribution_comparison_mismatch")
    _require(identity["scope"] == "WP2-B2-A3_STATIC_IDENTITY_ONLY" and identity["authorized_for_capture"] is False
             and identity["natural_range"] == [contract["calendar_start"], contract["cutoff"]],
             "static_identity_scope_mismatch")
    _dairy_disclosures(a3, identity, dates, archive)


def _six_files(folder, contract, archive=None):
    # The signed-off index covers the receipts and panels not individually hashed in identity.json.
    def contents(path):
        return archive.read(path) if archive is not None else _local_path(path).read_bytes()

    raw = contents(folder / "index.csv")
    _require(sha256(raw).hexdigest() == contract["identity_index_sha256"], "identity_index_mismatch")
    files = {}
    for item in csv.DictReader(raw.decode("utf-8-sig").splitlines()):
        name = item["path"].replace("\\", "/")
        if not name.startswith(("official/", "receipts/", "panels/")):
            continue
        _require(re.fullmatch(r"(official|receipts|panels)/[\w.-]+", name) and name not in files,
                 "identity_file_path_invalid")
        data = contents(folder / name)
        digest = sha256(data).hexdigest()
        _require(len(data) == int(item["bytes"]) and digest == item["sha256"].lower(),
                 "identity_file_mismatch")
        files[name] = (digest, data)
    return files


def _six_disclosures(files, entry):
    code, name, org = entry["code"], entry["name"], entry["cninfo_org_id"]
    documents = set()
    locators = 0
    for ref in entry["catalog_files"] + entry["evidence"]:
        n = ref["request_number"]
        receipt = f"receipts/{n:02}.json"
        proof = json.loads(files[receipt][1])
        digest, data = files[ref["local"]]
        _require(ref["local"] == "official/" + proof["file"] and proof["file"].startswith(code + "-")
                 and digest == ref["sha256"] == proof["sha256"] and proof["bytes"] == len(data)
                 and (proof["n"], proof["code"], proof["status"]) == (n, code, 200),
                 "identity_receipt_mismatch")
        if "role" not in ref:
            _require(ref["receipt"] == receipt, "catalog_receipt_mismatch")
            catalog = json.loads(data)
            if proof["kind"] == "locator":
                locators += 1
                _require([(i["code"], i["zwjc"], i["orgId"]) for i in catalog] == [(code, name, org)],
                         "issuer_locator_mismatch")
            else:
                _require(proof["kind"].startswith("period"), "issuer_catalog_mismatch")
                for row in catalog["announcements"]:
                    _require((row["secCode"], row["secName"], row["orgId"]) == (code, name, org),
                             "issuer_catalog_mismatch")
                    documents.add("https://static.cninfo.com.cn/" + row["adjunctUrl"])
        else:
            _require(ref["issuer_code"] == code and ref["role"] == proof["kind"]
                     and ref["url"] == proof["url"] and ref["url"] in documents
                     and ref["identity_pages"] and all(1 <= p <= ref["pdf_pages"] for p in ref["identity_pages"]),
                     "issuer_disclosure_mismatch")
            if ref["role"] == "half":
                panel = f"panels/{code}.png"
                _require(ref["exchange_page"] in ref["identity_pages"] and ref["rendered_table"] == panel
                         and panel in files, "exchange_proof_mismatch")
    _require(locators == 1 and len(documents) == entry["catalog_entries"]
             and {"half", "late"} <= {doc["role"] for doc in entry["evidence"]}, "issuer_proof_incomplete")


def _six_evidence(paths, archive=None):
    contract = SIX_CONTRACT
    _require(set(paths) == {"pool", "a0", "a1"}, "six_evidence_paths_required")
    local = archive.path if archive else _local_path
    read = archive.json if archive else _read
    digest = archive.digest if archive else _sha
    folder, a0, a1 = (local(paths[k], directory=True) for k in ("pool", "a0", "a1"))
    pool = read(folder / "pools.json", contract["research_pool_sha256"])
    review = read(a0 / "six-source-check.json", contract["source_review_sha256"])
    identity = read(a1 / "identity.json", contract["identity_sha256"])
    _require(digest(a1 / "身份核对与证据表.md") == contract["identity_table_sha256"]
             and digest(a1 / "WP4-B2-B.md") == contract["design_sha256"], "six_document_mismatch")
    _require(review["baseline"] == identity["installed_sha"] == contract["evidence_sha"]
             and review["pool_sha256"] == identity["frozen_pool_sha256"] == contract["research_pool_sha256"]
             and identity["source_review_sha256"] == contract["source_review_sha256"]
             and pool["ledger"] == identity["ledger_sha256"] == review["ledger_sha256"],
             "six_evidence_link_mismatch")
    days = ["2026-12-16", *contract["comparison_dates"]]
    samples = review["samples"]
    _require(samples == identity["source_samples"] and [s["date"] for s in samples] == pool["dates"] == days
             and [s["index_sha256"] for s in samples] == pool["anchors"]
             and len({s["batch"] for s in samples}) == len(set(pool["anchors"])) == 3,
             "six_sample_mismatch")
    _require(review["real_dispatch_authorized"] is False and identity["schema"] == "wp4b2_a1_static_identity_v1"
             and identity["authorization"] == "NOT_AUTHORIZED_FOR_PRICES"
             and identity["calendar_verified"] is False and identity["endpoint_dates"] is None
             and identity["price_interval_requested"] == contract["comparison_dates"]
             and identity["ths_market_enum"] == identity["trade_status"] == "UNKNOWN", "six_scope_mismatch")
    expected = {}
    for theme, market, code, name, *_ in SIX_IDENTITIES:
        expected.setdefault(theme, []).append([market, code, name])
    _require(pool["priority"] == expected, "six_pool_mismatch")
    files = _six_files(a1, contract, archive)
    for fixed, source, entry in zip(SIX_IDENTITIES, review["members"], identity["members"], strict=True):
        key = [source["market_raw"], source["code_raw"], source["name_raw"]]
        actual = (source["theme"], *key, source["relation"], source["candidate"], entry["exchange"], entry["company"])
        _require(actual == fixed and type(key[0]) is int and entry["source"] == key
                 and (entry["theme"], entry["code"], entry["name"], entry["relation"], entry["identity"])
                 == (fixed[0], fixed[2], fixed[3], fixed[4], fixed[5]), "six_identity_mismatch")
        rows = source["source_rows"]
        active = days[1:] if fixed[4] == "retained" else days[2:]
        _require(set(rows) == set(days) and [d for d in days if rows[d]] == entry["source_days"] == active,
                 "six_relation_mismatch")
        for s in samples:
            for row in rows[s["date"]]:
                _require(0 <= row["row0"] < s["rows"] and fixed[0] in row["reason"].split("+")
                         and re.fullmatch("[a-f0-9]{64}", row["record_id"]), "six_attribution_mismatch")
        # Cover the entire permitted calendar, thus every possible returned endpoint.
        _require(entry["status"] == "VERIFIED" and entry["scope"] == "STATIC_IDENTITY_ONLY"
                 and entry["name_change_effective_date"] is None
                 and entry["change_assessment"] == "NO_TARGET_IDENTITY_CHANGE_IDENTIFIED_IN_REVIEWED_SCOPE"
                 and entry["supported_calendar_span"] == [contract["calendar_start"], contract["cutoff"]],
                 "six_identity_period_insufficient")
        _six_disclosures(files, entry)


def _validate(plan, *, archive=None):
    contract = _contract(plan.get("schema"))
    extra = {"run_date", "window_start", "window_end", "output", "approved_sha",
             "identity_status", "scope", "sdk_wheel"}
    if contract is SIX_CONTRACT and archive is not None:
        from overnight_quant.data.private_history import SixArchive

        _require(type(archive) is SixArchive and plan["scope"] == "LIMITED_LIVE"
                 and archive.json(archive.batch / "intent.json")["plan"] == plan, "six_unregistered_archive")
    if contract["schema"] in FIXED_WINDOWS:
        extra.add("evidence_dirs")
    _require(set(plan) == set(contract) | extra, "invalid_plan_fields")
    _require(all(type(plan[k]) is type(v) and plan[k] == v for k, v in contract.items()),
             "plan_contract_mismatch")
    day = _day(plan["run_date"])
    start, end = (_stamp(plan[k]) for k in ("window_start", "window_end"))
    _require(start < end and start.date() == end.date() == day, "plan_window_invalid")
    if archive:
        output = archive.path(plan["output"], directory=True)
        location = archive.physical(output / "intent.json").parent
    else:
        output = location = _local_path(plan["output"], directory=True, allow_missing_leaf=True)
    # Only the directory entry matters, even if .git itself is a reparse point.
    _require(all(_attributes(p / ".git") is None for p in location.parents),
             "output_must_be_outside_repository")
    _require(re.fullmatch("[a-f0-9]{40}", plan["approved_sha"]), "plan_code_invalid")
    size = {VERSION: "five", QUANTUM_VERSION: "four", DAIRY_VERSION: "three", SIX_VERSION: "six"}[plan["schema"]]
    _require(plan["identity_status"] == dict.fromkeys(contract["codes"], "SUPPORTED_STATIC"),
             f"{size}_identities_required")
    _require(plan["scope"] in ("TEST_ONLY", "LIMITED_LIVE"), "plan_scope_invalid")
    if contract["schema"] in FIXED_WINDOWS:
        _require(day > _day(contract["cutoff"]), "run_must_follow_cutoff")
        _require(plan["approved_sha"] != contract["evidence_sha"], "historical_sha_not_executable")
    if contract is SIX_CONTRACT:
        _six_evidence(plan["evidence_dirs"], archive)
    elif contract is DAIRY_CONTRACT:
        _dairy_evidence(plan["evidence_dirs"], archive)
    if plan["scope"] == "LIMITED_LIVE":
        digest = archive.digest if archive else _sha
        _require(digest(plan["sdk_wheel"]) == WHEEL_SHA, "sdk_wheel_anchor_mismatch")
    else:
        _require(plan["sdk_wheel"] is None, "fixture_cannot_load_sdk")
    return output


def _approval(plan, plan_sha, path, anchor):
    from overnight_quant.data.quote_observation_permit import (
        LOCAL_PERMIT_SCHEMA, _check_approval_reference, _code_matches,
    )

    _require(bool(path and anchor), "separate_user_approval_required")
    auth = _read(path, anchor, limit=65536)
    expected = {"schema": plan["schema"], "status": "USER_APPROVED", "plan_sha256": plan_sha,
                "purpose": "PERSONAL_INTERNAL_HISTORICAL_CLOSE_EVIDENCE",
                "source_use_basis": "UNKNOWN", "known_use_constraint": "NO_KNOWN_PROHIBITION",
                "acknowledges_unknown_basis": True, "non_public": True, "single_use": True,
                "no_access_control_bypass": True}
    _require(set(auth) == set(expected) | {"approval_reference"} and
             all(type(auth[k]) is type(v) and auth[k] == v for k, v in expected.items()),
             "approval_scope_mismatch")
    ref = auth["approval_reference"]
    _local_path(ref["local_original_path"])
    _check_approval_reference(LOCAL_PERMIT_SCHEMA, ref, plan["approved_sha"])
    _require(_stamp(auth["approval_reference"]["operator_check"]["checked_at"]) <= _now(),
             "approval_check_in_future")
    _code_matches(plan["approved_sha"])


def _calendar_parameters(plan):
    if plan["schema"] in FIXED_WINDOWS:
        return {"start_date": plan["calendar_start"], "end_date": plan["cutoff"]}
    day = _day(plan["run_date"])
    return {"start_date": str(day - timedelta(days=120)), "end_date": str(day - timedelta(days=1))}


def _strings(rows, width):
    _require(isinstance(rows, list) and all(isinstance(r, list) and len(r) == width and
             all(isinstance(v, str) for v in r) for r in rows), "sdk_string_rows_required")
    return rows


def _sessions(value, plan):
    _require(value["fields"] == ["calendar_date", "is_trading_day"], "calendar_fields_mismatch")
    rows = _strings(value["rows"], 2)
    start = _day(_calendar_parameters(plan)["start_date"])
    expected = {str(start + timedelta(days=n)) for n in range(120)}
    _require(len(rows) == 120 and {d for d, _ in rows} == expected and
             all(flag in ("0", "1") for _, flag in rows), "calendar_invalid_or_incomplete")
    sessions = sorted(d for d, flag in rows if flag == "1")
    _require(len(sessions) >= 21, "calendar_fewer_than_21_sessions")
    if plan["schema"] == DAIRY_VERSION:
        _require([d for d, _ in rows] == sorted(expected) and sessions[-3:] == plan["last_three"],
                 "calendar_order_or_fixed_tail_mismatch")
    if plan["schema"] == SIX_VERSION:
        _require([d for d, _ in rows] == sorted(expected) and sessions[-1] == plan["cutoff"]
                 and set(plan["comparison_dates"]) <= set(sessions[-21:]), "six_calendar_endpoints_mismatch")
    return sessions[-21:]


def _daily_parameters(code, sessions):
    return {"code": code, "fields": FIELDS, "start_date": sessions[0], "end_date": sessions[-1],
            "frequency": "d", "adjustflag": "2"}


def _check_daily(value, code, sessions, *, ordered=False, schema=None):
    _require(value["fields"] == FIELDS.split(","), "daily_fields_mismatch")
    rows = _strings(value["rows"], 5)
    _require(len(rows) == 21 and {r[0] for r in rows} == set(sessions), "daily_coverage_or_duplicate")
    if ordered or schema in FIXED_WINDOWS:
        _require([r[0] for r in rows] == sessions, "daily_order_mismatch")
    for _, native_code, close, adjustflag, _ in rows:
        _require(native_code == code and adjustflag == "2", "daily_identity_or_adjustment")
        if schema == SIX_VERSION:
            # Match theme_price_strength.observe before Decimal accepts alternate spellings.
            _require(re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", close), "daily_close_invalid")
        try:
            price = Decimal(close)
        except InvalidOperation:
            raise ValueError("daily_close_invalid") from None
        _require(price.is_finite() and price > 0, "daily_close_invalid")


def _returned_ok(value):
    _require(value["error_code"] == "0", "sdk_error:" + str(value["error_code"]))


class Dispatch:
    """Journal observed SDK dispatch hooks before allowing each operation."""

    def __init__(self, root, task):
        self.root, self.task = root, task
        self.messages = _messages(_contract(task["plan"]["schema"]))
        self.stage, self.seen, self.violation = None, set(), None

    def ready(self):
        _require(time.perf_counter() < self.task["work_deadline"], "work_deadline")
        _require(_window(self.task["plan"], _now()), "outside_window")

    def mark(self, kind, value):
        try:
            self.ready()
            key = (kind, self.stage)
            _require(key not in self.seen and self.stage in self.messages, "unexpected_sdk_repeat")
            valid = self.stage == "login" if kind == "connection" else self.messages[self.stage] == value
            _require(valid, "unexpected_sdk_message_or_reconnect")
            seal(self.root / f"{self.stage}-{kind}.json", {"value": value, "clock": time.perf_counter()})
            self.ready()
            self.seen.add(key)
        except Exception as exc:
            self.violation = str(exc)
            raise

    def connect(self, event, args):
        if event == "socket.connect":
            if (self.task["plan"]["scope"] != "LIMITED_LIVE"
                    or args[1] != ("public-api.baostock.com", 10030)):
                self.violation = "unexpected_socket_destination"
                raise ValueError(self.violation)
            self.mark("connection", list(args[1]))
        elif event in ("socket.sendto", "socket.getaddrinfo", "socket.gethostbyname",
                       "socket.gethostbyname_ex"):
            self.violation = "unexpected_socket_operation"
            raise ValueError(self.violation)


def _sdk(plan, gate):
    # Check the wheel identity and installed Python files before importing the SDK.
    dist = importlib.metadata.distribution("baostock")
    _require(dist.version == plan["sdk_version"], "sdk_version_mismatch")
    package = Path(dist.locate_file("baostock")).resolve()
    from importlib.util import find_spec

    spec = find_spec("baostock")
    _require(spec and Path(spec.origin).resolve() == package / "__init__.py", "sdk_import_mismatch")
    with ZipFile(_local_path(plan["sdk_wheel"])) as wheel:
        files = {name for name in wheel.namelist() if name.startswith("baostock/") and name.endswith(".py")}
        _require(files and files == {f.relative_to(package.parent).as_posix()
                                     for f in package.rglob("*.py")}, "installed_sdk_file_set_mismatch")
        _require(all((package.parent / name).read_bytes() == wheel.read(name) for name in files),
                 "installed_sdk_bytes_mismatch")
    import baostock
    from baostock.common import context
    from baostock.util import socketutil

    send = socketutil.send_msg

    def observed(message):
        gate.mark("message", message.split("\x01", 2)[1])
        return send(message)

    socketutil.send_msg = observed

    def close():
        sock = getattr(context, "default_socket", None)
        if sock is not None:
            sock.close()

    return dict(zip(("login", "calendar", "daily", "logout"), (
        baostock.login, baostock.query_trade_dates, baostock.query_history_k_data_plus, baostock.logout,
    ))), close


def _fixture(value, gate):
    _require(value["scope"] == "TEST_ONLY", "explicit_fixture_scope_required")

    def call(**params):
        step = value["steps"][gate.stage]
        for event in step["events"]:
            if event == "connect":
                gate.mark("connection", "TEST_ONLY")
            else:
                gate.mark("message", event)
        return step["returned"]

    return dict.fromkeys(("login", "calendar", "daily", "logout"), call), lambda: None


def _capture(root, task, io_factory, *, write=seal, intent_sha=None):
    gate = Dispatch(root, task)
    plan = task["plan"]
    binding = {}
    if plan["schema"] == SIX_VERSION:
        _require(intent_sha and re.fullmatch("[a-f0-9]{64}", intent_sha), "six_intent_anchor_required")
        binding["intent_sha256"] = intent_sha
    errors, sessions = [], None
    logged_in = False
    close = lambda: None
    counts = dict.fromkeys(gate.messages, 0)

    def invoke(stage, function, params):
        nonlocal logged_in
        gate.ready()
        gate.stage = stage
        write(root / f"{stage}-call.json", {"parameters": params, "clock": time.perf_counter(),
                                            "at": _now().isoformat()})
        gate.ready()
        counts[stage] += 1
        result = function(**params)
        returned = result if isinstance(result, dict) else {
            "error_code": result.error_code, "error_msg": result.error_msg,
            "fields": result.fields, "rows": result.data,
        }
        if stage == "login" and returned["error_code"] == "0":
            logged_in = True
        # Do not call ResultData.next/get_row_data: a full page can issue another request.
        write(root / f"{stage}-return.json",
              {**returned, **binding, "parameters": params, "representation": "SDK_RETURNED_UNMODIFIED",
               "clock": time.perf_counter(), "at": _now().isoformat()})
        gate.ready()
        _require(stage != "login" or ("connection", stage) in gate.seen,
                 "login_connection_not_observed")
        _require(("message", stage) in gate.seen, "sdk_message_not_observed")
        _require(not gate.violation, gate.violation)
        _returned_ok(returned)
        return returned

    try:
        gate.ready()
        io, close = io_factory(gate)
        invoke("login", io["login"], {})
        sessions = _sessions(invoke("calendar", io["calendar"], _calendar_parameters(plan)), plan)
        for code in _contract(plan["schema"])["codes"]:
            response = invoke(code, io["daily"], _daily_parameters(code, sessions))
            _check_daily(response, code, sessions, schema=plan["schema"])
    except Exception as exc:
        errors.append(f"{gate.stage or 'prepare'}:{type(exc).__name__}:{exc}")
    finally:
        if logged_in and not gate.violation and _window(plan, _now()) and time.perf_counter() < task["work_deadline"]:
            try:
                invoke("logout", io["logout"], {})
            except Exception as exc:
                errors.append(f"logout:{type(exc).__name__}:{exc}")
        try:
            close()
        except Exception as exc:
            errors.append(f"socket_close:{type(exc).__name__}:{exc}")
    if time.perf_counter() >= task["work_deadline"]:
        errors.append("work_deadline")
    result = {"errors": errors, "logical_calls": sum(counts.values()), "calls_by_stage": counts,
              "observed_messages": sum(k == "message" for k, _ in gate.seen),
              "observed_connections": sum(k == "connection" for k, _ in gate.seen),
              "wire_packets": "UNKNOWN", "clock": time.perf_counter()}
    seal(root / "worker-result.json", result)
    return result


def _worker(task):
    root = _local_path(task["root"], directory=True)
    intent = _read(root / "intent.json", task["intent_sha256"])
    plan = intent["plan"]
    _require(_validate(plan) == root and time.perf_counter() < intent["work_deadline"],
             "worker_plan_or_deadline_mismatch")
    if plan["scope"] == "LIMITED_LIVE":
        _require(_read(task["plan_path"], intent["plan_sha256"], limit=65536) == plan and
                 task["approval_sha256"] == intent["approval_sha256"], "worker_approval_binding_mismatch")
        _approval(plan, intent["plan_sha256"], task["approval"], task["approval_sha256"])
        factory = lambda gate: _sdk(plan, gate)
    else:
        fixture = _read(task["fixture"], intent["fixture_sha256"])
        factory = lambda gate: _fixture(fixture, gate)

    def setup(gate):
        sys.addaudithook(gate.connect)
        return factory(gate)

    with contextlib.redirect_stdout(sys.stderr):
        _capture(root, intent, setup, intent_sha=task["intent_sha256"])
    return {"ok": True}  # Transport success only; outcome is in the sealed worker record.


def _clock(value, start, end):
    _require(type(value) in (int, float) and math.isfinite(value) and start <= value < end,
             "observed_clock_outside_budget")
    return value


def _replay(root, intent, report, archive=None):
    """Re-evaluate evidence; a worker success flag never certifies a batch."""
    read = archive.json if archive else _read
    plan = intent["plan"]
    contract = _contract(plan.get("schema"))
    messages = _messages(contract)
    codes = contract["codes"]
    _require(all(plan.get(k) == v and type(plan[k]) is type(v) for k, v in contract.items()),
             "replay_plan_mismatch")
    _require(plan["identity_status"] == dict.fromkeys(codes, "SUPPORTED_STATIC"), "replay_identity_unproven")
    if contract["schema"] in FIXED_WINDOWS:
        _require(_validate(plan, archive=archive) == root, "replay_output_mismatch")
        live = plan["scope"] == "LIMITED_LIVE"
        auth, fixture = intent["approval_sha256"], intent["fixture_sha256"]
        _require((fixture if live else auth) is None and re.fullmatch("[a-f0-9]{64}", auth if live else fixture),
                 "replay_scope_mismatch")
    start, work, hard = (intent[k] for k in ("start", "work_deadline", "hard_deadline"))
    _require(math.isfinite(start) and work == start + 115 and hard == work + 5, "intent_deadline_invalid")
    process = report["process"]
    worker = read(root / "worker-result.json") if "worker-result.json" in report["files"] else None
    _require(process.get("ok") is True and process.get("cleanup_complete") is True and
             process.get("pipes_closed") is True and process.get("tree_empty_observed") is True
             and process.get("request_timed_out") is False
             and process["io_deadline_monotonic"] == work and process["hard_deadline_monotonic"] == hard,
             "process_or_cleanup_unconfirmed")
    _clock(process["cleanup_ms"], 0, 5000)
    _require(worker is not None and worker["errors"] == [] and
             worker["logical_calls"] == contract["max_sdk_calls"] and
             worker["observed_messages"] == contract["max_sdk_messages"] and worker["observed_connections"] == 1,
             "incomplete_or_failed_execution")
    finished = _clock(worker["clock"], start, work)
    if contract is SIX_CONTRACT:
        _require(process["returncode"] == 0 and process["cleanup_budget_exhausted"] is False
                 and process["stdout_eof"] is True and process["stderr_eof"] is True
                 and report["counts"]["durable_pre_dispatch_marks"] ==
                 {"call": len(messages), "message": len(messages), "connection": 1},
                 "six_process_or_marks_mismatch")
    if contract["schema"] in FIXED_WINDOWS:
        _require(worker["calls_by_stage"] == dict.fromkeys(messages, 1)
                 and all(report["counts"][k] == worker[k] for k in
                         ("logical_calls", "observed_messages", "observed_connections")),
                 "dairy_dispatch_counts_mismatch" if contract is DAIRY_CONTRACT else "six_dispatch_counts_mismatch")
    sessions = None
    previous = start
    required = {"intent.json", "worker-result.json", "login-connection.json"}
    for stage in messages:
        names = [f"{stage}-{suffix}.json" for suffix in ("call", "message", "return")]
        _require(set(names) <= set(report["files"]), "missing_stage_evidence")
        required.update(names)
        call, message, returned = (read(root / name) for name in names)
        if contract is SIX_CONTRACT:
            _require(returned["intent_sha256"] == report["files"]["intent.json"], "six_return_batch_mismatch")
        dispatch_start = _clock(call["clock"], previous, work)
        if stage == "login":
            _require("login-connection.json" in report["files"], "missing_connection_evidence")
            connection = read(root / "login-connection.json")
            endpoint = "TEST_ONLY" if plan["scope"] == "TEST_ONLY" else ["public-api.baostock.com", 10030]
            _require(connection["value"] == endpoint, "connection_evidence_mismatch")
            dispatch_start = _clock(connection["clock"], dispatch_start, work)
        sent = _clock(message["clock"], dispatch_start, work)
        previous = _clock(returned["clock"], sent, work)
        _require(previous <= finished and message["value"] == messages[stage] and
                 _window(plan, _stamp(call["at"])) and _stamp(call["at"]) <= _stamp(returned["at"])
                 and _window(plan, _stamp(returned["at"]))
                 and returned["representation"] == "SDK_RETURNED_UNMODIFIED", "stage_evidence_mismatch")
        params = _calendar_parameters(plan) if stage == "calendar" else (
            _daily_parameters(stage, sessions) if stage in codes else {})
        _require(call["parameters"] == returned["parameters"] == params, "sdk_parameters_mismatch")
        _returned_ok(returned)
        if stage == "calendar":
            sessions = _sessions(returned, plan)
        elif stage in codes:
            _check_daily(returned, stage, sessions, schema=contract["schema"])
    _require(set(report["files"]) == required, "unexpected_stage_evidence")
    return sessions


def _files(root):
    files = {}
    for path in sorted(_local_path(root, directory=True).iterdir()):
        if path.name in ("report.json", "confirmation.json"):
            continue
        attrs = _attributes(path)
        _require(attrs is not None and not attrs & FILE_ATTRIBUTE_REPARSE_POINT,
                 "local_evidence_entry_unconfirmed")
        if not attrs & FILE_ATTRIBUTE_DIRECTORY:
            files[path.name] = _sha(path)
    return files


def _conclusion(root, intent, report, archive=None):
    try:
        return {"status": "COMPLETE", "trading_dates": _replay(root, intent, report, archive)}
    except (ValueError, KeyError, TypeError, OSError, AttributeError) as exc:
        return {"status": "FAILED", "reason": str(exc)}


def verify(root, anchor, *, archive=None):
    if archive is not None:
        from overnight_quant.data.private_history import Archive, SixArchive, SIX_CONFIRMATION

        if anchor == SIX_CONFIRMATION or type(archive) is SixArchive:
            _require(type(archive) is SixArchive and anchor == SIX_CONFIRMATION
                     and Path(root) == archive.batch, "six_unregistered_archive")
        else:
            _require(type(archive) is Archive, "unregistered_archive")
    local = archive.path if archive else _local_path
    read = archive.json if archive else _read
    files = archive.files if archive else _files
    root = local(root, directory=True)
    confirmation = read(root / "confirmation.json", anchor)
    report = read(root / "report.json", confirmation["report_sha256"])
    _require(report["files"] == files(root), "batch_evidence_anchor_mismatch")
    intent = read(root / "intent.json", report["files"]["intent.json"])
    _require(Path(intent["plan"]["output"]) == root and intent["plan"]["scope"] == confirmation["scope"],
             "batch_scope_or_location_mismatch")
    conclusion = _conclusion(root, intent, report, archive)
    if conclusion["status"] == "COMPLETE":
        try:
            worker = read(root / "worker-result.json")
            _clock(confirmation["observed_clock"], worker["clock"], intent["hard_deadline"])
        except ValueError as exc:
            conclusion = {"status": "FAILED", "reason": str(exc)}
    _require(conclusion == confirmation["conclusion"], "execution_and_replay_disagree")
    return {"scope": confirmation["scope"], **conclusion, "counts": report["counts"]}


def execute(plan, plan_sha, *, plan_path=None, fixture=None, approval=None, approval_sha=None, started=None):
    started = time.perf_counter() if started is None else started
    root = _validate(plan)
    _require(_window(plan, _now()), "outside_window")
    if fixture:
        _require(plan["scope"] == "TEST_ONLY" and not approval and not approval_sha and
                 _read(fixture)["scope"] == "TEST_ONLY", "fixture_scope_mismatch")
    else:
        _require(plan["scope"] == "LIMITED_LIVE", "fixture_or_separate_approval_required")
        _require(_read(plan_path, plan_sha, limit=65536) == plan, "live_plan_binding_mismatch")
        _approval(plan, plan_sha, approval, approval_sha)
    # One plan names exactly one output; even a crash or failed batch consumes it.
    root.mkdir(exist_ok=False)
    intent = {"plan": plan, "plan_sha256": plan_sha, "fixture_sha256": _sha(Path(fixture)) if fixture else None,
              "approval_sha256": approval_sha, "start": started, "work_deadline": started + 115,
              "hard_deadline": started + 120}
    seal(root / "intent.json", intent)
    task = {"root": str(root), "intent_sha256": _sha(root / "intent.json"), "fixture": fixture,
            "plan_path": plan_path,
            "approval": approval, "approval_sha256": approval_sha}
    try:
        process = run_probe_worker_process(task, 120000,
            worker_command=[sys.executable, "-B", "-m", __name__ if __name__ != "__main__"
                            else __spec__.name, "_worker"],
            hard_deadline_monotonic=intent["hard_deadline"], bounded_cleanup_ms=5000,
            strict_utf8=True, retain_streams=True)
    except Exception as exc:
        process = {"ok": False, "cleanup_complete": None, "error": f"{type(exc).__name__}:{exc}"}
    files = _files(root)
    worker = _read(root / "worker-result.json") if "worker-result.json" in files else {}
    known_zero = ("pid" in process and process["pid"] is None and
                  process.get("stage") in ("prepare", "startup") and process.get("cleanup_complete") is True)
    counts = {k: worker.get(k, 0 if known_zero else None)
              for k in ("logical_calls", "observed_messages", "observed_connections")}
    counts["wire_packets"] = "UNKNOWN"
    counts["durable_pre_dispatch_marks"] = {
        kind: sum(f"{stage}-{kind}.json" in files for stage in _messages(_contract(plan["schema"])))
        for kind in ("call", "message", "connection")
    }
    report = {"files": files, "process": process, "counts": counts}
    seal(root / "report.json", report)
    conclusion = _conclusion(root, intent, report)
    observed = time.perf_counter()
    if conclusion["status"] == "COMPLETE" and not started <= observed < intent["hard_deadline"]:
        conclusion = {"status": "FAILED", "reason": "observed_clock_outside_budget"}
    # This write persists the already evaluated outcome; it is outside the sampled deadline.
    seal(root / "confirmation.json", {"scope": plan["scope"], "conclusion": conclusion,
                                     "observed_clock": observed, "report_sha256": _sha(root / "report.json")})
    return {"scope": plan["scope"], **conclusion, "counts": counts,
            "confirmation_sha256": _sha(root / "confirmation.json"),
            "cleanup_complete": process.get("cleanup_complete")}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", nargs="?", default="describe",
                        choices=("describe", "validate", "fixture", "execute", "verify", "_worker"))
    parser.add_argument("--plan")
    parser.add_argument("--plan-sha")
    parser.add_argument("--fixture")
    parser.add_argument("--approval")
    parser.add_argument("--approval-sha")
    parser.add_argument("--output")
    parser.add_argument("--confirmation-sha")
    parser.add_argument("--contract", choices=(VERSION, QUANTUM_VERSION, DAIRY_VERSION, SIX_VERSION),
                        help="Contract to describe; execution is bound by the plan schema.")
    args = parser.parse_args(argv)
    try:
        _require(not args.contract or args.action == "describe", "contract_flag_describe_only")
        if args.action == "describe":
            result = {"status": "NOT_AUTHORIZED", "logical_calls": 0, **_contract(args.contract or VERSION)}
        elif args.action == "_worker":
            raw = sys.stdin.buffer.read(MAX_BOUNDED_WORKER_INPUT_BYTES + 1)
            _require(len(raw) <= MAX_BOUNDED_WORKER_INPUT_BYTES, "worker_input_byte_limit")
            result = _worker(json.loads(raw.decode("utf-8", "strict")))
        elif args.action == "verify":
            _require(args.output and args.confirmation_sha, "external_confirmation_anchor_required")
            result = verify(args.output, args.confirmation_sha)
        else:
            _require(args.plan and args.plan_sha, "external_plan_anchor_required")
            plan = _read(args.plan, args.plan_sha, limit=65536)
            if args.action == "validate":
                path = _validate(plan)
                _require(_attributes(path) is None, "output_occupied")
                result = {"status": "PLAN_VALID_NOT_AUTHORIZED", "logical_calls": 0}
            else:
                _require((args.action == "fixture") == bool(args.fixture), "explicit_fixture_path_required")
                result = execute(plan, args.plan_sha, plan_path=args.plan, fixture=args.fixture, approval=args.approval,
                                 approval_sha=args.approval_sha, started=ENTRY_STARTED)
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as exc:
        result = {"status": "REJECTED_OR_UNCONFIRMED", "reason": str(exc)}
    print(json.dumps(result, ensure_ascii=True, allow_nan=False))
    return 2 if result.get("status") in ("FAILED", "REJECTED_OR_UNCONFIRMED") else 0


if __name__ == "__main__":
    raise SystemExit(main())
