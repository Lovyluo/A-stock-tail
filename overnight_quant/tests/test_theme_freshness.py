"""Offline display checks. Dates are sample labels, not a trading calendar."""
import builtins
from datetime import date
import sys
import unittest
from unittest.mock import Mock, patch

from overnight_quant.ui.frozen_close_research import _chart
from overnight_quant.ui.theme_changes import _freshness


def sample(day, received="2027-01-01T16:01:02+00:00"):
    return {"request_target_date": day, "response_completed_at": received}


class ThemeFreshnessTests(unittest.TestCase):
    def test_age_uses_label_not_receipt_and_receipt_uses_beijing(self):
        label, receipt, gap = _freshness([sample("2026-12-31")], date(2027, 1, 3))
        self.assertIn("距今 3 个自然日", label)
        self.assertIn("2027-01-02 00:01:02", receipt)
        self.assertFalse(gap)

    def test_window_gaps_across_year_are_not_trading_day_claims(self):
        dates = ["2026-12-29", "2026-12-31", "2027-01-03"]
        label, _, gap = _freshness([sample(d) for d in dates], date(2027, 1, 3))
        self.assertIn("距今 0 个自然日", label)
        self.assertEqual(gap, "12-30、01-01 至 01-02 未纳入本窗口，不推定交易日连续。")

    def test_future_or_naive_time_not_reported_as_fresh(self):
        label, receipt, gap = _freshness(
            [sample("2026-12-31"), sample("2027-01-01", "2027-01-02T00:01:02")], date(2026, 12, 31))
        self.assertIn("晚于今天", label)
        self.assertIn("时区不明", receipt)
        self.assertFalse(gap)

    def test_chart_joins_pandas_import_before_altair_and_keeps_all_points(self):
        # Check the synchronization even if a previous test has warmed sys.modules.
        original = builtins.__import__
        imports = []

        def observe(name, *args, **kwargs):
            module = original(name, *args, **kwargs)
            if sys._getframe(1).f_code is _chart.__code__:
                imports.append(name)
                if name == "pandas":
                    self.assertIsNotNone(module.Timestamp)
            return module

        rows = [{"date": f"2026-01-{i:02}", "close": str(i), "tradestatus": "0"}
                for i in range(1, 22)]
        st = Mock()
        with patch("builtins.__import__", observe):
            _chart(st, "TEST_ONLY", rows, range(100, 121))
        self.assertLess(imports.index("pandas"), imports.index("altair"))
        chart = st.altair_chart.call_args.args[0]
        points = chart.to_dict()["data"]["values"]
        self.assertEqual(points, [
            {"date": row["date"][5:], "index": i, "close": row["close"], "status": "0"}
            for i, row in enumerate(rows, 100)
        ])
