"""Pinned, read-only historical inputs. Never used for capture or publication writes."""
from hashlib import sha256
import json
from pathlib import Path, PureWindowsPath
import re


def _physical(path, directory=False):
    from overnight_quant.data.baostock_close_sample import _local_path

    result = _local_path(path, directory=directory)
    if not directory and result.stat().st_nlink != 1:
        raise ValueError("history_link_rejected")
    return result


def _logical(value):
    # Do not resolve or stat the original path: its drive need not be mounted.
    raw = str(value).replace("/", "\\")
    path = PureWindowsPath(raw)
    if (not re.fullmatch(r"[A-Za-z]:", path.drive) or not path.root or str(path) != raw
            or any(part.endswith((" ", ".")) or PureWindowsPath(part).is_reserved()
                   or re.search(r'[:*?"<>|\x00-\x1f]', part) for part in path.parts[1:])):
        raise ValueError("invalid_history_reference")
    return Path(raw)


def _unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("duplicate_history_field")
    return dict(pairs)


class Archive:
    def __init__(self, root, anchor, versions):
        self.root = _physical(root, True)
        self.versions = _physical(versions, True)
        index = _physical(self.root / "evidence/history-references.json").read_bytes()
        if sha256(index).hexdigest() != anchor:
            raise ValueError("history_manifest_changed")
        self.entries = {}
        self.directories = set()
        identities = {}
        self.config = {}
        for row in json.loads(index.decode("utf-8-sig"), object_pairs_hook=_unique):
            path = _logical(row["path"])
            digest, size = row["sha256"], row["bytes"]
            if (not re.fullmatch("[a-f0-9]{64}", digest) or type(size) is not int or size < 0
                    or type(row["archive"]) is not bool):
                raise ValueError("invalid_history_identity")
            identity = (digest, size)
            if identities.setdefault(path, identity) != identity:
                raise ValueError("conflicting_history_identity")
            if row["archive"]:
                file = self.root / "history" / (digest + ".bin")
            elif row["section"] == "sdk-archive-only" and path.name == "baostock-0.9.4-py3-none-any.whl":
                file = self.root / "A2.1/history" / path.name
            else:
                continue  # Uncopied audit references are not readable inputs.
            entry = (file, digest, size)
            if self.entries.setdefault(path, entry) != entry or path.is_relative_to(self.versions):
                raise ValueError("conflicting_history_location")
            if row["section"] == "external-config":
                if self.config.setdefault(path.name, path) != path:
                    raise ValueError("ambiguous_history_config")
            self.directories.add(path.parent)
        if not self.entries or any(parent in self.entries for p in self.entries for parent in p.parents):
            raise ValueError("invalid_history_layout")
        for path in self.entries:
            self.read(path)

    def launcher_files(self):
        # Preserve original locations inside historical evidence, including price inputs.
        return {name: (str(self.physical(p) if name == "working.json" else p), self.read(p))
                for name, p in self.config.items()}

    def path(self, value, *, directory=False):
        path = _logical(value)
        if path not in (self.directories if directory else self.entries):
            raise ValueError("unregistered_history_reference")
        return path

    def read(self, value, limit=None):
        file, digest, size = self.entries[self.path(value)]
        if limit is not None and size > limit:
            raise ValueError("history_size_limit")
        with _physical(file).open("rb") as stream:
            data = stream.read(size + 1)
        if len(data) != size or sha256(data).hexdigest() != digest:
            raise ValueError("history_copy_changed")
        return data

    def physical(self, value):
        """For already hash-bound base manifest and calendar consumers only."""
        self.read(value)
        return self.entries[self.path(value)][0]

    def digest(self, path):
        return sha256(self.read(path)).hexdigest()

    def json(self, path, expected=None, *, limit=1048576):
        data = self.read(path, limit)
        if expected is not None and sha256(data).hexdigest() != expected:
            raise ValueError("anchor_mismatch")
        return json.loads(data.decode("utf-8"))

    def files(self, directory):
        return {p.name: self.digest(p) for p in self.entries
                if p.parent == directory and p.name not in ("report.json", "confirmation.json")}


# Set once by the desktop launcher, before Streamlit creates session threads.
_archive = None


def bind(root, anchor, versions):
    global _archive
    if _archive is not None:
        raise ValueError("history_already_bound")
    _archive = Archive(root, anchor, versions)
    return _archive


def current():
    return _archive


def for_index(value):
    if _archive is None:
        return None
    path = _logical(value)
    if path.parent == _archive.versions and re.fullmatch(r"[a-f0-9]{64}\.index\.json", path.name):
        return None  # New ledger entries retain the original on-disk verifier.
    _archive.path(path)
    return _archive
