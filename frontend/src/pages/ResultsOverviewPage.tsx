import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../services/api";

type SortKey = "total_score" | "student_id" | "student_name";

function computeStats(students: any[]) {
  if (students.length === 0) {
    return { avg: 0, max: 0, min: 0, passCount: 0, passRate: 0 };
  }
  const scores = students.map((student) => Number(student.total_score || 0));
  const passCount = scores.filter((score) => score >= 60).length;
  return {
    avg: scores.reduce((sum, score) => sum + score, 0) / scores.length,
    max: Math.max(...scores),
    min: Math.min(...scores),
    passCount,
    passRate: (passCount / scores.length) * 100,
  };
}

export function ResultsOverviewPage() {
  const [data, setData] = useState<any>(null);
  const [search, setSearch] = useState("");
  const [sortKey, setSortKey] = useState<SortKey>("student_id");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("asc");
  const [downloading, setDownloading] = useState(false);
  const [gradingRunning, setGradingRunning] = useState(false);
  const [loadError, setLoadError] = useState("");

  useEffect(() => {
    let cancelled = false;

    async function loadData() {
      try {
        const [summaryResponse, latestTaskResponse] = await Promise.allSettled([
          api.get("/ui/results/summary"),
          api.get("/upload/tasks/latest/grade"),
        ]);

        if (cancelled) return;

        if (summaryResponse.status === "fulfilled") {
          setData(summaryResponse.value.data);
          setLoadError("");
        } else {
          setLoadError("暂时还没有可展示的成绩数据。");
        }

        if (latestTaskResponse.status === "fulfilled") {
          const task = latestTaskResponse.value.data;
          setGradingRunning(task?.status === "running" || task?.status === "queued");
        }
      } catch {
        if (!cancelled) {
          setLoadError("加载成绩数据失败。");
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

  async function downloadExcel() {
    setDownloading(true);
    try {
      const response = await api.get("/ui/results/export/excel", {
        responseType: "blob",
        timeout: 30000,
      });
      const blob = new Blob([response.data], {
        type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
      });
      const url = window.URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = "成绩总表.xlsx";
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      window.URL.revokeObjectURL(url);
    } catch {
      alert("Excel 下载失败，请稍后重试。");
    } finally {
      setDownloading(false);
    }
  }

  function toggleSort(key: SortKey) {
    if (sortKey === key) {
      setSortDir((current) => (current === "asc" ? "desc" : "asc"));
    } else {
      setSortKey(key);
      setSortDir("asc");
    }
  }

  const filteredStudents = useMemo(() => {
    const students = data?.students || [];
    return students
      .filter(
        (student: any) =>
          !search ||
          String(student.student_id || "").includes(search) ||
          String(student.student_name || "").includes(search)
      )
      .sort((left: any, right: any) => {
        const compareValue =
          sortKey === "total_score"
            ? Number(left.total_score || 0) - Number(right.total_score || 0)
            : String(left[sortKey] || "").localeCompare(String(right[sortKey] || ""));
        return sortDir === "desc" ? -compareValue : compareValue;
      });
  }, [data, search, sortDir, sortKey]);

  const stats = useMemo(() => computeStats(filteredStudents), [filteredStudents]);
  const sortIcon = (key: SortKey) => (sortKey === key ? (sortDir === "asc" ? " ↑" : " ↓") : "");

  if (loadError && !data) {
    return (
      <div className="page">
        <div className="card">
          <p className="text-error">{loadError}</p>
        </div>
      </div>
    );
  }

  if (!data) {
    return (
      <div className="page">
        <div className="loading-state">
          <div className="spinner" />
          <span>正在加载成绩数据...</span>
        </div>
      </div>
    );
  }

  return (
    <div className="page fade-in">
      <h2>成绩总览</h2>

      <div className="row gap-md mb-lg" style={{ alignItems: "center", flexWrap: "wrap" }}>
        {gradingRunning && <span className="badge badge-warn">批改进行中，数据自动刷新</span>}
        {!gradingRunning && <span className="badge badge-info">实时读取后端批改结果</span>}
      </div>

      <div className="grid four mb-lg">
        <div className="stat-card" style={{ "--stat-color": "#2563eb" } as any}>
          <div className="stat-label">已批改学生</div>
          <div className="stat-value">{filteredStudents.length}</div>
        </div>
        <div className="stat-card" style={{ "--stat-color": "#0891b2" } as any}>
          <div className="stat-label">平均分</div>
          <div className="stat-value">{stats.avg.toFixed(1)}</div>
          <div className="stat-sub">
            最高 {stats.max.toFixed(1)} / 最低 {stats.min.toFixed(1)}
          </div>
        </div>
        <div className="stat-card" style={{ "--stat-color": "#16a34a" } as any}>
          <div className="stat-label">及格率</div>
          <div className="stat-value">{stats.passRate.toFixed(1)}%</div>
          <div className="stat-sub">
            {stats.passCount}/{filteredStudents.length || 0} 人及格
          </div>
        </div>
        <div className="stat-card" style={{ "--stat-color": "#7c3aed" } as any}>
          <div className="stat-label">数据来源</div>
          <div className="stat-value" style={{ fontSize: 18 }}>
            实时
          </div>
          <div className="stat-sub">AI + 规则引擎混合批改</div>
        </div>
      </div>

      <div className="card mb-lg">
        <div className="row space-between" style={{ gap: 12, flexWrap: "wrap" }}>
          <div className="search-bar" style={{ width: 280 }}>
            <input
              placeholder="搜索学号或姓名..."
              value={search}
              onChange={(event) => setSearch(event.target.value)}
            />
          </div>
          <button onClick={downloadExcel} disabled={downloading}>
            {downloading ? "正在生成..." : "导出 Excel 成绩表"}
          </button>
        </div>
      </div>

      <div className="card" style={{ padding: 0 }}>
        <div className="table-wrapper">
          <table>
            <thead>
              <tr>
                <th>#</th>
                <th style={{ cursor: "pointer" }} onClick={() => toggleSort("student_id")}>
                  学号{sortIcon("student_id")}
                </th>
                <th style={{ cursor: "pointer" }} onClick={() => toggleSort("student_name")}>
                  姓名{sortIcon("student_name")}
                </th>
                <th>试卷</th>
                <th style={{ cursor: "pointer" }} onClick={() => toggleSort("total_score")}>
                  总分{sortIcon("total_score")}
                </th>
                <th>等级</th>
                <th>详情</th>
              </tr>
            </thead>
            <tbody>
              {filteredStudents.map((student: any, index: number) => {
                const score = Number(student.total_score || 0);
                let grade = "不及格";
                let badgeClass = "badge-error";
                if (score >= 90) {
                  grade = "优秀";
                  badgeClass = "badge-ok";
                } else if (score >= 80) {
                  grade = "良好";
                  badgeClass = "badge-ok";
                } else if (score >= 70) {
                  grade = "中等";
                  badgeClass = "badge-info";
                } else if (score >= 60) {
                  grade = "及格";
                  badgeClass = "badge-warn";
                }

                return (
                  <tr key={student.student_id} className="clickable">
                    <td className="text-muted">{index + 1}</td>
                    <td className="font-mono">{student.student_id}</td>
                    <td>{student.student_name}</td>
                    <td>
                      <span className="badge badge-info">{student.paper || "-"}</span>
                    </td>
                    <td>
                      <strong
                        style={{
                          color:
                            score >= 80
                              ? "var(--status-ok)"
                              : score >= 60
                              ? "var(--status-warn)"
                              : "var(--status-error)",
                        }}
                      >
                        {score.toFixed(1)}
                      </strong>
                    </td>
                    <td>
                      <span className={`badge ${badgeClass}`}>{grade}</span>
                    </td>
                    <td>
                      <Link
                        to={`/student/${student.student_id}`}
                        className="btn-ghost btn-sm"
                        style={{ textDecoration: "none" }}
                      >
                        查看
                      </Link>
                    </td>
                  </tr>
                );
              })}
              {filteredStudents.length === 0 && (
                <tr>
                  <td colSpan={7} className="text-muted" style={{ textAlign: "center", padding: 32 }}>
                    当前筛选条件下还没有成绩数据。
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
