import unittest
from pathlib import Path

from app.importer import extract_questions


class ImporterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.questions = extract_questions()

    def test_extracts_all_questions_in_order(self):
        self.assertEqual([q["number"] for q in self.questions], list(range(1, 121)))

    def test_section_boundaries(self):
        expected = {1: "政治理论", 16: "常识判断", 28: "言语理解与表达", 55: "数量关系", 71: "判断推理", 99: "资料分析"}
        for number, section in expected.items():
            self.assertEqual(self.questions[number - 1]["section"], section)

    def test_source_pages_progress_through_paper(self):
        pages = [q["page"] for q in self.questions]
        self.assertEqual(pages[0], 3)
        self.assertEqual(pages[-1], 37)
        self.assertEqual(pages, sorted(pages))

    def test_text_options_are_widely_available(self):
        parsed = sum(len(q["options"]) == 4 for q in self.questions)
        self.assertGreaterEqual(parsed, 116)
        self.assertEqual(self.questions[0]["options"][0], {"key": "A", "text": "1项"})

    def test_next_section_material_does_not_leak_into_answers(self):
        for number in (15, 70, 100, 105, 110, 115):
            text = " ".join(option["text"] for option in self.questions[number - 1]["options"])
            self.assertNotIn("部分", text)
            self.assertNotRegex(text, r"材料[一二三四五六七八九十]+：")

    def test_finds_questions_when_the_paper_has_one_instruction_page(self):
        paper = Path.home() / "Downloads" / "2024年重庆省公务员行测考试真题.pdf"
        if not paper.exists():
            self.skipTest("Local 2024 sample PDF is unavailable")
        questions = extract_questions(paper)
        self.assertEqual(len(questions), 120)
        self.assertEqual(questions[0]["page"], 2)
        self.assertEqual(questions[0]["section"], "常识判断")
        self.assertEqual(questions[20]["section"], "言语理解与表达")
        self.assertEqual(questions[60]["section"], "数量关系")


if __name__ == "__main__":
    unittest.main()
