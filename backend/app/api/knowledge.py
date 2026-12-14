"""Knowledge base API endpoints for RAG-based lecture knowledge management."""

from __future__ import annotations

import threading
from typing import Any

from fastapi import APIRouter, HTTPException, Query

from backend.app.services.rag_knowledge import (
    build_knowledge_base,
    get_build_status,
    get_knowledge_stats,
    list_chunks,
    query_knowledge,
)

router = APIRouter(prefix="/knowledge", tags=["knowledge"])


@router.get("/status")
def knowledge_status() -> dict[str, Any]:
    """Get knowledge base build status."""
    return get_build_status()


@router.get("/stats")
def knowledge_stats() -> dict[str, Any]:
    """Get knowledge base statistics."""
    return get_knowledge_stats()


@router.post("/build")
def knowledge_build(
    force: bool = Query(False, description="Force rebuild even if already built"),
) -> dict[str, Any]:
    """Trigger knowledge base build from lecture PDF.

    Runs in background thread. Poll /status to check progress.
    """
    status = get_build_status()
    if status.get("status") == "building":
        return {
            "status": "already_building",
            "message": "Knowledge base is currently being built.",
        }

    def _build_background():
        try:
            build_knowledge_base(force=force)
        except Exception as exc:
            import logging
            logging.getLogger("rag_knowledge").error(f"Build failed: {exc}")

    thread = threading.Thread(target=_build_background, daemon=True)
    thread.start()

    return {
        "status": "started",
        "message": "Knowledge base build started. Poll /knowledge/status for progress.",
    }


@router.get("/chunks")
def knowledge_chunks(
    chapter: int | None = Query(None, description="Filter by chapter number"),
) -> dict[str, Any]:
    """List knowledge chunks, optionally filtered by chapter."""
    chunks = list_chunks(chapter=chapter)
    return {
        "chunks": chunks,
        "count": len(chunks),
        "chapter_filter": chapter,
    }


@router.post("/search")
def knowledge_search(body: dict[str, Any]) -> dict[str, Any]:
    """Search knowledge base using semantic similarity.

    Body: {"query": "...", "top_k": 5, "chapter": null}
    """
    query_text = body.get("query", "").strip()
    if not query_text:
        raise HTTPException(status_code=400, detail="query is required")

    top_k = int(body.get("top_k", 5))
    chapter = body.get("chapter")

    results = query_knowledge(
        query_text=query_text,
        top_k=top_k,
        chapter_filter=int(chapter) if chapter is not None else None,
    )
    return {
        "query": query_text,
        "results": results,
        "count": len(results),
    }
