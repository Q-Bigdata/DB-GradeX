import { useEffect, useMemo, useState } from "react";
import { api } from "../services/api";

type PaperType = "A" | "B";

interface SqlExecResult {
  success: boolean;
  columns: string[];
  rows: any[][];
  row_count: number;
  execution_time_ms: number;
  error: string;
}

export function ReferenceReviewPage() {
  const [availablePapers, setAvailablePapers] = useState<PaperType[]>([]);
  const [paper, setPaper] = useState<PaperType>("A");
  const [doc, setDoc] = useState<any>(null);
  const [selectedId, setSelectedId] = useState("");
  const [message, setMessage] = useState("");
  const [loading, setLoading] = useState(false);
  const [aiAnalysis, setAiAnalysis] = useState<Record<string, any>>({});
  const [aiLoading, setAiLoading] = useState(false);

  
  const [mysqlAvailable, setMysqlAvailable] = useState(false);
  const [sqlResults, setSqlResults] = useState<Record<string, SqlExecResult>>({});
  const [sqlLoading, setSqlLoading] = useState<Record<string, boolean>>({});

  
  const [newSolutionSql, setNewSolutionSql] = useState("");
  const [newSolutionNotes, setNewSolutionNotes] = useState("");
  const [addingSolution, setAddingSolution] = useState(false);

  
  useEffect(() => {
    api.get("/sql/databases")
      .then((r) => setMysqlAvailable(r.data?.mysql_available || false))
      .catch(() => setMysqlAvailable(false));
  }, []);

  async function generateAiAnalysis(questionId: string) {
    setAiLoading(true);
    try {
      const response = await api.post("/ui/reference/ai-analysis", {
        paper,
        question_id: questionId,
      });
      if (response.data?.analysis) {
        setAiAnalysis((prev) => ({ ...prev, [questionId]: response.data.analysis }));
      }
    } catch {
      setMessage("AI分析生成失败，请重试");
    } finally {
      setAiLoading(false);
    }
  }

  
  async function executeReferenceSQL(questionId: string, sql: string) {
    if (!sql?.trim() || !mysqlAvailable) return;
    setSqlLoading((prev) => ({ ...prev, [questionId]: true }));
    try {
      const res = await api.post("/sql/execute", { sql_text: sql }, { timeout: 35000 });
      setSqlResults((prev) => ({ ...prev, [questionId]: res.data }));
    } catch (e: any) {
      setSqlResults((prev) => ({
        ...prev,
        [questionId]: {
          success: false,
          columns: [],
          rows: [],
          row_count: 0,
          execution_time_ms: 0,
          error: e.response?.data?.detail || e.message,
        },
      }));
    } finally {
      setSqlLoading((prev) => ({ ...prev, [questionId]: false }));
    }
  }

  useEffect(() => {
    async function loadPapers() {
      try {
        const response = await api.get("/ui/reference/available");
        const papers = (response.data?.papers || [])
          .filter((item: any) => item.draft_exists || item.working_exists || item.official_exists)
          .map((item: any) => item.paper as PaperType);
        setAvailablePapers(papers);
        if (papers.length > 0 && !papers.includes(paper)) {
          setPaper(papers[0]);
        }
      } catch {
        setAvailablePapers([]);
      }
    }
    loadPapers();
  }, [paper]);

  async function loadCurrentPaper() {
    setLoading(true);
    setMessage("");
    try {
      const response = await api.get(`/review/papers/${paper}`);
      setDoc(response.data);
      setSelectedId((current) => current || response.data?.questions?.[0]?.question_id || "");
    } catch {
      setDoc(null);
      setSelectedId("");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void loadCurrentPaper();
  }, [paper]);

  const selected = useMemo(
    () => (doc?.questions || []).find((question: any) => question.question_id === selectedId),
    [doc, selectedId]
  );
  const answerPack = selected?.answer_pack || null;
  const reviewStatus = String(doc?.review_meta?.status || "").toLowerCase();
  const isConfirmed = reviewStatus === "confirmed" || doc?.source === "official";

  
  useEffect(() => {
    if (!selected || !mysqlAvailable) return;
    const sql = answerPack?.primary_solution?.sql;
    if (sql && !sqlResults[selected.question_id] && !sqlLoading[selected.question_id]) {
      executeReferenceSQL(selected.question_id, sql);
    }
  }, [selected?.question_id, mysqlAvailable]);

  
  function updateSelectedQuestion(updater: (q: any) => any) {
    setDoc((prev: any) => ({
      ...prev,
      questions: prev.questions.map((question: any) =>
        question.question_id === selectedId ? updater(question) : question
      ),
    }));
  }

  async function saveQuestion() {
    if (!selected || isConfirmed) return;
    await api.put(`/review/papers/${paper}/questions/${selected.question_id}`, {
      normalized_text: selected.normalized_text,
      answer_pack: selected.answer_pack,
      reviewer_note: selected.reviewer_note || "",
    });
    
    setSqlResults((prev) => {
      const copy = { ...prev };
      delete copy[selected.question_id];
      return copy;
    });
    setMessage(`已保存 ${selected.question_id} 的修改`);
    await loadCurrentPaper();
  }

  async function confirmPaper() {
    if (isConfirmed) return;
    await api.post(`/review/papers/${paper}/confirm`, { reviewer: "web-teacher" });
    setMessage(`${paper} 卷已确认并写入正式参考答案`);
    await loadCurrentPaper();
  }

  async function addExpertSolution() {
    if (!selected || !newSolutionSql.trim()) return;
    setAddingSolution(true);
    try {
      await api.post(`/review/papers/${paper}/questions/${selected.question_id}/add-solution`, {
        sql: newSolutionSql,
        notes: newSolutionNotes || "教师新增解法",
      });
      setNewSolutionSql("");
      setNewSolutionNotes("");
      setMessage(`已为 ${selected.question_id} 添加新解法`);
      await loadCurrentPaper();
    } catch (e: any) {
      setMessage(e?.response?.data?.detail || "添加解法失败");
    } finally {
      setAddingSolution(false);
    }
  }

  const currentSqlResult = selected ? sqlResults[selected.question_id] : null;
  const currentSqlLoading = selected ? sqlLoading[selected.question_id] : false;

  return (
    <div className="page fade-in">
      <h2>审核参考答案</h2>

      <div className="row gap-md mb-lg" style={{ alignItems: "center", flexWrap: "wrap" }}>
        <div className="tab-group">
          {availablePapers.map((item) => (
            <button
              key={item}
              className={`tab-btn ${paper === item ? "active" : ""}`}
              onClick={() => setPaper(item)}
              type="button"
            >
              {item} 卷
            </button>
          ))}
        </div>
        {isConfirmed ? <span className="badge badge-ok">已确认</span> : <span className="badge badge-warn">待确认</span>}
        <button className="btn-ghost btn-sm" onClick={() => void loadCurrentPaper()}>
          刷新
        </button>
        {mysqlAvailable && (
          <span style={{
            display: "inline-flex", alignItems: "center", gap: 4,
            fontSize: 12, color: "var(--status-success)",
          }}>
            <span style={{
              display: "inline-block", width: 7, height: 7, borderRadius: "50%",
              background: "var(--status-success)", boxShadow: "0 0 6px var(--status-success)",
            }} />
            MySQL 已连接
          </span>
        )}
        {message && <span className="text-sm ok">{message}</span>}
      </div>

      {loading ? (
        <div className="loading-state">
          <div className="spinner" />
          <span>加载参考答案中...</span>
        </div>
      ) : null}

      {!loading && doc && (
        <div style={{ display: "grid", gridTemplateColumns: "minmax(180px, 240px) minmax(0, 1fr)", gap: 20 }}>
          <div className="card" style={{ padding: 10 }}>
            <h3 style={{ fontSize: "0.9rem" }}>题目列表</h3>
            {(doc.questions || []).map((question: any, index: number) => (
              <button
                key={question.question_id}
                className={selectedId === question.question_id ? "list-item active" : "list-item"}
                onClick={() => {
                  setSelectedId(question.question_id);
                  setMessage("");
                }}
              >
                <span style={{ display: "inline-block", width: 48, fontWeight: 700 }}>
                  第{index + 1}题
                </span>
                <span className="text-muted text-xs">{question.question_id}</span>
              </button>
            ))}
          </div>

          <div className="card">
            {!selected && <p className="text-muted">请选择题目</p>}
            {selected && answerPack && (
              <div className="fade-in">
                <div className="row space-between mb-md">
                  <h3 style={{ margin: 0 }}>
                    {selected.question_id} 参考答案审核
                  </h3>
                  <span className="badge badge-info badge-lg">满分 {selected.max_score} 分</span>
                </div>

                <div className="q-card" style={{ marginTop: 0 }}>
                  <label>题目描述</label>
                  {isConfirmed ? (
                    <p style={{ margin: "6px 0", lineHeight: 1.7 }}>{selected.normalized_text}</p>
                  ) : (
                    <textarea
                      value={selected.normalized_text}
                      onChange={(event) =>
                        updateSelectedQuestion((q) => ({ ...q, normalized_text: event.target.value }))
                      }
                      style={{ minHeight: 70 }}
                    />
                  )}
                </div>

                <div className="q-card">
                  <label>题意解释</label>
                  <p style={{ margin: "6px 0 10px", fontSize: "0.88rem" }}>
                    {answerPack.intent_explanation || "暂无"}
                  </p>
                  <label>知识点</label>
                  <div className="row gap-sm mt-sm" style={{ flexWrap: "wrap" }}>
                    {(answerPack.knowledge_points || []).map((item: string) => (
                      <span key={item} className="badge badge-info">
                        {item}
                      </span>
                    ))}
                  </div>
                </div>

                {}
                <div className="q-card">
                  <label>主参考 SQL</label>
                  <p className="text-xs text-muted mb-sm">{answerPack.primary_solution?.notes || "暂无备注"}</p>
                  <textarea
                    value={answerPack.primary_solution?.sql || ""}
                    onChange={(event) =>
                      updateSelectedQuestion((q) => ({
                        ...q,
                        answer_pack: {
                          ...q.answer_pack,
                          primary_solution: {
                            ...q.answer_pack.primary_solution,
                            sql: event.target.value,
                          },
                        },
                      }))
                    }
                    style={{
                      minHeight: 120,
                      fontFamily: "'JetBrains Mono', monospace",
                      fontSize: "0.82rem",
                    }}
                  />
                  {isConfirmed && (
                    <p className="text-xs text-muted" style={{ margin: "4px 0 0", fontStyle: "italic" }}>
                      💡 已确认状态下，可直接修改SQL并点击「重新执行」测试，但不会保存到参考答案。
                    </p>
                  )}
                </div>

                {}
                {mysqlAvailable && (
                  <div className="q-card" style={{
                    background: "linear-gradient(145deg, rgba(16,185,129,0.04), rgba(34,197,94,0.02))",
                    border: "1px solid rgba(34,197,94,0.15)",
                  }}>
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                      <label style={{ display: "flex", alignItems: "center", gap: 6 }}>
                        <span style={{ fontSize: 16 }}>⚡</span>
                        数据库执行结果
                      </label>
                      <button
                        className="btn-ghost btn-sm"
                        disabled={currentSqlLoading}
                        onClick={() => {
                          
                          const sql = answerPack?.primary_solution?.sql;
                          if (sql) {
                            setSqlResults((prev) => {
                              const copy = { ...prev };
                              delete copy[selected.question_id];
                              return copy;
                            });
                            executeReferenceSQL(selected.question_id, sql);
                          }
                        }}
                        style={{ fontSize: "0.78rem" }}
                      >
                        {currentSqlLoading ? "执行中..." : "🔄 重新执行"}
                      </button>
                    </div>

                    {currentSqlLoading && (
                      <div style={{ display: "flex", alignItems: "center", gap: 8, marginTop: 8 }}>
                        <div className="spinner" style={{ width: 16, height: 16 }} />
                        <span style={{ fontSize: 13, color: "var(--text-muted)" }}>正在执行参考SQL...</span>
                      </div>
                    )}

                    {currentSqlResult && !currentSqlLoading && (
                      <div style={{ marginTop: 8 }}>
                        {!currentSqlResult.success && (
                          <pre style={{
                            padding: "10px 14px", borderRadius: 8,
                            background: "rgba(239,68,68,0.06)", border: "1px solid rgba(239,68,68,0.15)",
                            color: "var(--status-error)", fontSize: 12, lineHeight: 1.5,
                            whiteSpace: "pre-wrap", wordBreak: "break-word",
                          }}>
                            ❌ {currentSqlResult.error}
                          </pre>
                        )}

                        {currentSqlResult.success && currentSqlResult.columns.length > 0 && (
                          <>
                            <div style={{ display: "flex", gap: 16, marginBottom: 8, fontSize: 12, color: "var(--text-muted)" }}>
                              <span>✅ {currentSqlResult.row_count} 行 × {currentSqlResult.columns.length} 列</span>
                              <span>⏱ {currentSqlResult.execution_time_ms.toFixed(1)}ms</span>
                            </div>
                            <div style={{
                              overflow: "auto", maxHeight: 280, borderRadius: 8,
                              border: "1px solid rgba(255,255,255,0.06)",
                            }}>
                              <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
                                <thead>
                                  <tr style={{ background: "rgba(34,197,94,0.08)" }}>
                                    <th style={thStyle}>#</th>
                                    {currentSqlResult.columns.map((col, i) => (
                                      <th key={i} style={thStyle}>{col}</th>
                                    ))}
                                  </tr>
                                </thead>
                                <tbody>
                                  {currentSqlResult.rows.slice(0, 50).map((row, ri) => (
                                    <tr key={ri} style={{ borderBottom: "1px solid rgba(255,255,255,0.04)" }}>
                                      <td style={tdStyle}>{ri + 1}</td>
                                      {row.map((cell, ci) => (
                                        <td key={ci} style={tdStyle}>
                                          {cell === null ? (
                                            <span style={{ color: "var(--text-muted)", fontStyle: "italic" }}>NULL</span>
                                          ) : String(cell)}
                                        </td>
                                      ))}
                                    </tr>
                                  ))}
                                </tbody>
                              </table>
                            </div>
                            {currentSqlResult.row_count > 50 && (
                              <p style={{ color: "var(--status-warning)", fontSize: 11, marginTop: 4 }}>
                                展示前50行，共 {currentSqlResult.row_count} 行
                              </p>
                            )}
                          </>
                        )}

                        {currentSqlResult.success && currentSqlResult.columns.length === 0 && (
                          <p style={{ color: "var(--status-success)", margin: 0, fontSize: 13 }}>
                            ✅ 语句执行成功（非查询语句）
                          </p>
                        )}
                      </div>
                    )}

                    {!currentSqlResult && !currentSqlLoading && (
                      <p style={{ color: "var(--text-muted)", fontSize: 12, margin: "8px 0 0" }}>
                        {answerPack?.primary_solution?.sql
                          ? "点击「重新执行」查看参考SQL的数据库输出"
                          : "该题无参考SQL"}
                      </p>
                    )}
                  </div>
                )}

                <div className="q-card">
                  <div className="row space-between" style={{ alignItems: "center" }}>
                    <label>AI 题目分析</label>
                    {!answerPack.ai_analysis && !aiAnalysis[selected.question_id] && (
                      <button
                        className="btn-ghost btn-sm"
                        disabled={aiLoading}
                        onClick={() => void generateAiAnalysis(selected.question_id)}
                        style={{ fontSize: "0.78rem" }}
                      >
                        {aiLoading ? "分析中..." : "🔄 生成AI分析"}
                      </button>
                    )}
                  </div>
                  {(() => {
                    const analysis = answerPack.ai_analysis || aiAnalysis[selected.question_id];
                    if (!analysis) {
                      return <p className="text-xs text-muted">暂无AI分析，点击按钮生成</p>;
                    }
                    return (
                      <div style={{ marginTop: 8 }}>
                        {Object.entries(analysis as Record<string, any>).map(
                          ([key, val]: [string, any]) => (
                            <div key={key} style={{
                              padding: "8px 0",
                              borderBottom: "1px solid rgba(148,163,184,0.15)",
                            }}>
                              <div style={{
                                fontWeight: 600,
                                color: "var(--brand-primary)",
                                fontSize: "0.82rem",
                                marginBottom: 4,
                              }}>
                                {key}
                              </div>
                              <div style={{ fontSize: "0.88rem", lineHeight: 1.6 }}>
                                {Array.isArray(val) ? (
                                  <div className="row gap-sm" style={{ flexWrap: "wrap" }}>
                                    {val.map((item: string, i: number) => (
                                      <span key={i} className="badge badge-info" style={{ fontSize: "0.8rem" }}>
                                        {item}
                                      </span>
                                    ))}
                                  </div>
                                ) : (
                                  <span style={{ color: "var(--text-secondary)" }}>{String(val)}</span>
                                )}
                              </div>
                            </div>
                          )
                        )}
                      </div>
                    );
                  })()}
                </div>

                {}
                <div className="q-card">
                  <label>其他解法</label>
                  {(answerPack.equivalent_solutions || []).length === 0 && (
                    <p className="text-xs text-muted">暂无其他解法</p>
                  )}
                  {(answerPack.equivalent_solutions || []).map((item: any, index: number) => (
                    <div
                      key={`${selected.question_id}-eq-${index}`}
                      style={{
                        marginTop: 10,
                        padding: "10px 12px",
                        borderRadius: 8,
                        background: "var(--bg-secondary)",
                        border: "1px solid var(--border-color)",
                      }}
                    >
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 6 }}>
                        <span style={{ fontWeight: 600, fontSize: "0.85rem" }}>
                          解法 {index + 1}
                          {item.added_by === "teacher" && (
                            <span className="badge badge-ok" style={{ marginLeft: 8, fontSize: "0.7rem" }}>教师添加</span>
                          )}
                        </span>
                        {!isConfirmed && (
                          <button
                            className="btn-ghost btn-sm"
                            style={{ fontSize: "0.75rem", color: "var(--status-error)" }}
                            onClick={() => {
                              updateSelectedQuestion((q) => ({
                                ...q,
                                answer_pack: {
                                  ...q.answer_pack,
                                  equivalent_solutions: q.answer_pack.equivalent_solutions.filter(
                                    (_: any, i: number) => i !== index
                                  ),
                                },
                              }));
                            }}
                          >
                            删除
                          </button>
                        )}
                      </div>
                      {isConfirmed ? (
                        <>
                          <p className="text-xs text-muted" style={{ margin: "0 0 4px" }}>{item.notes || "无备注"}</p>
                          <pre>{item.sql}</pre>
                        </>
                      ) : (
                        <>
                          <input
                            value={item.notes || ""}
                            placeholder="解法备注说明..."
                            onChange={(e) => {
                              const newEq = [...answerPack.equivalent_solutions];
                              newEq[index] = { ...newEq[index], notes: e.target.value };
                              updateSelectedQuestion((q) => ({
                                ...q,
                                answer_pack: { ...q.answer_pack, equivalent_solutions: newEq },
                              }));
                            }}
                            style={{ marginBottom: 6, fontSize: "0.82rem" }}
                          />
                          <textarea
                            value={item.sql || ""}
                            onChange={(e) => {
                              const newEq = [...answerPack.equivalent_solutions];
                              newEq[index] = { ...newEq[index], sql: e.target.value };
                              updateSelectedQuestion((q) => ({
                                ...q,
                                answer_pack: { ...q.answer_pack, equivalent_solutions: newEq },
                              }));
                            }}
                            style={{
                              minHeight: 80,
                              fontFamily: "'JetBrains Mono', monospace",
                              fontSize: "0.82rem",
                            }}
                          />
                        </>
                      )}
                    </div>
                  ))}
                </div>

                {}
                <div className="q-card" style={{
                  background: "linear-gradient(145deg, rgba(37,99,235,0.04), rgba(124,58,237,0.04))",
                  border: "1px solid rgba(37,99,235,0.15)",
                }}>
                  <label style={{ display: "flex", alignItems: "center", gap: 8 }}>
                    添加新解法
                  </label>
                  <p className="text-xs text-muted" style={{ margin: "4px 0 10px" }}>
                    教师可以在此添加新的等价解法，丰富参考答案。{isConfirmed ? "添加后将同步更新到正式参考答案。" : ""}
                  </p>
                  <input
                    value={newSolutionNotes}
                    placeholder="解法备注（如：使用CTE递归实现）"
                    onChange={(e) => setNewSolutionNotes(e.target.value)}
                    style={{ marginBottom: 8 }}
                  />
                  <textarea
                    value={newSolutionSql}
                    placeholder="输入新解法的SQL..."
                    onChange={(e) => setNewSolutionSql(e.target.value)}
                    style={{
                      minHeight: 100,
                      fontFamily: "'JetBrains Mono', monospace",
                      fontSize: "0.82rem",
                    }}
                  />
                  <button
                    style={{ marginTop: 10, width: "100%" }}
                    disabled={!newSolutionSql.trim() || addingSolution}
                    onClick={() => void addExpertSolution()}
                  >
                    {addingSolution ? "提交中..." : "➕ 提交新解法"}
                  </button>
                </div>

                {!isConfirmed && (
                  <div className="row gap-md mt-lg">
                    <button onClick={() => void saveQuestion()}>保存当前题目修改</button>
                    <button className="btn-success" onClick={() => void confirmPaper()}>
                      确认整卷并写入正式参考答案
                    </button>
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

const thStyle: React.CSSProperties = {
  padding: "6px 10px",
  textAlign: "left",
  fontWeight: 600,
  fontSize: 11,
  color: "var(--text-secondary)",
  whiteSpace: "nowrap",
  position: "sticky",
  top: 0,
  background: "var(--bg-card)",
};

const tdStyle: React.CSSProperties = {
  padding: "4px 10px",
  fontSize: 11,
  color: "var(--text-secondary)",
  whiteSpace: "nowrap",
  maxWidth: 200,
  overflow: "hidden",
  textOverflow: "ellipsis",
};
