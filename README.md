# DB-GradeX

DB-GradeX is an explainable, auditable, and iterative grading system for database practical exams.
It is designed for grading SQL-based student submissions against `mygrade` schema-aware references.

## Project Goals

- Understand `mygrade` schema deeply (tables, keys, relations, query paths)
- Generate structured reference answers for A/B papers with scoring rubrics
- Parse messy student scripts and align answer segments to question numbers
- Grade with hybrid strategy:
  - rule matching
  - SQL structure matching
  - SQL execution verification
  - LLM explanation
- Compare system scores with teacher scores and generate error reports
- Provide a teacher-facing web workflow for review and approval

## Run locally

The React teacher workspace includes schema exploration, SQL verification, reference review,
grading logs and results. See [the technical guide](DB-GradeX.md) for details in Chinese.

Use Python 3.10+ and Node.js with npm. In PowerShell, start the backend from the repository root.

```powershell
python -m pip install -e ".[dev]"
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

In a second terminal, start the frontend.

```powershell
Set-Location frontend
npm ci
npm run dev
```

Open [the local workspace](http://127.0.0.1:5173/). The login form uses prefilled demo credentials.
**Logging in clears the B-paper demo submissions, grading records, references and expert score file.**
Keep the demo on localhost and use a disposable teaching database.

This repository excludes student work, exam papers, grade sheets, database dumps and generated
artifacts. Supply authorized local inputs for data-dependent views. Run the backend tests with
`python -m pytest backend/tests` to use synthetic student records.

## Directory Layout

```text
.
├─ artifacts/
│  ├─ 00_bootstrap/
│  ├─ 01_schema/
│  ├─ 02_exam_parsed/
│  ├─ 03_reference_answers/
│  ├─ 04_teacher_reviewed/
│  ├─ 05_answer_parsed/
│  ├─ 06_alignment/
│  ├─ 07_grading/
│  ├─ 08_new_solutions/
│  └─ 09_evaluation/
├─ backend/
│  ├─ app/
│  │  ├─ api/
│  │  ├─ core/
│  │  ├─ models/
│  │  ├─ repos/
│  │  ├─ services/
│  │  └─ tasks/
│  └─ tests/
├─ frontend/
│  └─ src/
│     ├─ components/
│     ├─ pages/
│     ├─ services/
│     └─ types/
├─ scripts/
├─ data/
│  ├─ raw/
│  │  ├─ db/
│  │  ├─ exams/
│  │  ├─ answers/
│  │  └─ scores/
│  ├─ staging/
│  │  ├─ db/
│  │  ├─ exams/
│  │  ├─ answers/
│  │  └─ scores/
│  └─ exports/
└─ README.md
```

## Data Organization Rules

### Raw data (`data/raw/`)

- `data/raw/db/*.sql`: source schema/data dump
- `data/raw/exams/*.docx|*.pdf`: source exam papers (A/B included)
- `data/raw/answers/*.sql`: source student answer scripts
- `data/raw/scores/*.xlsx`: teacher score files

Raw data should be immutable.

### Staging data (`data/staging/`)

- Normalized files for model and grader pipelines
- Parsed structured objects (JSON/SQLite)
- Canonical encodings and cleaned metadata

### Export data (`data/exports/`)

- Final grading workbook
- Per-student detail reports
- Error analysis report

### Auditable artifacts (`artifacts/`)

Each stage writes machine-readable + human-readable outputs:

- `json` for pipeline consumption
- `md` for teacher review

## How to Run Stage 1

### 1) Install dependencies

```bash
pip install -e .[dev]
```

### 2) Run bootstrap & inventory

```bash
python scripts/stage1_bootstrap.py
```

This script will:

- copy detected legacy source files into `data/raw/*`
- scan schema/exam/answers/scores
- output reports into:
  - `artifacts/00_bootstrap/data_inventory.json`
  - `artifacts/00_bootstrap/data_inventory.md`

### 3) Run schema intelligence (Stage 2)

```bash
python scripts/stage2_schema_intel.py
```

This script writes:

- `artifacts/01_schema/schema_knowledge.json`
- `artifacts/01_schema/relationship_graph.json`
- `artifacts/01_schema/query_paths.json`
- `artifacts/01_schema/schema_report.md`

### 4) Check the local API

Open:

- `http://127.0.0.1:8000/healthz`
- `http://127.0.0.1:8000/api/v1/health`
- `http://127.0.0.1:8000/api/v1/ai/status`

## Local configuration

The default AI gateway uses Qwen. Set `LLM_API_KEY` in the local `.env` file to enable model
requests. A comma-separated `LLM_API_KEYS` list takes priority for grading. Keep real credentials
out of `.env.example`. MySQL is disabled by default. The SQL workspace runs queries against the
configured database, and the reset command recreates it from `data/mygrade.sql`.

## Phase Plan (Summary)

1. Stage 1: bootstrap and data specification
2. Stage 2: schema intelligence module
3. Stage 3: exam parser + reference builder
4. Stage 4: teacher review workflow
5. Stage 5: student answer parser + alignment
6. Stage 6: grading engine
7. Stage 7: novel solution intake
8. Stage 8: evaluation and error analytics
9. Stage 9: web UI full workflow
