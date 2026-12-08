import unittest

from fastapi.testclient import TestClient

from app.main import app


class ApiTests(unittest.TestCase):
    def test_home_uses_new_explanation_ui_without_browser_cache(self):
        with TestClient(app) as client:
            response = client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertIn("查看答案解析", response.text)
        self.assertIn("app.js?v=20261208-1", response.text)
        self.assertIn('id="explanationPanel" aria-hidden="true"', response.text)
        self.assertIn('id="explanationButton" aria-controls="explanationPanel" aria-expanded="false"', response.text)
        self.assertIn('id="workspace"', response.text)
        self.assertIn('id="menuButton"', response.text)
        self.assertIn("原卷对比", response.text)
        self.assertIn('href="/paper.pdf" target="_blank"', response.text)
        self.assertNotIn("答案管理", response.text)

    def test_returns_single_question_explanation(self):
        with TestClient(app) as client:
            response = client.get("/api/explanations/1")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["number"], 1)
        self.assertEqual(response.json()["answer"], "D")
        self.assertIn("城乡融合发展", response.json()["explanation"])

    def test_original_pdf_opens_inline(self):
        with TestClient(app) as client:
            response = client.get("/paper.pdf")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"], "application/pdf")
        self.assertEqual(response.headers["content-disposition"], "inline")
        self.assertTrue(response.content.startswith(b"%PDF"))


if __name__ == "__main__":
    unittest.main()
