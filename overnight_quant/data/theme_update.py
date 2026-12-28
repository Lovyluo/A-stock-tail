"""Explicit one-shot THS launch, sealed evidence, and network-free publication recovery."""
from dataclasses import dataclass
from datetime import date, datetime
import json
import os
import re
import subprocess
import sys

from overnight_quant.data import theme_registry as registry, ths_single_sample as ths
from overnight_quant.data.baostock_close_sample import _local_path
from overnight_quant.data.theme_publication import Request, Store, encode, immutable, require
from overnight_quant.data.ths_history_clues import _read

STORE = "THS_UPDATE_STORE"
BASE_SHA = "THS_OBSERVATION_BASE_SHA256"
LAUNCHER = ths.ROOT / "overnight_quant/scripts/run_ths_single_sample_manual.ps1"
_personal = None


@dataclass(frozen=True)
class Offer:
    text: str
    day: str = ""
    request: Request | None = None
    recover: bool = False


def configured(path):
    if STORE not in os.environ:
        return None
    if _personal is not None:
        store = _personal.store
        require(store.directory == _local_path(os.environ[STORE], directory=True)
                and store.base == _local_path(path) and store.anchor == os.environ[BASE_SHA]
                and os.environ.get("THS_UPDATE_ENABLED") == "0", "personal_context_changed")
        return _personal
    return Update(Store(path, os.environ[BASE_SHA], os.environ[STORE]))


def bind_personal(service, head, calendar=None):
    """Opt in once from the loopback launcher, never via a persistent network flag."""
    global _personal
    from overnight_quant.data.theme_personal import Personal
    require(_personal is None and _git("rev-parse", "HEAD") == head
            and not _git("status", "--porcelain") and os.environ.get("THS_UPDATE_ENABLED") == "0"
            and not os.environ.get("THS_UPDATE_PERMISSION"), "invalid_personal_launch")
    service.personal = Personal(service, head, calendar)
    _personal = service


def _git(*args):
    return subprocess.check_output(["git", "-C", str(ths.ROOT), *args], text=True,
                                   timeout=3, creationflags=subprocess.CREATE_NO_WINDOW).strip()


def _shell():
    shell = _local_path(os.environ["THS_UPDATE_PWSH"])
    require(shell.name.casefold() in ("pwsh.exe", "powershell.exe"), "unexpected_shell")
    return shell


def _ready(state):
    _local_path(state, directory=True)
    for name in ("active.lock", "cleanup-incomplete.json"):
        require(not _local_path(state / name, allow_missing_leaf=True).exists(), "cleanup_blocked")


def _check_result(result, req, output, synthetic):
    for key in ("supervisor_process", "process"):
        p = result[key]
        require(p["ok"] is True and p["cleanup_complete"] is True
                and type(p["returncode"]) is int and p["returncode"] == 0
                and p["tree_empty_observed"] is True and p["cleanup_budget_exhausted"] is False,
                "cleanup_unknown")
    require(result["supervisor_cleanup_complete"] is True and result["cleanup_complete"] is True
            and result["status"] == "SAMPLE_PARSED" and result["synthetic_test_only"] is synthetic
            and result["contract_hash"] == ths.CONTRACT and result["approved_sha"] == req.head
            and result["batch_id"] == req.batch and result["target_date"] == req.day
            and result["output"] == str(output) and type(result["requests_attempted"]) is int
            and result["requests_attempted"] == 1 and type(result["actual_http_requests"]) is int
            and result["actual_http_requests"] == (0 if synthetic else 1), "invalid_receipt")


def _entry(directory, name):
    file = _local_path(directory / name)
    with file.open("rb") as stream:
        raw = stream.read(4194305)
    require(len(raw) <= 4194304, "oversized_evidence")
    return dict(file=name, path=str(file), bytes=len(raw), sha256=ths.digest(raw))


