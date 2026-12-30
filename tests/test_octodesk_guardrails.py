"""Regression tests for OctoDesk's daily paper-entry cap."""
import unittest
from datetime import datetime, timezone

from octodesk_paper_trader import _count_trades_today


class DailyTradeCapTests(unittest.TestCase):
    def test_counts_only_current_utc_day(self):
        now = datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc).timestamp()
        midnight = datetime(2026, 12, 30, 0, 0, tzinfo=timezone.utc).timestamp()
        state = {"trade_timestamps": [midnight - 1, midnight, midnight + 60, now, now + 60, "bad"]}
        self.assertEqual(_count_trades_today(state, now), 3)

    def test_empty_history(self):
        self.assertEqual(_count_trades_today({}, 1_798_000_000.0), 0)

    def test_utc_boundary(self):
        now = datetime(2026, 12, 31, 0, 1, tzinfo=timezone.utc).timestamp()
        previous_day = datetime(2026, 12, 30, 23, 59, tzinfo=timezone.utc).timestamp()
        current_day = datetime(2026, 12, 31, 0, 0, tzinfo=timezone.utc).timestamp()
        self.assertEqual(_count_trades_today({"trade_timestamps": [previous_day, current_day]}, now), 1)


if __name__ == "__main__":
    unittest.main()
