"""TEST_ONLY. No live documents, system calendar, sources or child services."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, datetime, timedelta
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Barrier
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from overnight_quant.data import theme_personal as personal, theme_update as update, ths_single_sample as ths
from overnight_quant.data.theme_publication import Store, encode
from overnight_quant.tests.fixtures.theme_update_demo import Demo


class PersonalTests(unittest.TestCase):
    now = datetime(2025, 1, 5, 10, tzinfo=ths.CN)
    target = date(2025, 1, 3)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        manifest = self.root / "base.json"
        manifest.write_bytes(encode(dict(version="ths_observation_series_v1", samples=[
            dict(series="TEST_ONLY", date="2024-12-30", batch_id="test-only", index_path="unused",
                 index_sha256="0" * 64)])))
        folder = self.root / "test"
        folder.mkdir()
        self.store = Store(manifest, ths.digest(manifest.read_bytes()), folder)
        with patch.object(update.registry, "load_window"):
            self.store.install()
        self.service = Demo(self.store, self.root / "fixture", self.target.isoformat(), "a" * 40)
        (self.service.state / "intents").mkdir(parents=True)
        self.version = self.store.current()
        self.flow = personal.Personal(self.service, self.service.head, None)
        self.service.personal = self.flow
        self.review = self.flow.review(self.version, self.now)

    def calendar(self, flags, **extra):
        first = date(2024, 12, 31)
        rows = [[(first + timedelta(days=i)).isoformat(), f] for i, f in enumerate(flags)]
        path = self.root / "TEST_ONLY-calendar.json"
        doc = dict(error_code="0", fields=["calendar_date", "is_trading_day"], synthetic_test_only=True,
                   parameters=dict(start_date=rows[0][0], end_date=rows[-1][0]), rows=rows)
        path.write_bytes(encode(doc | extra))
        return path, ths.digest(path.read_bytes())

    def test_calendar_mode_and_source_bound_to_service(self):
        regular = personal.Personal(update.Update(self.store), self.service.head, self.calendar("10110"))
        with self.assertRaisesRegex(ValueError, "calendar_mode_mismatch"):
            regular.review(self.version, self.now)
        self.flow.calendar = regular.calendar
        self.assertEqual(self.flow.review(self.version, self.now).choices.automatic, self.target)
        for marker in (0, 1, "true", "false", None):
            for flow in (regular, self.flow):
                flow.calendar = self.calendar("10110", synthetic_test_only=marker)
                with self.assertRaisesRegex(ValueError, "calendar_mode_mismatch"):
                    flow.choices(self.version, self.now)

        # TEST_ONLY shape of the archived, unmarked SDK return. Never dispatch.
        path, _ = self.calendar("10110")
        doc = json.loads(path.read_bytes())
        del doc["synthetic_test_only"]
        doc.update(representation="SDK_RETURNED_UNMODIFIED", at=self.now.isoformat(), clock=1.0, error_msg="success")
        path.write_bytes(encode(doc))
        regular.calendar = self.flow.calendar = path, ths.digest(path.read_bytes())
        self.assertEqual(regular.choices(self.version, self.now).automatic, self.target)
        with self.assertRaisesRegex(ValueError, "calendar_mode_mismatch"):
            self.flow.choices(self.version, self.now)
        for fault in (dict(synthetic_test_only=True), dict(representation="TEST_ONLY"),
                      dict(source="other"), dict(rows=doc["rows"][1:]), dict(clock=None)):
            path.write_bytes(encode(doc | fault))
            regular.calendar = path, ths.digest(path.read_bytes())
            with self.assertRaises(ValueError):
                regular.review(self.version, self.now)

    def test_all_closed_requires_both_ends_of_candidate_range(self):
        self.flow.calendar = self.calendar("00000")
        closed = self.flow.choices(self.version, self.now)
        self.assertIsNone(closed.automatic)
        self.assertTrue(closed.current)
        with self.assertRaisesRegex(ValueError, "already_current"):
            self.flow.review(self.version, self.now)
        # If the first candidate is uncovered, a closed suffix does not prove current.
        early = replace(closed, latest=closed.latest - timedelta(days=1))
        self.assertFalse(early.current)
        self.assertTrue(early.accepts(closed.latest))
        self.flow.calendar = self.calendar("0000")
        partial = self.flow.review(self.version, self.now).choices
        self.assertFalse(partial.current)
        self.assertTrue(partial.accepts(self.now.date() - timedelta(days=1)))

    def test_year_holiday_weekend_no_weekday_guess(self):
        for flags, expected in [("10000", date(2024, 12, 31)), ("10110", self.target),
                                ("10001", date(2025, 1, 4))]:
            known = personal.dates("2024-12-30", self.now.date(), self.calendar(flags), synthetic=True)
            self.assertEqual(known.automatic, expected)
            self.assertTrue(known.accepts(expected))
            self.assertFalse(known.accepts(date(2025, 1, 1)))
            self.assertTrue(replace(known, latest=expected).current)

    def test_partial_manual_never_today_duplicate_or_known_closure(self):
        choice = personal.dates("2024-12-30", self.now.date(), self.calendar("10"), synthetic=True)
        self.assertIsNone(choice.automatic)
        self.assertTrue(choice.accepts(self.target))
        for day in (choice.today, choice.latest, date(2025, 1, 1), choice.today + timedelta(days=1)):
            self.assertFalse(choice.accepts(day))

    def test_bad_calendar_not_manual_fallback(self):
        path, anchor = self.calendar("10x0")
        for digest in (anchor, "0" * 64):
            with self.assertRaises(ValueError):
                personal.dates("2024-12-30", self.now.date(), (path, digest), synthetic=True)

    def test_cancel_refresh_expiry_midnight_restart_and_snapshot_change(self):
        self.assertEqual(self.store.current(), self.version)
        self.assertFalse(list(self.store.files.iterdir()))
        for now in (self.now + timedelta(seconds=120), self.now - timedelta(seconds=1)):
            self.assertFalse(self.flow.valid(self.review, self.version, now))
        late = self.now.replace(hour=23, minute=59, second=50)
        self.assertFalse(self.flow.valid(self.flow.review(self.version, late), self.version,
                                         late + timedelta(seconds=11)))
        self.assertFalse(personal.Personal(self.service, self.service.head, None).valid(
            self.review, self.version, self.now))
        self.assertFalse(self.flow.valid(self.review, replace(self.version, anchor="b"*64), self.now))

    def test_one_pending_claim_and_child_binding(self):
        barrier = Barrier(2)
        dispatched = []

        def dispatch(version, req, args, env):
            self.assertNotIn("-Execute", args)
            self.assertIn("-Fixture", args)
            barrier.wait(timeout=10)
            self.store.claim(version, req)
            dispatched.append((req, env))

        def click(review):
            try:
                self.flow.confirm(review, self.version, self.target)
            except ValueError:
                return False
            return True

        # Local views only: restoring the process environment drops inherited empty values on Windows.
        local = SimpleNamespace(environ={update.STORE: str(self.store.directory),
                                         update.BASE_SHA: self.store.anchor, "THS_UPDATE_ENABLED": "0"})
        with (patch.object(update, "os", local), patch.object(personal, "os", local),
              patch.object(update, "_personal", self.service),
              patch.object(update, "_git", side_effect=lambda arg, *_: self.service.head if arg == "rev-parse" else ""),
              patch.object(update, "_shell", return_value=Path("pwsh.exe")),
              patch.object(personal, "datetime") as clock,
              patch.object(self.service, "_dispatch", side_effect=dispatch)):
            clock.now.return_value = self.now
            with ThreadPoolExecutor(2) as pool:
                self.assertEqual(sum(pool.map(click, [self.review, self.flow.review(self.version, self.now)])), 1)
            self.assertFalse(click(self.review))
            self.assertEqual(len(dispatched), 1)
            req, env = dispatched[0]
            path = self.store.files / (req.batch + ".consent.json")
            self.assertEqual(json.loads(path.read_bytes())["status"], "TEST_ONLY")
            params = dict(target=req.day, head=req.head, output=self.service.state / req.batch,
                          batch=req.batch, evaluated_at=self.now, synthetic=True)
            with patch.object(ths, "os", SimpleNamespace(environ=env)):
                self.assertEqual(ths.check_permission(path, req.approval, **params)["schema"], ths.PERSONAL)
                for invalid in (dict(synthetic=False), dict(evaluated_at=self.now + timedelta(seconds=120)),
                                dict(head="b"*40), dict(target="2025-01-02"), dict(batch="other")):
                    with self.assertRaises(ValueError):
                        ths.check_permission(path, req.approval, **(params | invalid))
                self.store.seal(self.version, req, "c" * 64)
                with self.assertRaisesRegex(ValueError, "claim_mismatch"):
                    ths.check_permission(path, req.approval, **params)
                env.pop("THS_CONFIRM_PROOF")
                with self.assertRaisesRegex(ValueError, "confirmation_invalid"):
                    ths.check_permission(path, req.approval, **params)

    def test_inheriting_child_keeps_native_empty_after_binding_test(self):
        # Supply a native empty entry on process creation; never pass env to its children.
        script = """
import os, subprocess, sys
from overnight_quant.tests.test_theme_personal import PersonalTests
def check():
    assert os.environ['PERSONAL_TEST_EMPTY'] == ''
    subprocess.check_call([sys.executable, '-I', '-B', '-c',
                           "import os; assert os.environ['PERSONAL_TEST_EMPTY'] == ''"])
check()
PersonalTests('test_one_pending_claim_and_child_binding').debug()
check()
"""
        child = subprocess.run([sys.executable, "-B", "-c", script], cwd=ths.ROOT,
                               env=dict(os.environ, PERSONAL_TEST_EMPTY=""), timeout=30,
                               capture_output=True, text=True)
        self.assertEqual(child.returncode, 0, child.stderr)
