from __future__ import annotations

import json
import logging
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    from backend.app.core.config import get_settings
except ImportError:
    _root = Path(__file__).resolve().parents[1]
    if str(_root) not in sys.path:
        sys.path.insert(0, str(_root))
    from backend.app.core.config import get_settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(message)s")
logger = logging.getLogger("stage5")


ROOT = Path(__file__).resolve().parents[1]
ANS_DIR = ROOT / "data" / "raw" / "answers"
EXAM_A = ROOT / "artifacts" / "02_exam_parsed" / "exam_A_questions.json"
EXAM_B = ROOT / "artifacts" / "02_exam_parsed" / "exam_B_questions.json"

PARSED_OUT = ROOT / "artifacts" / "05_answer_parsed"
ALIGN_OUT = ROOT / "artifacts" / "06_alignment"


@dataclass
class Segment:
    segment_id: str
    explicit_question_no: int | None
    raw_text: str
    sql_blocks: list[str]
    sql_count: int
    length: int


def read_text_best_effort(path: Path) -> tuple[str, str]:
    data = path.read_bytes()
    for enc in ("utf-8", "gb18030", "gbk", "latin1"):
        try:
            return data.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace"), "utf-8-replace"


def parse_student_identity(filename: str) -> tuple[str, str]:
    stem = Path(filename).stem
    sid_match = re.search(r"(\d{10,})", stem)
    student_id = sid_match.group(1) if sid_match else f"unknown_{stem}"
    name = stem
    if sid_match:
        name = stem.replace(student_id, "")
    name = re.sub(r"[_\-\+\.\s]+", "", name).strip()
    if not name:
        name = "unknown"
    return student_id, name


def split_sql_blocks(text: str) -> list[str]:
    blocks: list[str] = []
    in_quote = False
    start = 0
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "'":
            if in_quote and i + 1 < n and text[i + 1] == "'":
                i += 2
                continue
            in_quote = not in_quote
        elif ch == ";" and not in_quote:
            chunk = text[start:i + 1].strip()
            if chunk:
                blocks.append(chunk)
            start = i + 1
        i += 1
    tail = text[start:].strip()
    if tail:
        blocks.append(tail)
    return blocks


                                                                
                                                               
                                                                

def _extract_qno_from_text(text: str) -> int | None:
    """Try to extract a question number from a short text snippet."""
    m = re.search(r'(?:^|\s)(\d{1,2})\s*[\.、\)\]：:\t]', text)
    if m:
        n = int(m.group(1))
        if 1 <= n <= 10:
            return n
    m = re.search(r'第\s*(\d{1,2})\s*题', text)
    if m:
        n = int(m.group(1))
        if 1 <= n <= 10:
            return n
    return None


def _split_by_comment_lines(text: str) -> list[tuple[int, str, int | None]]:
    """Split text by comment lines that look like question descriptions.

    Returns list of (position, chunk_text, question_no_or_None).
    Comments matched:  -- description  or  /* description */  or  # description
    Only matches descriptive comments (contain Chinese chars), not SQL comments.
    """
    lines = text.split("\n")
                                                                                      
    comment_starts: list[tuple[int, int, int | None]] = []                             
    char_pos = 0
    for i, line in enumerate(lines):
        stripped = line.strip()
        is_comment = False
        comment_text = stripped

        if stripped.startswith("--"):
            comment_text = stripped[2:].strip()
            is_comment = True
        elif stripped.startswith("#") and not stripped.startswith("#!"):
            comment_text = stripped[1:].strip()
            is_comment = True
        elif stripped.startswith("/*"):
            comment_text = stripped[2:].rstrip("*/").strip()
            is_comment = True

                                                                                         
        has_chinese = bool(re.search(r'[\u4e00-\u9fff]{2,}', comment_text))
        if is_comment and has_chinese and len(comment_text) >= 6:
            qno = _extract_qno_from_text(comment_text)
            comment_starts.append((i, char_pos, qno))

        char_pos += len(line) + 1             

    return comment_starts, lines