def _replay(index, synthetic):
    # Run the existing verifier in a fresh process. No network, subprocesses or capture arguments.
    code = """
import sys
def deny(event, args):
    if event.startswith(('socket.', 'subprocess.')):
        raise RuntimeError('offline_replay_required')
sys.addaudithook(deny)
from overnight_quant.data.ths_single_sample import verify
result = verify(*sys.argv[1:5])
s = result['sample']
if not (result['capture_execution_result'] == 'PASSED' and result['execution_time_verified'] is True
        and result['evidence_integrity_verified'] is True
        and result['synthetic_test_only'] is (sys.argv[5] == 'True')
        and s['received_rows'] == s['readable_attribution_rows'] > 0
        and all(c['source_values']['date'] == sys.argv[6] for c in s['clues'])):
    raise ValueError('replay_failed')
print('verified')
"""
    run = subprocess.run([sys.executable, "-B", "-c", code, index["output"], index["completion_sha256"],
                          index["returned_result"], index["returned_sha256"], str(synthetic), index["day"]],
                         capture_output=True, cwd=ths.ROOT, timeout=15, creationflags=subprocess.CREATE_NO_WINDOW)
    require(run.returncode == 0 and run.stdout.strip() == b"verified", "replay_failed")


class Update:
    personal = None
    synthetic = False
    state = ths.STATE

    def __init__(self, store):
        self.store = store

    def window(self, samples):
        return registry.load_window(samples)

    def offer(self, version):
        if version.pending:
            if not version.seal:
                return Offer("更新已占用或上次结果未确认，不再请求。", version.pending.day)
            return Offer("材料待核验 · 仅可离线恢复，不再请求。", version.pending.day, recover=True)
        if os.environ.get("THS_UPDATE_ENABLED") != "1":
            return Offer("来源更新已关闭，仅检查本地材料。")
        if not os.environ.get("THS_UPDATE_PERMISSION") or not os.environ.get("THS_UPDATE_PERMISSION_SHA256"):
            return Offer("没有本次更新许可，可查看本地历史。")
        path = _local_path(os.environ["THS_UPDATE_PERMISSION"])
        sha = os.environ["THS_UPDATE_PERMISSION_SHA256"]
        require(not path.is_relative_to(ths.ROOT), "external_permission_required")
        doc = json.loads(_read(path, sha, 65536).decode("utf-8-sig"), object_pairs_hook=registry._unique)
        req = Request(doc["target_date"], doc["batch_id"], os.environ["THS_UPDATE_SERIES"],
                      doc["approved_sha"], sha)
        require(date.fromisoformat(req.day).isoformat() == req.day
                and re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", req.batch)
                and re.fullmatch(r"[0-9a-f]{40}", req.head)
                and req.series == version.samples[-1].series, "target_invalid")
        if any(s.day == req.day and s.series == req.series for s in version.samples):
            return Offer("无需更新 · 已有该日期的登记。", req.day)
        require(req.day > version.samples[-1].day and len(version.samples) < 256
                and all(s.batch != req.batch for s in version.samples), "not_new")
        now = datetime.now(ths.CN)
        if now < ths.stamp(doc["window_start"]):
            return Offer("尚未到许可时间。", req.day)
        if now >= ths.stamp(doc["window_end"]):
            return Offer("许可已过期，不能更新。", req.day)
        _local_path(doc["approval_reference"]["local_original_path"])
        output = self.state / req.batch
        ths.check_permission(path, sha, target=req.day, head=req.head, output=output, batch=req.batch,
                             evaluated_at=now)
        _ready(self.state)
        _local_path(self.state / "intents", directory=True)
        if any(_local_path(p, allow_missing_leaf=True).exists()
               for p in (output, self.state / "intents" / (req.batch + ".json"))):
            return Offer("许可已使用或批次已占用，不再请求。", req.day)
        require(_shell().name.casefold() == "pwsh.exe"
                and _local_path(sys.executable).name.casefold() == "python.exe", "unexpected_runtime")
        _local_path(LAUNCHER)
        require(_git("rev-parse", "HEAD") == req.head and not _git("status", "--porcelain"),
                "wrong_worktree")
        return Offer("单次许可 · 同花顺历史归因，仅限个人内部研究。", req.day, req)

    def _arguments(self, req):
        return ["-Execute", "-Approval", str(_local_path(os.environ["THS_UPDATE_PERMISSION"])),
                "-ApprovalSha", req.approval]

    def start(self, version, req):
        require(req and self.offer(version).request == req, "offer_changed")
        return self._dispatch(version, req, self._arguments(req))

    def _dispatch(self, version, req, arguments, env=None):
        latest = next(iter(registry.windows(version.samples).values()))
        self.window(latest)
        for sample in version.samples:
            if sample not in latest:
                self.window((sample,))
        output = self.state / req.batch
        args = [str(_shell()), "-NoLogo", "-NoProfile", "-NonInteractive", "-File", str(LAUNCHER),
                "-TargetDate", req.day, "-ApprovedSha", req.head, "-BatchId", req.batch,
                "-Output", str(output), "-PythonPath", sys.executable, *arguments]
        require(("-Execute" in args) is not self.synthetic, "wrong_launch_mode")
        if env is not None:
            require(self.personal is not None and self.store.current() == version, "registration_changed")
            doc = json.loads(_read(_local_path(self.store.files / (req.batch + ".consent.json")),
                                    req.approval, 65536))
            require(ths.stamp(doc["window_start"]) <= datetime.now(ths.CN) < ths.stamp(doc["window_end"]),
                    "confirmation_expired")
        self.store.claim(version, req)
        # The versioned launcher owns the entire timed process tree. Never restart or kill it on a UI rerun.
        run = subprocess.run(args, cwd=ths.ROOT, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW,
                             env=env)
        returned = self.store.files / (version.anchor + ".returned.json")
        returned_sha = immutable(returned, run.stdout)
        require(run.returncode == 0, "launcher_failed")
        result = json.loads(run.stdout)
        _check_result(result, req, output, self.synthetic)
        _ready(self.state)
        names = ["intent.json", "request.json", "response.json", "response-bytes.json",
                 "execution.json", "completion.json", "python-result.json"]
        for part in result["partial_artifacts"]:
            require(re.fullmatch(r"received-[0-9]{7}\.json", part["file"]), "invalid_partial")
            names.append(part["file"])
        index = dict(output=str(output), files=[_entry(output, name) for name in names],
                     completion_sha256=result["completion_sha256"], returned_result=str(returned),
                     returned_sha256=returned_sha, day=req.day, synthetic_test_only=self.synthetic)
        seal = immutable(self.store.files / (version.anchor + ".index.json"), encode(index))
        self.store.seal(version, req, seal)
        return self.recover(self.store.current())

    def recover(self, pending):
        """No dispatch path. Reuse only original receipt anchors, even after a restart."""
        req = pending.pending
        require(req and pending.seal and self.store.current() == pending, "no_confirmed_receipt")
        _ready(self.state)
        path = _local_path(self.store.files / (pending.anchor + ".index.json"))
        index = json.loads(_read(path, pending.seal, 262144))
        output = _local_path(self.state / req.batch, directory=True)
        require(index["output"] == str(output) and index["day"] == req.day
                and index["synthetic_test_only"] is self.synthetic, "wrong_evidence")
        returned = _read(_local_path(index["returned_result"]), index["returned_sha256"], 262144)
        _check_result(json.loads(returned), req, output, self.synthetic)
        for entry in index["files"]:
            require(_entry(output, entry["file"]) == entry, "evidence_changed")
        intent = json.loads((output / "intent.json").read_bytes())
        require(intent["approved_sha"] == req.head and intent["synthetic_test_only"] is self.synthetic
                and (self.synthetic or intent["approval_sha256"] == req.approval), "intent_mismatch")
        _replay(index, self.synthetic)
        item = registry.Sample(req.series, req.day, req.batch, str(path), pending.seal)
        _ready(self.state)
        return self.store.publish(pending, item, self.window)
