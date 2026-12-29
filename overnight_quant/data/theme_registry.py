"""Explicit append-only THS observation series. No directory discovery or anchor generation."""
from functools import partial
from dataclasses import dataclass
from datetime import date
import json
import re

from overnight_quant.data import private_history
from overnight_quant.data.baostock_close_sample import _local_path
from overnight_quant.data.theme_changes import load_group, member
from overnight_quant.data.ths_history_clues import _read, load_history
from overnight_quant.data.ths_single_sample import CONTRACT, stamp

CONFIG = "THS_OBSERVATION_MANIFEST"


@dataclass(frozen=True)
class Sample:
    series: str
    day: str
    batch: str
    path: str
    anchor: str


def _unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("duplicate_field")
    return dict(pairs)


def read_registry(path):
    with _local_path(path).open("rb") as stream:
        raw = stream.read(262145)
    if len(raw) > 262144:
        raise ValueError("manifest_too_large")
    doc = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique)
    if (not isinstance(doc, dict) or set(doc) != {"version", "samples"}
            or doc["version"] != "ths_observation_series_v1"
            or not isinstance(doc["samples"], list) or not 1 <= len(doc["samples"]) <= 256):
        raise ValueError("invalid_manifest")
    samples = []
    days, batches = set(), set()
    for row in doc["samples"]:
        if (not isinstance(row, dict)
                or set(row) != {"series", "date", "batch_id", "index_path", "index_sha256"}
                or not all(isinstance(v, str) and v.strip() == v and v for v in row.values())):
            raise ValueError("incomplete_registration")
        item = Sample(row["series"], row["date"], row["batch_id"], row["index_path"], row["index_sha256"])
        if (not re.fullmatch(r"[\w-]{1,32}", item.series)
                or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", item.batch)
                or date.fromisoformat(item.day).isoformat() != item.day):
            raise ValueError("invalid_registration")
        if item.day in days or item.batch in batches:
            raise ValueError("duplicate_date_or_batch")
        days.add(item.day)
        batches.add(item.batch)
        samples.append(item)
    return tuple(sorted(samples, key=lambda s: s.day))


def windows(samples):
    """Only consecutive registrations within one series; no calendar inference."""
    series = {}
    choices = {}
    for item in sorted(samples, key=lambda s: s.day):
        group = series.setdefault(item.series, [])
        group.append(item)
        for size in ((3, 2) if len(group) >= 3 else (len(group),)):
            window = tuple(group[-size:])
            span = f"{window[0].day} 至 {item.day}" if size > 1 else item.day
            choices[f"{span} · {size} 份 · {item.series}"] = window
    return dict(sorted(choices.items(), key=lambda p: (p[1][-1].day, len(p[1])), reverse=True))


def _preflight(sample):
    # Check all indirections before resolve() or replay, including partial body files.
    archive = private_history.for_index(sample.path)
    local = archive.path if archive else _local_path
    read = partial(_read, archive=archive) if archive else _read
    path = local(sample.path)
    index = json.loads(read(path, sample.anchor, 262144).decode("utf-8-sig"))
    directory = local(index["output"], directory=True)
    local(index["returned_result"])
    required = {"intent.json", "request.json", "response.json", "response-bytes.json",
                "execution.json", "completion.json", "python-result.json"}
    files = {}
    for entry in index["files"]:
        name = entry["file"]
        if ((name not in required and not re.fullmatch(r"received-\d{7}\.json", name))
                or name in files or local(entry["path"]) != directory / name):
            raise ValueError("invalid_evidence_reference")
        files[name] = entry["sha256"]
    if not required.issubset(files):
        raise ValueError("missing_evidence")
    intent = json.loads(read(directory / "intent.json", files["intent.json"], 65536).decode("utf-8-sig"))
    if (intent["batch_id"] != sample.batch or intent["target_date"] != sample.day
            or intent["contract_hash"] != CONTRACT or intent["synthetic_test_only"] is not False
            or local(intent["output"], directory=True) != directory):
        raise ValueError("invalid_sample_binding")
    execution = json.loads(read(directory / "execution.json", files["execution.json"], 65536).decode("utf-8-sig"))
    if any(part["file"] not in files for part in execution.get("partial_artifacts", [])):
        raise ValueError("unregistered_partial")


def load_window(window):
    if (not 1 <= len(window) <= 3 or len({s.series for s in window}) != 1
            or len({s.batch for s in window}) != len(window)
            or [s.day for s in window] != sorted({s.day for s in window})):
        raise ValueError("invalid_observation_window")
    for sample in window:
        _preflight(sample)
    selection = {s.day: s.batch for s in window}
    batches = {s.batch: (s.path, s.anchor) for s in window}
    report = load_group(selection, batches) if len(window) > 1 else None
    histories = report.histories if report else (load_history(*batches[window[0].batch]),)
    identities = {}
    for sample, history in zip(window, histories, strict=True):
        if (history["batch_id"] != sample.batch or history["index_sha256"] != sample.anchor
                or history["request_target_date"] != sample.day or history["row_dates_raw"] != [sample.day]
                or history["evidence_integrity_verified"] is not True
                or history["capture_execution_result"] != "PASSED"
                or not history["records"] or history["unique_records"] != len(history["records"])
                or history["received_records"] < len(history["records"])):
            raise ValueError("unverified_sample")
        stamp(history["response_completed_at"])
        for row in history["records"]:
            market, code, name = member(row)
            if (row["row_date_raw"] != sample.day or not row["tags"]
                    or identities.setdefault(code, (market, name)) != (market, name)):
                raise ValueError("conflicting_source_record")
    return report, histories
