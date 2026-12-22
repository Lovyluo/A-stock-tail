"""Local, append-only observations. The external journal is the publication boundary."""
from contextlib import closing, contextmanager
from dataclasses import dataclass
import json
import os
import sqlite3
from uuid import uuid4

from overnight_quant.data import theme_registry as registry
from overnight_quant.data.baostock_close_sample import _local_path
from overnight_quant.data.ths_history_clues import _read
from overnight_quant.data.ths_single_sample import ROOT, digest


def require(ok, error):
    if not ok:
        raise ValueError(error)


def encode(doc):
    return json.dumps(doc, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()


def immutable(path, raw):
    """Publish only complete bytes, without ever replacing an existing file."""
    _local_path(path.parent, directory=True)
    temp = path.with_name(uuid4().hex + ".tmp")
    with temp.open("xb") as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())
    try:
        os.link(temp, path)
    except FileExistsError:
        require(_read(_local_path(path), digest(raw), len(raw)) == raw, "immutable_conflict")
    finally:
        temp.unlink()
    return digest(raw)


@dataclass(frozen=True)
class Request:
    day: str
    batch: str
    series: str
    head: str
    approval: str


@dataclass(frozen=True)
class Version:
    anchor: str
    samples: tuple[registry.Sample, ...]
    pending: Request | None = None
    seal: str | None = None


def _snapshot(path, expected):
    path = _local_path(path)
    raw = _read(path, expected, 262144)
    samples = registry.read_registry(path)
    require(_read(path, expected, 262144) == raw, "snapshot_changed")
    return samples


class Store:
    def __init__(self, base, anchor, directory):
        self.base = _local_path(base)
        self.anchor = anchor
        self.directory = _local_path(directory, directory=True)
        require(not self.directory.is_relative_to(ROOT)
                and not self.base.is_relative_to(self.directory), "external_store_required")
        self.db = self.directory / "anchors.sqlite"
        self.files = self.directory / "versions"

    def install(self):
        """Explicit, once, offline. Never initialize or reset on a dashboard read."""
        samples = _snapshot(self.base, self.anchor)
        for item in samples:
            registry.load_window((item,))
        require(not any(self.directory.iterdir()), "new_directory_required")
        self.files.mkdir()
        self.db.touch(exist_ok=False)
        with self.transaction(write=True) as db:
            db.execute("CREATE TABLE origin (anchor TEXT NOT NULL)")
            db.execute("INSERT INTO origin VALUES (?)", (self.anchor,))
            db.execute("""CREATE TABLE updates (
                parent TEXT PRIMARY KEY, day TEXT UNIQUE NOT NULL, batch TEXT UNIQUE NOT NULL,
                series TEXT NOT NULL, head TEXT NOT NULL, approval TEXT UNIQUE NOT NULL,
                seal TEXT, published TEXT UNIQUE)""")

    def baseline(self):
        return _snapshot(self.base, self.anchor)

    @contextmanager
    def transaction(self, *, write=False):
        _local_path(self.files, directory=True)
        uri = _local_path(self.db).as_uri() + "?mode=rw"
        with closing(sqlite3.connect(uri, uri=True, timeout=2)) as db, db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db

    def _version(self, db):
        require(db.execute("SELECT anchor FROM origin").fetchall() == [(self.anchor,)], "base_changed")
        items = self.baseline()
        current = Version(self.anchor, items)
        for parent, day, batch, series, head, approval, seal, published in db.execute(
                "SELECT parent,day,batch,series,head,approval,seal,published FROM updates ORDER BY rowid"):
            req = Request(day, batch, series, head, approval)
            require(current.pending is None and parent == current.anchor
                    and series == items[-1].series and day > items[-1].day, "broken_lineage")
            if published is None:
                current = Version(parent, items, req, seal)
                continue
            require(seal is not None, "missing_seal")
            marker = self.directory / (parent + ".next")
            _read(_local_path(marker), digest(published.encode()), 64)
            updated = _snapshot(self.files / (published + ".json"), published)
            require(updated[:-1] == items and updated[-1].day == day and updated[-1].batch == batch
                    and updated[-1].series == series and updated[-1].anchor == seal
                    and updated[-1].path == str(self.files / (parent + ".index.json")), "registration_rollback")
            items = updated
            current = Version(published, items)
        # A restored older database must not silently hide a later committed snapshot.
        if current.pending is None:
            marker = self.directory / (current.anchor + ".next")
            require(not _local_path(marker, allow_missing_leaf=True).exists(), "stale_ledger")
        return current

    def current(self):
        with self.transaction() as db:
            return self._version(db)

    def claim(self, previous, req):
        # Commit before starting PowerShell. Refresh, disconnect and process loss cannot refund it.
        with self.transaction(write=True) as db:
            require(self._version(db) == previous and previous.pending is None, "already_claimed")
            require(req.day > previous.samples[-1].day and req.series == previous.samples[-1].series
                    and all(s.batch != req.batch for s in previous.samples), "invalid_append")
            db.execute("INSERT INTO updates VALUES (?,?,?,?,?,?,NULL,NULL)",
                       (previous.anchor, req.day, req.batch, req.series, req.head, req.approval))

    def seal(self, previous, req, anchor):
        with self.transaction(write=True) as db:
            require(self._version(db) == Version(previous.anchor, previous.samples, req), "claim_changed")
            db.execute("UPDATE updates SET seal=? WHERE parent=?", (anchor, previous.anchor))

    def publish(self, pending, item, check_window):
        req = pending.pending
        require(req and pending.seal and (item.day, item.batch, item.series) ==
                (req.day, req.batch, req.series), "unsealed_append")
        items = (*pending.samples, item)
        raw = encode({"version": "ths_observation_series_v1", "samples": [
            dict(series=s.series, date=s.day, batch_id=s.batch, index_path=s.path, index_sha256=s.anchor)
            for s in items]})
        anchor = digest(raw)
        snapshot = self.files / (anchor + ".json")
        immutable(snapshot, raw)
        require(_snapshot(snapshot, anchor) == items, "snapshot_mismatch")
        window = next(iter(registry.windows(items).values()))
        check_window(window)
        # A staged file is invisible until the independent journal commits. Roll back on re-read failure.
        with self.transaction(write=True) as db:
            require(self._version(db) == pending, "changed_before_publish")
            immutable(self.directory / (pending.anchor + ".next"), anchor.encode())
            db.execute("UPDATE updates SET published=? WHERE parent=?", (anchor, pending.anchor))
            require(self._version(db) == Version(anchor, items), "publication_changed")
            check_window(window)
            require(self._version(db) == Version(anchor, items), "changed_during_reload")
        return Version(anchor, items)