def build_segments(text: str) -> list[Segment]:
    """Main entry: split student answer text into per-question segments."""

    comment_starts, lines = _split_by_comment_lines(text)

    if len(comment_starts) >= 2:
                                                                             
        segments: list[Segment] = []
        for i, (line_idx, char_pos, qno) in enumerate(comment_starts):
            if i + 1 < len(comment_starts):
                end_pos = comment_starts[i + 1][1]
            else:
                end_pos = len(text)
            chunk = text[char_pos:end_pos].strip()
            if not chunk:
                continue
            sql_blocks = split_sql_blocks(chunk)
            segments.append(Segment(
                segment_id=f"seg_{len(segments) + 1:03d}",
                explicit_question_no=qno,
                raw_text=chunk,
                sql_blocks=sql_blocks,
                sql_count=len(sql_blocks),
                length=len(chunk),
            ))
        if segments:
            return segments

                                                                      
    anchors = _explicit_question_anchors(text)
    if len(anchors) >= 2:
        segments = []
        for i, (start, qn) in enumerate(anchors):
            end = anchors[i + 1][0] if i + 1 < len(anchors) else len(text)
            chunk = text[start:end].strip()
            sql_blocks = split_sql_blocks(chunk)
            segments.append(Segment(
                segment_id=f"seg_{i + 1:03d}",
                explicit_question_no=qn,
                raw_text=chunk,
                sql_blocks=sql_blocks,
                sql_count=len(sql_blocks),
                length=len(chunk),
            ))
        return segments

                                                                            
    segments = _split_by_sql_statements(text)
    if len(segments) >= 2:
        return segments

                                 
    sql_blocks = split_sql_blocks(text)
    return [Segment(
        segment_id="seg_001",
        explicit_question_no=None,
        raw_text=text.strip(),
        sql_blocks=sql_blocks,
        sql_count=len(sql_blocks),
        length=len(text),
    )]


def _explicit_question_anchors(text: str) -> list[tuple[int, int]]:
    """Extract (position, question_number) from question markers in text.
    Only matches markers that appear at the START of a comment or line, not inside SQL."""
    anchors: list[tuple[int, int]] = []
    patterns = [
                      
        re.compile(r"/\*\s*(\d{1,2})\s*[\.\t、\)\]：:]"),
                           
        re.compile(r"(?m)^\s*#\s*(\d{1,2})\s*[\.\t、\)\]：:]"),
                            
        re.compile(r"(?m)^\s*--\s*(\d{1,2})\s*[\.\t、\)\]：:]"),
             
        re.compile(r"第\s*(\d{1,2})\s*题"),
                   
        re.compile(r"题目?\s*(\d{1,2})\s*[\.\t、：:)\s]"),
    ]
    for pat in patterns:
        for m in pat.finditer(text):
            qn = int(m.group(1))
            if 1 <= qn <= 10:
                anchors.append((m.start(), qn))

    if not anchors:
        return []

    anchors.sort(key=lambda x: x[0])
                                 
    deduped: list[tuple[int, int]] = []
    for pos, qn in anchors:
        if deduped and abs(pos - deduped[-1][0]) < 10:
            continue
        deduped.append((pos, qn))

                                                                   
    result: list[tuple[int, int]] = []
    for pos, qn in deduped:
        if not result or qn >= result[-1][1]:
            result.append((pos, qn))
                                                                            

    return result


def _split_by_sql_statements(text: str) -> list[Segment]:
    """Split by semicolon-terminated SQL statements. Skip trivial ones."""
    blocks = split_sql_blocks(text)
    segments: list[Segment] = []
    for block in blocks:
        stripped = block.strip()
                                                                         
        if len(stripped) < 30:
            continue
                                                             
        if re.match(r'^\s*select\s+\*\s+from\s+\w+\s*;?\s*$', stripped, re.IGNORECASE):
            continue
        qno = _extract_qno_from_text(stripped[:100])                             
        segments.append(Segment(
            segment_id=f"seg_{len(segments) + 1:03d}",
            explicit_question_no=qno,
            raw_text=stripped,
            sql_blocks=[stripped],
            sql_count=1,
            length=len(stripped),
        ))
    return segments


                                                        
                                                     
                                                        

