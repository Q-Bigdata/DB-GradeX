from __future__ import annotations

import json
import re
import shutil
from collections import Counter
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
ARTIFACT_DIR = ROOT / "artifacts" / "00_bootstrap"


@dataclass
class CopiedFile:
    src: str
    dst: str


def ensure_dirs() -> None:
    for p in [
        RAW_DIR / "db",
        RAW_DIR / "exams",
        RAW_DIR / "answers",
        RAW_DIR / "scores",
        ARTIFACT_DIR,
    ]:
        p.mkdir(parents=True, exist_ok=True)


def copy_if_exists(src: Path, dst: Path, copied: list[CopiedFile]) -> None:
    if not src.exists():
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    copied.append(CopiedFile(src=str(src), dst=str(dst)))


def copy_legacy_files() -> list[CopiedFile]:
    copied: list[CopiedFile] = []

                   
    copy_if_exists(DATA_DIR / "mygrade.sql", RAW_DIR / "db" / "mygrade.sql", copied)

                 
    for src in sorted(DATA_DIR.glob("*.docx")):
        copy_if_exists(src, RAW_DIR / "exams" / src.name, copied)
    for src in sorted(DATA_DIR.glob("*.pdf")):
        copy_if_exists(src, RAW_DIR / "exams" / src.name, copied)

                         
    for src in sorted(DATA_DIR.glob("*.xlsx")):
        copy_if_exists(src, RAW_DIR / "scores" / src.name, copied)

                     
    legacy_answer_dir = DATA_DIR / "answer sheet"
    if legacy_answer_dir.exists():
        for src in sorted(legacy_answer_dir.glob("*.sql")):
            copy_if_exists(src, RAW_DIR / "answers" / src.name, copied)

    return copied


def read_text_best_effort(path: Path) -> tuple[str, str]:
    data = path.read_bytes()
    for enc in ("utf-8", "gb18030", "gbk", "latin1"):
        try:
            return data.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace"), "utf-8-replace"


def parse_docx_paragraphs(path: Path) -> list[str]:
    with ZipFile(path) as zf:
        xml = zf.read("word/document.xml")
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    root = ET.fromstring(xml)

    lines: list[str] = []
    for p in root.findall(".//w:p", ns):
        chunks = []
        for t in p.findall(".//w:t", ns):
            if t.text:
                chunks.append(t.text)
        if chunks:
            line = "".join(chunks).strip()
            if line:
                lines.append(line)
    return lines


def inventory_schema(db_sql: Path) -> dict[str, Any]:
    if not db_sql.exists():
        return {"exists": False}

    text, encoding = read_text_best_effort(db_sql)
    tables = re.findall(r"CREATE TABLE `([^`]+)`", text, flags=re.IGNORECASE)

    table_blocks = list(
        re.finditer(
            r"CREATE TABLE `([^`]+)`\s*\((.*?)\)\s*ENGINE=",
            text,
            flags=re.IGNORECASE | re.DOTALL,
        )
    )
    table_details: dict[str, Any] = {}
    for m in table_blocks:
        table_name = m.group(1)
        block = m.group(2)
        fields = re.findall(r"^\s*`([^`]+)`\s+", block, flags=re.MULTILINE)
        pk = re.findall(r"PRIMARY KEY\s*\((.*?)\)", block, flags=re.IGNORECASE)
        table_details[table_name] = {
            "field_count": len(fields),
            "fields": fields,
            "primary_key_raw": pk[0] if pk else "",
        }

    inserts = Counter(re.findall(r"INSERT INTO `([^`]+)`", text, flags=re.IGNORECASE))
    return {
        "exists": True,
        "path": str(db_sql),
        "encoding": encoding,
        "table_count": len(tables),
        "tables": tables,
        "table_details": table_details,
        "insert_statements_per_table": dict(inserts),
    }


def inventory_exam(exam_files: list[Path]) -> dict[str, Any]:
    out: dict[str, Any] = {"count": len(exam_files), "files": []}
    for path in exam_files:
        if path.suffix.lower() != ".docx":
            out["files"].append({"path": str(path), "kind": path.suffix.lower()})
            continue
        lines = parse_docx_paragraphs(path)
        a_idx = next((i for i, s in enumerate(lines, 1) if "试题A" in s), None)
        b_idx = next((i for i, s in enumerate(lines, 1) if "试题B" in s), None)
        out["files"].append(
            {
                "path": str(path),
                "kind": "docx",
                "line_count": len(lines),
                "contains_exam_a": a_idx is not None,
                "contains_exam_b": b_idx is not None,
                "line_exam_a": a_idx,
                "line_exam_b": b_idx,
                "preview": lines[:20],
            }
        )
    return out


def classify_paper_hint(content: str) -> str:
    if (
        "软件开发工具" in content
        or "2022-2023-1" in content
        or "杨君萍" in content
        or "大数据管理与应用" in content
    ):
        return "B_or_mixed"
    if "梁晓雯" in content or "2021-2022-1" in content:
        return "A_or_mixed"
    return "unknown"


