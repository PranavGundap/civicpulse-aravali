import unittest
from datetime import timedelta

from src.metrics import calculate_metrics


class TestClosureMetrics(unittest.TestCase):
    def setUp(self):
        # Closed durations are 2, 4, 10 and 20 hours.
        # SLA is 10 hours, so 3 of 4 closed rows meet the SLA.
        self.rows = [
            {"created_at": "2026-01-01T00:00:00", "closed_at": "2026-01-01T02:00:00", "status": "closed"},
            {"created_at": "2026-01-01T00:00:00", "closed_at": "2026-01-01T04:00:00", "status": "CLOSED"},
            {"created_at": "2026-01-01T00:00:00", "closed_at": "2026-01-01T10:00:00", "status": "closed"},
            {"created_at": "2026-01-01T00:00:00", "closed_at": "2026-01-01T20:00:00", "status": "closed"},
            {"created_at": "2026-01-01T00:00:00", "closed_at": None, "status": "open"},
            {"created_at": "2026-01-01T00:00:00", "closed_at": None, "status": "in progress"},
        ]

    def test_all_five_measures(self):
        result = calculate_metrics(self.rows, allowed_time=timedelta(hours=10))

        self.assertEqual(result["volume"], 6)
        self.assertEqual(result["median_time_to_close_hours"], 7.0)
        # Nearest-rank P90 for [2, 4, 10, 20] is the 4th value.
        self.assertEqual(result["p90_time_to_close_hours"], 20.0)
        self.assertEqual(result["open_backlog"], 2)
        self.assertEqual(result["share_closed_within_allowed_time_pct"], 75.0)

    def test_no_closed_rows(self):
        rows = [
            {"created_at": "2026-01-01T00:00:00", "closed_at": None, "status": "open"}
        ]
        result = calculate_metrics(rows, allowed_time=timedelta(hours=10))

        self.assertEqual(result["volume"], 1)
        self.assertIsNone(result["median_time_to_close_hours"])
        self.assertIsNone(result["p90_time_to_close_hours"])
        self.assertEqual(result["open_backlog"], 1)
        self.assertIsNone(result["share_closed_within_allowed_time_pct"])


if __name__ == "__main__":
    unittest.main()
