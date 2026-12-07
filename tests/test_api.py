import unittest

from fastapi.testclient import TestClient

from app.main import app


class ApiTests(unittest.TestCase):
    def test_pdf_is_displayed_inline(self):
        with TestClient(app) as client:
            response = client.get("/paper.pdf")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"], "application/pdf")
        self.assertTrue(response.headers["content-disposition"].startswith("inline;"))


if __name__ == "__main__":
    unittest.main()
