import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../services/api";

const stages = [
  { key: "stage1", label: "数据引导", path: "/schema" },
  { key: "stage2", label: "Schema理解", path: "/schema" },
  { key: "stage3", label: "试卷分析", path: "/exam-upload" },
  { key: "stage4", label: "参考答案", path: "/reference-review" },
  { key: "stage5", label: "答卷解析", path: "/answer-upload" },
  { key: "stage6", label: "在线批改", path: "/grading-log" },
  { key: "stage7", label: "新解法复核", path: "/grading-log" },
  { key: "stage8", label: "误差分析", path: "/evaluation" },
];

export function DashboardPage() {
  const [overview, setOverview] = useState<any>(null);
  const [summary, setSummary] = useState<any>(null);
  const [systemStatus, setSystemStatus] = useState<any>(null);
  const navigate = useNavigate();

  useEffect(() => {
    async function load() {
      try {
        const [overviewRes, summaryRes, statusRes] = await Promise.allSettled([
          api.get("/ui/overview"),
          api.get("/ui/results/summary"),
          api.get("/ui/system-status"),
        ]);
        if (overviewRes.status === "fulfilled") setOverview(overviewRes.value.data);
        if (summaryRes.status === "fulfilled") setSummary(summaryRes.value.data);
        if (statusRes.status === "fulfilled") setSystemStatus(statusRes.value.data);
      } catch {
        
      }
    }

    void load();
  }, []);

  const artifacts = overview?.artifacts || {};
  const students = summary?.students || [];
  const avgScore = students.length > 0
    ? students.reduce((sum: number, item: any) => sum + Number(item.total_score || 0), 0) / students.length
    : null;
  const passCount = students.filter((item: any) => Number(item.total_score || 0) >= 60).length;
  const passRate = students.length > 0 ? ((passCount / students.length) * 100).toFixed(1) : null;
  const headline = systemStatus?.headline_metrics || {};
  const paperStates = systemStatus?.paper_states || [];

  const stageIndex = useMemo(() => {
    const firstPending = stages.findIndex((stage) => !artifacts[stage.key]);
    return firstPending === -1 ? stages.length - 1 : firstPending;
  }, [artifacts]);

  return (
    <div className="page fade-in">
      <h2>系统总览</h2>

      <div className="step-progress" style={{ marginBottom: 28 }}>
        {stages.map((stage, index) => {
          const done = artifacts[stage.key] === true;
          const active = index === stageIndex;
          return (
            <div
              key={stage.key}
              className={`step-item ${done ? "done" : active ? "active" : ""}`}
              style={{ cursor: "pointer" }}
              onClick={() => navigate(stage.path)}
            >
              <div className="step-dot">{done ? "✓" : index + 1}</div>
              <div className="step-label">{stage.label}</div>
            </div>
          );
        })}
      </div>

      <div className="grid four" style={{ marginBottom: 28 }}>
        <div className="stat-card" style={{ "--stat-color": "#2563eb" } as any}>
          <div className="stat-label">当前展示学生数</div>
          <div className="stat-value">{students.length || "—"}</div>
          <div className="stat-sub">按当前激活状态聚合</div>
        </div>
        <div className="stat-card" style={{ "--stat-color": "#0891b2" } as any}>
          <div className="stat-label">平均分</div>
          <div className="stat-value">{avgScore != null ? avgScore.toFixed(1) : "—"}</div>
          <div className="stat-sub">当前显示批次</div>
        </div>
        <div className="stat-card" style={{ "--stat-color": "#16a34a" } as any}>
          <div className="stat-label">及格率</div>
          <div className="stat-value">{passRate != null ? `${passRate}%` : "—"}</div>
          <div className="stat-sub">{students.length > 0 ? `${passCount}/${students.length}` : "暂无数据"}</div>
        </div>
        <div className="stat-card" style={{ "--stat-color": "#7c3aed" } as any}>
          <div className="stat-label">在线 MAE</div>
          <div className="stat-value">
            {headline?.count ? Number(headline.mae || 0).toFixed(2) : "—"}
          </div>
          <div className="stat-sub">{headline?.count ? `bias ${Number(headline.bias || 0).toFixed(2)}` : "待比对教师成绩"}</div>
        </div>
      </div>

      <div className="card" style={{ marginBottom: 24 }}>
        <h3>纸卷状态</h3>
        <div className="grid two" style={{ marginTop: 16 }}>
          {paperStates.map((paper: any) => (
            <div key={paper.paper} className="card" style={{ background: "#f8fafc" }}>
              <div className="row space-between" style={{ alignItems: "center", marginBottom: 12 }}>
                <strong>{paper.paper} 卷</strong>
                <span className={`badge ${paper.display_source === "online" ? "badge-ok" : "badge-info"}`}>
                  {paper.display_source === "online" ? "在线态" : "历史态"}
                </span>
              </div>
              <div className="text-sm text-muted" style={{ marginBottom: 8 }}>
                参考基线: {paper.confirmed_reference ? "已确认" : "待确认"}
              </div>
              <div className="text-sm text-muted" style={{ marginBottom: 8 }}>
                当前展示学生数: {paper.student_count || 0}
              </div>
              <div className="text-sm text-muted" style={{ marginBottom: 8 }}>
                待激活批次: {paper.pending_online_batch?.task_id || "无"}
              </div>
              <div className="text-sm text-muted" style={{ marginBottom: 8 }}>
                活动批次: {paper.active_online_batch?.task_id || "无"}
              </div>
              <div className="text-sm text-muted">
                需要人工复核题数: {paper.pending_review_count || 0}
              </div>
            </div>
          ))}
        </div>
      </div>

      <div className="card">
        <h3>快速操作</h3>
        <div className="row gap-md" style={{ flexWrap: "wrap" }}>
          <button onClick={() => navigate("/exam-upload")}>上传试卷</button>
          <button onClick={() => navigate("/reference-review")}>审核参考答案</button>
          <button onClick={() => navigate("/answer-upload")}>上传答卷</button>
          <button onClick={() => navigate("/results")}>查看成绩</button>
          <button onClick={() => navigate("/evaluation")}>误差分析</button>
        </div>
      </div>

      {!overview && (
        <div className="loading-state">
          <div className="spinner" />
          <span>加载中...</span>
        </div>
      )}
    </div>
  );
}
