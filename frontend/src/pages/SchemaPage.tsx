import { useEffect, useState } from "react";
import { api } from "../services/api";

export function SchemaPage() {
  const [payload, setPayload] = useState<any>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    api.get("/ui/schema").then((r) => setPayload(r.data)).catch((e) => setError(e.message));
  }, []);

  if (error) return <div className="page"><div className="card"><p style={{ color: "var(--status-error)" }}>加载失败: {error}</p></div></div>;
  if (!payload) return <div className="page"><div className="loading-state"><div className="spinner" /><span>加载数据库Schema...</span></div></div>;

  const dbu = payload.db_understanding || {};
  const tables = dbu.tables ? Object.entries(dbu.tables) : [];
  const rels = dbu.table_relationships || [];
  const patterns = dbu.common_query_patterns ? Object.entries(dbu.common_query_patterns) : [];
  const gotchas = dbu.critical_gotchas || [];

  return (
    <div className="page fade-in">
      <h2>数据库理解</h2>
      {}
      <div className="card mb-lg">
        <h3>ER 关系图</h3>
        <div style={{
          background: "linear-gradient(145deg, #0c1222 0%, #162032 50%, #0c1222 100%)",
          borderRadius: 16,
          padding: "32px 24px",
          overflowX: "auto",
          border: "1px solid rgba(59,130,246,0.15)",
        }}>
          <svg viewBox="0 0 820 460" style={{ width: "100%", maxWidth: 820, display: "block", margin: "0 auto" }}>
            <defs>
              <marker id="fk-arrow" viewBox="0 0 10 6" refX="10" refY="3" markerWidth="8" markerHeight="6" orient="auto">
                <path d="M0,0 L10,3 L0,6" fill="none" stroke="#60a5fa" strokeWidth="1.2" />
              </marker>
              <marker id="aux-arrow" viewBox="0 0 10 6" refX="10" refY="3" markerWidth="7" markerHeight="5" orient="auto">
                <path d="M0,0 L10,3 L0,6" fill="none" stroke="#f59e0b" strokeWidth="1" />
              </marker>
              <filter id="glow">
                <feGaussianBlur stdDeviation="3" result="blur" />
                <feMerge><feMergeNode in="blur" /><feMergeNode in="SourceGraphic" /></feMerge>
              </filter>
              <linearGradient id="grad-gold" x1="0" y1="0" x2="1" y2="1">
                <stop offset="0%" stopColor="#92400e" />
                <stop offset="100%" stopColor="#78350f" />
              </linearGradient>
              <linearGradient id="grad-blue" x1="0" y1="0" x2="1" y2="1">
                <stop offset="0%" stopColor="#1e3a5f" />
                <stop offset="100%" stopColor="#172554" />
              </linearGradient>
              <linearGradient id="grad-dim" x1="0" y1="0" x2="1" y2="1">
                <stop offset="0%" stopColor="#1a2332" />
                <stop offset="100%" stopColor="#151d2b" />
              </linearGradient>
            </defs>

            {}

            {}
            <path d="M 200,215 L 200,125" fill="none" stroke="#60a5fa" strokeWidth="1.8" markerEnd="url(#fk-arrow)" />
            <rect x="170" y="158" width="62" height="16" rx="3" fill="#0c1222" />
            <text x="201" y="170" textAnchor="middle" fill="#93c5fd" fontSize="9" fontFamily="monospace">studentid</text>

            {}
            <path d="M 310,215 L 410,125" fill="none" stroke="#60a5fa" strokeWidth="1.8" markerEnd="url(#fk-arrow)" />
            <rect x="335" y="155" width="52" height="16" rx="3" fill="#0c1222" />
            <text x="361" y="167" textAnchor="middle" fill="#93c5fd" fontSize="9" fontFamily="monospace">classno</text>

            {}
            <path d="M 530,85 L 588,85" fill="none" stroke="#34d399" strokeWidth="1.8" markerEnd="url(#fk-arrow)" />
            <rect x="537" y="72" width="50" height="14" rx="3" fill="#0c1222" />
            <text x="562" y="83" textAnchor="middle" fill="#6ee7b7" fontSize="8" fontFamily="monospace">CourseID⚡</text>

            {}
            <path d="M 460,125 L 460,345" fill="none" stroke="#34d399" strokeWidth="1.8" markerEnd="url(#fk-arrow)" />
            <rect x="428" y="220" width="66" height="14" rx="3" fill="#0c1222" />
            <text x="461" y="231" textAnchor="middle" fill="#6ee7b7" fontSize="8" fontFamily="monospace">TeacherID</text>

            {}
            <path d="M 100,95 L 100,355 L 156,355" fill="none" stroke="#f59e0b" strokeWidth="1.2" strokeDasharray="5,3" markerEnd="url(#aux-arrow)" />
            <rect x="70" y="215" width="42" height="14" rx="3" fill="#0c1222" />
            <text x="91" y="226" textAnchor="middle" fill="#fcd34d" fontSize="8" fontFamily="monospace">DeptID</text>

            {}
            <path d="M 140,125 L 140,410 L 156,410" fill="none" stroke="#f59e0b" strokeWidth="1.2" strokeDasharray="5,3" markerEnd="url(#aux-arrow)" />
            <rect x="110" y="280" width="38" height="14" rx="3" fill="#0c1222" />
            <text x="129" y="291" textAnchor="middle" fill="#fcd34d" fontSize="8" fontFamily="monospace">CityID</text>

            {}
            <path d="M 760,85 L 760,355 L 730,355" fill="none" stroke="#f59e0b" strokeWidth="1.2" strokeDasharray="5,3" markerEnd="url(#aux-arrow)" />
            <rect x="735" y="215" width="46" height="14" rx="3" fill="#0c1222" />
            <text x="758" y="226" textAnchor="middle" fill="#fcd34d" fontSize="8" fontFamily="monospace">courseid</text>

            {}

            {}
            <g>
              <rect x="100" y="55" width="200" height="70" rx="10" fill="url(#grad-blue)" stroke="#3b82f6" strokeWidth="1.5" />
              <rect x="100" y="55" width="200" height="24" rx="10" fill="#2563eb" opacity="0.3" />
              <text x="200" y="72" textAnchor="middle" fill="#93c5fd" fontSize="12" fontWeight="bold" fontFamily="monospace">students</text>
              <text x="200" y="92" textAnchor="middle" fill="#94a3b8" fontSize="9" fontFamily="monospace">🔑 StudentID · Name</text>
              <text x="200" y="108" textAnchor="middle" fill="#64748b" fontSize="8.5" fontFamily="monospace">DeptID · CityID · Birth</text>
            </g>

            {}
            <g>
              <rect x="350" y="55" width="180" height="70" rx="10" fill="url(#grad-blue)" stroke="#3b82f6" strokeWidth="1.5" />
              <rect x="350" y="55" width="180" height="24" rx="10" fill="#2563eb" opacity="0.3" />
              <text x="440" y="72" textAnchor="middle" fill="#93c5fd" fontSize="12" fontWeight="bold" fontFamily="monospace">classes</text>
              <text x="440" y="92" textAnchor="middle" fill="#94a3b8" fontSize="9" fontFamily="monospace">🔑 Classno · TeacherID</text>
              <text x="440" y="108" textAnchor="middle" fill="#a78bfa" fontSize="8.5" fontFamily="monospace">⚡ Period · ⚡ CourseID</text>
            </g>

            {}
            <g>
              <rect x="590" y="55" width="170" height="70" rx="10" fill="url(#grad-blue)" stroke="#3b82f6" strokeWidth="1.5" />
              <rect x="590" y="55" width="170" height="24" rx="10" fill="#2563eb" opacity="0.3" />
              <text x="675" y="72" textAnchor="middle" fill="#93c5fd" fontSize="12" fontWeight="bold" fontFamily="monospace">courses</text>
              <text x="675" y="92" textAnchor="middle" fill="#94a3b8" fontSize="9" fontFamily="monospace">🔑 CourseID · Title</text>
              <text x="675" y="108" textAnchor="middle" fill="#64748b" fontSize="8.5" fontFamily="monospace">Credit · Category</text>
            </g>

            {}
            <g filter="url(#glow)">
              <rect x="170" y="215" width="220" height="75" rx="12" fill="url(#grad-gold)" stroke="#f59e0b" strokeWidth="2" />
              <rect x="170" y="215" width="220" height="26" rx="12" fill="#f59e0b" opacity="0.2" />
              <text x="280" y="234" textAnchor="middle" fill="#fbbf24" fontSize="13" fontWeight="bold" fontFamily="monospace">⭐ grades</text>
              <text x="280" y="256" textAnchor="middle" fill="#fde68a" fontSize="9.5" fontFamily="monospace">studentid · classno · score</text>
              <text x="280" y="275" textAnchor="middle" fill="#d4a574" fontSize="8.5" fontFamily="monospace">核心关联表（连接学生与课程）</text>
            </g>

            {}
            <g>
              <rect x="370" y="335" width="180" height="60" rx="10" fill="url(#grad-blue)" stroke="#3b82f6" strokeWidth="1.5" />
              <rect x="370" y="335" width="180" height="22" rx="10" fill="#2563eb" opacity="0.3" />
              <text x="460" y="350" textAnchor="middle" fill="#93c5fd" fontSize="11" fontWeight="bold" fontFamily="monospace">teachers</text>
              <text x="460" y="370" textAnchor="middle" fill="#94a3b8" fontSize="9" fontFamily="monospace">🔑 TeacherID · Name</text>
              <text x="460" y="385" textAnchor="middle" fill="#64748b" fontSize="8.5" fontFamily="monospace">Title · DeptID</text>
            </g>

            {}
            <g>
              <rect x="155" y="335" width="120" height="50" rx="8" fill="url(#grad-dim)" stroke="#475569" strokeWidth="1" />
              <text x="215" y="356" textAnchor="middle" fill="#94a3b8" fontSize="10" fontFamily="monospace">departments</text>
              <text x="215" y="374" textAnchor="middle" fill="#64748b" fontSize="8" fontFamily="monospace">🔑 DeptID · Name</text>
            </g>

            {}
            <g>
              <rect x="155" y="395" width="120" height="45" rx="8" fill="url(#grad-dim)" stroke="#475569" strokeWidth="1" />
              <text x="215" y="414" textAnchor="middle" fill="#94a3b8" fontSize="10" fontFamily="monospace">areas</text>
              <text x="215" y="430" textAnchor="middle" fill="#64748b" fontSize="8" fontFamily="monospace">🔑 AreaID · Level</text>
            </g>

            {}
            <g>
              <rect x="600" y="335" width="130" height="50" rx="8" fill="url(#grad-dim)" stroke="#475569" strokeWidth="1" />
              <text x="665" y="356" textAnchor="middle" fill="#94a3b8" fontSize="10" fontFamily="monospace">precourses</text>
              <text x="665" y="374" textAnchor="middle" fill="#64748b" fontSize="8" fontFamily="monospace">🔑 courseid · pre</text>
            </g>

            {}
            <g transform="translate(20, 12)">
              <rect x="0" y="0" width="290" height="30" rx="6" fill="rgba(15,23,42,0.8)" stroke="#334155" strokeWidth="0.5" />
              <line x1="12" y1="15" x2="40" y2="15" stroke="#60a5fa" strokeWidth="2" markerEnd="url(#fk-arrow)" />
              <text x="46" y="19" fill="#94a3b8" fontSize="8.5">FK/JOIN</text>
              <line x1="90" y1="15" x2="118" y2="15" stroke="#f59e0b" strokeWidth="1.2" strokeDasharray="5,3" />
              <text x="124" y="19" fill="#94a3b8" fontSize="8.5">辅助关联</text>
              <line x1="170" y1="15" x2="198" y2="15" stroke="#34d399" strokeWidth="1.8" />
              <text x="204" y="19" fill="#94a3b8" fontSize="8.5">GENERATED⚡</text>
            </g>
          </svg>
        </div>
      </div>

      {}
      <div className="grid four mb-lg">
        <div className="stat-card" style={{ "--stat-color": "#2563eb" } as any}>
          <div className="stat-label">数据表</div>
          <div className="stat-value">{tables.length}</div>
        </div>
        <div className="stat-card" style={{ "--stat-color": "#0891b2" } as any}>
          <div className="stat-label">表间关系</div>
          <div className="stat-value">{rels.length}</div>
        </div>
        <div className="stat-card" style={{ "--stat-color": "#16a34a" } as any}>
          <div className="stat-label">查询模式</div>
          <div className="stat-value">{patterns.length}</div>
        </div>
        <div className="stat-card" style={{ "--stat-color": "#dc2626" } as any}>
          <div className="stat-label">注意事项</div>
          <div className="stat-value">{gotchas.length}</div>
        </div>
      </div>

      {}
      <div className="card mb-lg">
        <h3>数据表详情</h3>
        <p className="text-xs text-muted mb-md">点击展开查看每张表的字段语义、业务规则和数据量</p>
        {tables.map(([name, info]: any) => (
          <details key={name} style={{ marginBottom: 6 }}>
            <summary style={{ padding: "8px 0" }}>
              <span className="font-mono" style={{ fontWeight: 600 }}>{name}</span>
              {info?.chinese_name && <span className="badge badge-info" style={{ marginLeft: 8 }}>{info.chinese_name}</span>}
              {info?.row_count && <span className="text-xs text-muted" style={{ marginLeft: 8 }}>{info.row_count} 行</span>}
              {info?.description && <span className="text-xs" style={{ marginLeft: 8, color: "var(--text-secondary)" }}>{info.description}</span>}
            </summary>
            <div style={{ padding: "0 12px 12px" }}>
              {}
              {info?.key_columns && (
                <div className="table-wrapper" style={{ marginBottom: 12 }}>
                  <table>
                    <thead><tr><th>列名</th><th>说明</th></tr></thead>
                    <tbody>
                      {Object.entries(info.key_columns).map(([col, desc]: any) => (
                        <tr key={col}>
                          <td className="font-mono" style={{ fontWeight: 500 }}>{col}</td>
                          <td className="text-sm">{desc}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              {}
              {info?.business_rules?.length > 0 && (
                <div>
                  <div className="text-xs font-bold text-muted" style={{ marginBottom: 4 }}>业务规则：</div>
                  {info.business_rules.map((rule: string, i: number) => (
                    <div key={i} className="text-sm" style={{ padding: "3px 0 3px 12px", borderLeft: "2px solid var(--brand-primary)" }}>
                      {rule}
                    </div>
                  ))}
                </div>
              )}
            </div>
          </details>
        ))}
      </div>

      <div className="grid two mb-lg">
        {}
        <div className="card">
          <h3>表间关联关系</h3>
          <p className="text-xs text-muted mb-sm">外键和虚拟列关联</p>
          <div style={{ maxHeight: 400, overflowY: "auto" }}>
            {rels.map((r: any, i: number) => (
              <div key={i} style={{
                padding: "8px 12px", marginBottom: 4, borderRadius: 6,
                background: "var(--bg-secondary)", border: "1px solid var(--border-color)",
                display: "flex", justifyContent: "space-between", alignItems: "center",
              }}>
                <div>
                  <span className="font-mono text-sm" style={{ fontWeight: 600 }}>{r.from_table}</span>
                  <span className="text-xs text-muted">.{r.from_column}</span>
                  <span style={{ margin: "0 6px", color: "var(--brand-primary)" }}>→</span>
                  <span className="font-mono text-sm" style={{ fontWeight: 600 }}>{r.to_table}</span>
                  <span className="text-xs text-muted">.{r.to_column}</span>
                </div>
                <span className="text-xs text-muted">{r.type}</span>
              </div>
            ))}
          </div>
        </div>

        {}
        <div className="card">
          <h3>常用查询模式</h3>
          <p className="text-xs text-muted mb-sm">试题中常见的SQL查询路径和技巧</p>
          <div style={{ maxHeight: 400, overflowY: "auto" }}>
            {patterns.map(([key, p]: any) => (
              <details key={key} style={{ marginBottom: 6 }}>
                <summary style={{ padding: "6px 0" }}>
                  <span style={{ fontWeight: 600 }}>{p.description}</span>
                </summary>
                <div style={{ padding: "8px 12px" }}>
                  {p.path && <div className="font-mono text-xs" style={{ padding: "6px 10px", background: "#0f172a", color: "#e2e8f0", borderRadius: 6, marginBottom: 6 }}>{p.path}</div>}
                  {p.sql_pattern && <div className="font-mono text-xs" style={{ padding: "6px 10px", background: "#0f172a", color: "#4ade80", borderRadius: 6, marginBottom: 6, whiteSpace: "pre-wrap" }}>{p.sql_pattern}</div>}
                  {p.method && <div className="text-sm" style={{ color: "var(--brand-primary)" }}>{p.method}</div>}
                  {p.methods?.map((m: string, i: number) => (
                    <div key={i} className="text-sm font-mono" style={{ padding: "2px 0" }}>{m}</div>
                  ))}
                </div>
              </details>
            ))}
          </div>
        </div>
      </div>

      {}
      {gotchas.length > 0 && (
        <div className="card mb-lg" style={{ borderLeft: "4px solid #dc2626" }}>
          <h3 style={{ color: "#dc2626" }}>⚠️ 关键注意事项</h3>
          <p className="text-xs text-muted mb-sm">改卷时需特别注意的数据库陷阱</p>
          {gotchas.map((g: string, i: number) => (
            <div key={i} className="text-sm" style={{ padding: "4px 0 4px 16px", borderBottom: "1px solid var(--border-color)" }}>
              <span style={{ color: "#dc2626", fontWeight: 600, marginRight: 8 }}>{i + 1}.</span>
              {g}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