def inventory_answers(answer_files: list[Path]) -> dict[str, Any]:
    pattern_counter = Counter()
    encoding_counter = Counter()
    paper_hint_counter = Counter()
    files: list[dict[str, Any]] = []

    for f in answer_files:
        size = f.stat().st_size
        if size == 0:
            pattern_counter["empty"] += 1
            files.append({"name": f.name, "size": size, "empty": True})
            continue

        text, enc = read_text_best_effort(f)
        encoding_counter[enc] += 1

        if re.search(r"^\s*#\s*\d+", text, flags=re.MULTILINE):
            pattern_counter["hash_number"] += 1
        if re.search(r"/\*\s*\d+\s*[.)、]?", text, flags=re.DOTALL):
            pattern_counter["c_comment_number"] += 1
        if re.search(r"^\s*--\s*\d+\s*[.)、]?", text, flags=re.MULTILINE):
            pattern_counter["dash_number"] += 1
        if re.search(r"^\s*use\s+\w+", text, flags=re.MULTILINE | re.IGNORECASE):
            pattern_counter["has_use_stmt"] += 1
        if re.search(r"(create\s+procedure|create\s+function)", text, flags=re.IGNORECASE):
            pattern_counter["contains_sp_or_fn"] += 1

        hint = classify_paper_hint(text)
        paper_hint_counter[hint] += 1

        first_non_empty = ""
        for line in text.splitlines():
            s = line.strip()
            if s:
                first_non_empty = s[:140]
                break
        files.append(
            {
                "name": f.name,
                "size": size,
                "empty": False,
                "encoding_guess": enc,
                "paper_hint": hint,
                "first_non_empty_line": first_non_empty,
            }
        )

    return {
        "count": len(answer_files),
        "pattern_stats": dict(pattern_counter),
        "encoding_stats": dict(encoding_counter),
        "paper_hint_stats": dict(paper_hint_counter),
        "files": files,
    }


def inventory_scores(score_files: list[Path]) -> dict[str, Any]:
    out: dict[str, Any] = {"count": len(score_files), "files": []}
    for path in score_files:
        wb = pd.ExcelFile(path)
        sheet_summaries = []
        for name in wb.sheet_names:
            df = wb.parse(name)
            cols = [str(c) for c in df.columns]
            sheet_summaries.append(
                {
                    "sheet_name": name,
                    "shape": [int(df.shape[0]), int(df.shape[1])],
                    "columns": cols,
                }
            )
        out["files"].append({"path": str(path), "sheets": sheet_summaries})
    return out


def write_markdown_report(payload: dict[str, Any], dst: Path) -> None:
    schema = payload.get("schema", {})
    exams = payload.get("exams", {})
    answers = payload.get("answers", {})
    scores = payload.get("scores", {})
    copied = payload.get("copied_files", [])

    lines = [
        "# Stage-1 Data Inventory",
        "",
        f"- Generated at (UTC): `{payload['generated_at_utc']}`",
        f"- Copied files into `data/raw/*`: **{len(copied)}**",
        "",
        "## Schema",
        f"- SQL exists: `{schema.get('exists', False)}`",
        f"- Table count: **{schema.get('table_count', 0)}**",
        f"- Tables: `{', '.join(schema.get('tables', []))}`",
        "",
        "## Exam Files",
        f"- Exam file count: **{exams.get('count', 0)}**",
    ]

    for item in exams.get("files", []):
        lines.append(f"- `{item.get('path')}`")
        if item.get("kind") == "docx":
            lines.append(
                "  - "
                + f"A: `{item.get('contains_exam_a')}`, "
                + f"B: `{item.get('contains_exam_b')}`, "
                + f"line_count: `{item.get('line_count')}`"
            )

    lines.extend(
        [
            "",
            "## Student Answers",
            f"- Answer file count: **{answers.get('count', 0)}**",
            f"- Pattern stats: `{answers.get('pattern_stats', {})}`",
            f"- Encoding stats: `{answers.get('encoding_stats', {})}`",
            f"- Paper hint stats: `{answers.get('paper_hint_stats', {})}`",
            "",
            "## Teacher Scores",
            f"- Score file count: **{scores.get('count', 0)}**",
        ]
    )

    for item in scores.get("files", []):
        lines.append(f"- `{item.get('path')}`")
        for s in item.get("sheets", []):
            lines.append(
                "  - "
                + f"`{s['sheet_name']}` shape={tuple(s['shape'])} columns={len(s['columns'])}"
            )

    lines.extend(
        [
            "",
            "## Key Risks Found",
            "- Student SQL answer formatting is inconsistent; robust question alignment is mandatory.",
            "- Some answer contents contain mojibake-like Chinese text and require normalization heuristics.",
            "- Teacher score workbook has multiple sheets with different structures; normalization is required.",
        ]
    )

    dst.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    ensure_dirs()
    copied = copy_legacy_files()

    db_sql = RAW_DIR / "db" / "mygrade.sql"
    exam_files = sorted((RAW_DIR / "exams").glob("*"))
    answer_files = sorted((RAW_DIR / "answers").glob("*.sql"))
    score_files = sorted((RAW_DIR / "scores").glob("*.xlsx"))

    payload: dict[str, Any] = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "project_root": str(ROOT),
        "copied_files": [asdict(x) for x in copied],
        "schema": inventory_schema(db_sql),
        "exams": inventory_exam(exam_files),
        "answers": inventory_answers(answer_files),
        "scores": inventory_scores(score_files),
    }

    json_path = ARTIFACT_DIR / "data_inventory.json"
    md_path = ARTIFACT_DIR / "data_inventory.md"
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    write_markdown_report(payload, md_path)

    print(f"[stage1] wrote: {json_path}")
    print(f"[stage1] wrote: {md_path}")


if __name__ == "__main__":
    main()

