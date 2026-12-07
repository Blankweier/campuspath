"""学生相关路由。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from ..db import get_conn
from ..models import TranscriptUpload
from ..tools.course_tools import get_student, get_transcript

router = APIRouter(prefix="/api/students", tags=["students"])


@router.get("")
def list_students():
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT student_id,name,major,grade,interests,goal FROM students ORDER BY student_id"
        ).fetchall()
    return {"items": [dict(r) for r in rows]}


@router.get("/{student_id}")
def get_student_detail(student_id: str):
    student = get_student(student_id)
    if not student:
        raise HTTPException(status_code=404, detail="学生不存在")
    return {"student": student, "transcript": get_transcript(student_id)}


@router.post("/{student_id}/transcript")
def update_transcript(student_id: str, payload: TranscriptUpload):
    if not get_student(student_id):
        raise HTTPException(status_code=404, detail="学生不存在")

    with get_conn() as conn:
        conn.execute("DELETE FROM transcripts WHERE student_id = ?", (student_id,))
        for item in payload.items:
            status = item.status or ("passed" if item.score >= 60 else "failed")
            conn.execute(
                "INSERT INTO transcripts (student_id,course_id,score,semester,status) "
                "VALUES (?,?,?,?,?)",
                (student_id, item.course_id, item.score, item.semester, status),
            )
    return {"ok": True, "count": len(payload.items)}
