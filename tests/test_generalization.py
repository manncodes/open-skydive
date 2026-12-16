"""Check that scoring distinguishes finished work, early stops, retries and late edits."""

import unittest
from benchmarks.writing import CASES, HINT, sources
from open_skydive.quality import LITERAL, OPEN, _SINGLE_LIST, capability_list, guided_task
from benchmarks.score_writing import score


def observation(step, text="", case="story", data=None):
    files = {k: [v, len(v.encode()), 0] for k, v in {**sources(case), **(data or {})}.items()}
    return dict(files=files, editor=text, title='"*Untitled Document 1 - gedit"', step=step)


def result(samples, case="story", status="Agent reported success"):
    return score(
        dict(case=case, samples=samples, steps=samples[-1]["step"], status=status, elapsed=1)
    )


class Generalization(unittest.TestCase):
    story = "A kite got lost above the rooftops. A crow showed it the winding way. Home at last, it slept."

    def test_no_fast_paths(self):
        for key, c in CASES.items():
            with self.subTest(key=key):
                for pattern in (OPEN, LITERAL, _SINGLE_LIST):
                    self.assertIsNone(pattern.fullmatch(c.task))
                self.assertFalse(capability_list(c.task))
                self.assertEqual(guided_task(c.task, None), c.task)
                for name in [*sources(key), *c.outputs]:
                    self.assertNotIn(name, HINT)

    def test_agent_claim_is_not_evidence(self):
        row = result([observation(1)])
        self.assertFalse(row["success"])
        self.assertIsNone(row["first_match"])

    def test_completion_can_be_undone(self):
        wrong = self.story[:-1] + "\n" + self.story
        row = result([observation(1, self.story), observation(2, wrong), observation(3, wrong)])
        self.assertEqual(row["first_match"], 1)
        self.assertEqual(row["changed_after_match"], 1)
        self.assertIn("no obvious loop", row["misses"])
        self.assertFalse(row["success"])

    def test_step_limit_is_not_a_stop(self):
        row = result([observation(15, self.story)], status="Step limit reached")
        self.assertFalse(row["success"])
        self.assertEqual(row["first_match"], 15)

    def test_verification_and_rewrite(self):
        good = [observation(1), observation(2, self.story), observation(3, self.story)]
        checked = result(good + [observation(4, self.story)])
        self.assertTrue(checked["success"])
        self.assertEqual(checked["extra_turns"], 1)
        self.assertEqual(checked["changed_after_match"], 0)
        edited = result(good + [observation(4, self.story.replace("crow", "robin"))])
        self.assertEqual(edited["changed_after_match"], 1)

    def test_preserve_input_and_correct_math(self):
        row = {
            "Reports/restock.txt": "Restock Mug first because its 15 units were the highest total."
        }

        def check():
            return result([observation(1, case="sales", data=row)], case="sales")

        self.assertTrue(check()["success"])
        row["orders.csv"] = "overwritten"
        self.assertFalse(check()["success"])
        row.pop("orders.csv")
        row["Reports/restock.txt"] = "Restock Mug first because its 7 units were the highest total."
        self.assertFalse(check()["success"])

    def test_visible_output_required(self):
        data = {
            "museum.html": "<title>Starlight</title><h1>Starlight</h1><ul><li>Rockets</li><li>Mars</li><li>Moon dust</li></ul>"
        }
        page = observation(2, case="museum", data=data)
        self.assertFalse(result([page], case="museum")["success"])
        page["title"] = "Starlight - Google Chrome"
        self.assertTrue(result([page], case="museum")["success"])


if __name__ == "__main__":
    unittest.main()