def infer_paper(text: str) -> str:
    score_a = 0
    score_b = 0
    a_terms = ["梁晓雯", "信息管理与信息系统", "2021-2022-1", "数据库原理与应用1"]
    b_terms = ["杨君萍", "大数据管理与应用", "2022-2023-1", "软件开发工具"]
    for t in a_terms:
        if t in text:
            score_a += 1
    for t in b_terms:
        if t in text:
            score_b += 1
    if score_a > score_b:
        return "A"
    if score_b > score_a:
        return "B"
    return "unknown"


                                                                
                                                  
                                                                

def _load_llm_tools():
    """Load LLM tools, return (chat_json, schema_summary) or (None, None)."""
    try:
        ROOT_DIR = Path(__file__).resolve().parents[1]
        if str(ROOT_DIR) not in sys.path:
            sys.path.insert(0, str(ROOT_DIR))
        from backend.app.services.ai_gateway.service import chat_json
        return chat_json
    except Exception as e:
        logger.warning(f"[stage5] LLM not available: {e}")
        return None


def ai_infer_paper(
    student_sql: str,
    question_bank: dict[str, list[dict[str, Any]]],
    chat_json_fn,
) -> str | None:
    """Use AI to determine which exam paper (A/B) a student answered."""
                                                    
    q_summary_a = "\n".join(
        f"  A{q['question_no']:02d}: {q['normalized_text'][:60]}"
        for q in question_bank.get("A", [])
    )
    q_summary_b = "\n".join(
        f"  B{q['question_no']:02d}: {q['normalized_text'][:60]}"
        for q in question_bank.get("B", [])
    )

                                                               
    sql_preview = student_sql[:2000]

    messages = [
        {"role": "system", "content": "你是数据库课程的助教，负责判断学生的答卷属于哪套试卷。"},
        {"role": "user", "content": f"""请判断以下学生SQL答案属于A卷还是B卷。

## A卷题目摘要
{q_summary_a}

## B卷题目摘要
{q_summary_b}

## 学生SQL答案（前2000字符）
```sql
{sql_preview}
```

请只输出纯JSON：
{{"paper": "A或B", "confidence": 0.0到1.0, "reason": "一句话判断理由"}}
"""}
    ]

    result = chat_json_fn(
        messages=messages,
        model=get_settings().llm_fast_model or get_settings().llm_model,
        temperature=0.05,
        max_tokens=256,
    )
    if result and result.get("paper") in ("A", "B"):
        logger.info(f"[stage5] AI paper inference: {result['paper']} (conf={result.get('confidence',0)})")
        return result["paper"]
    return None


