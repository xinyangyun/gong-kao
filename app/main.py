import json
import os
import shutil
import sqlite3
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .explanations import EXPLANATIONS, extract_explanations, refresh_explanations
from .importer import QUESTIONS, extract_questions, refresh

ROOT = Path(__file__).resolve().parents[1]
DB = Path(os.environ.get("GONG_KAO_DB", ROOT / "data" / "progress.db"))
PAPER_PDF = ROOT / "data" / "2025-chongqing-xingce.pdf"
DEFAULT_EXAM_ID = "default"
app = FastAPI(title="行测刷题", version="2.0.0")
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


def connect():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    return conn


def _columns(conn, table):
    return {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}


def init_db():
    DB.parent.mkdir(parents=True, exist_ok=True)
    if not QUESTIONS.exists():
        refresh()
    if not EXPLANATIONS.exists():
        refresh_explanations()
    initial_questions = json.loads(QUESTIONS.read_text(encoding="utf-8"))
    initial_explanations = json.loads(EXPLANATIONS.read_text(encoding="utf-8"))
    with connect() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS exams (id TEXT PRIMARY KEY, name TEXT NOT NULL, paper_path TEXT, answers_path TEXT, question_count INTEGER NOT NULL DEFAULT 0, explanation_count INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL)")
        for table, create_sql in (
            ("answers", "CREATE TABLE answers (exam_id TEXT NOT NULL, number INTEGER NOT NULL, choice TEXT, flagged INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (exam_id, number), FOREIGN KEY (exam_id) REFERENCES exams(id))"),
            ("session", "CREATE TABLE session (exam_id TEXT PRIMARY KEY, started_at TEXT, remaining_seconds INTEGER NOT NULL DEFAULT 7200, submitted INTEGER NOT NULL DEFAULT 0, FOREIGN KEY (exam_id) REFERENCES exams(id))"),
        ):
            columns = _columns(conn, table)
            if columns and "exam_id" not in columns:
                legacy = f"{table}_legacy"
                if not _columns(conn, legacy):
                    conn.execute(f"ALTER TABLE {table} RENAME TO {legacy}")
                columns = set()
            if not columns:
                conn.execute(create_sql)
        conn.execute("CREATE TABLE IF NOT EXISTS questions (exam_id TEXT NOT NULL, number INTEGER NOT NULL, data TEXT NOT NULL, PRIMARY KEY (exam_id, number), FOREIGN KEY (exam_id) REFERENCES exams(id))")
        conn.execute("CREATE TABLE IF NOT EXISTS explanations (exam_id TEXT NOT NULL, number INTEGER NOT NULL, data TEXT NOT NULL, PRIMARY KEY (exam_id, number), FOREIGN KEY (exam_id) REFERENCES exams(id))")
        conn.execute("INSERT OR IGNORE INTO exams (id, name, paper_path, question_count, explanation_count, created_at) VALUES (?, ?, ?, ?, ?, ?)", (DEFAULT_EXAM_ID, "2025年重庆市公务员行测考试真题", "data/2025-chongqing-xingce.pdf", len(initial_questions), len(initial_explanations), datetime.now(timezone.utc).isoformat()))
        conn.executemany("INSERT OR IGNORE INTO questions (exam_id, number, data) VALUES (?, ?, ?)", [(DEFAULT_EXAM_ID, q["number"], json.dumps(q, ensure_ascii=False)) for q in initial_questions])
        conn.executemany("INSERT OR IGNORE INTO explanations (exam_id, number, data) VALUES (?, ?, ?)", [(DEFAULT_EXAM_ID, e["number"], json.dumps(e, ensure_ascii=False)) for e in initial_explanations])
        if _columns(conn, "answers_legacy"):
            conn.execute("INSERT OR IGNORE INTO answers (exam_id, number, choice, flagged) SELECT ?, number, choice, flagged FROM answers_legacy", (DEFAULT_EXAM_ID,))
        if _columns(conn, "session_legacy"):
            legacy_session = conn.execute("SELECT * FROM session_legacy WHERE id=1").fetchone()
            if legacy_session:
                conn.execute("INSERT OR IGNORE INTO session (exam_id, started_at, remaining_seconds, submitted) VALUES (?, ?, ?, ?)", (DEFAULT_EXAM_ID, legacy_session["started_at"], legacy_session["remaining_seconds"], legacy_session["submitted"]))
        conn.execute("INSERT OR IGNORE INTO session (exam_id, remaining_seconds) VALUES (?, 7200)", (DEFAULT_EXAM_ID,))


init_db()


class SaveAnswer(BaseModel):
    choice: Optional[str] = Field(default=None, pattern=r"^[A-D]$")


