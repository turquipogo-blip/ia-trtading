"""Regression tests for OctoDesk's rolling hourly entry cap."""
import unittest
from datetime import datetime, timezone

from octodesk_paper_trader import _prune_recent_trades


class HourlyTradeCapTests(unittest.TestCase):
    def test_counts_only_last_hour(self):
        now = datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc).timestamp()
        state = {"trade_timestamps": [now - 3601, now - 1800, now - 60, now]}
        self.assertEqual(_prune_recent_trades(state, now), 3)
        self.assertEqual(state["trade_timestamps"], [now - 1800, now - 60, now])

    def test_empty_history(self):
        self.assertEqual(_prune_recent_trades({}, 1_798_000_000.0), 0)

    def test_future_and_invalid_timestamps_are_removed(self):
        now = datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc).timestamp()
        state = {"trade_timestamps": [now - 10, now + 60, "bad", None]}
        self.assertEqual(_prune_recent_trades(state, now), 1)
        self.assertEqual(state["trade_timestamps"], [now - 10])


if __name__ == "__main__":
    unittest.main()
