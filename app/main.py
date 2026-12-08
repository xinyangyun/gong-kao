import json
import os
import shutil
import sqlite3
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, Optional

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


class MaterialLocation(BaseModel):
    path: str = ""
    name: str


class MaterialDocument(BaseModel):
    path: str
    content: str


class MaterialDelete(BaseModel):
    path: str


class MaterialReorder(BaseModel):
    path: str
    target_path: str
    placement: Literal["before", "after"]


@app.get("/")
def home():
    return FileResponse(ROOT / "static" / "index.html", headers={"Cache-Control": "no-store"})


@app.get("/admin")
def admin():
    return FileResponse(ROOT / "static" / "admin.html", headers={"Cache-Control": "no-store"})


@app.get("/materials")
def materials_page():
    return FileResponse(ROOT / "static" / "materials.html", headers={"Cache-Control": "no-store"})


MATERIALS_ROOT = ROOT / "data" / "materials"
MATERIALS_ORDER_FILE = ".materials-order.json"


def _material_path(relative_path: str = "") -> Path:
    if "\\" in relative_path or Path(relative_path).is_absolute():
        raise HTTPException(400, "资料路径无效")
    parts = [part for part in relative_path.split("/") if part]
    if any(part in {".", ".."} for part in parts):
        raise HTTPException(400, "资料路径无效")
    root = MATERIALS_ROOT.resolve()
    target = (root / Path(*parts)).resolve()
    if target != root and root not in target.parents:
        raise HTTPException(400, "资料路径无效")
    return target


def _material_name(name: str, is_file: bool = False) -> str:
    name = name.strip()
    if is_file and name.lower().endswith(".md"):
        name = name[:-3].strip()
    if not name or name in {".", ".."} or any(char in name for char in ("/", "\\", "\0")):
        raise HTTPException(400, "名称不能为空，也不能包含路径分隔符")
    return name + ".md" if is_file else name


def _material_tree(folder: Path, relative: str = "", order_data=None):
    if order_data is None:
        order_data = {}
    entries = []
    for item in folder.iterdir():
        if item.is_symlink():
            continue
        path = f"{relative}/{item.name}".strip("/")
        if item.is_dir():
            entries.append({"name": item.name, "path": path, "type": "folder", "children": _material_tree(item, path, order_data)})
        elif item.is_file() and item.suffix.lower() == ".md":
            entries.append({"name": item.name, "path": path, "type": "file"})
    folders = sorted((entry for entry in entries if entry["type"] == "folder"), key=lambda entry: entry["name"].lower())
    order = order_data.get(relative, [])
    file_names = sorted((entry["name"] for entry in entries if entry["type"] == "file"), key=str.lower)
    ordered_names = [name for name in order if name in file_names]
    ordered_names.extend(name for name in file_names if name not in ordered_names)
    file_by_name = {entry["name"]: entry for entry in entries if entry["type"] == "file"}
    files = [file_by_name[name] for name in ordered_names]
    return folders + files


@app.get("/api/materials/tree")
def get_material_tree():
    MATERIALS_ROOT.mkdir(parents=True, exist_ok=True)
    try:
        order_data = json.loads((MATERIALS_ROOT / MATERIALS_ORDER_FILE).read_text(encoding="utf-8"))
        if not isinstance(order_data, dict):
            order_data = {}
    except (FileNotFoundError, json.JSONDecodeError):
        order_data = {}
    return _material_tree(MATERIALS_ROOT, order_data=order_data)


@app.post("/api/materials/folders")
def create_material_folder(body: MaterialLocation):
    MATERIALS_ROOT.mkdir(parents=True, exist_ok=True)
    parent = _material_path(body.path)
    if not parent.is_dir():
        raise HTTPException(404, "上级目录不存在")
    target = parent / _material_name(body.name)
    try:
        target.mkdir()
    except FileExistsError as error:
        raise HTTPException(409, "同名文件或文件夹已存在") from error
    return {"path": target.relative_to(MATERIALS_ROOT.resolve()).as_posix(), "type": "folder"}


@app.post("/api/materials/files")
def create_material_file(body: MaterialLocation):
    MATERIALS_ROOT.mkdir(parents=True, exist_ok=True)
    parent = _material_path(body.path)
    if not parent.is_dir():
        raise HTTPException(404, "上级目录不存在")
    name = _material_name(body.name, is_file=True)
    target = parent / name
    try:
        with target.open("x", encoding="utf-8") as stream:
            stream.write(f"# {name[:-3]}\n\n")
    except FileExistsError as error:
        raise HTTPException(409, "同名文件或文件夹已存在") from error
    return {"path": target.relative_to(MATERIALS_ROOT.resolve()).as_posix(), "type": "file"}


