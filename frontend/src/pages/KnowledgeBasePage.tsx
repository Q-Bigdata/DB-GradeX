import { useEffect, useState, useCallback } from "react";
import { api } from "../services/api";


interface ChunkItem {
  chunk_id: string;
  text: string;
  full_text?: string;
  chapter: number;
  chapter_title: string;
  page_start: number;
  page_end: number;
  section: string;
  tags: string[];
}

interface ChapterStat {
  chapter: number;
  title: string;
  chunk_count: number;
}

interface SearchResult {
  chunk_id: string;
  text: string;
  metadata: Record<string, any>;
  distance: number;
  relevance_score: number;
}


const relevanceColor = (score: number) =>
  score >= 0.7 ? "var(--status-ok)" : score >= 0.4 ? "var(--status-warn)" : "var(--text-muted)";

const relevanceBg = (score: number) =>
  score >= 0.7 ? "var(--status-ok-bg)" : score >= 0.4 ? "var(--status-warn-bg)" : "#f8fafc";


export function KnowledgeBasePage() {
  const [stats, setStats] = useState<any>(null);
  const [buildStatus, setBuildStatus] = useState<any>(null);
  const [chunks, setChunks] = useState<ChunkItem[]>([]);
  const [searchResults, setSearchResults] = useState<SearchResult[]>([]);
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedChapter, setSelectedChapter] = useState<number | null>(null);
  const [expandedChunk, setExpandedChunk] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [building, setBuilding] = useState(false);
  const [searching, setSearching] = useState(false);
  const [error, setError] = useState("");

  const loadData = useCallback(async () => {
    try {
      const [statsRes, statusRes] = await Promise.all([
        api.get("/knowledge/stats"),
        api.get("/knowledge/status"),
      ]);
      setStats(statsRes.data);
      setBuildStatus(statusRes.data);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { loadData(); }, [loadData]);

  
  useEffect(() => {
    if (!building) return;
    const interval = setInterval(async () => {
      try {
        const res = await api.get("/knowledge/status");
        setBuildStatus(res.data);
        if (res.data.status === "done" || res.data.status === "error") {
          setBuilding(false);
          loadData();
        }
      } catch {}
    }, 2000);
    return () => clearInterval(interval);
  }, [building, loadData]);

  const handleBuild = async (force = false) => {
    setBuilding(true);
    try {
      await api.post(`/knowledge/build?force=${force}`);
    } catch (e: any) {
      setError(e.message);
      setBuilding(false);
    }
  };

  const handleSearch = async () => {
    if (!searchQuery.trim()) return;
    setSearching(true);
    try {
      const res = await api.post("/knowledge/search", {
        query: searchQuery,
        top_k: 6,
        chapter: selectedChapter,
      });
      setSearchResults(res.data.results || []);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setSearching(false);
    }
  };

  const loadChunks = async (chapter?: number) => {
    try {
      const url = chapter != null ? `/knowledge/chunks?chapter=${chapter}` : "/knowledge/chunks";
      const res = await api.get(url);
      setChunks(res.data.chunks || []);
    } catch {}
  };

  useEffect(() => {
    if (stats?.built) {
      loadChunks(selectedChapter ?? undefined);
    }
  }, [stats?.built, selectedChapter]);

  if (loading) return (
    <div className="page">
      <div className="loading-state"><div className="spinner" /><span>加载知识库信息...</span></div>
    </div>
  );

  const chapters: ChapterStat[] = stats?.chapters || [];
  const isBuilt = stats?.built;
  const maxChunkCount = Math.max(...chapters.map((c) => c.chunk_count), 1);

  return (
    <div className="page fade-in">
      <h2>知识库管理</h2>

      {error && (
        <div className="card mb-md" style={{ borderLeft: "4px solid var(--status-error)" }}>
          <p className="text-error" style={{ margin: 0, fontSize: "0.85rem" }}>⚠ {error}</p>
          <button className="btn-ghost btn-sm mt-sm" onClick={() => setError("")}>关闭</button>
        </div>
      )}

      {}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(200px, 1fr))", gap: 20 }} className="mb-lg">
        <div className="stat-card" style={{ "--stat-color": "var(--brand-blue)" } as any}>
          <div className="stat-label">构建状态</div>
          <div className="stat-value" style={{ fontSize: "1.2rem" }}>
            {buildStatus?.status === "done" ? (
              <span className="text-ok">● 已就绪</span>
            ) : buildStatus?.status === "building" ? (
              <span style={{ color: "var(--status-warn)" }}>◐ 构建中</span>
            ) : (
              <span className="text-muted">○ 未构建</span>
            )}
          </div>
          {buildStatus?.built_at && (
            <div className="stat-sub">{new Date(buildStatus.built_at).toLocaleString("zh-CN")}</div>
          )}
        </div>
        <div className="stat-card" style={{ "--stat-color": "var(--brand-indigo)" } as any}>
          <div className="stat-label">知识块总数</div>
          <div className="stat-value">{stats?.total_chunks ?? 0}</div>
          <div className="stat-sub">PDF {buildStatus?.page_count ?? 473} 页</div>
        </div>
        <div className="stat-card" style={{ "--stat-color": "var(--brand-violet)" } as any}>
          <div className="stat-label">覆盖章节</div>
          <div className="stat-value">{chapters.length}</div>
          <div className="stat-sub">教材章节</div>
        </div>
        <div className="stat-card" style={{ "--stat-color": "#059669" } as any}>
          <div className="stat-label">知识标签</div>
          <div className="stat-value">{stats?.top_tags?.length ?? 0}</div>
          <div className="stat-sub">自动提取</div>
        </div>
      </div>

      {}
      {building && buildStatus?.progress != null && (
        <div className="card mb-lg" style={{ borderLeft: "4px solid var(--status-warn)" }}>
          <div className="row space-between mb-sm">
            <span style={{ fontWeight: 600, fontSize: "0.9rem" }}>
              ◐ 正在构建知识库...
            </span>
            <span className="badge badge-warn badge-lg">
              {buildStatus.progress}%
            </span>
          </div>
          <div style={{
            height: 8, borderRadius: 4,
            background: "#f1f5f9", overflow: "hidden",
          }}>
            <div style={{
              height: "100%",
              width: `${buildStatus.progress}%`,
              background: "linear-gradient(90deg, var(--brand-blue), var(--brand-violet))",
              borderRadius: 4,
              transition: "width 0.8s cubic-bezier(0.16,1,0.3,1)",
            }} />
          </div>
          <p className="text-muted text-xs mt-sm">
            {buildStatus.message || "提取PDF → 分块 → 向量化..."}
          </p>
        </div>
      )}

      {}
      {!isBuilt && !building && (
        <div className="card mb-lg" style={{ textAlign: "center", padding: 48 }}>
          <div style={{ fontSize: 48, marginBottom: 12 }}>📚</div>
          <h3 style={{ marginBottom: 8 }}>知识库尚未构建</h3>
          <p className="text-muted" style={{ marginBottom: 20, maxWidth: 420, margin: "0 auto 20px" }}>
            从教材 PDF 自动提取知识，构建语义向量索引。构建后可用于辅助评分时的知识注入。
          </p>
          {!stats?.pdf_exists ? (
            <div className="badge badge-error badge-lg">
              ⚠ 缺少讲义PDF文件
            </div>
          ) : (
            <button className="btn-lg" onClick={() => handleBuild(false)}>
              🔨 开始构建知识库
            </button>
          )}
        </div>
      )}

      {}
      {isBuilt && (
        <>
          {}
          <div className="row space-between mb-lg">
            <p className="text-muted text-sm" style={{ margin: 0 }}>
              教材已完成向量化构建，支持语义检索和知识注入评分
            </p>
            <button className="btn-outline btn-sm" onClick={() => handleBuild(true)} disabled={building}>
              {building ? "重建中..." : "🔄 重新构建"}
            </button>
          </div>

          {}
          <div className="card mb-lg" style={{
            background: "linear-gradient(135deg, #eff6ff 0%, #f5f3ff 100%)",
            border: "1px solid #dbeafe",
          }}>
            <h3 style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <span style={{ fontSize: 18 }}>🔍</span> 语义搜索
            </h3>
            <p className="text-muted text-sm" style={{ marginBottom: 14, marginTop: -6 }}>
              输入自然语言查询，检索最相关的教材知识片段
            </p>
            <div className="row gap-md" style={{ flexWrap: "wrap" }}>
              <input
                type="text"
                placeholder="例: 多表连接查询 JOIN 路径"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && handleSearch()}
                style={{ flex: 1, minWidth: 240 }}
              />
              <select
                value={selectedChapter ?? ""}
                onChange={(e) => setSelectedChapter(e.target.value ? parseInt(e.target.value) : null)}
                style={{ width: 160 }}
              >
                <option value="">全部章节</option>
                {chapters.map((ch) => (
                  <option key={ch.chapter} value={ch.chapter}>第{ch.chapter}章 {ch.title}</option>
                ))}
              </select>
              <button onClick={handleSearch} disabled={searching || !searchQuery.trim()}>
                {searching ? "搜索中..." : "搜索"}
              </button>
            </div>

            {}
            {searchResults.length > 0 && (
              <div className="mt-lg">
                <div className="row space-between mb-sm">
                  <h4 style={{ margin: 0, fontSize: "0.9rem" }}>
                    检索结果 <span className="badge badge-info">{searchResults.length}</span>
                  </h4>
                  <button className="btn-ghost btn-sm" onClick={() => setSearchResults([])}>清空</button>
                </div>
                <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                  {searchResults.map((result, idx) => (
                    <div key={result.chunk_id} className="card" style={{
                      padding: "14px 18px",
                      borderLeft: `4px solid ${relevanceColor(result.relevance_score)}`,
                      background: relevanceBg(result.relevance_score),
                    }}>
                      <div className="row space-between mb-sm">
                        <div className="row gap-sm" style={{ alignItems: "center" }}>
                          <span style={{
                            display: "inline-flex", alignItems: "center", justifyContent: "center",
                            width: 26, height: 26, borderRadius: "50%", fontSize: "0.72rem", fontWeight: 700,
                            background: "var(--brand-blue)", color: "#fff",
                          }}>{idx + 1}</span>
                          <span style={{ fontWeight: 600, fontSize: "0.88rem" }}>
                            第{result.metadata.chapter}章 · {result.metadata.chapter_title}
                          </span>
                          {result.metadata.section && (
                            <span className="text-muted text-xs">/ {result.metadata.section}</span>
                          )}
                        </div>
                        <span className="badge badge-lg" style={{
                          background: relevanceBg(result.relevance_score),
                          color: relevanceColor(result.relevance_score),
                          border: `1px solid ${relevanceColor(result.relevance_score)}20`,
                          fontWeight: 700,
                        }}>
                          {(result.relevance_score * 100).toFixed(0)}%
                        </span>
                      </div>
                      <p className="text-sm" style={{ margin: 0, lineHeight: 1.7, color: "var(--text-secondary)", wordBreak: "break-word", overflowWrap: "anywhere" }}>
                        {result.text.length > 280 ? result.text.slice(0, 280) + "..." : result.text}
                      </p>
                      {result.metadata.tags && (
                        <div className="row gap-sm mt-sm" style={{ flexWrap: "wrap" }}>
                          {String(result.metadata.tags).split(",").filter(Boolean).map((tag) => (
                            <span key={tag} className="badge badge-info">{tag.trim()}</span>
                          ))}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>

          {}
          <div className="card mb-lg">
            <h3 style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <span style={{ fontSize: 18 }}>📖</span> 章节分布
            </h3>
            <div style={{ marginTop: 4 }}>
              {chapters.map((ch) => {
                const pct = Math.round((ch.chunk_count / maxChunkCount) * 100);
                const isActive = selectedChapter === ch.chapter;
                return (
                  <div
                    key={ch.chapter}
                    onClick={() => setSelectedChapter(isActive ? null : ch.chapter)}
                    style={{
                      display: "flex", alignItems: "center", gap: 14,
                      padding: "10px 14px", marginBottom: 4, borderRadius: 8,
                      cursor: "pointer",
                      background: isActive ? "var(--status-info-bg)" : "transparent",
                      border: isActive ? "1px solid #bfdbfe" : "1px solid transparent",
                      transition: "all 0.15s ease",
                    }}
                  >
                    <span style={{
                      width: 32, flexShrink: 0, fontWeight: 700,
                      fontSize: "0.82rem", color: isActive ? "var(--brand-blue)" : "var(--text-muted)",
                    }}>
                      {ch.chapter}
                    </span>
                    <span style={{
                      width: 140, flexShrink: 0, fontSize: "0.82rem",
                      fontWeight: isActive ? 600 : 500,
                      color: isActive ? "var(--text-heading)" : "var(--text-secondary)",
                      overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap",
                    }}>
                      {ch.title}
                    </span>
                    <div style={{
                      flex: 1, height: 22, background: "#f1f5f9",
                      borderRadius: 11, overflow: "hidden",
                    }}>
                      <div style={{
                        height: "100%", width: `${pct}%`,
                        borderRadius: 11, minWidth: 20,
                        background: isActive
                          ? "linear-gradient(90deg, var(--brand-blue), var(--brand-indigo))"
                          : "linear-gradient(90deg, #93c5fd, #a5b4fc)",
                        display: "flex", alignItems: "center", justifyContent: "flex-end",
                        paddingRight: 8,
                        transition: "width 0.6s cubic-bezier(0.16,1,0.3,1)",
                      }}>
                        <span style={{ fontSize: "0.68rem", fontWeight: 700, color: "#fff" }}>
                          {ch.chunk_count}
                        </span>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {}
          {chunks.length > 0 && (
            <div className="card mb-lg">
              <div className="row space-between mb-md">
                <h3 style={{ margin: 0, display: "flex", alignItems: "center", gap: 8 }}>
                  <span style={{ fontSize: 18 }}>📄</span> 知识块浏览
                  {selectedChapter != null && (
                    <span className="badge badge-info badge-lg">第{selectedChapter}章</span>
                  )}
                  <span className="text-muted text-xs" style={{ fontWeight: 400 }}>
                    ({chunks.length} 条)
                  </span>
                </h3>
                {selectedChapter != null && (
                  <button className="btn-ghost btn-sm" onClick={() => setSelectedChapter(null)}>
                    查看全部
                  </button>
                )}
              </div>

              <div style={{
                maxHeight: 520, overflowY: "auto",
                display: "flex", flexDirection: "column", gap: 6,
              }}>
                {chunks.map((chunk) => {
                  const isOpen = expandedChunk === chunk.chunk_id;
                  return (
                    <div
                      key={chunk.chunk_id}
                      onClick={() => setExpandedChunk(isOpen ? null : chunk.chunk_id)}
                      style={{
                        padding: "12px 16px", borderRadius: 8,
                        background: isOpen ? "#fafbff" : "#fafbfc",
                        border: `1px solid ${isOpen ? "#bfdbfe" : "var(--border-subtle)"}`,
                        cursor: "pointer",
                        transition: "all 0.15s ease",
                      }}
                    >
                      {}
                      <div className="row space-between">
                        <div className="row gap-sm" style={{ alignItems: "center" }}>
                          <span style={{
                            fontSize: "0.68rem", fontWeight: 600, fontFamily: "'JetBrains Mono', monospace",
                            color: isOpen ? "var(--brand-blue)" : "var(--text-muted)",
                            padding: "1px 6px", borderRadius: 4,
                            background: isOpen ? "var(--status-info-bg)" : "#f1f5f9",
                          }}>
                            {chunk.chunk_id}
                          </span>
                          {chunk.section && (
                            <span className="text-xs text-muted">{chunk.section}</span>
                          )}
                        </div>
                        <span className="text-xs text-muted">
                          p.{chunk.page_start}–{chunk.page_end}
                        </span>
                      </div>

                      {}
                      <p style={{
                        margin: "6px 0 0", fontSize: "0.82rem", lineHeight: 1.65,
                        color: "var(--text-secondary)",
                        whiteSpace: isOpen ? "pre-wrap" : "nowrap",
                        overflow: isOpen ? "visible" : "hidden",
                        textOverflow: "ellipsis",
                        maxHeight: isOpen ? "none" : "1.65em",
                        wordBreak: "break-word",
                        overflowWrap: "anywhere",
                      }}>
                        {isOpen ? (chunk.full_text || chunk.text) : chunk.text}
                      </p>

                      {}
                      {chunk.tags.length > 0 && isOpen && (
                        <div className="row gap-sm mt-sm" style={{ flexWrap: "wrap" }}>
                          {chunk.tags.map((tag) => (
                            <span key={tag} className="badge" style={{
                              background: "#f5f3ff", color: "#7c3aed",
                              border: "1px solid #ede9fe",
                            }}>{tag}</span>
                          ))}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {}
          {stats?.top_tags?.length > 0 && (
            <div className="card">
              <h3 style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <span style={{ fontSize: 18 }}>🏷</span> 知识点标签
              </h3>
              <div className="row gap-sm" style={{ flexWrap: "wrap", marginTop: 4 }}>
                {stats.top_tags.map((t: any, i: number) => {
                  const maxCount = stats.top_tags[0]?.count ?? 1;
                  const intensity = Math.max(0.3, t.count / maxCount);
                  return (
                    <span key={t.tag} style={{
                      padding: "5px 14px", borderRadius: 20,
                      fontSize: `${0.72 + intensity * 0.16}rem`,
                      fontWeight: intensity > 0.6 ? 600 : 500,
                      background: `rgba(99,102,241,${0.04 + intensity * 0.08})`,
                      border: `1px solid rgba(99,102,241,${0.08 + intensity * 0.12})`,
                      color: intensity > 0.6 ? "var(--brand-indigo)" : "var(--text-secondary)",
                      transition: "all 0.2s ease",
                      cursor: "default",
                    }}>
                      {t.tag}
                      <strong style={{
                        marginLeft: 4, fontSize: "0.72rem",
                        color: "var(--brand-blue)",
                        fontWeight: 700,
                      }}>
                        {t.count}
                      </strong>
                    </span>
                  );
                })}
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}