class SaveFlag(BaseModel):
    flagged: bool


class SaveTimer(BaseModel):
    remaining_seconds: int = Field(ge=0, le=7200)


@app.get("/")
def home():
    return FileResponse(ROOT / "static" / "index.html", headers={"Cache-Control": "no-store"})


@app.get("/admin")
def admin():
    return FileResponse(ROOT / "static" / "admin.html", headers={"Cache-Control": "no-store"})


@app.get("/paper.pdf")
def original_paper():
    return FileResponse(PAPER_PDF, media_type="application/pdf", headers={"Content-Disposition": "inline"})


@app.get("/api/exams")
def list_exams():
    with connect() as conn:
        return [dict(row) for row in conn.execute("SELECT id, name, question_count, explanation_count, created_at FROM exams ORDER BY created_at DESC")]


@app.delete("/api/exams/{exam_id}")
def delete_exam(exam_id: str):
    if exam_id == DEFAULT_EXAM_ID:
        raise HTTPException(409, "默认考试不能删除")
    with connect() as conn:
        exam = conn.execute("SELECT paper_path, answers_path FROM exams WHERE id=?", (exam_id,)).fetchone()
        if not exam:
            raise HTTPException(404, "Exam not found")
        conn.execute("DELETE FROM answers WHERE exam_id=?", (exam_id,))
        conn.execute("DELETE FROM session WHERE exam_id=?", (exam_id,))
        conn.execute("DELETE FROM questions WHERE exam_id=?", (exam_id,))
        conn.execute("DELETE FROM explanations WHERE exam_id=?", (exam_id,))
        conn.execute("DELETE FROM exams WHERE id=?", (exam_id,))
    exam_dir = (ROOT / "data" / "exams" / exam_id).resolve()
    exams_root = (ROOT / "data" / "exams").resolve()
    if exam_dir.parent == exams_root:
        shutil.rmtree(exam_dir, ignore_errors=True)
    return {"deleted": True}


@app.post("/api/exams")
async def create_exam(paper_pdf: UploadFile = File(...), answers_pdf: UploadFile = File(...)):
    if not paper_pdf.filename or not paper_pdf.filename.lower().endswith(".pdf"):
        raise HTTPException(400, "试卷文件必须是 PDF")
    if not answers_pdf.filename or not answers_pdf.filename.lower().endswith(".pdf"):
        raise HTTPException(400, "答案解析文件必须是 PDF")
    name = Path(paper_pdf.filename).stem.strip()
    if not name:
        raise HTTPException(400, "无法从试卷文件名获取考试名称")
    exam_id = uuid.uuid4().hex
    exam_dir = ROOT / "data" / "exams" / exam_id
    try:
        with tempfile.TemporaryDirectory(prefix="gongkao-") as temp_dir:
            temp = Path(temp_dir)
            paper_path = temp / "paper.pdf"
            answers_path = temp / "answers.pdf"
            paper_path.write_bytes(await paper_pdf.read())
            answers_path.write_bytes(await answers_pdf.read())
            questions = extract_questions(paper_path)
            explanations = extract_explanations(answers_path)
            if {q["number"] for q in questions} != {e["number"] for e in explanations}:
                raise ValueError("试题与答案解析题号无法对应")
            exam_dir.mkdir(parents=True, exist_ok=False)
            shutil.copyfile(paper_path, exam_dir / "paper.pdf")
            shutil.copyfile(answers_path, exam_dir / "answers.pdf")
        with connect() as conn:
            conn.execute("INSERT INTO exams (id, name, paper_path, answers_path, question_count, explanation_count, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)", (exam_id, name, str((exam_dir / "paper.pdf").relative_to(ROOT)), str((exam_dir / "answers.pdf").relative_to(ROOT)), len(questions), len(explanations), datetime.now(timezone.utc).isoformat()))
            conn.executemany("INSERT INTO questions (exam_id, number, data) VALUES (?, ?, ?)", [(exam_id, q["number"], json.dumps(q, ensure_ascii=False)) for q in questions])
            conn.executemany("INSERT INTO explanations (exam_id, number, data) VALUES (?, ?, ?)", [(exam_id, e["number"], json.dumps(e, ensure_ascii=False)) for e in explanations])
            conn.execute("INSERT INTO session (exam_id, remaining_seconds) VALUES (?, 7200)", (exam_id,))
    except Exception as error:
        shutil.rmtree(exam_dir, ignore_errors=True)
        if isinstance(error, HTTPException):
            raise
        raise HTTPException(422, f"PDF 解析失败：{error}") from error
    return {"id": exam_id, "name": name, "question_count": len(questions), "explanation_count": len(explanations)}


