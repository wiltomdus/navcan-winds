import unittest

import pandas as pd

import analytics as a
from forecasts import normalize
from test_forecasts import document, entry


class AnalyticsTests(unittest.TestCase):
    def setUp(self):
        first = entry(7, [[3000, 350, 50, None], [6000, 90, 10, -5]])
        last = entry(9, [[3000, 10, 50, 0], [9000, None, 0, -10]])
        rows, _, history = normalize("CYYU", [document(1, first, last), document(2, last)],
                                     revisions=True)
        self.data = pd.DataFrame(rows, columns=a.COLUMNS)
        self.history = pd.DataFrame(history, columns=a.HISTORY)

    def test_revisions(self):
        result = a.revisions(self.history)
        self.assertEqual(result.Status.tolist(), ["Changed", "Removed", "Added"])
        self.assertEqual(result["Change " + a.DIRECTION].iloc[0], 20)
        self.assertTrue(result["Change " + a.TEMP].isna().all())
        self.assertEqual(result["First lead (h)"].iloc[0], 17)

    def test_threshold_and_shared_windows(self):
        summary, matches = a.thresholds(self.data, a.SPEED, 50, True)
        self.assertEqual(len(matches), 1)
        self.assertEqual(summary.Percent.tolist(), [100, 0])
        usable = self.data[a.DIRECTION].notna()
        self.assertTrue(a.shared_windows(self.data, usable, 2).empty)
        self.assertEqual(len(a.shared_windows(self.data, self.data[a.SPEED].notna(), 2)), 2)

    def test_components_and_rose(self):
        result = a.components(self.data, 280)
        self.assertEqual(result[a.CROSS].tolist(), [50, 0])
        self.assertEqual(a.components(self.data, 190)[a.HEAD].tolist(), [-50, 0])
        self.assertEqual(a.wind_rose(self.data).loc["N", "≥50"], 1)

    def test_overlaps(self):
        rows = self.data.iloc[[0]].copy()
        later = rows.copy()
        later[a.START] = later[a.START] + pd.Timedelta(hours=1)
        later[a.END] = later[a.END] - pd.Timedelta(hours=1)
        later[a.ISSUED] = later[a.ISSUED] + pd.Timedelta(hours=1)
        later[a.SPEED] = 70
        intervals = a.intervals(pd.concat([rows, later]))
        self.assertEqual([row[a.SPEED] for _, _, row in intervals], [50, 70, 50])
