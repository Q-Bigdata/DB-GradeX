import { useEffect, useState } from "react";
import { useParams, Link } from "react-router-dom";
import { api } from "../services/api";

export function StudentDetailPage() {
  const { studentId } = useParams();
  const [doc, setDoc] = useState<any>(null);
  const [refA, setRefA] = useState<any>(null);
  const [refB, setRefB] = useState<any>(null);
  const [consolidation, setConsolidation] = useState<any>(null);

  useEffect(() => {
    if (!studentId) return;
    api.get(`/ui/results/students/${studentId}`).then((r) => setDoc(r.data));
    api.get("/ui/reference/A").then((r) => setRefA(r.data?.doc)).catch(() => null);
    api.get("/ui/reference/B").then((r) => setRefB(r.data?.doc)).catch(() => null);
    api.get(`/ui/students/${studentId}/consolidation`).then((r) => setConsolidation(r.data)).catch(() => null);
  }, [studentId]);

  if (!doc) return <div className="page"><div className="loading-state"><div className="spinner" /><span>加载学生答卷...</span></div></div>;

  const totalScore = doc.total_score ?? 0;
  const maxPossible = (doc.questions || []).reduce((s: number, q: any) => s + (q.max_score || 10), 0);

  function getRefQuestion(questionId: string): any {
    const ref = doc.paper === "A" ? refA : refB;
    if (!ref?.questions) return null;
    return ref.questions.find((q: any) => q.question_id === questionId);
  }

  
  function getBestRefSql(q: any, refQ: any): string | null {
    if (!refQ?.answer_pack) return null;
    const ap = refQ.answer_pack;
    const bestIdx = q.best_match_solution_index;
    
    if (bestIdx === 0 || bestIdx === undefined || bestIdx === null) {
      return ap.primary_solution?.sql || null;
    }
    const eqIdx = bestIdx - 1;
    if (ap.equivalent_solutions && ap.equivalent_solutions[eqIdx]) {
      return ap.equivalent_solutions[eqIdx].sql;
    }
    return ap.primary_solution?.sql || null;
  }

  return (
    <div className="page fade-in">
      <Link to="/results" className="btn-ghost btn-sm mb-md" style={{ textDecoration: "none" }}>← 返回成绩总览</Link>
      <h2>答卷详情</h2>

      {}
      <div className="card mb-lg">
        <div className="row space-between">
          <div className="row gap-lg">
            <div><div className="text-muted text-xs">学号</div><div className="font-mono font-bold">{doc.student_id}</div></div>
            <div><div className="text-muted text-xs">姓名</div><div className="font-bold">{doc.student_name}</div></div>
            <div><div className="text-muted text-xs">试卷</div><span className="badge badge-info badge-lg">{doc.paper}卷</span></div>
          </div>
          <div style={{ textAlign: "right" }}>
            <div className="text-muted text-xs">总分</div>
            <div style={{ fontSize: "1.8rem", fontWeight: 800, color: totalScore >= 80 ? "var(--status-ok)" : totalScore >= 60 ? "var(--status-warn)" : "var(--status-error)" }}>
              {totalScore.toFixed(1)}<span className="text-muted text-sm font-bold"> / {maxPossible}</span>
            </div>
          </div>
        </div>
      </div>

      {}
      <div className="card mb-lg">
        <h3>各题得分概览</h3>
        <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 6 }}>
          {(doc.questions || []).map((q: any) => {
            const pct = q.max_score > 0 ? (q.score / q.max_score) * 100 : 0;
            const color = pct >= 80 ? "var(--status-ok)" : pct >= 50 ? "var(--status-warn)" : "var(--status-error)";
            return (
              <div key={q.question_id} style={{ flex: 1, minWidth: 55, textAlign: "center", padding: "6px 3px", borderRadius: 6, background: "#f8fafc", border: "1px solid var(--border-subtle)" }}>
                <div className="text-xs text-muted">{q.question_id}</div>
                <div style={{ fontWeight: 700, color, fontSize: "1rem" }}>{q.score.toFixed(1)}</div>
                <div className="text-xs text-muted">/{q.max_score}</div>
              </div>
            );
          })}
        </div>
      </div>

      {}
      <h3 className="mb-md">逐题批改详情</h3>
      {(doc.questions || []).map((q: any, idx: number) => {
        const refQ = getRefQuestion(q.question_id);
        const score = q.score ?? 0;
        const maxS = q.max_score ?? 10;
        const pct = maxS > 0 ? (score / maxS) * 100 : 0;
        const studentSql = q.student_sql || "";
        const aiComment = q.ai_comment || "";
        const bestRefSql = getBestRefSql(q, refQ);

        let statusText = "正确", statusClass = "badge-ok";
        if (q.status === "missing") { statusText = "未作答"; statusClass = "badge-error"; }
        else if (q.status === "partial") { statusText = "部分正确"; statusClass = "badge-warn"; }
        else if (score === 0) { statusText = "错误"; statusClass = "badge-error"; }

        return (
          <div key={q.question_id} className="q-card">
            <div className="q-card-header">
              <div className="row gap-md">
                <span className="q-title">第{idx + 1}题 ({q.question_id})</span>
                <span className={`badge ${statusClass}`}>{statusText}</span>
              </div>
              <span className={`q-score ${pct >= 80 ? "full" : pct >= 40 ? "partial" : "zero"}`}>{score.toFixed(1)} / {maxS}</span>
            </div>

            {}
            <div className="bar-track" style={{ height: 6, marginBottom: 14 }}>
              <div className="bar-fill" style={{ width: `${Math.max(pct, 2)}%`, background: pct >= 80 ? "#16a34a" : pct >= 50 ? "#d97706" : "#dc2626" }} />
            </div>

            {}
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
              {}
              <div>
                <div className="code-header"><span>学生答案</span></div>
                {studentSql ? (
                  <pre style={{ minHeight: 80 }}>{studentSql}</pre>
                ) : (
                  <div style={{ padding: 16, borderRadius: "0 0 8px 8px", background: "var(--status-error-bg)", color: "var(--status-error)", fontSize: "0.82rem", border: "1px solid var(--border-card)", borderTop: "none" }}>
                    未检测到该题有效作答片段
                  </div>
                )}
              </div>

              {}
              <div>
                <div className="code-header"><span>参考答案</span></div>
                {bestRefSql ? (
                  <pre style={{ minHeight: 80 }}>{bestRefSql}</pre>
                ) : (
                  <div style={{ padding: 16, borderRadius: "0 0 8px 8px", background: "#f8fafc", color: "var(--text-muted)", fontSize: "0.82rem", border: "1px solid var(--border-card)", borderTop: "none" }}>
                    参考答案加载中...
                  </div>
                )}
              </div>
            </div>

            {}
            {aiComment ? (
              <div style={{
                marginTop: 14, padding: "14px 16px",
                background: "linear-gradient(135deg, rgba(37,99,235,0.04) 0%, rgba(124,58,237,0.04) 100%)",
                borderRadius: 10,
                border: "1px solid rgba(37,99,235,0.12)",
              }}>
                <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 8 }}>
                  <span style={{ fontSize: "1rem" }}>🤖</span>
                  <span style={{ fontSize: "0.78rem", fontWeight: 700, color: "var(--text-secondary)" }}>AI 批改评语</span>
                </div>
                <div style={{ fontSize: "0.85rem", lineHeight: 1.8, color: "var(--text-primary)", whiteSpace: "pre-wrap" }}>{aiComment}</div>
              </div>
            ) : (
              
              q.rubric_scores && q.rubric_scores.length > 0 && (
                <div style={{ marginTop: 12, padding: "12px 14px", background: "#f8fafc", borderRadius: 8, border: "1px solid var(--border-subtle)" }}>
                  <div style={{ fontSize: "0.78rem", fontWeight: 700, color: "var(--text-secondary)", marginBottom: 8 }}>踩分点明细</div>
                  <div style={{ display: "grid", gap: 4 }}>
                    {q.rubric_scores.map((r: any, i: number) => (
                      <div key={i} style={{ display: "flex", alignItems: "center", gap: 8, padding: "4px 8px", borderRadius: 6, background: r.hit ? "#f0fdf4" : "#fef2f2", border: `1px solid ${r.hit ? "#bbf7d0" : "#fecaca"}` }}>
                        <span style={{ fontSize: "0.9rem", width: 20, textAlign: "center" }}>{r.hit ? "✅" : "❌"}</span>
                        <span style={{ flex: 1, fontSize: "0.82rem", color: "var(--text-primary)" }}>{r.criterion}</span>
                        <span style={{ fontWeight: 700, fontSize: "0.82rem", color: r.hit ? "#16a34a" : "#dc2626", minWidth: 60, textAlign: "right" }}>
                          {r.earned}分 / {r.max_points}分
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )
            )}
          </div>
        );
      })}

      {}
      {consolidation && consolidation.exercises && consolidation.exercises.length > 0 && (
        <div style={{ marginTop: 32 }}>
          <h3 className="mb-md" style={{ display: "flex", alignItems: "center", gap: 8 }}>
            个性化知识点巩固
          </h3>
          <p className="text-sm text-muted mb-md">
            根据本次考试中的薄弱知识点，AI 为该学生生成的针对性练习。每道巩固题覆盖一个核心知识点。
          </p>
          {consolidation.weak_knowledge_points?.length > 0 && (
            <div className="row gap-sm mb-md" style={{ flexWrap: "wrap" }}>
              <span className="text-xs text-muted" style={{ marginRight: 4 }}>薄弱知识点：</span>
              {consolidation.weak_knowledge_points.map((kp: string) => (
                <span key={kp} className="badge badge-warn">{kp}</span>
              ))}
            </div>
          )}
          {consolidation.exercises.map((ex: any, i: number) => (
            <div key={i} className="q-card" style={{
              borderLeft: "3px solid var(--accent)",
            }}>
              <div className="q-card-header">
                <div className="row gap-md" style={{ alignItems: "center" }}>
                  <span className="q-title">{ex.title || `巩固题 ${i + 1}`}</span>
                  <span className="badge badge-info">{ex.knowledge_point}</span>
                </div>
                <span className="text-xs text-muted">
                  源自: {(ex.source_questions || []).join(", ")} ({(ex.source_scores || []).join(", ")})
                </span>
              </div>
              {ex.why_this_exercise && (
                <p className="text-xs" style={{ color: "var(--accent)", margin: "6px 0 0", fontStyle: "italic" }}>
                  💡 {ex.why_this_exercise}
                </p>
              )}
              <div style={{
                padding: "12px 14px", background: "#f8fafc", borderRadius: 8,
                border: "1px solid var(--border-subtle)", marginBottom: 10,
                fontSize: "0.88rem", lineHeight: 1.8,
              }}>
                {ex.exercise_text}
              </div>
              <details>
                <summary>查看参考答案与提示</summary>
                <pre style={{ marginTop: 8 }}>{ex.reference_sql}</pre>
                {ex.hints && ex.hints.length > 0 && (
                  <div style={{ marginTop: 8, padding: "8px 12px", background: "#fffbeb", borderRadius: 6, border: "1px solid #fde68a" }}>
                    <div style={{ fontSize: "0.78rem", fontWeight: 700, color: "#d97706", marginBottom: 4 }}>解题提示</div>
                    {ex.hints.map((h: string, hi: number) => (
                      <div key={hi} className="text-sm" style={{ marginBottom: 2 }}>• {h}</div>
                    ))}
                  </div>
                )}
              </details>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
