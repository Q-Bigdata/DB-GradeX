"""RAG-based lecture knowledge base for DB-GradeX."""

from backend.app.services.rag_knowledge.rag_knowledge import (
    build_knowledge_base,
    get_build_status,
    get_knowledge_stats,
    list_chunks,
    query_knowledge,
    get_knowledge_summary_for_grading,
)

__all__ = [
    "build_knowledge_base",
    "get_build_status",
    "get_knowledge_stats",
    "list_chunks",
    "query_knowledge",
    "get_knowledge_summary_for_grading",
]
