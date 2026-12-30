"""Regression tests for OctoDesk's rolling hourly entry cap."""
import unittest
from datetime import datetime, timezone

from octodesk_paper_trader import _prune_recent_trades


class HourlyTradeCapTests(unittest.TestCase):
    def test_counts_last_hour_and_preserves_same_day_history(self):
        now = datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc).timestamp()
        three_hours_ago = now - 3 * 3600
        thirty_minutes_ago = now - 1800
        state = {"trade_timestamps": [three_hours_ago, thirty_minutes_ago]}
        self.assertEqual(_prune_recent_trades(state, now), 1)
        self.assertEqual(state["trade_timestamps"], [three_hours_ago, thirty_minutes_ago])

    def test_empty_history(self):
        self.assertEqual(_prune_recent_trades({}, 1_798_000_000.0), 0)

    def test_removes_previous_day_future_and_invalid_timestamps(self):
        now = datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc).timestamp()
        previous_day = now - 15 * 3600
        state = {"trade_timestamps": [previous_day, now - 10, now + 60, "bad", None]}
        self.assertEqual(_prune_recent_trades(state, now), 1)
        self.assertEqual(state["trade_timestamps"], [now - 10])


if __name__ == "__main__":
    unittest.main()
