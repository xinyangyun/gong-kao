import json
import sqlite3
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .explanations import EXPLANATIONS, refresh_explanations
from .importer import QUESTIONS, refresh

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "progress.db"
PAPER_PDF = ROOT / "data" / "2025-chongqing-xingce.pdf"
app = FastAPI(title="行测刷题", version="1.0.0")
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


def connect():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    DB.parent.mkdir(exist_ok=True)
    with connect() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS answers (number INTEGER PRIMARY KEY, choice TEXT, flagged INTEGER NOT NULL DEFAULT 0)")
        conn.execute("CREATE TABLE IF NOT EXISTS session (id INTEGER PRIMARY KEY CHECK (id = 1), started_at TEXT, remaining_seconds INTEGER NOT NULL DEFAULT 7200, submitted INTEGER NOT NULL DEFAULT 0)")
        conn.execute("INSERT OR IGNORE INTO session (id, remaining_seconds) VALUES (1, 7200)")


init_db()
if not QUESTIONS.exists():
    refresh()
if not EXPLANATIONS.exists():
    refresh_explanations()


class SaveAnswer(BaseModel):
    choice: Optional[str] = Field(default=None, pattern=r"^[A-D]$")


class SaveFlag(BaseModel):
    flagged: bool


class SaveTimer(BaseModel):
    remaining_seconds: int = Field(ge=0, le=7200)


@app.get("/")
def home():
    return FileResponse(
        ROOT / "static" / "index.html",
        headers={"Cache-Control": "no-store"},
    )


@app.get("/paper.pdf")
def original_paper():
    return FileResponse(
        PAPER_PDF,
        media_type="application/pdf",
        headers={"Content-Disposition": "inline"},
    )


@app.get("/api/questions")
def get_questions():
    return json.loads(QUESTIONS.read_text(encoding="utf-8"))


@app.get("/api/explanations/{number}")
def get_explanation(number: int):
    if not 1 <= number <= 120:
        raise HTTPException(404, "Question not found")
    explanations = json.loads(EXPLANATIONS.read_text(encoding="utf-8"))
    return explanations[number - 1]


@app.get("/api/progress")
def get_progress():
    with connect() as conn:
        answers = {str(row["number"]): row["choice"] for row in conn.execute("SELECT number, choice FROM answers WHERE choice IS NOT NULL")}
        flags = [row["number"] for row in conn.execute("SELECT number FROM answers WHERE flagged = 1")]
        session = dict(conn.execute("SELECT * FROM session WHERE id = 1").fetchone())
    return {"answers": answers, "flags": flags, "session": session}


@app.put("/api/answers/{number}")
def save_answer(number: int, body: SaveAnswer):
    if not 1 <= number <= 120:
        raise HTTPException(404, "Question not found")
    with connect() as conn:
        conn.execute("INSERT INTO answers(number, choice) VALUES(?, ?) ON CONFLICT(number) DO UPDATE SET choice=excluded.choice", (number, body.choice))
    return {"saved": True}


@app.put("/api/flags/{number}")
def save_flag(number: int, body: SaveFlag):
    if not 1 <= number <= 120:
        raise HTTPException(404, "Question not found")
    with connect() as conn:
        conn.execute("INSERT INTO answers(number, flagged) VALUES(?, ?) ON CONFLICT(number) DO UPDATE SET flagged=excluded.flagged", (number, int(body.flagged)))
    return {"saved": True}


@app.put("/api/timer")
@app.post("/api/timer")
def save_timer(body: SaveTimer):
    with connect() as conn:
        conn.execute("UPDATE session SET remaining_seconds=? WHERE id=1", (body.remaining_seconds,))
    return {"saved": True}


@app.post("/api/reset")
def reset():
    with connect() as conn:
        conn.execute("DELETE FROM answers")
        conn.execute("UPDATE session SET started_at=NULL, remaining_seconds=7200, submitted=0 WHERE id=1")
    return {"reset": True}


@app.get("/api/grade")
def grade():
    explanations = json.loads(EXPLANATIONS.read_text(encoding="utf-8"))
    key = {str(item["number"]): item["answer"] for item in explanations}
    with connect() as conn:
        answers = {str(row["number"]): row["choice"] for row in conn.execute("SELECT number, choice FROM answers WHERE choice IS NOT NULL")}
    correct = sum(answers.get(number) == answer for number, answer in key.items())
    with connect() as conn:
        conn.execute("UPDATE session SET submitted=1 WHERE id=1")
    return {"correct": correct, "total": len(key), "answered": len(answers), "details": {n: {"given": answers.get(n), "correct": ans, "is_correct": answers.get(n) == ans} for n, ans in key.items()}}