@app.post("/api/materials/reorder")
def reorder_material_file(body: MaterialReorder):
    paths = []
    root = MATERIALS_ROOT.resolve()
    for relative_path in (body.path, body.target_path):
        parts = [part for part in relative_path.split("/") if part]
        if not parts or "\\" in relative_path or any(part in {".", ".."} for part in parts):
            raise HTTPException(400, "资料路径无效")
        current = root
        for part in parts:
            current = current / part
            if current.is_symlink():
                raise HTTPException(400, "不支持操作符号链接")
        paths.append(_material_path(relative_path))
    source, target = paths
    if source.parent != target.parent:
        raise HTTPException(400, "只能在同一文件夹内调整顺序")
    if any(not item.is_file() or item.suffix.lower() != ".md" for item in paths):
        raise HTTPException(404, "Markdown 文件不存在")
    if source == target:
        return {"moved": False, "path": body.path}

    parent = source.parent
    parent_relative = "" if parent == root else parent.relative_to(root).as_posix()
    try:
        order_data = json.loads((root / MATERIALS_ORDER_FILE).read_text(encoding="utf-8"))
        if not isinstance(order_data, dict):
            order_data = {}
    except (FileNotFoundError, json.JSONDecodeError):
        order_data = {}
    names = sorted(
        (item.name for item in parent.iterdir() if not item.is_symlink() and item.is_file() and item.suffix.lower() == ".md"),
        key=str.lower,
    )
    saved_order = order_data.get(parent_relative, [])
    ordered_names = [name for name in saved_order if name in names]
    ordered_names.extend(name for name in names if name not in ordered_names)
    ordered_names.remove(source.name)
    target_index = ordered_names.index(target.name)
    insert_index = target_index + (body.placement == "after")
    ordered_names.insert(insert_index, source.name)
    order_data[parent_relative] = ordered_names
    (root / MATERIALS_ORDER_FILE).write_text(json.dumps(order_data, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"moved": True, "path": body.path}


@app.delete("/api/materials/entry")
def delete_material_entry(body: MaterialDelete):
    parts = [part for part in body.path.split("/") if part]
    if not parts or "\\" in body.path or any(part in {".", ".."} for part in parts):
        raise HTTPException(400, "不能删除根目录或无效路径")
    root = MATERIALS_ROOT.resolve()
    candidate = root / Path(*parts)
    current = root
    for part in parts:
        current = current / part
        if current.is_symlink():
            raise HTTPException(400, "不支持删除符号链接")
    target = _material_path(body.path)
    if target == root:
        raise HTTPException(400, "不能删除根目录")
    if not target.exists():
        raise HTTPException(404, "资料不存在")
    was_directory = target.is_dir()
    if was_directory:
        shutil.rmtree(target)
    elif target.is_file() and target.suffix.lower() == ".md":
        target.unlink()
    else:
        raise HTTPException(400, "仅支持删除 Markdown 文件或文件夹")
    try:
        order_data = json.loads((root / MATERIALS_ORDER_FILE).read_text(encoding="utf-8"))
        if isinstance(order_data, dict):
            removed_path = candidate.relative_to(root).as_posix()
            if was_directory:
                order_data = {key: value for key, value in order_data.items() if key != removed_path and not key.startswith(removed_path + "/")}
            else:
                parent_relative = "" if candidate.parent == root else candidate.parent.relative_to(root).as_posix()
                order_data[parent_relative] = [name for name in order_data.get(parent_relative, []) if name != candidate.name]
            (root / MATERIALS_ORDER_FILE).write_text(json.dumps(order_data, ensure_ascii=False, indent=2), encoding="utf-8")
    except (FileNotFoundError, json.JSONDecodeError):
        pass
    return {"deleted": True, "path": candidate.relative_to(root).as_posix()}


@app.get("/api/materials/document")
def get_material_document(path: str):
    target = _material_path(path)
    if target.suffix.lower() != ".md" or not target.is_file():
        raise HTTPException(404, "Markdown 文件不存在")
    return {"path": path, "content": target.read_text(encoding="utf-8")}


@app.put("/api/materials/document")
def save_material_document(body: MaterialDocument):
    target = _material_path(body.path)
    if target.suffix.lower() != ".md" or not target.is_file():
        raise HTTPException(404, "Markdown 文件不存在")
    target.write_text(body.content, encoding="utf-8")
    return {"saved": True}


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
