"""Pydantic 请求/响应模型。"""
from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field


class TranscriptItem(BaseModel):
    course_id: str
    score: float = Field(ge=0, le=100)
    semester: str
    status: Optional[str] = None  # 不传则按分数自动判定


class TranscriptUpload(BaseModel):
    items: list[TranscriptItem]


class DocumentCreate(BaseModel):
    title: str
    category: str = "培养方案"
    content: str


class SearchRequest(BaseModel):
    query: str
    top_k: int = 5


class PlanRequest(BaseModel):
    student_id: str


class ChatRequest(BaseModel):
    student_id: str
    question: str


class HealthResponse(BaseModel):
    status: str
    mode: str
    version: str


class ApiError(BaseModel):
    error: str
    detail: Optional[Any] = None