def _question_count(conn, exam_id):
    return conn.execute("SELECT question_count FROM exams WHERE id=?", (exam_id,)).fetchone()


@app.get("/api/questions")
def get_questions(exam_id: str = DEFAULT_EXAM_ID):
    with connect() as conn:
        if not _question_count(conn, exam_id):
            raise HTTPException(404, "Exam not found")
        return [json.loads(row["data"]) for row in conn.execute("SELECT data FROM questions WHERE exam_id=? ORDER BY number", (exam_id,))]


@app.get("/api/explanations/{number}")
def get_explanation(number: int, exam_id: str = DEFAULT_EXAM_ID):
    with connect() as conn:
        row = conn.execute("SELECT data FROM explanations WHERE exam_id=? AND number=?", (exam_id, number)).fetchone()
    if not row:
        raise HTTPException(404, "Question not found")
    return json.loads(row["data"])


@app.get("/api/progress")
def get_progress(exam_id: str = DEFAULT_EXAM_ID):
    with connect() as conn:
        if not _question_count(conn, exam_id):
            raise HTTPException(404, "Exam not found")
        answers = {str(row["number"]): row["choice"] for row in conn.execute("SELECT number, choice FROM answers WHERE exam_id=? AND choice IS NOT NULL", (exam_id,))}
        flags = [row["number"] for row in conn.execute("SELECT number FROM answers WHERE exam_id=? AND flagged = 1", (exam_id,))]
        session = dict(conn.execute("SELECT * FROM session WHERE exam_id=?", (exam_id,)).fetchone())
    return {"answers": answers, "flags": flags, "session": session}


@app.put("/api/answers/{number}")
def save_answer(number: int, body: SaveAnswer, exam_id: str = DEFAULT_EXAM_ID):
    with connect() as conn:
        if not _question_count(conn, exam_id) or not conn.execute("SELECT 1 FROM questions WHERE exam_id=? AND number=?", (exam_id, number)).fetchone():
            raise HTTPException(404, "Question not found")
        conn.execute("INSERT INTO answers(exam_id, number, choice) VALUES(?, ?, ?) ON CONFLICT(exam_id, number) DO UPDATE SET choice=excluded.choice", (exam_id, number, body.choice))
    return {"saved": True}


@app.put("/api/flags/{number}")
def save_flag(number: int, body: SaveFlag, exam_id: str = DEFAULT_EXAM_ID):
    with connect() as conn:
        if not _question_count(conn, exam_id) or not conn.execute("SELECT 1 FROM questions WHERE exam_id=? AND number=?", (exam_id, number)).fetchone():
            raise HTTPException(404, "Question not found")
        conn.execute("INSERT INTO answers(exam_id, number, flagged) VALUES(?, ?, ?) ON CONFLICT(exam_id, number) DO UPDATE SET flagged=excluded.flagged", (exam_id, number, int(body.flagged)))
    return {"saved": True}


@app.put("/api/timer")
@app.post("/api/timer")
def save_timer(body: SaveTimer, exam_id: str = DEFAULT_EXAM_ID):
    with connect() as conn:
        conn.execute("UPDATE session SET remaining_seconds=? WHERE exam_id=?", (body.remaining_seconds, exam_id))
    return {"saved": True}


@app.post("/api/reset")
def reset(exam_id: str = DEFAULT_EXAM_ID):
    with connect() as conn:
        conn.execute("DELETE FROM answers WHERE exam_id=?", (exam_id,))
        conn.execute("UPDATE session SET started_at=NULL, remaining_seconds=7200, submitted=0 WHERE exam_id=?", (exam_id,))
    return {"reset": True}


@app.get("/api/grade")
def grade(exam_id: str = DEFAULT_EXAM_ID):
    with connect() as conn:
        if not _question_count(conn, exam_id):
            raise HTTPException(404, "Exam not found")
        key = {str(item["number"]): item["answer"] for item in (json.loads(row["data"]) for row in conn.execute("SELECT data FROM explanations WHERE exam_id=?", (exam_id,)))}
        answers = {str(row["number"]): row["choice"] for row in conn.execute("SELECT number, choice FROM answers WHERE exam_id=? AND choice IS NOT NULL", (exam_id,))}
        conn.execute("UPDATE session SET submitted=1 WHERE exam_id=?", (exam_id,))
    return {"correct": sum(answers.get(number) == answer for number, answer in key.items()), "total": len(key), "answered": len(answers), "details": {n: {"given": answers.get(n), "correct": ans, "is_correct": answers.get(n) == ans} for n, ans in key.items()}}
