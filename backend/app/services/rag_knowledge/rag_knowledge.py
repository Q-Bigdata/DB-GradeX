"""RAG knowledge base service: PDF → chunk → embed → ChromaDB → retrieve.

This module replaces the old hardcoded lecture_knowledge.json approach
with a semantic retrieval pipeline backed by vector embeddings.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger("rag_knowledge")

                                                                    
       
                                                                    

def _project_root() -> Path:
    return Path(__file__).resolve().parents[4]


def _pdf_path() -> Path:
    return _project_root() / "data" / "2025《数据库高级实例教程》-最终版v1.pdf"


def _chroma_persist_dir() -> Path:
    path = _project_root() / "artifacts" / "rag_knowledge" / "chroma_db"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _build_status_path() -> Path:
    return _project_root() / "artifacts" / "rag_knowledge" / "build_status.json"


def _chunks_cache_path() -> Path:
    return _project_root() / "artifacts" / "rag_knowledge" / "chunks_cache.json"


_COLLECTION_NAME = "lecture_knowledge"

                                                                    
                       
                                                                    

_build_lock = threading.Lock()
_build_status: dict[str, Any] = {
    "status": "idle",                               
    "progress": 0,
    "total_chunks": 0,
    "message": "",
    "built_at": None,
    "error": None,
}


def get_build_status() -> dict[str, Any]:
    """Return current build status."""
    status_path = _build_status_path()
    if _build_status["status"] == "idle" and status_path.exists():
        try:
            saved = json.loads(status_path.read_text(encoding="utf-8"))
            _build_status.update(saved)
        except Exception:
            pass
    return dict(_build_status)


def _save_build_status() -> None:
    path = _build_status_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(_build_status, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


                                                                    
              
                                                                    

@dataclass
class Chunk:
    chunk_id: str
    text: str
    chapter: int
    chapter_title: str
    page_start: int
    page_end: int
    section: str = ""
    tags: list[str] = field(default_factory=list)


def _extract_pdf_text(pdf_path: Path) -> list[tuple[int, str]]:
    """Extract text from PDF, returning list of (page_number, text)."""
    import pdfplumber

    pages: list[tuple[int, str]] = []
    with pdfplumber.open(str(pdf_path)) as pdf:
        for i, page in enumerate(pdf.pages):
            text = page.extract_text() or ""
            if text.strip():
                pages.append((i + 1, text))
    return pages


def _detect_chapter(line: str) -> tuple[int, str] | None:
    """Detect chapter heading like '第1章 ...' or '第一章 ...'."""
    m = re.match(r"第(\d+)章\s+(.+?)(?:\s*[·\.…]+\s*\d+\s*)?$", line.strip())
    if m:
        return int(m.group(1)), m.group(2).strip()

                      
    cn_nums = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
               "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
               "十一": 11, "十二": 12, "十三": 13, "十四": 14}
    m = re.match(r"第([一二三四五六七八九十]+)章\s+(.+?)(?:\s*[·\.…]+\s*\d+\s*)?$", line.strip())
    if m and m.group(1) in cn_nums:
        return cn_nums[m.group(1)], m.group(2).strip()
    return None


def _detect_section(line: str) -> str | None:
    """Detect section heading like '3.5 JOIN连接查询'."""
    m = re.match(r"(\d+\.\d+(?:\.\d+)?)\s+(.+?)$", line.strip())
    if m:
        return f"{m.group(1)} {m.group(2).strip()}"
    return None


def _infer_tags(text: str) -> list[str]:
    """Infer topic tags from chunk text."""
    tags: list[str] = []
    text_lower = text.lower()
    tag_patterns = {
        "SELECT查询": ["select", "查询", "检索"],
        "JOIN连接": ["join", "连接", "内连接", "外连接", "自连接"],
        "聚合分组": ["group by", "having", "count", "sum", "avg", "聚合", "分组"],
        "子查询": ["子查询", "subquery", "exists", "not in"],
        "CTE": ["with ", "cte", "公用表", "递归"],
        "存储过程": ["procedure", "存储过程", "call"],
        "自定义函数": ["function", "自定义函数", "存储函数", "returns"],
        "游标": ["cursor", "游标", "fetch"],
        "触发器": ["trigger", "触发器"],
        "视图": ["view", "视图"],
        "索引": ["index", "索引"],
        "事务": ["transaction", "事务", "commit", "rollback"],
        "JSON": ["json", "json_extract"],
        "层次模型": ["层次", "recursive", "递归"],
        "数据完整性": ["完整性", "约束", "constraint", "foreign key"],
        "规范化": ["范式", "1nf", "2nf", "3nf", "bcnf", "规范化"],
        "ER模型": ["e-r", "er图", "概念模型", "实体"],
        "数据类型": ["数据类型", "char", "varchar", "int", "decimal"],
        "DML操作": ["insert", "update", "delete", "插入", "修改", "删除"],
        "DDL操作": ["create table", "alter table", "drop", "建表"],
    }
    for tag, keywords in tag_patterns.items():
        if any(kw in text_lower for kw in keywords):
            tags.append(tag)
    return tags[:5]                             


def _chunk_pages(
    pages: list[tuple[int, str]],
    chunk_size: int = 600,
    overlap: int = 100,
) -> list[Chunk]:
    """Split page texts into overlapping chunks with metadata."""
    chunks: list[Chunk] = []
    current_chapter = 0
    current_chapter_title = "前言"
    current_section = ""
    chunk_counter = 0

                                                        
    full_text = ""
    page_positions: list[tuple[int, int, int]] = []                          

    for page_num, text in pages:
        start = len(full_text)
        full_text += text + "\n"
        page_positions.append((start, len(full_text), page_num))

                           
    paragraphs = re.split(r"\n\s*\n|\n(?=第\d+章|\d+\.\d+)", full_text)

    buffer = ""
    buffer_page_start = pages[0][0] if pages else 1
    buffer_page_end = buffer_page_start

    for para in paragraphs:
        para = para.strip()
        if not para:
            continue

                                   
        for line in para.split("\n")[:3]:
            ch = _detect_chapter(line)
            if ch:
                current_chapter, current_chapter_title = ch
                break
            sec = _detect_section(line)
            if sec:
                current_section = sec

                                             
        para_pos = full_text.find(para)
        for start, end, page_num in page_positions:
            if start <= para_pos < end:
                buffer_page_end = page_num
                if not buffer:
                    buffer_page_start = page_num
                break

        buffer += para + "\n"

                                              
        if len(buffer) >= chunk_size:
            chunk_counter += 1
            chunks.append(Chunk(
                chunk_id=f"ch{current_chapter:02d}_{chunk_counter:04d}",
                text=buffer.strip(),
                chapter=current_chapter,
                chapter_title=current_chapter_title,
                page_start=buffer_page_start,
                page_end=buffer_page_end,
                section=current_section,
                tags=_infer_tags(buffer),
            ))

                          
            if overlap > 0 and len(buffer) > overlap:
                buffer = buffer[-overlap:]
            else:
                buffer = ""
            buffer_page_start = buffer_page_end

                            
    if buffer.strip():
        chunk_counter += 1
        chunks.append(Chunk(
            chunk_id=f"ch{current_chapter:02d}_{chunk_counter:04d}",
            text=buffer.strip(),
            chapter=current_chapter,
            chapter_title=current_chapter_title,
            page_start=buffer_page_start,
            page_end=buffer_page_end,
            section=current_section,
            tags=_infer_tags(buffer),
        ))

    return chunks


                                                                    
                     
                                                                    

def _get_collection():
    """Get or create the ChromaDB collection."""
    import chromadb

    client = chromadb.PersistentClient(path=str(_chroma_persist_dir()))
    return client.get_or_create_collection(
        name=_COLLECTION_NAME,
        metadata={"hnsw:space": "cosine"},
    )


def _collection_exists() -> bool:
    """Check if a populated collection exists."""
    try:
        collection = _get_collection()
        return collection.count() > 0
    except Exception:
        return False


def build_knowledge_base(force: bool = False) -> dict[str, Any]:
    """Build the RAG knowledge base from the lecture PDF.

    Steps:
    1. Extract text from PDF using pdfplumber
    2. Chunk text into segments with metadata
    3. Embed chunks using DashScope API
    4. Store in ChromaDB for retrieval

    Args:
        force: If True, rebuild even if already built.

    Returns:
        Build result summary.
    """
    global _build_status

    if not force and _collection_exists():
        collection = _get_collection()
        return {
            "status": "already_built",
            "chunk_count": collection.count(),
            "message": "Knowledge base already exists. Use force=True to rebuild.",
        }

    pdf_path = _pdf_path()
    if not pdf_path.exists():
        raise FileNotFoundError(f"Lecture PDF not found: {pdf_path}")

    with _build_lock:
        _build_status = {
            "status": "building",
            "progress": 0,
            "total_chunks": 0,
            "message": "Extracting text from PDF...",
            "built_at": None,
            "error": None,
        }
        _save_build_status()

        try:
                                      
            logger.info("[rag] Extracting text from PDF...")
            pages = _extract_pdf_text(pdf_path)
            _build_status["message"] = f"Extracted {len(pages)} pages, chunking..."
            _save_build_status()

                                
            logger.info("[rag] Chunking text...")
            chunks = _chunk_pages(pages, chunk_size=600, overlap=100)
            _build_status["total_chunks"] = len(chunks)
            _build_status["message"] = f"Created {len(chunks)} chunks, embedding..."
            _save_build_status()

                                                           
            from backend.app.services.rag_knowledge.embedding import embed_texts

            logger.info(f"[rag] Embedding {len(chunks)} chunks...")
            texts = [chunk.text for chunk in chunks]
            embeddings: list[list[float]] = []
            embed_batch_size = 10
            for batch_start in range(0, len(texts), embed_batch_size):
                batch = texts[batch_start : batch_start + embed_batch_size]
                batch_embeddings = embed_texts(batch)
                embeddings.extend(batch_embeddings)
                                                      
                progress = 10 + int(70 * len(embeddings) / len(texts))
                _build_status["progress"] = progress
                _build_status["message"] = f"Embedding... {len(embeddings)}/{len(texts)} chunks"
                _save_build_status()
                logger.info(f"[rag] Embedded {len(embeddings)}/{len(texts)} chunks")

            _build_status["progress"] = 80
            _build_status["message"] = "Embeddings generated, storing in ChromaDB..."
            _save_build_status()

                                       
            import chromadb

            client = chromadb.PersistentClient(path=str(_chroma_persist_dir()))
                                                 
            try:
                client.delete_collection(_COLLECTION_NAME)
            except Exception:
                pass

            collection = client.create_collection(
                name=_COLLECTION_NAME,
                metadata={"hnsw:space": "cosine"},
            )

                                     
            batch_size = 100
            for i in range(0, len(chunks), batch_size):
                batch_chunks = chunks[i : i + batch_size]
                batch_embeddings = embeddings[i : i + batch_size]

                collection.add(
                    ids=[c.chunk_id for c in batch_chunks],
                    embeddings=batch_embeddings,
                    documents=[c.text for c in batch_chunks],
                    metadatas=[
                        {
                            "chapter": c.chapter,
                            "chapter_title": c.chapter_title,
                            "page_start": c.page_start,
                            "page_end": c.page_end,
                            "section": c.section,
                            "tags": ",".join(c.tags),
                        }
                        for c in batch_chunks
                    ],
                )

                                                    
            chunks_data = [
                {
                    "chunk_id": c.chunk_id,
                    "text": c.text[:200] + "..." if len(c.text) > 200 else c.text,
                    "full_text": c.text,
                    "chapter": c.chapter,
                    "chapter_title": c.chapter_title,
                    "page_start": c.page_start,
                    "page_end": c.page_end,
                    "section": c.section,
                    "tags": c.tags,
                }
                for c in chunks
            ]
            cache_path = _chunks_cache_path()
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            cache_path.write_text(
                json.dumps(chunks_data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

                           
            _build_status = {
                "status": "done",
                "progress": 100,
                "total_chunks": len(chunks),
                "message": f"Knowledge base built: {len(chunks)} chunks from {len(pages)} pages.",
                "built_at": datetime.now(timezone.utc).isoformat(),
                "error": None,
            }
            _save_build_status()

            logger.info(f"[rag] Knowledge base built: {len(chunks)} chunks")
            return {
                "status": "done",
                "chunk_count": len(chunks),
                "page_count": len(pages),
                "message": _build_status["message"],
            }

        except Exception as exc:
            _build_status = {
                "status": "error",
                "progress": 0,
                "total_chunks": 0,
                "message": f"Build failed: {exc}",
                "built_at": None,
                "error": str(exc),
            }
            _save_build_status()
            logger.error(f"[rag] Build failed: {exc}")
            raise


def query_knowledge(
    query_text: str,
    top_k: int = 5,
    chapter_filter: int | None = None,
) -> list[dict[str, Any]]:
    """Query the knowledge base for relevant chunks.

    Args:
        query_text: The query string (e.g., question text).
        top_k: Number of results to return.
        chapter_filter: Optional chapter number to filter by.

    Returns:
        List of matching chunks with scores.
    """
    if not _collection_exists():
        return []

    from backend.app.services.rag_knowledge.embedding import embed_query

    query_embedding = embed_query(query_text)
    collection = _get_collection()

    where_filter = None
    if chapter_filter is not None:
        where_filter = {"chapter": chapter_filter}

    results = collection.query(
        query_embeddings=[query_embedding],
        n_results=top_k,
        where=where_filter,
        include=["documents", "metadatas", "distances"],
    )

    chunks: list[dict[str, Any]] = []
    if results and results["ids"] and results["ids"][0]:
        for i, chunk_id in enumerate(results["ids"][0]):
            chunks.append({
                "chunk_id": chunk_id,
                "text": results["documents"][0][i] if results["documents"] else "",
                "metadata": results["metadatas"][0][i] if results["metadatas"] else {},
                "distance": results["distances"][0][i] if results["distances"] else 1.0,
                "relevance_score": round(
                    1.0 - (results["distances"][0][i] if results["distances"] else 1.0),
                    4,
                ),
            })

    return chunks


def get_knowledge_summary_for_grading(
    question_text: str,
    top_k: int = 4,
) -> str:
    """Get a formatted knowledge context string for LLM grading prompts.

    This replaces the old static `knowledge_summary` approach with
    dynamic RAG retrieval based on the question being graded.
    """
    if not _collection_exists():
                                            
        return _get_static_knowledge_fallback()

    chunks = query_knowledge(question_text, top_k=top_k)
    if not chunks:
        return _get_static_knowledge_fallback()

    lines = ["## 课程知识背景（RAG检索）\n"]
    for i, chunk in enumerate(chunks, 1):
        meta = chunk.get("metadata", {})
        chapter = meta.get("chapter_title", "")
        section = meta.get("section", "")
        score = chunk.get("relevance_score", 0)
        header = f"### 知识片段 {i}"
        if chapter:
            header += f" — 第{meta.get('chapter', '?')}章 {chapter}"
        if section:
            header += f" / {section}"
        header += f" (相关度: {score:.2f})"
        lines.append(header)
        lines.append(chunk.get("text", "")[:500])
        lines.append("")

    return "\n".join(lines)


def _get_static_knowledge_fallback() -> str:
    """Fallback to old static knowledge_summary from lecture_knowledge.json."""
    lk_path = _project_root() / "data" / "lecture_knowledge.json"
    if lk_path.exists():
        try:
            lk = json.loads(lk_path.read_text(encoding="utf-8"))
            return lk.get("knowledge_summary", "")
        except Exception:
            pass
    return ""


def list_chunks(chapter: int | None = None) -> list[dict[str, Any]]:
    """List all knowledge chunks, optionally filtered by chapter."""
    cache_path = _chunks_cache_path()
    if not cache_path.exists():
        return []

    chunks = json.loads(cache_path.read_text(encoding="utf-8"))
    if chapter is not None:
        chunks = [c for c in chunks if c.get("chapter") == chapter]
    return chunks


def get_knowledge_stats() -> dict[str, Any]:
    """Get statistics about the knowledge base."""
    cache_path = _chunks_cache_path()
    if not cache_path.exists():
        return {
            "built": False,
            "total_chunks": 0,
            "chapters": [],
            "pdf_exists": _pdf_path().exists(),
        }

    chunks = json.loads(cache_path.read_text(encoding="utf-8"))

                      
    chapter_stats: dict[int, dict[str, Any]] = {}
    all_tags: dict[str, int] = {}
    for chunk in chunks:
        ch = chunk.get("chapter", 0)
        if ch not in chapter_stats:
            chapter_stats[ch] = {
                "chapter": ch,
                "title": chunk.get("chapter_title", ""),
                "chunk_count": 0,
            }
        chapter_stats[ch]["chunk_count"] += 1

        for tag in chunk.get("tags", []):
            all_tags[tag] = all_tags.get(tag, 0) + 1

                            
    top_tags = sorted(all_tags.items(), key=lambda x: -x[1])[:20]

    return {
        "built": True,
        "total_chunks": len(chunks),
        "chapters": sorted(chapter_stats.values(), key=lambda x: x["chapter"]),
        "top_tags": [{"tag": t, "count": c} for t, c in top_tags],
        "pdf_exists": _pdf_path().exists(),
        "build_status": get_build_status(),
    }