def ai_align_segments(
    segments: list[Segment],
    questions: list[dict[str, Any]],
    paper: str,
    chat_json_fn,
) -> dict[str, list[str]] | None:
    """Use AI to align student SQL segments to exam questions.

    Returns: {question_id: [segment_ids]} or None on failure.
    """
                                                                  
    seg_summaries = []
    for s in segments:
        sql_preview = s.raw_text[:150].replace('\n', ' ')
        seg_summaries.append(f"  {s.segment_id} (qno={s.explicit_question_no}): {sql_preview}")
    seg_text = "\n".join(seg_summaries)

    q_summaries = []
    for q in questions:
        q_summaries.append(f"  {q['question_id']}: {q['normalized_text'][:80]}")
    q_text = "\n".join(q_summaries)

    messages = [
        {"role": "system", "content": (
            "你是数据库课程的助教，负责将学生的SQL代码段与考试题目对应起来。"
            "学生的SQL文件被分割成多个片段(segment)，每个片段可能对应一道题。"
            "你需要根据SQL内容判断每个片段最可能是回答哪道题。"
        )},
        {"role": "user", "content": f"""请将以下学生SQL片段与{paper}卷的题目对应。

## {paper}卷题目
{q_text}

## 学生SQL片段
{seg_text}

## 要求
1. 每个segment最多对应一道题
2. 一道题可以有多个segment（学生可能分多段作答）
3. 如果某segment无法确定对应哪道题，不要强行分配

请只输出纯JSON：
{{"alignments": [{{"segment_id": "seg_001", "question_id": "{paper}01", "confidence": 0.9}}]}}
"""}
    ]

    result = chat_json_fn(
        messages=messages,
        model=get_settings().llm_fast_model or get_settings().llm_model,
        temperature=0.05,
        max_tokens=1024,
    )

    if not result or "alignments" not in result:
        return None

                                 
    mapping: dict[str, list[str]] = {}
    for item in result["alignments"]:
        qid = item.get("question_id", "")
        sid = item.get("segment_id", "")
        conf = float(item.get("confidence", 0))
        if qid and sid and conf >= 0.3:
            mapping.setdefault(qid, []).append(sid)

    return mapping if mapping else None


                                                           
                                                          
                                                           

def load_question_bank() -> dict[str, list[dict[str, Any]]]:
    qa = json.loads(EXAM_A.read_text(encoding="utf-8"))
    qb = json.loads(EXAM_B.read_text(encoding="utf-8"))
    return {"A": qa, "B": qb}


def question_type_from_text(text: str) -> str:
    if "创建一个存储过程" in text:
        return "proc"
    if "创建一个用户函数" in text or "创建一个函数" in text:
        return "func"
    if "重修了" in text:
        return "retake"
    if "55 岁以上授课门数最多" in text or "55岁以上" in text:
        return "age_max_teacher"
    if "随机提取1个学生" in text or "随机提取" in text:
        return "random_rank"
    if "至少有 3 门课程" in text or "至少有3门" in text:
        return "top_rank"
    if "每个学生每个学期的选课门数" in text:
        return "period_summary"
    if "至少选了" in text:
        return "same_teacher_two_courses"
    return "query"


def key_terms(q_text: str) -> list[str]:
    terms = []
    terms.extend(re.findall(r'["\u201c\u201d\u2018\u2019\'\u300c\u300d](.*?)["\u201c\u201d\u2018\u2019\'\u300c\u300d]', q_text))
    for t in [
        "数据库原理与应用1", "软件开发工具", "梁晓雯", "杨君萍",
        "信息管理与信息系统", "大数据管理与应用",
        "2021-2022-1", "2022-2023-1", "55", "前修", "存储过程",
        "函数", "排名", "重修", "20195400001",
    ]:
        if t in q_text:
            terms.append(t)
    return sorted(set(terms))


def score_segment_to_question(seg: Segment, q: dict[str, Any]) -> tuple[float, list[str]]:
    score = 0.0
    reasons: list[str] = []
    qno = q["question_no"]
    q_text = q["normalized_text"]
    seg_text = seg.raw_text
    seg_low = seg_text.lower()

                                       
    if seg.explicit_question_no is not None and seg.explicit_question_no == qno:
        score += 0.75
        reasons.append("explicit_question_number_match")

                                                                         
    q_words = [w for w in re.findall(r'[\u4e00-\u9fff]{2,}', q_text) if len(w) >= 2]
    if q_words:
        matches = sum(1 for w in q_words if w in seg_text)
        ratio = matches / len(q_words)
        if ratio >= 0.5:
            score += 0.6
            reasons.append("question_text_match")
        elif ratio >= 0.25:
            score += 0.3
            reasons.append("partial_question_text_match")

                             
    qtype = question_type_from_text(q_text)
    if qtype == "proc" and "create procedure" in seg_low:
        score += 0.35
        reasons.append("create_procedure_pattern")
    if qtype == "func" and "create function" in seg_low:
        score += 0.35
        reasons.append("create_function_pattern")
    if qtype == "random_rank" and ("rank" in seg_low or "dense_rank" in seg_low or "rand()" in seg_low):
        score += 0.2
        reasons.append("ranking_pattern")
    if qtype == "period_summary" and ("group by" in seg_low and ("avg(" in seg_low or "count(" in seg_low)):
        score += 0.2
        reasons.append("summary_pattern")
    if qtype == "retake" and "having" in seg_low and ("count" in seg_low or "重修" in seg_text):
        score += 0.15
        reasons.append("retake_pattern")

                          
    for term in key_terms(q_text):
        if term and term in seg_text:
            score += 0.15
            reasons.append(f"term_match:{term}")

    return min(1.0, score), reasons


