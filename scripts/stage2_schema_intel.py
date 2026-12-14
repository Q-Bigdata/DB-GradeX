from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
SQL_PATH = ROOT / "data" / "raw" / "db" / "mygrade.sql"
OUT_DIR = ROOT / "artifacts" / "01_schema"


@dataclass
class ColumnDef:
    name: str
    data_type: str
    raw_definition: str
    nullable: bool
    has_default: bool
    is_generated: bool
    generated_expr: str | None
    semantic_tags: list[str]


def read_sql(path: Path) -> str:
    data = path.read_bytes()
    for enc in ("utf-8", "gb18030", "gbk", "latin1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def normalize_token(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def singular(table: str) -> str:
    t = table.lower()
    if t.endswith("ies"):
        return t[:-3] + "y"
    if t.endswith("s"):
        return t[:-1]
    return t


def semantic_tags(column_name: str, data_type: str) -> list[str]:
    n = column_name.lower()
    dt = data_type.lower()
    tags: list[str] = []

    if n.endswith("id") or n in {"classno", "courseid", "studentid", "teacherid"}:
        tags.append("identifier")
    if "name" in n or "title" in n:
        tags.append("name_or_title")
    if "score" in n or n == "level":
        tags.append("grading")
    if "date" in n or "time" in n or "period" in n:
        tags.append("time_period")
    if "phone" in n or "email" in n or "qq" in n or "weixin" in n:
        tags.append("contact")
    if "json" in dt:
        tags.append("json_struct")
    if "text" in dt:
        tags.append("textual")
    if any(k in dt for k in ("char", "text", "json")):
        tags.append("string_like")
    if any(k in dt for k in ("int", "decimal", "float", "double", "numeric")):
        tags.append("numeric_like")

    return tags


def parse_create_tables(sql_text: str) -> dict[str, Any]:
    table_pattern = re.compile(
        r"CREATE TABLE `([^`]+)`\s*\((.*?)\)\s*ENGINE=([^;]+);",
        flags=re.IGNORECASE | re.DOTALL,
    )
    out: dict[str, Any] = {}

    for m in table_pattern.finditer(sql_text):
        table_name = m.group(1)
        body = m.group(2)
        options = m.group(3).strip()
        lines = [ln.strip() for ln in body.splitlines() if ln.strip()]

        columns: list[ColumnDef] = []
        primary_keys: list[str] = []
        unique_keys: list[dict[str, Any]] = []
        indexes: list[dict[str, Any]] = []
        explicit_foreign_keys: list[dict[str, Any]] = []

        for ln in lines:
            line = ln.rstrip(",")
            if line.startswith("`"):
                cm = re.match(r"^`([^`]+)`\s+(.*)$", line)
                if not cm:
                    continue
                col_name = cm.group(1)
                rest = cm.group(2).strip()
                dt_match = re.match(r"^([a-zA-Z]+(?:\([^)]*\))?)", rest)
                dtype = dt_match.group(1) if dt_match else rest.split()[0]

                gen_match = re.search(
                    r"GENERATED\s+ALWAYS\s+AS\s*\((.*?)\)",
                    rest,
                    flags=re.IGNORECASE,
                )
                is_generated = gen_match is not None
                generated_expr = gen_match.group(1) if gen_match else None

                columns.append(
                    ColumnDef(
                        name=col_name,
                        data_type=dtype,
                        raw_definition=rest,
                        nullable=("NOT NULL" not in rest.upper()),
                        has_default=("DEFAULT" in rest.upper()),
                        is_generated=is_generated,
                        generated_expr=generated_expr,
                        semantic_tags=semantic_tags(col_name, dtype),
                    )
                )
                continue

            pk_match = re.search(r"PRIMARY KEY\s*\((.*?)\)", line, flags=re.IGNORECASE)
            if pk_match:
                primary_keys = re.findall(r"`([^`]+)`", pk_match.group(1))
                continue

            uq_match = re.search(
                r"UNIQUE KEY\s+`([^`]+)`\s*\((.*?)\)",
                line,
                flags=re.IGNORECASE,
            )
            if uq_match:
                unique_keys.append(
                    {
                        "name": uq_match.group(1),
                        "columns": re.findall(r"`([^`]+)`", uq_match.group(2)),
                    }
                )
                continue

            key_match = re.search(r"KEY\s+`([^`]+)`\s*\((.*?)\)", line, flags=re.IGNORECASE)
            if key_match:
                indexes.append(
                    {
                        "name": key_match.group(1),
                        "columns": re.findall(r"`([^`]+)`", key_match.group(2)),
                    }
                )
                continue

            fk_match = re.search(
                r"FOREIGN KEY\s*\((.*?)\)\s*REFERENCES\s+`([^`]+)`\s*\((.*?)\)",
                line,
                flags=re.IGNORECASE,
            )
            if fk_match:
                explicit_foreign_keys.append(
                    {
                        "columns": re.findall(r"`([^`]+)`", fk_match.group(1)),
                        "ref_table": fk_match.group(2),
                        "ref_columns": re.findall(r"`([^`]+)`", fk_match.group(3)),
                    }
                )

        out[table_name] = {
            "table_name": table_name,
            "table_options": options,
            "columns": [c.__dict__ for c in columns],
            "primary_key": primary_keys,
            "unique_keys": unique_keys,
            "indexes": indexes,
            "explicit_foreign_keys": explicit_foreign_keys,
        }
    return out


def split_insert_rows(values_blob: str) -> list[str]:
    rows: list[str] = []
    in_quote = False
    depth = 0
    start_idx = -1
    i = 0
    n = len(values_blob)

    while i < n:
        ch = values_blob[i]
        if ch == "'":
                                          
            if in_quote and i + 1 < n and values_blob[i + 1] == "'":
                i += 2
                continue
            in_quote = not in_quote
        elif not in_quote:
            if ch == "(":
                if depth == 0:
                    start_idx = i + 1
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0 and start_idx >= 0:
                    rows.append(values_blob[start_idx:i])
                    start_idx = -1
        i += 1
    return rows


def split_row_values(row_blob: str) -> list[str]:
    values: list[str] = []
    in_quote = False
    start = 0
    i = 0
    n = len(row_blob)
    while i < n:
        ch = row_blob[i]
        if ch == "'":
            if in_quote and i + 1 < n and row_blob[i + 1] == "'":
                i += 2
                continue
            in_quote = not in_quote
        elif ch == "," and not in_quote:
            values.append(row_blob[start:i].strip())
            start = i + 1
        i += 1
    values.append(row_blob[start:].strip())
    return values


def unquote_sql_value(token: str) -> str | None:
    t = token.strip()
    if t.upper() == "NULL":
        return None
    if len(t) >= 2 and t[0] == "'" and t[-1] == "'":
        return t[1:-1].replace("''", "'")
    return t


def parse_insert_data(
    sql_text: str,
    tables: dict[str, Any],
) -> tuple[dict[str, int], dict[str, dict[str, list[str]]], dict[str, list[dict[str, Any]]]]:
    insert_pattern = re.compile(
        r"INSERT INTO `([^`]+)`(?:\s*\((.*?)\))?\s*VALUES\s*(.*?);",
        flags=re.IGNORECASE | re.DOTALL,
    )
    row_count_by_table: dict[str, int] = defaultdict(int)
    col_samples: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    row_samples: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for m in insert_pattern.finditer(sql_text):
        table = m.group(1)
        col_list_raw = m.group(2)
        blob = m.group(3)
        rows = split_insert_rows(blob)
        row_count_by_table[table] += len(rows)

        table_meta = tables.get(table, {})
        insertable_cols = [c["name"] for c in table_meta.get("columns", []) if not c["is_generated"]]
        if col_list_raw:
            listed_cols = re.findall(r"`([^`]+)`", col_list_raw)
            if listed_cols:
                insertable_cols = listed_cols

        for row_idx, row in enumerate(rows):
            vals = [unquote_sql_value(v) for v in split_row_values(row)]
                                                                                 
            pairs = list(zip(insertable_cols, vals))

                                                 
            for col, v in pairs:
                if v is None:
                    continue
                if v == "":
                    continue
                if len(col_samples[table][col]) < 1000:
                    col_samples[table][col].append(v)

                                  
            if row_idx < 3 and len(row_samples[table]) < 3:
                row_samples[table].append({k: v for k, v in pairs[:12]})

    return dict(row_count_by_table), col_samples, dict(row_samples)


def dtype_family(dtype: str) -> str:
    d = dtype.lower()
    if any(k in d for k in ("char", "text", "json")):
        return "string"
    if any(k in d for k in ("int", "decimal", "float", "double", "numeric")):
        return "numeric"
    if any(k in d for k in ("date", "time", "year")):
        return "time"
    return "other"


def infer_relationships(
    tables: dict[str, Any],
    col_samples: dict[str, dict[str, list[str]]],
) -> list[dict[str, Any]]:
    pk_single: dict[str, str] = {}
    col_meta: dict[tuple[str, str], dict[str, Any]] = {}
    for tname, tmeta in tables.items():
        if len(tmeta.get("primary_key", [])) == 1:
            pk_single[tname] = tmeta["primary_key"][0]
        for c in tmeta.get("columns", []):
            col_meta[(tname, c["name"])] = c

                                             
    pk_values: dict[str, set[str]] = {}
    for tname, pk_col in pk_single.items():
        vals = col_samples.get(tname, {}).get(pk_col, [])
        pk_values[tname] = set(v for v in vals if v)

    inferred: list[dict[str, Any]] = []
    for src_table, src_meta in tables.items():
        src_cols = src_meta.get("columns", [])
        src_pk = set(src_meta.get("primary_key", []))
        for col in src_cols:
            src_col = col["name"]
            if src_col in src_pk:
                continue

            src_norm = normalize_token(src_col)
            src_family = dtype_family(col["data_type"])
            src_vals = set(v for v in col_samples.get(src_table, {}).get(src_col, []) if v)

            for dst_table, dst_pk in pk_single.items():
                dst_norm = normalize_token(dst_pk)
                name_score = 0.0
                reasons: list[str] = []

                if src_norm == dst_norm:
                    name_score = 0.55
                    reasons.append("column_name_matches_target_pk")
                elif src_norm.endswith(dst_norm) or dst_norm.endswith(src_norm):
                    name_score = 0.45
                    reasons.append("column_name_suffix_prefix_match")
                elif src_norm in {"cityid", "regionid"} and dst_table.lower() == "areas" and dst_norm == "areaid":
                    name_score = 0.40
                    reasons.append("city_region_to_area_domain_synonym")
                elif src_norm.endswith("id") and singular(dst_table) in src_norm:
                    name_score = 0.40
                    reasons.append("column_mentions_target_entity")
                elif src_table == dst_table and src_norm.startswith("parent") and dst_norm.endswith("id"):
                    name_score = 0.35
                    reasons.append("self_parent_hierarchy_pattern")
                elif "course" in src_norm and dst_norm == "courseid":
                    name_score = 0.35
                    reasons.append("course_keyword_to_courseid")
                elif src_norm == "classno" and dst_norm == "classno":
                    name_score = 0.55
                    reasons.append("classno_exact_match")

                if name_score == 0:
                    continue

                dst_col_meta = col_meta.get((dst_table, dst_pk))
                dst_family = dtype_family(dst_col_meta["data_type"]) if dst_col_meta else "other"
                type_score = 0.15 if src_family == dst_family else 0.05
                if src_family == dst_family:
                    reasons.append("data_type_family_compatible")
                else:
                    reasons.append("data_type_family_mismatch")

                overlap_score = 0.0
                overlap_ratio = None
                if src_vals and pk_values.get(dst_table):
                    shared = len(src_vals & pk_values[dst_table])
                    denom = min(len(src_vals), len(pk_values[dst_table]))
                    overlap_ratio = (shared / denom) if denom else 0.0
                    if overlap_ratio >= 0.8:
                        overlap_score = 0.30
                    elif overlap_ratio >= 0.5:
                        overlap_score = 0.25
                    elif overlap_ratio >= 0.2:
                        overlap_score = 0.15
                    elif overlap_ratio > 0:
                        overlap_score = 0.05
                    reasons.append(f"value_overlap_ratio={overlap_ratio:.3f}")
                elif col.get("is_generated"):
                    overlap_score = 0.08
                    reasons.append("generated_column_no_direct_values")

                confidence = round(min(1.0, name_score + type_score + overlap_score), 3)
                if confidence < 0.55:
                    continue

                inferred.append(
                    {
                        "src_table": src_table,
                        "src_column": src_col,
                        "dst_table": dst_table,
                        "dst_column": dst_pk,
                        "confidence": confidence,
                        "kind": "inferred",
                        "overlap_ratio": overlap_ratio,
                        "reasons": reasons,
                    }
                )

                                                                                    
    best: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    for rel in inferred:
        k = (rel["src_table"], rel["src_column"], rel["dst_table"], rel["dst_column"])
        old = best.get(k)
        if old is None or rel["confidence"] > old["confidence"]:
            best[k] = rel
    return sorted(best.values(), key=lambda x: (-x["confidence"], x["src_table"], x["src_column"]))


def build_graph_payload(
    tables: dict[str, Any],
    relationships: list[dict[str, Any]],
) -> dict[str, Any]:
    nodes = []
    for tname, tmeta in tables.items():
        nodes.append(
            {
                "id": tname,
                "label": tname,
                "column_count": len(tmeta.get("columns", [])),
                "pk": tmeta.get("primary_key", []),
            }
        )

    edges = []
    for r in relationships:
        edges.append(
            {
                "source": r["src_table"],
                "target": r["dst_table"],
                "label": f"{r['src_column']} -> {r['dst_column']}",
                "confidence": r["confidence"],
                "kind": r["kind"],
            }
        )
    return {"nodes": nodes, "edges": edges}


def bfs_path(
    adjacency: dict[str, list[tuple[str, str]]],
    start: str,
    goal: str,
    max_depth: int = 5,
) -> list[tuple[str, str, str]] | None:
                                            
    queue: list[tuple[str, list[tuple[str, str, str]]]] = [(start, [])]
    seen = {start}

    while queue:
        node, path = queue.pop(0)
        if len(path) >= max_depth:
            continue
        for nxt, label in adjacency.get(node, []):
            new_path = path + [(node, label, nxt)]
            if nxt == goal:
                return new_path
            if nxt not in seen:
                seen.add(nxt)
                queue.append((nxt, new_path))
    return None


def build_typical_query_paths(relationships: list[dict[str, Any]]) -> list[dict[str, Any]]:
    adjacency: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for r in relationships:
        adjacency[r["src_table"]].append((r["dst_table"], f"{r['src_column']}={r['dst_column']}"))
        adjacency[r["dst_table"]].append((r["src_table"], f"{r['dst_column']}={r['src_column']}"))

    templates = [
        ("students", "grades", "student_grade"),
        ("grades", "classes", "grade_class"),
        ("classes", "teachers", "class_teacher"),
        ("classes", "courses", "class_course"),
        ("students", "departments", "student_department"),
        ("students", "areas", "student_city"),
        ("precourses", "courses", "course_prerequisite"),
        ("areas", "areas", "area_hierarchy"),
    ]

    paths = []
    for src, dst, name in templates:
        p = bfs_path(adjacency, src, dst, max_depth=4)
        if not p:
            continue
        paths.append(
            {
                "path_name": name,
                "from": src,
                "to": dst,
                "steps": [{"src": a, "join": b, "dst": c} for a, b, c in p],
            }
        )
    return paths


def build_schema_markdown(schema_payload: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append("# MyGrade Schema Report")
    lines.append("")
    lines.append(f"- Generated at (UTC): `{schema_payload['generated_at_utc']}`")
    lines.append(f"- Source SQL: `{schema_payload['source_sql']}`")
    lines.append(f"- Table count: **{len(schema_payload['tables'])}**")
    lines.append(
        f"- Explicit foreign key count: **{len(schema_payload['explicit_relationships'])}** "
        "(this dump mostly has no explicit FK constraints)"
    )
    lines.append(f"- Inferred relationship count: **{len(schema_payload['inferred_relationships'])}**")
    lines.append("")

    lines.append("## Tables")
    for tname in schema_payload["table_order"]:
        t = schema_payload["tables"][tname]
        lines.append(f"### {tname}")
        lines.append(f"- Columns: `{len(t['columns'])}`")
        lines.append(f"- Primary key: `{t['primary_key']}`")
        lines.append(f"- Indexes: `{len(t['indexes'])}`")
        lines.append(f"- Estimated rows (from INSERT): `{t['estimated_row_count']}`")
        lines.append("- Key columns:")
        for c in t["columns"][:8]:
            lines.append(
                f"  - `{c['name']}` `{c['data_type']}` "
                f"generated={c['is_generated']} tags={c['semantic_tags']}"
            )
        if t["sample_rows"]:
            lines.append("- Sample rows (partial):")
            for row in t["sample_rows"]:
                lines.append(f"  - `{row}`")
        lines.append("")

    lines.append("## Inferred Relationships")
    for r in schema_payload["inferred_relationships"]:
        lines.append(
            "- "
            + f"`{r['src_table']}.{r['src_column']} -> {r['dst_table']}.{r['dst_column']}` "
            + f"(confidence={r['confidence']})"
        )

    lines.append("")
    lines.append("## Typical Query Paths")
    for p in schema_payload["typical_query_paths"]:
        lines.append(f"- `{p['path_name']}`: `{p['from']} -> {p['to']}`")
        for step in p["steps"]:
            lines.append(f"  - `{step['src']} JOIN {step['dst']} ON {step['join']}`")
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    if not SQL_PATH.exists():
        raise FileNotFoundError(f"Missing SQL file: {SQL_PATH}")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    sql_text = read_sql(SQL_PATH)

    tables = parse_create_tables(sql_text)
    row_counts, col_samples, row_samples = parse_insert_data(sql_text, tables)

    explicit_relationships: list[dict[str, Any]] = []
    for tname, tmeta in tables.items():
        for fk in tmeta.get("explicit_foreign_keys", []):
            explicit_relationships.append(
                {
                    "src_table": tname,
                    "src_columns": fk["columns"],
                    "dst_table": fk["ref_table"],
                    "dst_columns": fk["ref_columns"],
                    "kind": "explicit",
                }
            )

    inferred_relationships = infer_relationships(tables, col_samples)
    graph_payload = build_graph_payload(tables, inferred_relationships)
    query_paths = build_typical_query_paths(inferred_relationships)

    for tname, tmeta in tables.items():
        tmeta["estimated_row_count"] = row_counts.get(tname, 0)
        tmeta["sample_rows"] = row_samples.get(tname, [])

    schema_payload = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_sql": str(SQL_PATH),
        "table_order": sorted(tables.keys()),
        "tables": tables,
        "explicit_relationships": explicit_relationships,
        "inferred_relationships": inferred_relationships,
        "graph": graph_payload,
        "typical_query_paths": query_paths,
    }

    knowledge_json = OUT_DIR / "schema_knowledge.json"
    graph_json = OUT_DIR / "relationship_graph.json"
    paths_json = OUT_DIR / "query_paths.json"
    report_md = OUT_DIR / "schema_report.md"
    summary_md = OUT_DIR / "stage2_summary.md"

    knowledge_json.write_text(json.dumps(schema_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    graph_json.write_text(json.dumps(graph_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    paths_json.write_text(json.dumps(query_paths, ensure_ascii=False, indent=2), encoding="utf-8")
    report_md.write_text(build_schema_markdown(schema_payload), encoding="utf-8")

    summary_lines = [
        "# Stage 2 Summary",
        "",
        "## Completed",
        "- Parsed schema definitions from `mygrade.sql`",
        "- Extracted table/column/PK/index metadata",
        "- Estimated row counts from INSERT statements",
        "- Inferred inter-table relationships for grading-time joins",
        "- Generated schema knowledge artifacts for downstream modules",
        "",
        "## Output Files",
        f"- `{knowledge_json}`",
        f"- `{graph_json}`",
        f"- `{paths_json}`",
        f"- `{report_md}`",
        "",
        "## Acceptance Snapshot",
        f"- table_count={len(tables)}",
        f"- explicit_fk_count={len(explicit_relationships)}",
        f"- inferred_relationship_count={len(inferred_relationships)}",
        f"- typical_query_path_count={len(query_paths)}",
    ]
    summary_md.write_text("\n".join(summary_lines), encoding="utf-8")

    print(f"[stage2] wrote: {knowledge_json}")
    print(f"[stage2] wrote: {graph_json}")
    print(f"[stage2] wrote: {paths_json}")
    print(f"[stage2] wrote: {report_md}")
    print(f"[stage2] wrote: {summary_md}")


if __name__ == "__main__":
    main()
