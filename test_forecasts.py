import json
import unittest
from datetime import UTC, datetime

from forecasts import normalize, summarize


def entry(hour, rows):
    stamp = f"2024-12-14T{hour:02}:00:00+00:00"
    return {"text": json.dumps(["FB", "CWAO", stamp, None, None,
                                "2024-12-15T00:00:00Z", "2024-12-15T12:00:00Z", rows])}


def document(identifier, *entries):
    return {"_id": identifier, "RAW": {"data": [{"data": list(entries)}]}}


class ForecastTests(unittest.TestCase):
    def test_latest_complete_bulletin(self):
        old = entry(7, [[3000, 270, 15, 1], [6000, 280, 30, -5]])
        new = entry(9, [[3000, 90, 0, None]])
        rows, skipped = normalize("CYYU", [document(1, old, new), document(2, old, {})])
        self.assertEqual(skipped, 1)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][2], datetime(2024, 12, 15, tzinfo=UTC))
        self.assertEqual(rows[0][-3:], (0, None, None))

    def test_ties_and_zero_temperature(self):
        first = entry(9, [[3000, 10, 5, None]])
        last = entry(9, [[3000, 350, 20, 0]])
        rows, _ = normalize("CYYU", [document(2, first, last), document(1, first)])
        self.assertEqual(rows[0][-3:], (20, 350, 0))

    def test_statistics(self):
        result = summarize([10, 20])
        self.assertEqual(result["Mean"], 15)
        self.assertEqual(result["Variance"], 25)
        self.assertAlmostEqual(summarize([350, 10], True)["Circular mean (°)"], 0)
        self.assertIsNone(summarize([90, 270], True)["Circular mean (°)"])
        self.assertEqual(summarize([]), {"Count": 0})


if __name__ == "__main__":
    unittest.main()
