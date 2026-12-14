import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../services/api";
import {
  isTerminalTask,
  loadTaskSession,
  saveTaskSession,
} from "../services/taskSession";

type PaperType = "A" | "B";

interface LogEntry {
  text: string;
  type: "info" | "success" | "warn" | "error" | "highlight";
}

function classifyLog(text: string): LogEntry["type"] {
  const lower = text.toLowerCase();
  if (lower.includes("error") || text.includes("失败")) return "error";
  if (lower.includes("done") || text.includes("完成") || text.includes("已同步")) return "success";
  if (text.includes("reasoning") || text.includes("score ") || text.includes("专家") || text.includes("打分")) return "highlight";
  if (lower.includes("warn") || text.includes("等待老师") || text.includes("辅助")) return "warn";
  return "info";
}

function getScoreColor(score: number, max: number) {
  const ratio = max > 0 ? score / max : 0;
  if (ratio >= 0.9) return "#16a34a";
  if (ratio >= 0.7) return "#0891b2";
  if (ratio >= 0.5) return "#d97706";
  return "#dc2626";
}

function logsToEntries(lines: string[] = []): LogEntry[] {
  return lines.map((line) => ({
    text: line,
    type: classifyLog(line),
  }));
}

export function GradingLogPage() {
  const saved = useMemo(() => loadTaskSession("grade"), []);
  const [paper, setPaper] = useState<PaperType>(
    saved?.paper === "A" || saved?.paper === "B" ? (saved.paper as PaperType) : "B"
  );
  const [mode, setMode] = useState<"loading" | "history" | "empty" | "live" | "error">("loading");
  const [historyDoc, setHistoryDoc] = useState<any>(null);
  const [liveTask, setLiveTask] = useState<any>(null);
  const [displayedLogs, setDisplayedLogs] = useState<LogEntry[]>([]);
  const [currentStudent, setCurrentStudent] = useState<any>(null);
  const [progress, setProgress] = useState({ current: 0, total: 0 });
  const [reviewBusy, setReviewBusy] = useState(false);
  const logRef = useRef<HTMLDivElement>(null);
  const navigate = useNavigate();

  const hydrateLiveTask = useCallback(
    (task: any, nextTaskId?: string | null) => {
      const resolvedTaskId = nextTaskId ?? task?.task_id ?? null;
      setHistoryDoc(null);
      setLiveTask(task);
      setDisplayedLogs(logsToEntries(task?.logs || []));
      setProgress({
        current: task?.graded_count || 0,
        total: task?.total_to_grade || 0,
      });
      setCurrentStudent(task?.last_student_result || task?.current_student || null);
      setMode(task?.status === "error" ? "error" : "live");
      if (task?.paper === "A" || task?.paper === "B") {
        setPaper(task.paper as PaperType);
      }
      if (resolvedTaskId) {
        saveTaskSession("grade", {
          taskId: resolvedTaskId,
          paper: task?.paper || paper,
          task,
        });
      }
    },
    [paper]
  );

  const hydrateHistory = useCallback((doc: any) => {
    setHistoryDoc(doc);
    setLiveTask(null);
    const entries: LogEntry[] = [];
    for (const stage of doc?.stages || []) {
      entries.push({ text: `=== ${stage.stage_name} ===`, type: "success" });
      for (const line of stage.logs || []) {
        entries.push({ text: line, type: classifyLog(line) });
      }
    }
    setDisplayedLogs(entries);

    const gradingStage = doc?.stages?.find((stage: any) => stage.stage === "grading") || doc?.stages?.[0];
    const students = gradingStage?.students || [];
    setCurrentStudent(students.length > 0 ? students[students.length - 1] : null);
    setProgress({
      current: students.length,
      total: students.length,
    });
    setMode(students.length > 0 ? "history" : "empty");
  }, []);

  const loadHistory = useCallback(
    async (targetPaper: PaperType) => {
      try {
        const response = await api.get(`/ui/grading-log/${targetPaper}`);
        hydrateHistory(response.data);
      } catch {
        setHistoryDoc(null);
        setCurrentStudent(null);
        setDisplayedLogs([{ text: `当前没有 ${targetPaper} 卷批改记录。`, type: "warn" }]);
        setProgress({ current: 0, total: 0 });
        setMode("empty");
      }
    },
    [hydrateHistory]
  );

  const loadPaper = useCallback(
    async (targetPaper: PaperType) => {
      setPaper(targetPaper);
      setMode("loading");
      setHistoryDoc(null);
      setLiveTask(null);
      setCurrentStudent(null);
      setDisplayedLogs([]);
      setProgress({ current: 0, total: 0 });

      try {
        const response = await api.get(`/upload/tasks/latest/grade?paper=${targetPaper}`);
        const latestTask = response.data;
        if (latestTask?.task_id) {
          if (latestTask.status === "done") {
            if (latestTask?.result?.history_doc) {
              hydrateHistory(latestTask.result.history_doc);
            } else {
              await loadHistory(targetPaper);
            }
          } else {
            hydrateLiveTask(latestTask, latestTask.task_id);
          }
          return;
        }
      } catch {
        
      }

      await loadHistory(targetPaper);
    },
    [hydrateHistory, hydrateLiveTask, loadHistory]
  );

  useEffect(() => {
    let cancelled = false;

    if (saved?.taskId && saved?.task) {
      hydrateLiveTask(saved.task, saved.taskId);
    }

    async function restoreTask() {
      if (saved?.taskId) {
        try {
          const response = await api.get(`/upload/tasks/${saved.taskId}`);
          if (cancelled) return;
          const task = response.data;
          if (task?.status === "done" && task?.result?.history_doc) {
            hydrateHistory(task.result.history_doc);
          } else if (task?.task_id) {
            hydrateLiveTask(task, saved.taskId);
          }
          return;
        } catch {
          
        }
      }

      if (!cancelled) {
        const targetPaper =
          saved?.paper === "A" || saved?.paper === "B" ? (saved.paper as PaperType) : paper;
        await loadPaper(targetPaper);
      }
    }

    void restoreTask();
    return () => {
      cancelled = true;
    };
  }, [hydrateHistory, hydrateLiveTask, loadPaper, paper, saved?.paper, saved?.task, saved?.taskId]);

  useEffect(() => {
    if ((mode !== "live" && mode !== "error") || !liveTask?.task_id) return;

    const interval = window.setInterval(async () => {
      try {
        const response = await api.get(`/upload/tasks/${liveTask.task_id}`);
        const task = response.data;
        hydrateLiveTask(task, task.task_id);

        if (isTerminalTask(task)) {
          window.clearInterval(interval);
          if (task.status === "done" && task?.result?.history_doc) {
            hydrateHistory(task.result.history_doc);
          } else if (task.status === "done") {
            await loadHistory(task.paper || paper);
          }
        }
      } catch {
        
      }
    }, 1500);

    return () => window.clearInterval(interval);
  }, [hydrateHistory, hydrateLiveTask, liveTask?.task_id, loadHistory, mode, paper]);

  useEffect(() => {
    if (!logRef.current) return;
    logRef.current.scrollTop = logRef.current.scrollHeight;
  }, [displayedLogs]);

  const [expertScore, setExpertScore] = useState(5);

  async function submitExpertScore() {
    if (!liveTask?.task_id || !liveTask?.pending_candidate || reviewBusy) return;
    setReviewBusy(true);
    try {
      await api.post(`/upload/tasks/${liveTask.task_id}/expert/score`, {
        score: expertScore,
        reviewer: "web-teacher",
        comment: `老师在批改流程中直接打分: ${expertScore}分`,
      });
    } catch (error: any) {
      alert(error?.response?.data?.detail || "专家打分提交失败");
    } finally {
      setReviewBusy(false);
    }
  }

  const gradingStage = useMemo(
    () => historyDoc?.stages?.find((stage: any) => stage.stage === "grading") || historyDoc?.stages?.[0],
    [historyDoc]
  );
  const currentStageName =
    mode === "live" || mode === "error"
      ? liveTask?.current_stage || "批改进行中"
      : gradingStage?.stage_name || (mode === "empty" ? "暂无数据" : "加载中");

  const questions = currentStudent?.questions || [];

  return (
    <div className="page fade-in" style={{ position: "relative" }}>
      <h2>批改日志</h2>

      <div className="row gap-md mb-lg" style={{ alignItems: "center", flexWrap: "wrap" }}>
        <div className="tab-group">
          {(["A", "B"] as PaperType[]).map((item) => (
            <button
              key={item}
              className={`tab-btn ${paper === item ? "active" : ""}`}
              onClick={() => void loadPaper(item)}
              type="button"
            >
              {item} 卷日志
            </button>
          ))}
        </div>
        {mode === "history" && <span className="badge badge-ok">本次批次记录</span>}
        {mode === "empty" && <span className="badge badge-warn">暂无数据</span>}
        {mode === "loading" && <span className="badge badge-info">加载中</span>}
        {mode === "live" && liveTask?.status !== "waiting_review" && <span className="badge badge-warn">实时批改中</span>}
        {mode === "live" && liveTask?.status === "waiting_review" && <span className="badge badge-warn">等待老师辅助打分</span>}
      </div>

      <div className="card mb-lg" style={{ padding: "16px 20px" }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
          <div>
            <span className="text-sm text-muted">当前阶段: </span>
            <strong>{currentStageName}</strong>
          </div>
          <div className="text-sm text-muted">
            {mode === "history" && <span className="badge badge-ok">已完成</span>}
            {mode === "live" && liveTask?.status === "waiting_review" && <span className="badge badge-warn">待确认</span>}
            {mode === "live" && liveTask?.status !== "waiting_review" && <span className="badge badge-warn">进行中</span>}
            {mode === "empty" && <span className="badge badge-warn">等待批改</span>}
            {mode === "loading" && <span className="badge badge-info">加载中</span>}
          </div>
        </div>
        <div>
          <div className="text-xs text-muted" style={{ marginBottom: 4 }}>
            已完成答卷 {progress.current}
            {progress.total > 0 ? ` / ${progress.total}` : ""}
          </div>
          <div className="bar-track" style={{ height: 8 }}>
            <div
              className="bar-fill"
              style={{
                width: `${progress.total > 0 ? (progress.current / progress.total) * 100 : 0}%`,
                background: "linear-gradient(90deg, #2563eb, #0891b2)",
                transition: "width 0.3s ease",
              }}
            />
          </div>
        </div>
      </div>

      <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr) minmax(280px, 380px)", gap: 20 }}>
        <div
          className="card"
          style={{ padding: 0, display: "flex", flexDirection: "column", maxHeight: "calc(100vh - 300px)" }}
        >
          <div
            style={{
              padding: "12px 16px",
              borderBottom: "1px solid var(--border-color)",
              background: "var(--bg-secondary)",
            }}
          >
            <strong>批改日志</strong>
            <span className="text-xs text-muted" style={{ marginLeft: 8 }}>
              {displayedLogs.length} 条记录
            </span>
          </div>
          <div
            ref={logRef}
            style={{
              flex: 1,
              overflowY: "auto",
              padding: "12px 16px",
              fontFamily: "'JetBrains Mono', 'Fira Code', 'Consolas', monospace",
              fontSize: "0.82rem",
              lineHeight: 1.7,
              background: "#0f172a",
              color: "#e2e8f0",
            }}
          >
            {displayedLogs.length === 0 && (
              <div style={{ color: "#64748b", padding: 20, textAlign: "center" }}>
                这里会显示本次批改的实时日志。
              </div>
            )}
            {displayedLogs.map((entry, index) => (
              <div
                key={`${index}-${entry.text.slice(0, 24)}`}
                style={{
                  color:
                    entry.type === "success"
                      ? "#4ade80"
                      : entry.type === "warn"
                      ? "#fbbf24"
                      : entry.type === "error"
                      ? "#f87171"
                      : entry.type === "highlight"
                      ? "#60a5fa"
                      : "#cbd5e1",
                  whiteSpace: "pre-wrap",
                  fontWeight: entry.text.startsWith("===") ? 700 : 400,
                }}
              >
                {entry.text}
              </div>
            ))}
          </div>
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          <div className="card">
            <div className="text-xs text-muted">
              {mode === "live" ? "当前学生 / 最近完成学生" : "本次批次最后一份答卷"}
            </div>
            <div className="text-lg font-bold" style={{ margin: "4px 0" }}>
              {currentStudent?.student_name || "等待中"}
            </div>
            {currentStudent?.student_id && (
              <div className="font-mono text-sm text-muted">{currentStudent.student_id}</div>
            )}
            <div style={{ marginTop: 12, display: "flex", justifyContent: "space-between", alignItems: "baseline" }}>
              <span className="text-sm text-muted">总分</span>
              <span
                style={{
                  fontSize: 28,
                  fontWeight: 700,
                  color: getScoreColor(currentStudent?.total_score || 0, 100),
                }}
              >
                {currentStudent?.total_score ?? "--"}
                <span style={{ fontSize: 14, fontWeight: 400, color: "var(--text-muted)" }}>/100</span>
              </span>
            </div>
          </div>

          <div className="card" style={{ padding: "12px 16px" }}>
            <div className="text-xs text-muted" style={{ marginBottom: 10 }}>
              题目判分摘要
            </div>
            {questions.length === 0 ? (
              <div className="text-sm text-muted">当前还没有可以展示的逐题判分信息。</div>
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: 10, maxHeight: 560, overflowY: "auto" }}>
                {questions.map((question: any) => (
                  <div
                    key={question.question_id}
                    style={{
                      padding: "10px 12px",
                      borderRadius: 10,
                      background: "var(--bg-secondary)",
                      border: "1px solid var(--border-color)",
                    }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", gap: 8, marginBottom: 6 }}>
                      <span className="font-mono font-bold">{question.question_id}</span>
                      <span style={{ color: getScoreColor(question.score, question.max_score), fontWeight: 700 }}>
                        {question.score}/{question.max_score}
                      </span>
                    </div>
                    {question.intent && (
                      <div className="text-xs text-muted" style={{ marginBottom: 4 }}>
                        题意: {question.intent}
                      </div>
                    )}
                    {question.student_logic && (
                      <div className="text-xs text-muted" style={{ marginBottom: 4 }}>
                        学生解法: {question.student_logic}
                      </div>
                    )}
                    {question.summary && <div style={{ fontSize: "0.86rem", marginBottom: 4 }}>{question.summary}</div>}
                    {question.reasoning && (
                      <div className="text-xs text-muted" style={{ marginBottom: 4 }}>
                        关键差异: {question.reasoning}
                      </div>
                    )}
                    {question.correction && (
                      <div className="text-xs text-muted">改进建议: {question.correction}</div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>

          {(mode === "history" || (mode === "live" && isTerminalTask(liveTask))) && (
            <div className="card" style={{ background: "linear-gradient(135deg, #eff6ff, #ecfeff)" }}>
              <div className="text-sm font-bold" style={{ color: "#0369a1", marginBottom: 8 }}>
                本次批改结果已同步到统计页
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                <button onClick={() => navigate("/results")} style={{ width: "100%" }}>
                  查看成绩总览
                </button>
                <button onClick={() => navigate("/evaluation")} className="btn-ghost" style={{ width: "100%" }}>
                  查看误差分析
                </button>
              </div>
            </div>
          )}
        </div>
      </div>

      {mode === "live" && liveTask?.pending_candidate && (
        <div
          style={{
            position: "fixed",
            inset: 0,
            background: "rgba(15, 23, 42, 0.55)",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            zIndex: 50,
            padding: 24,
          }}
        >
          <div
            className="card"
            style={{
              width: "min(760px, 100%)",
              maxHeight: "85vh",
              overflowY: "auto",
              boxShadow: "0 24px 60px rgba(15, 23, 42, 0.24)",
            }}
          >
            <div className="row space-between mb-md" style={{ alignItems: "center" }}>
              <div>
                <h3 style={{ margin: 0 }}>专家辅助打分</h3>
                <div className="text-sm text-muted" style={{ marginTop: 4 }}>
                  AI无法确定该答案的准确分数，请老师直接打分。系统会记住这个分数，后续相似答案将自动应用此分数。
                </div>
              </div>
              <span className="badge badge-warn">批改已暂停</span>
            </div>

            <div className="grid two" style={{ gap: 12 }}>
              <div className="q-card" style={{ marginTop: 0 }}>
                <label>学生</label>
                <div className="font-bold">
                  {liveTask.pending_candidate.student_name} ({liveTask.pending_candidate.student_id})
                </div>
                <div className="text-sm text-muted" style={{ marginTop: 8 }}>
                  题目: {liveTask.pending_candidate.question_id}
                </div>
                <div className="text-sm text-muted">
                  检测来源: {liveTask.pending_candidate.detected_by || "rule"}
                </div>
                <div className="text-sm text-muted">
                  AI建议得分: {liveTask.pending_candidate.score ?? "--"}
                </div>
              </div>
              <div className="q-card" style={{ marginTop: 0 }}>
                <label>AI/规则判断理由</label>
                <div style={{ lineHeight: 1.7 }}>
                  {liveTask.pending_candidate.reason || "该解法语义看起来成立，但与当前参考答案写法明显不同。"}
                </div>
              </div>
            </div>

            <div className="q-card">
              <label>学生 SQL</label>
              <pre style={{ maxHeight: 200, overflowY: "auto" }}>{liveTask.pending_candidate.sql_preview || ""}</pre>
            </div>

            <div className="q-card" style={{ background: "linear-gradient(135deg, #eff6ff, #ecfeff)", border: "1px solid #bae6fd" }}>
              <label style={{ fontSize: "0.95rem", fontWeight: 700, color: "#0369a1" }}>老师打分</label>
              <div style={{ display: "flex", alignItems: "center", gap: 16, marginTop: 12 }}>
                <input
                  type="range"
                  min={0}
                  max={liveTask.pending_candidate.max_score || 10}
                  step={1}
                  value={expertScore}
                  onChange={(e) => setExpertScore(Number(e.target.value))}
                  style={{ flex: 1, accentColor: "#2563eb" }}
                />
                <div style={{ display: "flex", alignItems: "baseline", gap: 4 }}>
                  <input
                    type="number"
                    min={0}
                    max={liveTask.pending_candidate.max_score || 10}
                    value={expertScore}
                    onChange={(e) => setExpertScore(Math.max(0, Math.min(liveTask.pending_candidate.max_score || 10, Number(e.target.value))))}
                    style={{
                      width: 60,
                      textAlign: "center",
                      fontSize: 20,
                      fontWeight: 700,
                      borderRadius: 8,
                      border: "2px solid #2563eb",
                      padding: "6px 4px",
                    }}
                  />
                  <span className="text-muted" style={{ fontSize: 14 }}>/ {liveTask.pending_candidate.max_score || 10}</span>
                </div>
              </div>
            </div>

            <div className="row gap-md" style={{ marginTop: 12 }}>
              <button
                className="btn-success"
                onClick={() => void submitExpertScore()}
                disabled={reviewBusy}
                style={{ flex: 1 }}
              >
                {reviewBusy ? "提交中..." : `确认打分 (${expertScore}分) 并继续批改`}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
