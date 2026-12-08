import json
import re
from pathlib import Path

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
PAPER = ROOT / "data" / "2025-chongqing-xingce.pdf"
QUESTIONS = ROOT / "data" / "questions.json"
SECTIONS = [
    (1, 15, "政治理论"), (16, 27, "常识判断"), (28, 54, "言语理解与表达"),
    (55, 70, "数量关系"), (71, 98, "判断推理"), (99, 120, "资料分析"),
]
QSTART = re.compile(r"(?m)^\s*(\d{1,3})[．.、]\s*")
OPTION = re.compile(r"(?<!\S)([A-D])[．.、]\s*")
PAGE_FOOTER = re.compile(r"\s*~\s*\d+\s*~\s*")
TRAILING_CONTENT = re.compile(
    r"\s*(?:第[一二三四五六]部分\s+|材料[一二三四五六七八九十]+：|"
    r"[一二三四五六七八九十]+、(?:图形推理|定义判断|类比推理|逻辑判断))"
)
SECTION_HEADING = re.compile(r"第[一二三四五六七八九十]+部分\s+([^\n（(]+)")


def section_for(number: int) -> str:
    return next((name for first, last, name in SECTIONS if first <= number <= last), "未分类")


def extract_questions(pdf_path: Path = PAPER) -> list[dict]:
    reader = PdfReader(str(pdf_path))
    page_texts = [(page.extract_text() or "") for page in reader.pages]
    first_question_page = next(
        (
            index
            for index, text in enumerate(page_texts)
            if any(int(match.group(1)) == 1 for match in QSTART.finditer(text))
            and OPTION.search(text)
        ),
        None,
    )
    if first_question_page is None:
        raise ValueError("未找到第 1 题。请确认 PDF 含有可提取文字；纯扫描图片需要先进行 OCR。")
    content_pages = page_texts[first_question_page:]
    page_offsets = []
    cursor = 0
    for page_number, text in enumerate(content_pages, start=first_question_page + 1):
        page_offsets.append((cursor, cursor + len(text), page_number))
        cursor += len(text) + 1
    full_text = "\n".join(content_pages)
    headings = [
        (match, re.sub(r"\s+", " ", match.group(1)).strip())
        for match in SECTION_HEADING.finditer(full_text)
    ]
    section_starts = []
    if headings and headings[0][1] != "政治理论":
        for heading, name in headings:
            next_question = QSTART.search(full_text, heading.end())
            if next_question:
                section_starts.append((int(next_question.group(1)), name))
    candidates = list(QSTART.finditer(full_text))
    matches = []
    expected = 1
    for match in candidates:
        if int(match.group(1)) == expected:
            matches.append(match)
            expected += 1
            if expected == 121:
                break
    if len(matches) != 120:
        raise ValueError(f"Expected 120 question starts, found {len(matches)}")
    items = []
    for index, match in enumerate(matches):
        number = int(match.group(1))
        end = matches[index + 1].start() if index + 1 < len(matches) else len(full_text)
        raw = full_text[match.end():end].strip()
        raw = PAGE_FOOTER.sub(" ", raw)
        raw = re.sub(r"\s+", " ", raw).strip()
        options = []
        option_matches = list(OPTION.finditer(raw))
        if len(option_matches) >= 4:
            stem = raw[:option_matches[0].start()].strip()
            for pos, opt in enumerate(option_matches):
                option_end = option_matches[pos + 1].start() if pos + 1 < len(option_matches) else len(raw)
                value = raw[opt.end():option_end].strip()
                if opt.group(1) == "D":
                    value = TRAILING_CONTENT.split(value, maxsplit=1)[0].strip()
                if value:
                    options.append({"key": opt.group(1), "text": value})
            # The question should have the complete four answer choices, not incidental A-D citations.
            if [o["key"] for o in options[-4:]] == list("ABCD"):
                options = options[-4:]
            else:
                options = []
                stem = raw
        else:
            stem = raw
        stem = TRAILING_CONTENT.split(stem, maxsplit=1)[0].strip()
        if not options:
            stem = re.sub(r"(?:\s+[A-D][．.、]\s*){2,}$", "", stem).strip()
        page = next((page_number for start, finish, page_number in page_offsets if start <= match.start() <= finish), 3)
        items.append({
            "number": number,
            "section": next(
                (name for first, name in reversed(section_starts) if first <= number),
                section_for(number),
            ),
            "stem": stem,
            "options": options,
            "page": page,
            "has_source_page": True,
        })
    by_number = {item["number"]: item for item in items}
    missing = set(range(1, 121)) - set(by_number)
    if missing:
        raise ValueError(f"Could not extract questions: {sorted(missing)}")
    return [by_number[n] for n in range(1, 121)]


def refresh() -> list[dict]:
    questions = extract_questions()
    QUESTIONS.write_text(json.dumps(questions, ensure_ascii=False, indent=2), encoding="utf-8")
    return questions


if __name__ == "__main__":
    qs = refresh()
    print(f"Imported {len(qs)} questions from {PAPER.name}")
    print("Parsed options:", sum(len(q["options"]) == 4 for q in qs))
