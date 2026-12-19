import importlib
import unittest

from lab import state

evaluate = importlib.import_module("scripts.08_evaluate")


class EvaluationQuestionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.questions = {q["id"]: q for q in evaluate.load_questions()}

    def test_direct_earnings_set_is_separate_and_transcript_grounded(self):
        earnings = [q for q in self.questions.values() if q["benchmark"] == "earnings_facts"]
        self.assertEqual({q["id"] for q in earnings}, {f"E{i}" for i in range(1, 10)})
        for question in earnings:
            self.assertEqual(question["suite"], ["main", "scope"])
            self.assertEqual(len(question["expected_evidence"]), 1)
            transcript = question["expected_evidence"][0].removesuffix(".txt")
            self.assertEqual(question["expected_scope"], [transcript])
            self.assertTrue((state.CORPUS / f"{transcript}.txt").is_file())

    def test_legacy_roster_rubrics_measure_what_the_questions_ask(self):
        q1 = self.questions["Q1"]
        self.assertEqual(len(q1["expected_answer"]), 8)
        self.assertTrue(all("answered his question" in item for item in q1["expected_answer"]))

        q3 = self.questions["Q3"]
        self.assertTrue(q3["complete_list"])
        self.assertEqual(len(q3["expected_answer"]), 7)
        self.assertFalse(any("Satya Nadella only" in item for item in q3["expected_answer"]))

        q5 = self.questions["Q5"]
        self.assertEqual(len(q5["expected_answer"]), 1)
        self.assertIn("Microsoft acquired GitHub", q5["expected_answer"][0])
        self.assertNotIn("Kash Rangan", q5["expected_answer"][0])

    def test_ambiguous_legacy_keys_include_supported_scope(self):
        self.assertIn("whenever Keith Weiss appears", self.questions["L5"]["expected_answer"][0])
        self.assertIn("Mark Murphy", self.questions["L9"]["expected_answer"])
        self.assertTrue(any("through at least fiscal year-end" in item
                            for item in self.questions["L16"]["expected_answer"]))


if __name__ == "__main__":
    unittest.main()
