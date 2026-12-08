import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import main
from app.main import app


class ApiTests(unittest.TestCase):
    def test_home_uses_new_explanation_ui_without_browser_cache(self):
        with TestClient(app) as client:
            response = client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertIn("查看答案解析", response.text)
        self.assertIn("app.js?v=20261208-3", response.text)
        self.assertIn('id="recentMaterialsSection"', response.text)
        self.assertIn('id="explanationPanel" aria-hidden="true"', response.text)
        self.assertIn('id="explanationButton" aria-controls="explanationPanel" aria-expanded="false"', response.text)
        self.assertIn('id="workspace"', response.text)
        self.assertIn('id="menuButton"', response.text)
        self.assertIn("原卷对比", response.text)
        self.assertIn('href="/admin"', response.text)
        self.assertIn('href="/paper.pdf" target="_blank"', response.text)
        self.assertIn('id="totalQuestions"', response.text)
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

    def test_admin_page_and_exam_list(self):
        with TestClient(app) as client:
            page = client.get("/admin")
            exams = client.get("/api/exams")

        self.assertEqual(page.status_code, 200)
        self.assertIn("导入考试", page.text)
        self.assertIn('id="uploadForm"', page.text)
        self.assertIn('id="examRows"', page.text)
        self.assertNotIn('class="brand" href="/"', page.text)
        self.assertNotIn('class="back-link" href="/"', page.text)
        self.assertIn("进入考试", (main.ROOT / "static" / "admin.js").read_text(encoding="utf-8"))
        self.assertIn("window.confirm", (main.ROOT / "static" / "admin.js").read_text(encoding="utf-8"))
        self.assertEqual(exams.status_code, 200)
        self.assertTrue(any(exam["id"] == "default" for exam in exams.json()))

    def test_materials_page_and_markdown_file_workflow(self):
        with tempfile.TemporaryDirectory() as temp_dir, patch.object(main, "MATERIALS_ROOT", Path(temp_dir) / "materials"):
            with TestClient(app) as client:
                page = client.get("/materials")
                folder = client.post("/api/materials/folders", json={"path": "", "name": "政治理论"})
                duplicate_folder = client.post("/api/materials/folders", json={"path": "", "name": "政治理论"})
                created = client.post("/api/materials/files", json={"path": "政治理论", "name": "重点整理"})
                saved = client.put("/api/materials/document", json={"path": created.json()["path"], "content": "# 重点\n\n复习内容"})
                document = client.get("/api/materials/document", params={"path": created.json()["path"]})
                tree = client.get("/api/materials/tree")
                traversal = client.get("/api/materials/document", params={"path": "../outside.md"})

        self.assertEqual(page.status_code, 200)
        self.assertIn("复习资料", page.text)
        self.assertIn('id="editSaveButton"', page.text)
        self.assertIn('id="materialsEmptyState"', page.text)
        self.assertIn('id="materialsRecentList"', page.text)
        self.assertNotIn('class="brand" href="/"', page.text)
        self.assertIn("编辑", page.text)
        self.assertNotIn('class="editor-grid"', page.text)
        materials_script = (main.ROOT / "static" / "materials.js").read_text(encoding="utf-8")
        self.assertIn('new URLSearchParams(window.location.search).get("open")', materials_script)
        self.assertIn('recent.unshift({path: document.path})', materials_script)
        self.assertEqual(folder.status_code, 200)
        self.assertEqual(duplicate_folder.status_code, 409)
        self.assertEqual(created.status_code, 200)
        self.assertEqual(created.json()["path"], "政治理论/重点整理.md")
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(document.json()["content"], "# 重点\n\n复习内容")
        self.assertEqual(tree.json()[0]["children"][0]["path"], "政治理论/重点整理.md")
        self.assertEqual(traversal.status_code, 400)

    def test_materials_delete_file_and_folder_and_reject_unsafe_paths(self):
        with tempfile.TemporaryDirectory() as temp_dir, patch.object(main, "MATERIALS_ROOT", Path(temp_dir) / "materials"):
            with TestClient(app) as client:
                folder = client.post("/api/materials/folders", json={"path": "", "name": "政治理论"}).json()["path"]
                file_path = client.post("/api/materials/files", json={"path": folder, "name": "重点整理"}).json()["path"]
                root_delete = client.request("DELETE", "/api/materials/entry", json={"path": ""})
                traversal_delete = client.request("DELETE", "/api/materials/entry", json={"path": "../outside.md"})
                deleted_file = client.request("DELETE", "/api/materials/entry", json={"path": file_path})
                missing_file = client.get("/api/materials/document", params={"path": file_path})
                recreated = client.post("/api/materials/files", json={"path": folder, "name": "重点整理"}).json()["path"]
                deleted_folder = client.request("DELETE", "/api/materials/entry", json={"path": folder})
                tree = client.get("/api/materials/tree")
                folder_exists = (Path(temp_dir) / "materials" / folder).exists()

        self.assertEqual(root_delete.status_code, 400)
        self.assertEqual(traversal_delete.status_code, 400)
        self.assertEqual(deleted_file.status_code, 200)
        self.assertEqual(deleted_file.json(), {"deleted": True, "path": file_path})
        self.assertEqual(missing_file.status_code, 404)
        self.assertEqual(deleted_folder.status_code, 200)
        self.assertFalse(folder_exists)
        self.assertEqual(tree.json(), [])

    def test_material_files_can_be_drag_reordered_within_same_folder(self):
        with tempfile.TemporaryDirectory() as temp_dir, patch.object(main, "MATERIALS_ROOT", Path(temp_dir) / "materials"):
            with TestClient(app) as client:
                first = client.post("/api/materials/files", json={"path": "", "name": "a-file"}).json()["path"]
                second = client.post("/api/materials/files", json={"path": "", "name": "b-file"}).json()["path"]
                third = client.post("/api/materials/files", json={"path": "", "name": "c-file"}).json()["path"]
                moved = client.post("/api/materials/reorder", json={"path": third, "target_path": first, "placement": "before"})
                tree = client.get("/api/materials/tree").json()
                folder = client.post("/api/materials/folders", json={"path": "", "name": "folder"}).json()["path"]
                nested = client.post("/api/materials/files", json={"path": folder, "name": "nested"}).json()["path"]
                cross_folder = client.post("/api/materials/reorder", json={"path": nested, "target_path": first, "placement": "after"})

        self.assertEqual(moved.status_code, 200)
        self.assertEqual([entry["path"] for entry in tree], [third, first, second])
        self.assertEqual(cross_folder.status_code, 400)

    def test_answer_progress_is_isolated_by_exam_id(self):
        with tempfile.TemporaryDirectory() as temp_dir, patch.object(main, "DB", Path(temp_dir) / "test.db"):
            main.init_db()
            with main.connect() as conn:
                conn.execute("INSERT INTO exams (id, name, question_count, explanation_count, created_at) VALUES ('other', '另一场考试', 1, 1, '2026-01-01')")
                conn.execute("INSERT INTO questions (exam_id, number, data) VALUES ('other', 1, '{\"number\":1,\"section\":\"测试\",\"stem\":\"题目\",\"options\":[]}')")
                conn.execute("INSERT INTO explanations (exam_id, number, data) VALUES ('other', 1, '{\"number\":1,\"answer\":\"A\",\"explanation\":\"解析\"}')")
                conn.execute("INSERT INTO session (exam_id, remaining_seconds) VALUES ('other', 7200)")
            with TestClient(app) as client:
                saved = client.put("/api/answers/1?exam_id=other", json={"choice": "B"})
                other_progress = client.get("/api/progress?exam_id=other").json()
                default_progress = client.get("/api/progress?exam_id=default").json()

        self.assertEqual(saved.status_code, 200)
        self.assertEqual(other_progress["answers"], {"1": "B"})
        self.assertEqual(default_progress["answers"], {})

    def test_exam_delete_removes_exam_but_protects_default(self):
        with tempfile.TemporaryDirectory() as temp_dir, patch.object(main, "DB", Path(temp_dir) / "test.db"):
            main.init_db()
            with main.connect() as conn:
                conn.execute("INSERT INTO exams (id, name, question_count, explanation_count, created_at) VALUES ('remove-me', '待删除考试', 0, 0, '2026-01-01')")
                conn.execute("INSERT INTO session (exam_id, remaining_seconds) VALUES ('remove-me', 7200)")
            with TestClient(app) as client:
                blocked = client.delete("/api/exams/default")
                deleted = client.delete("/api/exams/remove-me")
                exams = client.get("/api/exams").json()

        self.assertEqual(blocked.status_code, 409)
        self.assertEqual(deleted.status_code, 200)
        self.assertNotIn("remove-me", {exam["id"] for exam in exams})


if __name__ == "__main__":
    unittest.main()
