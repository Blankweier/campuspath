"""规划与咨询路由。"""
from __future__ import annotations

import json
import logging

from fastapi import APIRouter, HTTPException

from ..agents.orchestrator import orchestrator
from ..db import get_conn
from ..models import ChatRequest, PlanRequest

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["plan"])


@router.post("/plan/generate")
def generate_plan(payload: PlanRequest):
    try:
        return orchestrator.generate_plan(payload.student_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        logger.exception("生成计划失败")
        raise HTTPException(status_code=500, detail=f"生成计划失败：{exc}") from exc


@router.get("/plan/history/{student_id}")
def plan_history(student_id: str):
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, student_id, created_at FROM plans "
            "WHERE student_id = ? ORDER BY id DESC LIMIT 20",
            (student_id,),
        ).fetchall()
    return {"items": [dict(r) for r in rows]}


@router.get("/plan/{plan_id}")
def get_plan(plan_id: int):
    with get_conn() as conn:
        row = conn.execute(
            "SELECT id, student_id, plan_json, validation_json, created_at "
            "FROM plans WHERE id = ?",
            (plan_id,),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="计划不存在")
    return {
        "id": row["id"],
        "student_id": row["student_id"],
        "created_at": row["created_at"],
        "plan": json.loads(row["plan_json"]),
        "validation": json.loads(row["validation_json"]),
    }


@router.post("/advisor/chat")
def advisor_chat(payload: ChatRequest):
    try:
        return orchestrator.chat(payload.student_id, payload.question)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        logger.exception("咨询失败")
        raise HTTPException(status_code=500, detail=f"咨询失败：{exc}") from exc


@router.get("/agents/status")
def agents_status():
    """返回 Agent 链路的静态描述，供前端绘制链路图。"""
    return {
        "agents": [
            {"name": "ProfileAgent", "label": "画像分析", "desc": "解析成绩单，生成学生画像"},
            {"name": "CurriculumAgent", "label": "培养方案", "desc": "RAG 检索方案，计算达成度"},
            {"name": "PlannerAgent", "label": "规划排课", "desc": "拓扑排序，生成学期计划"},
            {"name": "ValidatorAgent", "label": "校验诊断", "desc": "6 项硬校验，产出修正建议"},
            {"name": "AdvisorAgent", "label": "咨询说明", "desc": "生成说明与对话回答"},
        ]
    }
