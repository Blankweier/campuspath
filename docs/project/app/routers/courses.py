"""课程相关路由。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from ..tools.course_tools import (
    get_all_courses,
    get_course,
    get_prereq_chain,
    parse_prereqs,
)

router = APIRouter(prefix="/api/courses", tags=["courses"])


@router.get("")
def list_courses(
    module: str | None = Query(default=None),
    q: str | None = Query(default=None),
):
    items = get_all_courses()
    if module:
        items = [c for c in items if c["module"] == module]
    if q:
        kw = q.strip().lower()
        items = [
            c
            for c in items
            if kw in c["name"].lower() or kw in c["course_id"].lower()
        ]
    return {"items": items, "total": len(items)}


@router.get("/modules")
def list_modules():
    items = get_all_courses()
    modules: dict[str, int] = {}
    for c in items:
        modules[c["module"]] = modules.get(c["module"], 0) + 1
    return {"items": [{"module": k, "count": v} for k, v in modules.items()]}


@router.get("/{course_id}")
def course_detail(course_id: str):
    course = get_course(course_id)
    if not course:
        raise HTTPException(status_code=404, detail="课程不存在")
    return {
        "course": course,
        "prerequisites": parse_prereqs(course),
        "prereq_chain": get_prereq_chain(course_id, depth=3),
    }
