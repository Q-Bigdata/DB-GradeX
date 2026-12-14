import { useEffect, useState, useRef } from "react";
import { api } from "../services/api";

interface DbInfo {
  database_id: string;
  name: string;
  description: string;
  connected: boolean;
  version: string;
  host: string;
  port: number;
  error: string;
}

interface ExecResult {
  success: boolean;
  columns: string[];
  rows: any[][];
  row_count: number;
  affected_rows: number;
  execution_time_ms: number;
  error: string;
  truncated?: boolean;
}

interface HistoryItem {
  sql: string;
  result: ExecResult;
  timestamp: string;
}

export function SqlPlaygroundPage() {
  const [dbInfo, setDbInfo] = useState<DbInfo | null>(null);
  const [sqlText, setSqlText] = useState("SELECT * FROM students LIMIT 10;");
  const [result, setResult] = useState<ExecResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [loadingDb, setLoadingDb] = useState(true);
  const [resetting, setResetting] = useState(false);
  const [history, setHistory] = useState<HistoryItem[]>([]);
  const [error, setError] = useState("");
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    loadDbInfo();
  }, []);

  const loadDbInfo = async () => {
    setLoadingDb(true);
    try {
      const res = await api.get("/sql/databases");
      const dbs = res.data.databases || [];
      setDbInfo(dbs[0] || null);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setLoadingDb(false);
    }
  };

  const handleExecute = async () => {
    if (!sqlText.trim()) return;
    setLoading(true);
    setResult(null);
    setError("");
    try {
      const res = await api.post("/sql/execute", { sql_text: sqlText }, { timeout: 35000 });
      setResult(res.data);
      setHistory((prev) => [
        { sql: sqlText, result: res.data, timestamp: new Date().toLocaleTimeString("zh-CN") },
        ...prev.slice(0, 19),
      ]);
    } catch (e: any) {
      const detail = e.response?.data?.detail || e.message;
      setError(detail);
    } finally {
      setLoading(false);
    }
  };

  const handleReset = async () => {
    if (!confirm("确认要重置数据库到初始状态？所有修改将丢失。")) return;
    setResetting(true);
    try {
      const res = await api.post("/sql/reset");
      if (res.data.success) {
        setError("");
        setResult(null);
        alert(`数据库重置成功！执行了 ${res.data.statements_executed} 条语句`);
      } else {
        setError(`重置失败: ${res.data.error}`);
      }
    } catch (e: any) {
      setError(e.response?.data?.detail || e.message);
    } finally {
      setResetting(false);
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      handleExecute();
    }
  };

  if (loadingDb) return (
    <div className="page">
      <div className="loading-state"><div className="spinner" /><span>检测数据库连接...</span></div>
    </div>
  );

  const isConnected = dbInfo?.connected;

  return (
    <div className="page fade-in">
      <h2>⚡ SQL 验证工具</h2>

      {}
      <div className="card mb-lg" style={{
        background: isConnected
          ? "linear-gradient(145deg, rgba(34,197,94,0.06), rgba(16,185,129,0.03))"
          : "linear-gradient(145deg, rgba(239,68,68,0.06), rgba(220,38,38,0.03))",
        border: `1px solid ${isConnected ? "rgba(34,197,94,0.2)" : "rgba(239,68,68,0.2)"}`,
      }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 12 }}>
          <div>
            <h3 style={{ margin: 0, display: "flex", alignItems: "center", gap: 8 }}>
              MySQL 连接
              <span style={{
                display: "inline-block", width: 10, height: 10, borderRadius: "50%",
                background: isConnected ? "var(--status-success)" : "var(--status-error)",
                boxShadow: `0 0 8px ${isConnected ? "var(--status-success)" : "var(--status-error)"}`,
              }} />
            </h3>
            {isConnected ? (
              <p style={{ color: "var(--text-muted)", margin: "4px 0 0", fontSize: 13 }}>
                {dbInfo?.name} — {dbInfo?.host}:{dbInfo?.port} — MySQL {dbInfo?.version}
              </p>
            ) : (
              <p style={{ color: "var(--status-error)", margin: "4px 0 0", fontSize: 13 }}>
                {dbInfo?.error || "未连接。请在 .env 中配置 MYSQL_ENABLED=true 及连接信息。"}
              </p>
            )}
          </div>
          {isConnected && (
            <div style={{ display: "flex", gap: 8 }}>
              <button className="btn-ghost btn-sm" onClick={loadDbInfo}>
                🔄 刷新
              </button>
              <button
                className="btn-ghost btn-sm"
                onClick={handleReset}
                disabled={resetting}
                style={{ color: "var(--status-warning)" }}
              >
                {resetting ? "重置中..." : "🗄 重置数据库"}
              </button>
            </div>
          )}
        </div>
      </div>

      {!isConnected && (
        <div className="card mb-lg">
          <h3>📋 配置说明</h3>
          <div style={{ fontSize: 13, lineHeight: 1.8, color: "var(--text-secondary)" }}>
            <p>要启用 SQL 直连验证，请在项目根目录 <code>.env</code> 中配置以下变量：</p>
            <pre style={{
              padding: "12px 16px", borderRadius: 8,
              background: "rgba(0,0,0,0.3)", border: "1px solid rgba(255,255,255,0.06)",
              fontSize: 13, lineHeight: 1.6,
              overflow: "auto",
            }}>
{`MYSQL_ENABLED=true
MYSQL_HOST=localhost
MYSQL_PORT=3306
MYSQL_USER=root
MYSQL_PASSWORD=your_password
MYSQL_DATABASE=mygrades`}
            </pre>
            <p style={{ color: "var(--text-muted)", fontSize: 12 }}>
              修改后需要重启后端服务生效。
            </p>
          </div>
        </div>
      )}

      {isConnected && (
        <>
          {}
          <div className="card mb-lg">
            <h3>📝 SQL 编辑器</h3>
            <p style={{ color: "var(--text-muted)", fontSize: 12, marginBottom: 8 }}>
              按 <kbd style={{ padding: "1px 5px", borderRadius: 4, background: "rgba(255,255,255,0.08)", border: "1px solid rgba(255,255,255,0.12)", fontSize: 11 }}>Ctrl+Enter</kbd> 执行
            </p>
            <textarea
              ref={textareaRef}
              value={sqlText}
              onChange={(e) => setSqlText(e.target.value)}
              onKeyDown={handleKeyDown}
              rows={8}
              spellCheck={false}
              style={{
                width: "100%", padding: "14px 16px", borderRadius: 10,
                background: "rgba(0,0,0,0.3)", border: "1px solid rgba(255,255,255,0.08)",
                color: "#e2e8f0", fontFamily: "'Cascadia Code', 'Fira Code', monospace",
                fontSize: 13, lineHeight: 1.6, resize: "vertical",
                outline: "none", boxSizing: "border-box",
              }}
            />
            <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 8 }}>
              <button className="btn-ghost btn-sm" onClick={() => { setSqlText(""); setResult(null); }}>
                清空
              </button>
              <button className="btn-primary" onClick={handleExecute} disabled={loading}>
                {loading ? "执行中..." : "▶ 执行"}
              </button>
            </div>
          </div>

          {}
          {error && (
            <div className="card mb-md" style={{ borderColor: "var(--status-error)" }}>
              <p style={{ color: "var(--status-error)", margin: 0, fontSize: 13 }}>❌ {error}</p>
            </div>
          )}

          {}
          {result && (
            <div className="card mb-lg">
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
                <h3 style={{ margin: 0 }}>
                  {result.success ? "✅ 执行结果" : "❌ 执行失败"}
                </h3>
                <div style={{ display: "flex", gap: 16, fontSize: 12, color: "var(--text-muted)" }}>
                  {result.success && result.columns.length > 0 && (
                    <span>{result.row_count} 行 × {result.columns.length} 列</span>
                  )}
                  <span>⏱ {result.execution_time_ms.toFixed(1)}ms</span>
                </div>
              </div>

              {!result.success && (
                <pre style={{
                  padding: "12px 16px", borderRadius: 8,
                  background: "rgba(239,68,68,0.06)", border: "1px solid rgba(239,68,68,0.15)",
                  color: "var(--status-error)", fontSize: 13, lineHeight: 1.5,
                  whiteSpace: "pre-wrap", wordBreak: "break-word",
                }}>
                  {result.error}
                </pre>
              )}

              {result.success && result.columns.length > 0 && (
                <div style={{ overflow: "auto", maxHeight: 400, borderRadius: 8, border: "1px solid rgba(255,255,255,0.06)" }}>
                  <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
                    <thead>
                      <tr style={{ background: "rgba(99,102,241,0.08)" }}>
                        <th style={thStyle}>#</th>
                        {result.columns.map((col, i) => (
                          <th key={i} style={thStyle}>{col}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {result.rows.map((row, ri) => (
                        <tr key={ri} style={{ borderBottom: "1px solid rgba(255,255,255,0.04)" }}>
                          <td style={tdStyle}>{ri + 1}</td>
                          {row.map((cell, ci) => (
                            <td key={ci} style={tdStyle}>
                              {cell === null ? <span style={{ color: "var(--text-muted)", fontStyle: "italic" }}>NULL</span> : String(cell)}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}

              {result.success && result.columns.length === 0 && (
                <p style={{ color: "var(--status-success)", margin: 0, fontSize: 13 }}>
                  语句执行成功，影响 {result.affected_rows} 行
                </p>
              )}

              {result.truncated && (
                <p style={{ color: "var(--status-warning)", fontSize: 12, marginTop: 8 }}>
                  ⚠ 结果已截断，只展示前 500 行
                </p>
              )}
            </div>
          )}

          {}
          {history.length > 0 && (
            <div className="card">
              <h3>📋 执行历史</h3>
              <div style={{ maxHeight: 300, overflowY: "auto" }}>
                {history.map((item, idx) => (
                  <div
                    key={idx}
                    onClick={() => setSqlText(item.sql)}
                    style={{
                      padding: "8px 12px", marginBottom: 4, borderRadius: 8,
                      background: "rgba(255,255,255,0.02)",
                      border: "1px solid rgba(255,255,255,0.04)",
                      cursor: "pointer",
                      transition: "all 0.15s ease",
                    }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                      <code style={{
                        fontSize: 12, color: "var(--text-secondary)",
                        whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis",
                        maxWidth: "70%",
                      }}>
                        {item.sql.length > 80 ? item.sql.slice(0, 80) + "..." : item.sql}
                      </code>
                      <div style={{ display: "flex", gap: 12, fontSize: 11, color: "var(--text-muted)", whiteSpace: "nowrap" }}>
                        <span style={{ color: item.result.success ? "var(--status-success)" : "var(--status-error)" }}>
                          {item.result.success ? `✓ ${item.result.row_count}行` : "✗ 失败"}
                        </span>
                        <span>{item.timestamp}</span>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}

const thStyle: React.CSSProperties = {
  padding: "8px 12px",
  textAlign: "left",
  fontWeight: 600,
  fontSize: 12,
  color: "var(--text-secondary)",
  whiteSpace: "nowrap",
  position: "sticky",
  top: 0,
  background: "var(--bg-card)",
};

const tdStyle: React.CSSProperties = {
  padding: "6px 12px",
  fontSize: 12,
  color: "var(--text-secondary)",
  whiteSpace: "nowrap",
  maxWidth: 250,
  overflow: "hidden",
  textOverflow: "ellipsis",
};
