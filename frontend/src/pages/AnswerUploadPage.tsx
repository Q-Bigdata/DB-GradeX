import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../services/api";
import { saveTaskSession } from "../services/taskSession";

type PaperType = "A" | "B";
type UploadStatus = "uploading" | "done" | "error";

interface UploadItem {
  name: string;
  paper: PaperType;
  status: UploadStatus;
  message?: string;
}

interface PaperAvailability {
  paper: PaperType;
  confirmed: boolean;
  status: string;
  source: string;
}

export function AnswerUploadPage() {
  const [paper, setPaper] = useState<PaperType>("B");
  const [files, setFiles] = useState<UploadItem[]>([]);
  const [dragActive, setDragActive] = useState(false);
  const [grading, setGrading] = useState(false);
  const [availability, setAvailability] = useState<Record<string, PaperAvailability>>({});
  const navigate = useNavigate();

  useEffect(() => {
    async function loadAvailability() {
      try {
        const response = await api.get("/ui/reference/available");
        const next: Record<string, PaperAvailability> = {};
        for (const item of response.data?.papers || []) {
          next[item.paper] = item;
        }
        setAvailability(next);
      } catch {
        setAvailability({});
      }
    }
    loadAvailability();
  }, []);

  async function uploadFile(file: File) {
    const item: UploadItem = { name: file.name, paper, status: "uploading" };
    setFiles((prev) => [...prev, item]);

    try {
      const formData = new FormData();
      formData.append("file", file);
      await api.post(`/upload/answers?paper=${paper}`, formData);
      setFiles((prev) =>
        prev.map((entry) =>
          entry.name === file.name && entry.paper === paper
            ? { ...entry, status: "done", message: `${paper} 卷上传成功` }
            : entry
        )
      );
    } catch (error: any) {
      setFiles((prev) =>
        prev.map((entry) =>
          entry.name === file.name && entry.paper === paper
            ? {
                ...entry,
                status: "error",
                message: error?.response?.data?.detail || "上传失败",
              }
            : entry
        )
      );
    }
  }

  async function handleFiles(fileList: FileList) {
    for (let index = 0; index < fileList.length; index += 1) {
      await uploadFile(fileList[index]);
    }
  }

  function onDrop(event: React.DragEvent) {
    event.preventDefault();
    setDragActive(false);
    if (event.dataTransfer.files.length) {
      void handleFiles(event.dataTransfer.files);
    }
  }

  function onFileChange(event: React.ChangeEvent<HTMLInputElement>) {
    if (event.target.files?.length) {
      void handleFiles(event.target.files);
    }
  }

  async function startGrading() {
    setGrading(true);
    try {
      const response = await api.post(`/upload/grade?paper=${paper}`);
      if (response.data?.task_id) {
        saveTaskSession("grade", {
          taskId: response.data.task_id,
          paper,
          task: response.data,
        });
        navigate("/grading-log");
      }
    } catch (error: any) {
      alert(`批改启动失败: ${error?.response?.data?.detail || error?.message || "未知错误"}`);
      setGrading(false);
    }
  }

  const currentPaperFiles = useMemo(
    () => files.filter((file) => file.paper === paper),
    [files, paper]
  );
  const doneCount = currentPaperFiles.filter((file) => file.status === "done").length;
  const errorCount = currentPaperFiles.filter((file) => file.status === "error").length;
  const paperMeta = availability[paper];
  const canGrade = doneCount > 0 && !grading;

  return (
    <div className="page fade-in">
      <h2>学生答卷上传</h2>

      <div className="row gap-md mb-lg" style={{ alignItems: "center", flexWrap: "wrap" }}>
        <div className="tab-group">
          {(["A", "B"] as PaperType[]).map((item) => (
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
        {paperMeta?.confirmed ? <span className="badge badge-ok">已确认参考答案</span> : null}
        {!paperMeta?.confirmed && paperMeta ? (
          <span className="badge badge-warn">当前为待确认/更新中的参考答案</span>
        ) : null}
        {!paperMeta && <span className="badge badge-warn">该卷参考答案尚未准备好</span>}
      </div>

      <div className="grid two">
        <div className="card">
          <h3>{paper} 卷答卷上传</h3>
          <p className="text-sm text-muted" style={{ marginBottom: 12 }}>
            {paperMeta
              ? `当前状态: ${paperMeta.status || (paperMeta.confirmed ? "confirmed" : "working")}，来源 ${paperMeta.source || "working"}`
              : "请先上传试卷并生成参考答案。"}
          </p>
          <div
            className={`dropzone ${dragActive ? "active" : ""}`}
            onDragOver={(event) => {
              event.preventDefault();
              setDragActive(true);
            }}
            onDragLeave={() => setDragActive(false)}
            onDrop={onDrop}
            onClick={() => document.getElementById("answer-file-input")?.click()}
          >
            <div className="drop-text">拖拽 .sql 文件到这里，或点击选择</div>
            <div className="drop-hint">当前会按 {paper} 卷加入在线批改队列</div>
            <input
              id="answer-file-input"
              type="file"
              accept=".sql"
              multiple
              style={{ display: "none" }}
              onChange={onFileChange}
            />
          </div>

          {currentPaperFiles.length > 0 && (
            <div className="row gap-md mt-md" style={{ flexWrap: "wrap" }}>
              <span className="badge badge-ok badge-lg">成功 {doneCount}</span>
              {errorCount > 0 && <span className="badge badge-error badge-lg">失败 {errorCount}</span>}
              <span className="text-muted text-sm">共 {currentPaperFiles.length} 个文件</span>
              <button
                className="btn-ghost btn-sm"
                style={{ marginLeft: "auto" }}
                onClick={() => setFiles((prev) => prev.filter((file) => file.paper !== paper))}
              >
                清空当前卷列表
              </button>
            </div>
          )}

          <div style={{ marginTop: 16 }}>
            <button
              className="btn-lg"
              onClick={startGrading}
              disabled={!canGrade}
              style={{
                width: "100%",
                background: canGrade
                  ? "linear-gradient(135deg, #2563eb, #0891b2)"
                  : "#94a3b8",
                color: "#fff",
                border: "none",
                cursor: canGrade ? "pointer" : "not-allowed",
                fontSize: 15,
                padding: "14px 20px",
                borderRadius: 10,
              }}
            >
              {grading ? "正在启动批改..." : `开始 ${paper} 卷批改并跳转日志`}
            </button>
            <p className="text-xs text-muted" style={{ marginTop: 8, textAlign: "center" }}>
              批改日志只会展示这次 {paper} 卷在线上传答卷的过程；如果遇到新解法，会在批改中弹出审核窗口等待老师确认。
            </p>
          </div>
        </div>

        <div className="card">
          <h3>{paper} 卷上传列表</h3>
          {currentPaperFiles.length === 0 ? (
            <div className="empty-state">
              <p className="text-muted">当前试卷还没有上传答卷</p>
            </div>
          ) : (
            <div style={{ maxHeight: 420, overflowY: "auto" }}>
              {currentPaperFiles.map((file, index) => (
                <div key={`${file.paper}-${file.name}-${index}`} className="file-item">
                  <span className="file-name">{file.name}</span>
                  <span
                    className={`file-status ${
                      file.status === "done"
                        ? "text-ok"
                        : file.status === "error"
                        ? "text-error"
                        : "text-muted"
                    }`}
                  >
                    {file.status === "uploading" ? "上传中..." : file.message || file.status}
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