def align_segments_to_questions(
    paper: str,
    segments: list[Segment],
    question_bank: dict[str, list[dict[str, Any]]],
) -> dict[str, Any]:
    questions = question_bank[paper]
    by_qid: dict[str, dict[str, Any]] = {}

    for q in questions:
        by_qid[q["question_id"]] = {
            "question_id": q["question_id"],
            "question_no": q["question_no"],
            "question_text": q["normalized_text"],
            "matched_segments": [],
            "final_confidence": 0.0,
            "status": "missing",
            "rationales": [],
        }

                                      
    scores: list[tuple[str, str, float, list[str]]] = []                                 
    for seg in segments:
        for q in questions:
            s, reasons = score_segment_to_question(seg, q)
            if s >= 0.15:
                scores.append((seg.segment_id, q["question_id"], s, reasons))

                                                                  
                                                         
    scores.sort(key=lambda x: -x[2])
    assigned_segs: set[str] = set()
    unassigned_segments: list[str] = []

    for seg_id, qid, sc, reasons in scores:
        if seg_id in assigned_segs:
            continue
        by_qid[qid]["matched_segments"].append(seg_id)
        by_qid[qid]["final_confidence"] = max(by_qid[qid]["final_confidence"], round(sc, 3))
        by_qid[qid]["status"] = "aligned"
        by_qid[qid]["rationales"] = sorted(set(by_qid[qid]["rationales"] + reasons))
        assigned_segs.add(seg_id)

    for seg in segments:
        if seg.segment_id not in assigned_segs:
            unassigned_segments.append(seg.segment_id)

    missing = [qid for qid, x in by_qid.items() if x["status"] == "missing"]
    answered = [qid for qid, x in by_qid.items() if x["status"] == "aligned"]

    return {
        "paper": paper,
        "question_alignment": list(by_qid.values()),
        "summary": {
            "answered_count": len(answered),
            "missing_count": len(missing),
            "missing_questions": missing,
            "unassigned_segments": unassigned_segments,
        },
    }


def best_paper_by_alignment(
    segments: list[Segment],
    question_bank: dict[str, list[dict[str, Any]]],
) -> tuple[str, dict[str, Any]]:
    cand = {}
    for p in ("A", "B"):
        aligned = align_segments_to_questions(p, segments, question_bank)
        conf_sum = sum(item["final_confidence"] for item in aligned["question_alignment"])
        answered = aligned["summary"]["answered_count"]
        cand[p] = (answered, conf_sum, aligned)
    best = sorted(cand.items(), key=lambda x: (x[1][0], x[1][1]), reverse=True)[0]
    return best[0], best[1][2]


                     
                     
                     

