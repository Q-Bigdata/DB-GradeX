import { useEffect, useMemo, useState } from "react";
import { api } from "../services/api";



function computeStats(list: any[]) {
  if (list.length === 0) {
    return { count: 0, avg: 0, max: 0, min: 0, pass: 0, passRate: 0 };
  }
  const scores = list.map((item) => Number(item.total_score || 0));
  const pass = scores.filter((score) => score >= 60).length;
  return {
    count: list.length,
    avg: scores.reduce((sum, score) => sum + score, 0) / list.length,
    max: Math.max(...scores),
    min: Math.min(...scores),
    pass,
    passRate: (pass / list.length) * 100,
  };
}

function computeErrorMetrics(rows: any[]) {
  if (rows.length === 0) {
    return { mae: 0, rmse: 0, bias: 0, within5: 0, within10: 0 };
  }

  let absSum = 0;
  let sqSum = 0;
  let diffSum = 0;
  let within5 = 0;
  let within10 = 0;

  for (const row of rows) {
    const diff = Number(row.model_score || 0) - Number(row.teacher_score || 0);
    absSum += Math.abs(diff);
    sqSum += diff * diff;
    diffSum += diff;
    if (Math.abs(diff) <= 5) within5 += 1;
    if (Math.abs(diff) <= 10) within10 += 1;
  }

  return {
    mae: absSum / rows.length,
    rmse: Math.sqrt(sqSum / rows.length),
    bias: diffSum / rows.length,
    within5: within5 / rows.length,
    within10: within10 / rows.length,
  };
}

