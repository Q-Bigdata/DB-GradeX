import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../services/api";
import { isTerminalTask, loadTaskSession, saveTaskSession } from "../services/taskSession";

type PaperType = "A" | "B" | "AB";
type UploadStatus = "idle" | "uploading" | "done" | "error";

function getLogColor(line: string) {
  if (line.toLowerCase().includes("error") || line.includes("失败")) return "#f87171";
  if (line.toLowerCase().includes("done") || line.includes("完成")) return "#4ade80";
  if (line.includes("intent:") || line.includes("points:") || line.includes("validation:")) return "#93c5fd";
  if (line.includes("warn") || line.includes("fallback")) return "#fbbf24";
  return "#cbd5e1";
}

export function ExamUploadPage() {
  const [file, setFile] = useState<File | null>(null);
  const [uploadStatus, setUploadStatus] = useState<UploadStatus>("idle");
  const [uploadMessage, setUploadMessage] = useState("");
  const [paper, setPaper] = useState<PaperType>("B");
  const [analyzing, setAnalyzing] = useState(false);
  const [taskId, setTaskId] = useState<string | null>(null);
  const [taskStatus, setTaskStatus] = useState<any>(null);
  const [logs, setLogs] = useState<string[]>([]);
  const logRef = useRef<HTMLDivElement>(null);
  const navigate = useNavigate();

  function hydrateTask(task: any, nextTaskId?: string | null) {
    const resolvedTaskId = nextTaskId ?? task?.task_id ?? null;
    setTaskId(resolvedTaskId);
    setTaskStatus(task);
    setLogs(task?.logs || []);
    setAnalyzing(Boolean(task && !isTerminalTask(task)));
    if (task?.paper && ["A", "B", "AB"].includes(task.paper)) {
      setPaper(task.paper as PaperType);
    }
    if (resolvedTaskId) {
      saveTaskSession("analyze", {
        taskId: resolvedTaskId,
        paper: task?.paper || paper,
        task,
      });
    }
  }

  useEffect(() => {
    let cancelled = false;
    const saved = loadTaskSession("analyze");
    if (saved?.paper && ["A", "B", "AB"].includes(saved.paper)) {
      setPaper(saved.paper as PaperType);
    }

    async function restoreTask() {
      if (saved?.taskId) {
        try {
          const response = await api.get(`/upload/tasks/${saved.taskId}`);
          if (cancelled) return;
          hydrateTask(response.data, saved.taskId);
          return;
        } catch {
          
        }
      }

      try {
        const response = await api.get("/upload/tasks/latest/analyze");
        if (cancelled) return;
        const latestTask = response.data;
        if (latestTask?.task_id && !isTerminalTask(latestTask)) {
          hydrateTask(latestTask, latestTask.task_id);
        }
      } catch {
        
      }
    }

    restoreTask();
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!taskId) return;
    const interval = window.setInterval(async () => {
      try {
        const response = await api.get(`/upload/tasks/${taskId}`);
        hydrateTask(response.data, taskId);
      } catch {
        
      }
    }, 1500);
    return () => window.clearInterval(interval);
  }, [taskId]);

  useEffect(() => {
    if (!logRef.current) return;
    const el = logRef.current;
    
    const isNearBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 120;
    if (isNearBottom) {
      el.scrollTop = el.scrollHeight;
    }
  }, [logs]);

  async function handleUpload() {
    if (!file) return;
    setUploadStatus("uploading");
    setUploadMessage("");
    try {
      const formData = new FormData();
      formData.append("file", file);
      const response = await api.post(`/upload/exam?paper=${paper}`, formData);
      setUploadStatus("done");
      setUploadMessage(`已上传 ${response.data.filename} 到 ${response.data.paper} 卷。`);
    } catch (error: any) {
      setUploadStatus("error");
      setUploadMessage(error?.response?.data?.detail || "上传失败。");
    }
  }

  async function startAnalyze() {
    setAnalyzing(true);
    setTaskStatus(null);
    setLogs([]);
    try {
      const response = await api.post(`/upload/exam/analyze?paper=${paper}`);
      setTaskId(response.data.task_id);
      saveTaskSession("analyze", {
        taskId: response.data.task_id,
        paper,
        task: {
          task_id: response.data.task_id,
          paper,
          status: "queued",
          logs: [],
        },
      });
    } catch (error: any) {
      setAnalyzing(false);
      setLogs([`ERROR: 分析启动失败：${error?.response?.data?.detail || error?.message || "未知错误"}`]);
    }
  }

  const isDone = taskStatus?.status === "done";
  const isError = taskStatus?.status === "error";
  const isRunning = analyzing && !isDone && !isError;
  const currentStage = taskStatus?.current_stage || (isRunning ? "任务进行中" : "等待开始");
  const reasonHighlights = useMemo(
    () => logs.filter((line) => line.includes("intent:") || line.includes("points:") || line.includes("validation:")),
    [logs]
  );

  return (
    <div className="page fade-in">
      <h2>上传试卷</h2>

      <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr) minmax(0, 1fr)", gap: 20 }}>
        <div className="card">
          <h3>试卷文件</h3>

          <div className="row gap-md mb-md" style={{ alignItems: "center" }}>
            <span className="text-sm text-muted">目标试卷：</span>
            <div className="tab-group">
              {(["A", "B", "AB"] as PaperType[]).map((item) => (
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
          </div>

          <div
            className="dropzone"
            onClick={() => document.getElementById("exam-file-input")?.click()}
            onDragOver={(event) => event.preventDefault()}
            onDrop={(event) => {
              event.preventDefault();
              if (event.dataTransfer.files[0]) setFile(event.dataTransfer.files[0]);
            }}
          >
            <div className="drop-text">{file ? `已选择：${file.name}` : "拖拽试卷到这里，或点击选择文件"}</div>
            <div className="drop-hint">支持 .docx / .pdf</div>
            <input
              id="exam-file-input"
              type="file"
              accept=".docx,.pdf"
              style={{ display: "none" }}
              onChange={(event) => {
                if (event.target.files?.[0]) setFile(event.target.files[0]);
              }}
            />
          </div>

          {uploadStatus !== "idle" && (
            <div
              className={`mt-md text-sm ${
                uploadStatus === "done" ? "text-ok" : uploadStatus === "error" ? "text-error" : "text-muted"
              }`}
            >
              {uploadStatus === "uploading" ? "正在上传..." : uploadMessage}
            </div>
          )}

          <div style={{ display: "flex", gap: 12, marginTop: 16 }}>
            <button onClick={handleUpload} disabled={!file || uploadStatus === "uploading"} style={{ flex: 1 }}>
              上传试卷
            </button>
            <button
              onClick={startAnalyze}
              disabled={uploadStatus !== "done" || isRunning}
              style={{
                flex: 1,
                background:
                  uploadStatus === "done" && !isRunning
                    ? "linear-gradient(135deg, #2563eb, #0891b2)"
                    : "#94a3b8",
                color: "#fff",
                border: "none",
                borderRadius: 10,
                cursor: uploadStatus === "done" && !isRunning ? "pointer" : "not-allowed",
              }}
            >
              {isRunning ? "AI 正在分析..." : isDone ? "分析已完成" : "开始 AI 分析"}
            </button>
          </div>

          {taskStatus?.task_id && (
            <div className="mt-md text-xs text-muted">
              当前任务：<span className="font-mono">{taskStatus.task_id}</span>
            </div>
          )}
        </div>

        <div className="card" style={{ padding: 0, display: "flex", flexDirection: "column" }}>
          <div
            style={{
              padding: "12px 16px",
              borderBottom: "1px solid var(--border-color)",
              background: "var(--bg-secondary)",
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
            }}
          >
            <strong>分析日志</strong>
            <div className="row gap-sm">
              <span className="badge badge-info">{currentStage}</span>
              {isRunning && <span className="badge badge-warn">进行中</span>}
              {isDone && <span className="badge badge-ok">完成</span>}
              {isError && <span className="badge badge-error">失败</span>}
            </div>
          </div>

          <div
            ref={logRef}
            style={{
              flex: 1,
              minHeight: 320,
              maxHeight: "calc(100vh - 460px)",
              overflowY: "auto",
              padding: "12px 16px",
              fontFamily: "'JetBrains Mono', 'Fira Code', 'Consolas', monospace",
              fontSize: "0.82rem",
              lineHeight: 1.8,
              background: "#0f172a",
              color: "#e2e8f0",
            }}
          >
            {logs.length === 0 && (
              <div style={{ color: "#64748b", padding: 20, textAlign: "center" }}>
                上传试卷并启动分析后，这里会实时展示 AI 对题意、考点和校验方式的分析摘要。
              </div>
            )}
            {logs.map((line, index) => (
              <div key={`${index}-${line.slice(0, 16)}`} style={{ color: getLogColor(line), whiteSpace: "pre-wrap" }}>
                {line}
              </div>
            ))}
            {isRunning && <div style={{ color: "#60a5fa", animation: "pulse 1s infinite" }}>...</div>}
          </div>
        </div>
      </div>

      {false && <div className="grid two mt-lg">
        <div className="card">
          <div className="text-xs text-muted" style={{ marginBottom: 8 }}>
            分析轨迹摘要
          </div>
          {reasonHighlights.length === 0 ? (
            <div className="text-sm text-muted">分析开始后会按题展示题意判断、考点提炼和校验方式。</div>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              {reasonHighlights.slice(-6).map((line, index) => (
                <div
                  key={`${line}-${index}`}
                  style={{
                    padding: "10px 12px",
                    borderRadius: 10,
                    background: "var(--bg-secondary)",
                    border: "1px solid var(--border-color)",
                    fontSize: "0.86rem",
                    lineHeight: 1.6,
                  }}
                >
                  {line}
                </div>
              ))}
            </div>
          )}
        </div>

        {isDone && (
          <div className="card" style={{ background: "linear-gradient(135deg, #eff6ff, #ecfeff)" }}>
            <div className="text-sm font-bold" style={{ color: "#0369a1", marginBottom: 8 }}>
              参考答案已生成
            </div>
            <p className="text-sm text-muted" style={{ marginBottom: 16 }}>
              分析完成后，下一步可以去审核参考答案，再进入答卷批改流程。
            </p>
            <button onClick={() => navigate("/reference-review")} style={{ width: "100%" }}>
              前往审核参考答案
            </button>
          </div>
        )}
      </div>}

      {isDone && (
        <div
          className="card mt-lg"
          style={{
            maxWidth: 760,
            marginInline: "auto",
            padding: "16px 20px",
            background: "linear-gradient(135deg, #eff6ff, #ecfeff)",
            textAlign: "center",
          }}
        >
          <button
            onClick={() => navigate("/reference-review")}
            style={{ minWidth: 240, marginInline: "auto", display: "inline-flex", justifyContent: "center" }}
          >
            前往审核参考答案
          </button>
        </div>
      )}
    </div>
  );
}
