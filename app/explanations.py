import json
import re
from pathlib import Path

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
ANSWERS_PDF = ROOT / "data" / "2025-chongqing-xingce-answers.pdf"
EXPLANATIONS = ROOT / "data" / "explanations.json"
ANSWER_START = re.compile(r"(?m)^\s*(\d{1,3})[．.]\s*([A-D])\s*$")
PAGE_FOOTER = re.compile(r"\s*~\s*\d+\s*~\s*")
SECTION_HEADING = re.compile(r"\s*第[一二三四五六]部分\s+[^\n]+\s*")


def extract_explanations(pdf_path: Path = ANSWERS_PDF) -> list[dict]:
    reader = PdfReader(str(pdf_path))
    page_texts = [(page.extract_text() or "") for page in reader.pages]
    content_pages = page_texts[1:]
    page_offsets = []
    cursor = 0
    for page_number, text in enumerate(content_pages, start=2):
        page_offsets.append((cursor, cursor + len(text), page_number))
        cursor += len(text) + 1

    full_text = "\n".join(content_pages)
    candidates = list(ANSWER_START.finditer(full_text))
    matches = []
    expected = 1
    for match in candidates:
        if int(match.group(1)) == expected:
            matches.append(match)
            expected += 1
            if expected == 121:
                break
    if len(matches) != 120:
        raise ValueError(f"Expected 120 explanations, found {len(matches)}")

    items = []
    for index, match in enumerate(matches):
        number = int(match.group(1))
        end = matches[index + 1].start() if index + 1 < len(matches) else len(full_text)
        explanation = full_text[match.end():end]
        explanation = PAGE_FOOTER.sub(" ", explanation)
        explanation = SECTION_HEADING.sub(" ", explanation)
        explanation = explanation.replace("【解析】", "", 1)
        explanation = re.sub(r"\s+", " ", explanation).strip()
        page = next(
            (page_number for start, finish, page_number in page_offsets if start <= match.start() <= finish),
            2,
        )
        items.append({
            "number": number,
            "answer": match.group(2),
            "explanation": explanation,
            "page": page,
        })
    return items


def refresh_explanations() -> list[dict]:
    items = extract_explanations()
    EXPLANATIONS.write_text(
        json.dumps(items, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return items


if __name__ == "__main__":
    explanations = refresh_explanations()
    print(f"Imported {len(explanations)} explanations from {ANSWERS_PDF.name}")