function renderQuestionTable(title: string, questionMap: Record<string, any>) {
  const entries = Object.entries(questionMap).sort(([left], [right]) => left.localeCompare(right));
  if (entries.length === 0) {
    return (
      <div className="card">
        <h3>{title}</h3>
        <p className="text-sm text-muted">暂无按题统计数据。</p>
      </div>
    );
  }

  const sortedByRate = [...entries].sort(([, left]: any, [, right]: any) => {
    const leftRate = left.max > 0 ? left.avg / left.max : 0;
    const rightRate = right.max > 0 ? right.avg / right.max : 0;
    return leftRate - rightRate;
  });

  return (
    <div className="card">
      <h3>{title}</h3>
      <div className="table-wrapper mt-sm">
        <table>
          <thead>
            <tr>
              <th>题号</th>
              <th>满分</th>
              <th>平均分</th>
              <th>得分率</th>
              <th>分布</th>
            </tr>
          </thead>
          <tbody>
            {entries.map(([questionId, value]: any) => {
              const rate = value.max > 0 ? (value.avg / value.max) * 100 : 0;
              const color = rate >= 70 ? "#16a34a" : rate >= 50 ? "#d97706" : "#dc2626";
              return (
                <tr key={questionId}>
                  <td className="font-mono font-bold">{questionId}</td>
                  <td>{value.max}</td>
                  <td>
                    <strong style={{ color }}>{Number(value.avg).toFixed(2)}</strong>
                  </td>
                  <td>{rate.toFixed(1)}%</td>
                  <td style={{ width: "40%" }}>
                    <div className="bar-track" style={{ height: 16 }}>
                      <div
                        className="bar-fill"
                        style={{
                          width: `${Math.max(rate, 3)}%`,
                          background: color,
                        }}
                      >
                        <span className="bar-value">{Number(value.avg).toFixed(1)}</span>
                      </div>
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <div
        style={{
          marginTop: 10,
          padding: "8px 12px",
          background: "#eff6ff",
          borderRadius: 8,
          fontSize: "0.82rem",
          border: "1px solid #dbeafe",
        }}
      >
        <strong>重点关注：</strong>
        得分率最低的题目是 {sortedByRate.slice(0, 2).map(([id]) => id).join("、") || "暂无"}；
        得分率最高的题目是 {sortedByRate.slice(-2).map(([id]) => id).join("、") || "暂无"}。
      </div>
    </div>
  );
}

export function EvaluationPage() {
  const [summary, setSummary] = useState<any>(null);
  const [comparison, setComparison] = useState<any>(null);
  const [questionSummary, setQuestionSummary] = useState<Record<string, any>>({});
  const [gradingRunning, setGradingRunning] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [sortKey, setSortKey] = useState<string>("diff");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");

  function toggleSort(key: string) {
    if (sortKey === key) {
      setSortDir((d) => (d === "asc" ? "desc" : "asc"));
    } else {
      setSortKey(key);
      setSortDir("asc");
    }
  }
  const sortIcon = (key: string) => (sortKey === key ? (sortDir === "asc" ? " ↑" : " ↓") : "");

  useEffect(() => {
    let cancelled = false;

    async function loadData() {
      try {
        const [summaryResponse, comparisonResponse, latestTaskResponse] = await Promise.allSettled([
          api.get("/ui/results/summary"),
          api.get("/ui/score-comparison"),
          api.get("/upload/tasks/latest/grade"),
        ]);

        if (cancelled) return;

        if (summaryResponse.status === "fulfilled") {
          setSummary(summaryResponse.value.data);
          setLoadError("");
        } else {
          setLoadError("暂时还没有可用于分析的批改结果。");
        }

        if (comparisonResponse.status === "fulfilled") {
          setComparison(comparisonResponse.value.data);
        }

        if (latestTaskResponse.status === "fulfilled") {
          const task = latestTaskResponse.value.data;
          setGradingRunning(task?.status === "running" || task?.status === "queued");
        }
      } catch {
        if (!cancelled) {
          setLoadError("加载分析数据失败。");
        }
      }
    }

    loadData();
    const interval = window.setInterval(loadData, 5000);
    return () => {
      cancelled = true;
      window.clearInterval(interval);
    };
  }, []);

  useEffect(() => {
    let cancelled = false;

    async function loadQuestionSummary() {
      try {
        
        const responses = await Promise.allSettled([
          api.get("/ui/results/per-question-summary?paper=A"),
          api.get("/ui/results/per-question-summary?paper=B"),
        ]);
        if (cancelled) return;
        const merged: Record<string, any> = {};
        for (const resp of responses) {
          if (resp.status === "fulfilled") {
            const qs = resp.value.data?.questions || {};
            for (const [qid, val] of Object.entries(qs) as any) {
              merged[qid] = val;
            }
          }
        }
        setQuestionSummary(merged);
      } catch {
        if (!cancelled) setQuestionSummary({});
      }
    }

    loadQuestionSummary();
    const interval = window.setInterval(loadQuestionSummary, 5000);
    return () => {
      cancelled = true;
      window.clearInterval(interval);
    };
  }, []);

  const allStudents = useMemo(() => summary?.students || [], [summary]);
  const stats = useMemo(() => computeStats(allStudents), [allStudents]);
  const comparisonRows = useMemo(
    () =>
      (comparison?.students || []).filter(
        (row: any) => row.teacher_score != null && row.model_score != null
      ),
    [comparison]
  );
  const errorMetrics = useMemo(() => computeErrorMetrics(comparisonRows), [comparisonRows]);

  const sortedRows = useMemo(() => {
    return [...comparisonRows].sort((a: any, b: any) => {
      let va: number, vb: number;
      switch (sortKey) {
        case "teacher_score":
          va = Number(a.teacher_score || 0); vb = Number(b.teacher_score || 0); break;
        case "model_score":
          va = Number(a.model_score || 0); vb = Number(b.model_score || 0); break;
        case "diff":
          va = Math.abs(Number(a.diff || 0)); vb = Math.abs(Number(b.diff || 0)); break;
        case "student_id":
          return sortDir === "asc" ? String(a.student_id || "").localeCompare(String(b.student_id || "")) : String(b.student_id || "").localeCompare(String(a.student_id || ""));
        default:
          va = 0; vb = 0;
      }
      return sortDir === "asc" ? va - vb : vb - va;
    });
  }, [comparisonRows, sortKey, sortDir]);

  if (loadError && !summary) {
    return (
      <div className="page">
        <div className="card">
          <p className="text-error">{loadError}</p>
        </div>
      </div>
    );
  }

  if (!summary) {
    return (
      <div className="page">
        <div className="loading-state">
          <div className="spinner" />
          <span>正在加载成绩分析数据...</span>
        </div>
      </div>
    );
  }

  return (
    <div className="page fade-in">
      <h2>成绩分析</h2>

      <div className="row gap-md mb-lg" style={{ alignItems: "center", flexWrap: "wrap" }}>
        {gradingRunning && <span className="badge badge-warn">批改进行中，分析自动刷新</span>}
        {!gradingRunning && <span className="badge badge-info">误差与均分实时计算</span>}
      </div>

      <div className="grid two mb-lg">
        <div className="card">
          <h3>整体统计</h3>
          <div className="grid two" style={{ gap: 8 }}>
            <div>
              <div className="text-muted text-xs">学生数</div>
              <div className="text-lg font-bold">{stats.count}</div>
            </div>
            <div>
              <div className="text-muted text-xs">平均分</div>
              <div className="text-lg font-bold">{stats.avg.toFixed(1)}</div>
            </div>
            <div>
              <div className="text-muted text-xs">最高 / 最低</div>
              <div className="text-sm">
                {stats.max.toFixed(1)} / {stats.min.toFixed(1)}
              </div>
            </div>
            <div>
              <div className="text-muted text-xs">及格率</div>
              <div className="text-sm">
                {stats.passRate.toFixed(1)}%（{stats.pass} 人）
              </div>
            </div>
          </div>
        </div>

        <div className="card" style={{ background: "linear-gradient(135deg, #eff6ff, #f8fafc)" }}>
          <h3 style={{ marginBottom: 8 }}>数据说明</h3>
          <div className="text-sm text-muted" style={{ lineHeight: 1.7 }}>
            成绩数据来自 AI + 规则引擎混合批改。
            误差分析来自教师成绩表和实时批改结果的逐学生对比。
          </div>
        </div>
      </div>

      <div className="mb-lg">{renderQuestionTable("各题平均得分", questionSummary)}</div>

      <h3 className="mb-md">误差分析</h3>
      <div className="grid four mb-lg">
        <div className="stat-card" style={{ "--stat-color": "#2563eb" } as any}>
          <div className="stat-label">平均绝对误差 (MAE)</div>
          <div className="stat-value">{errorMetrics.mae.toFixed(2)}</div>
        </div>
        <div className="stat-card" style={{ "--stat-color": "#0891b2" } as any}>
          <div className="stat-label">均方根误差 (RMSE)</div>
          <div className="stat-value">{errorMetrics.rmse.toFixed(2)}</div>
        </div>
        <div className="stat-card" style={{ "--stat-color": "#16a34a" } as any}>
          <div className="stat-label">±5 分覆盖率</div>
          <div className="stat-value">{(errorMetrics.within5 * 100).toFixed(0)}%</div>
          <div className="stat-sub">{comparisonRows.length} 人参与对比</div>
        </div>
        <div className="stat-card" style={{ "--stat-color": "#7c3aed" } as any}>
          <div className="stat-label">系统评分偏差</div>
          <div className="stat-value">
            {errorMetrics.bias > 0 ? "+" : ""}
            {errorMetrics.bias.toFixed(2)}
          </div>
          <div className="stat-sub">
            {errorMetrics.bias > 0 ? "整体偏高" : errorMetrics.bias < 0 ? "整体偏低" : "基本一致"}
          </div>
        </div>
      </div>

      <div className="card">
        <h3>教师评分 vs 系统评分</h3>
        {comparisonRows.length === 0 ? (
          <p className="text-sm text-muted">当前试卷还没有可对比的教师评分数据。</p>
        ) : (
          <div className="table-wrapper" style={{ maxHeight: 500, overflowY: "auto" }}>
            <table>
              <thead>
                <tr>
                  <th>#</th>
                  <th style={{ cursor: "pointer" }} onClick={() => toggleSort("student_id")}>学号{sortIcon("student_id")}</th>
                  <th>姓名</th>
                  <th style={{ cursor: "pointer" }} onClick={() => toggleSort("teacher_score")}>教师评分{sortIcon("teacher_score")}</th>
                  <th style={{ cursor: "pointer" }} onClick={() => toggleSort("model_score")}>系统评分{sortIcon("model_score")}</th>
                  <th style={{ cursor: "pointer" }} onClick={() => toggleSort("diff")}>差值{sortIcon("diff")}</th>
                  <th>评估</th>
                </tr>
              </thead>
              <tbody>
                {sortedRows.map((row: any, index: number) => {
                  const diff = Number(row.diff || 0);
                  const absDiff = Math.abs(diff);
                  let label = "偏差较大";
                  let badgeClass = "badge-error";
                  if (absDiff <= 2) {
                    label = "精确";
                    badgeClass = "badge-ok";
                  } else if (absDiff <= 5) {
                    label = "较准确";
                    badgeClass = "badge-ok";
                  } else if (absDiff <= 10) {
                    label = "可接受";
                    badgeClass = "badge-warn";
                  }

                  return (
                    <tr key={row.student_id}>
                      <td className="text-muted">{index + 1}</td>
                      <td className="font-mono">{row.student_id}</td>
                      <td>{row.student_name || "-"}</td>
                      <td>
                        <strong>{Number(row.teacher_score).toFixed(1)}</strong>
                      </td>
                      <td>
                        <strong style={{ color: "var(--text-brand)" }}>{Number(row.model_score).toFixed(1)}</strong>
                      </td>
                      <td>
                        <strong
                          style={{
                            color:
                              absDiff <= 5
                                ? "var(--status-ok)"
                                : absDiff <= 10
                                ? "var(--status-warn)"
                                : "var(--status-error)",
                          }}
                        >
                          {diff > 0 ? "+" : ""}
                          {diff.toFixed(1)}
                        </strong>
                      </td>
                      <td>
                        <span className={`badge ${badgeClass}`}>{label}</span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
