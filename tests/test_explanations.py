import unittest

from app.explanations import extract_explanations


class ExplanationImporterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.items = extract_explanations()

    def test_extracts_all_explanations_in_order(self):
        self.assertEqual([item["number"] for item in self.items], list(range(1, 121)))

    def test_all_answers_are_valid(self):
        self.assertTrue(all(item["answer"] in "ABCD" for item in self.items))

    def test_representative_answers(self):
        expected = {1: "D", 26: "C", 55: "A", 71: "A", 100: "A", 120: "B"}
        for number, answer in expected.items():
            self.assertEqual(self.items[number - 1]["answer"], answer)

    def test_explanations_contain_meaningful_text(self):
        self.assertTrue(all(len(item["explanation"]) >= 20 for item in self.items))
        self.assertIn("故正确答案为", self.items[0]["explanation"])


if __name__ == "__main__":
    unittest.main()