def main() -> None:
    PARSED_OUT.mkdir(parents=True, exist_ok=True)
    ALIGN_OUT.mkdir(parents=True, exist_ok=True)
    question_bank = load_question_bank()

                                      
    chat_json_fn = _load_llm_tools()
    if chat_json_fn:
        logger.info("[stage5] LLM loaded for AI-enhanced parsing")
    else:
        logger.info("[stage5] Running in rule-only mode")

    answer_files = sorted(ANS_DIR.glob("*.sql"))
    stage_summary = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "answer_file_count": len(answer_files),
        "students": [],
        "stats": {
            "empty_files": 0,
            "paper_A": 0,
            "paper_B": 0,
            "paper_unknown": 0,
            "avg_answered_questions": 0.0,
            "ai_paper_inferences": 0,
            "ai_alignments": 0,
        },
    }
    answered_total = 0
    valid_count = 0
    ai_paper_count = 0
    ai_align_count = 0

    for path in answer_files:
        student_id, student_name = parse_student_identity(path.name)
        text, encoding = read_text_best_effort(path)
        text = text.replace("\r\n", "\n")
        empty = len(text.strip()) == 0

        if empty:
            stage_summary["stats"]["empty_files"] += 1
            parsed_payload = {
                "student_id": student_id, "student_name": student_name,
                "source_file": str(path), "encoding_guess": encoding,
                "paper_hint": "unknown", "empty": True, "segments": [],
            }
            alignment_payload = {
                "student_id": student_id, "student_name": student_name,
                "paper": "unknown", "question_alignment": [],
                "summary": {"answered_count": 0, "missing_count": 10, "missing_questions": [], "unassigned_segments": []},
                "empty": True,
            }
            (PARSED_OUT / f"{student_id}.json").write_text(
                json.dumps(parsed_payload, ensure_ascii=False, indent=2), encoding="utf-8")
            (ALIGN_OUT / f"{student_id}_alignment.json").write_text(
                json.dumps(alignment_payload, ensure_ascii=False, indent=2), encoding="utf-8")
            stage_summary["students"].append({
                "student_id": student_id, "student_name": student_name,
                "paper": "unknown", "empty": True, "answered_count": 0,
            })
            continue

        segments = build_segments(text)
        paper_hint = infer_paper(text)

                                                                  
        if paper_hint == "unknown" and chat_json_fn:
            try:
                ai_paper = ai_infer_paper(text, question_bank, chat_json_fn)
                if ai_paper:
                    paper_hint = ai_paper
                    ai_paper_count += 1
                    time.sleep(0.3)
            except Exception as e:
                logger.warning(f"[stage5] AI paper inference failed for {student_id}: {e}")

        if paper_hint == "unknown":
            chosen_paper, aligned = best_paper_by_alignment(segments, question_bank)
            paper = chosen_paper
        else:
            paper = paper_hint
            aligned = align_segments_to_questions(paper, segments, question_bank)

                                                          
        low_conf_count = sum(
            1 for qa in aligned["question_alignment"]
            if qa["status"] == "missing" or qa["final_confidence"] < 0.3
        )
        if chat_json_fn and low_conf_count >= 3 and len(segments) >= 3:
            try:
                ai_mapping = ai_align_segments(
                    segments, question_bank[paper], paper, chat_json_fn
                )
                if ai_mapping:
                                                            
                    for qa in aligned["question_alignment"]:
                        qid = qa["question_id"]
                        if qid in ai_mapping and (qa["status"] == "missing" or qa["final_confidence"] < 0.3):
                            ai_segs = ai_mapping[qid]
                                                   
                            valid_segs = [s for s in ai_segs if s in {seg.segment_id for seg in segments}]
                            if valid_segs:
                                qa["matched_segments"] = valid_segs
                                qa["final_confidence"] = 0.6
                                qa["status"] = "ai_aligned"
                                qa["rationales"] = qa.get("rationales", []) + ["ai_alignment"]
                                ai_align_count += 1
                                       
                    missing = [qa["question_id"] for qa in aligned["question_alignment"] if qa["status"] == "missing"]
                    answered = [qa["question_id"] for qa in aligned["question_alignment"] if qa["status"] != "missing"]
                    aligned["summary"]["answered_count"] = len(answered)
                    aligned["summary"]["missing_count"] = len(missing)
                    aligned["summary"]["missing_questions"] = missing
                    time.sleep(0.3)
            except Exception as e:
                logger.warning(f"[stage5] AI alignment failed for {student_id}: {e}")

        if paper == "A":
            stage_summary["stats"]["paper_A"] += 1
        elif paper == "B":
            stage_summary["stats"]["paper_B"] += 1
        else:
            stage_summary["stats"]["paper_unknown"] += 1

        seg_payload = [
            {
                "segment_id": s.segment_id,
                "explicit_question_no": s.explicit_question_no,
                "raw_text": s.raw_text,
                "sql_blocks": s.sql_blocks,
                "sql_count": s.sql_count,
                "length": s.length,
            }
            for s in segments
        ]

        parsed_payload = {
            "student_id": student_id, "student_name": student_name,
            "source_file": str(path), "encoding_guess": encoding,
            "paper_hint": paper_hint, "paper_selected": paper,
            "empty": False, "segments": seg_payload,
        }
        alignment_payload = {
            "student_id": student_id, "student_name": student_name,
            "paper": paper,
            "question_alignment": aligned["question_alignment"],
            "summary": aligned["summary"],
            "empty": False,
        }

        (PARSED_OUT / f"{student_id}.json").write_text(
            json.dumps(parsed_payload, ensure_ascii=False, indent=2), encoding="utf-8")
        (ALIGN_OUT / f"{student_id}_alignment.json").write_text(
            json.dumps(alignment_payload, ensure_ascii=False, indent=2), encoding="utf-8")

        answered_count = aligned["summary"]["answered_count"]
        answered_total += answered_count
        valid_count += 1
        stage_summary["students"].append({
            "student_id": student_id, "student_name": student_name,
            "paper": paper, "empty": False,
            "segment_count": len(segments),
            "answered_count": answered_count,
            "missing_count": aligned["summary"]["missing_count"],
        })

    if valid_count > 0:
        stage_summary["stats"]["avg_answered_questions"] = round(answered_total / valid_count, 3)
    stage_summary["stats"]["ai_paper_inferences"] = ai_paper_count
    stage_summary["stats"]["ai_alignments"] = ai_align_count

    stage_json = ROOT / "artifacts" / "05_answer_parsed" / "stage5_summary.json"
    stage_md = ROOT / "artifacts" / "05_answer_parsed" / "stage5_summary.md"
    stage_json.write_text(json.dumps(stage_summary, ensure_ascii=False, indent=2), encoding="utf-8")
    stage_md.write_text(
        "\n".join([
            "# Stage 5 Summary (AI-Enhanced)", "",
            "## Completed",
            "- Parsed student answer scripts into structured segments",
            "- Detected question boundaries via comment lines and explicit anchors",
            "- AI-enhanced paper inference for uncertain cases",
            "- AI-enhanced segment-to-question alignment for low-confidence matches",
            "- Wrote parsed and alignment artifacts to disk", "",
            "## Acceptance Snapshot",
            f"- answer_file_count={stage_summary['answer_file_count']}",
            f"- empty_files={stage_summary['stats']['empty_files']}",
            f"- paper_A={stage_summary['stats']['paper_A']}",
            f"- paper_B={stage_summary['stats']['paper_B']}",
            f"- avg_answered_questions={stage_summary['stats']['avg_answered_questions']}",
            f"- ai_paper_inferences={ai_paper_count}",
            f"- ai_alignments={ai_align_count}",
            "", "## Output Paths",
            f"- `{PARSED_OUT}`", f"- `{ALIGN_OUT}`", f"- `{stage_json}`", f"- `{stage_md}`",
        ]),
        encoding="utf-8",
    )

    print(f"[stage5] wrote: {stage_json}")
    print(f"[stage5] wrote: {stage_md}")
    print(f"[stage5] parsed files: {len(answer_files)}")


if __name__ == "__main__":
    main()
