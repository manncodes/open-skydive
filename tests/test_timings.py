import unittest
from benchmarks.report import EXAMPLE, load, summarize, desktop_results


class TimingTests(unittest.TestCase):
    def test_published_desktop_results(self):
        results = desktop_results()
        self.assertEqual(set(results), {"Q4", "Q5", "Q6", "Q8"})
        self.assertEqual(
            [str(results[q][1]) for q in sorted(results)], ["44.766", "49.173", "67.532", "64.594"]
        )
        self.assertEqual(results["Q4"][2:], (4, 5))
        self.assertEqual(results["Q5"][2:], (15, 15))
        self.assertEqual(results["Q8"][2:], (15, 15))

    def test_published_run(self):
        s = summarize(load(EXAMPLE))
        self.assertEqual((s["tasks"], s["decisions"], s["inputs"]), (5, 100, 179))
        self.assertEqual((s["waits"], s["failed"], s["shell_ok"]), (15, 16, 9))
        self.assertEqual(s["seconds"], 482.968)
        self.assertEqual(round(s["input_hz"], 3), 0.371)
        self.assertEqual(s["clicks"], 23)
        self.assertEqual(round(s["mean_ms"]), 3115)
        self.assertEqual(round(s["tokens_per_s"]), 186)
        self.assertEqual(round(s["prefill_ms"]), 1339)
        self.assertEqual(round(s["decode_ms"]), 985)
        self.assertAlmostEqual(s["planning_ms"] + s["execution_ms"], s["mean_ms"])

    def test_bad_clock(self):
        sample = load(EXAMPLE)
        sample[0]["decision_ms"] = 0
        with self.assertRaises(ValueError):
            summarize(sample)

    def test_no_clicks(self):
        sample = load(EXAMPLE)
        for row in sample:
            row["single_click_end_ms"] = ""
        self.assertNotIn("mean_ms", summarize(sample))

    def test_missing_decision(self):
        sample = load(EXAMPLE)
        with self.assertRaises(ValueError):
            summarize(sample[:5] + sample[6:])
