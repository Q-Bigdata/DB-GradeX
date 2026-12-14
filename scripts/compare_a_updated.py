"""Compare updated A paper scores (from online_runtime) with teacher scores."""
import json
from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]

df = pd.read_excel(ROOT / "data" / "成绩.xlsx")
teacher = {}
for _, row in df.iterrows():
    sid = str(row.iloc[0]).strip()
    teacher[sid] = {"total": int(row.iloc[-1]), "per_q": [int(row.iloc[i]) for i in range(2, 12)]}

grading_dir = ROOT / "artifacts" / "online_runtime" / "A" / "07_grading"
abs_diffs = []
print(f"{'StudentID':>15} | {'Model':>5} | {'Teacher':>7} | {'Diff':>6}")
print("-" * 50)
for f in sorted(grading_dir.glob("*_grading.json")):
    d = json.load(open(f, encoding="utf-8"))
    sid = d.get("student_id", "")
    if sid not in teacher or d.get("paper") != "A":
        continue
    t = teacher[sid]
    model = d.get("total_score", 0)
    diff = model - t["total"]
    abs_diffs.append(abs(diff))
    marker = " ***" if abs(diff) > 10 else (" *" if abs(diff) > 5 else "")
    print(f"{sid:>15} | {model:>5} | {t['total']:>7} | {diff:>+6.1f}{marker}")

print(f"\n--- {len(abs_diffs)} A-paper students ---")
mae = sum(abs_diffs) / len(abs_diffs)
w5 = sum(1 for d in abs_diffs if d <= 5)
w10 = sum(1 for d in abs_diffs if d <= 10)
print(f"MAE: {mae:.1f}")
print(f"Within 5 pts: {w5}/{len(abs_diffs)} ({w5/len(abs_diffs)*100:.0f}%)")
print(f"Within 10 pts: {w10}/{len(abs_diffs)} ({w10/len(abs_diffs)*100:.0f}%)")
print(f"Max diff: {max(abs_diffs):.0f}")
