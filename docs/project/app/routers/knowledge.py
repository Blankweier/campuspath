"""知识库路由。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from ..db import get_conn
from ..models import DocumentCreate, SearchRequest
from ..rag.chunker import chunk_text
from ..rag.retriever import retriever

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])


@router.get("/documents")
def list_documents():
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT title, category, COUNT(*) AS chunks, MIN(id) AS id "
            "FROM kb_documents GROUP BY title, category ORDER BY MIN(id)"
        ).fetchall()
    return {"items": [dict(r) for r in rows], "total": len(rows)}


@router.get("/documents/{title}")
def document_chunks(title: str):
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT chunk_index, content FROM kb_documents "
            "WHERE title = ? ORDER BY chunk_index",
            (title,),
        ).fetchall()
    if not rows:
        raise HTTPException(status_code=404, detail="文档不存在")
    return {"title": title, "chunks": [dict(r) for r in rows]}


@router.post("/documents")
def create_document(payload: DocumentCreate):
    chunks = chunk_text(payload.content)
    if not chunks:
        raise HTTPException(status_code=400, detail="内容为空或过短，无法分块")

    with get_conn() as conn:
        # 同标题覆盖式更新
        conn.execute("DELETE FROM kb_documents WHERE title = ?", (payload.title,))
        for idx, chunk in enumerate(chunks):
            conn.execute(
                "INSERT INTO kb_documents (title,category,content,chunk_index) "
                "VALUES (?,?,?,?)",
                (payload.title, payload.category, chunk, idx),
            )
    retriever.reload()
    return {"ok": True, "title": payload.title, "chunks": len(chunks)}


@router.post("/search")
def search(payload: SearchRequest):
    results = retriever.search(payload.query, top_k=payload.top_k)
    return {"query": payload.query, "items": results, "total": len(results)}
