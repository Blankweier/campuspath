"""培养方案 Agent：RAG 检索 + 学分达成度计算。"""
from __future__ import annotations

from typing import Any

from ..rag.retriever import retriever
from ..tools.course_tools import get_requirements, get_transcript
from .base import BaseAgent

TOTAL_SEMESTERS = 8


class CurriculumAgent(BaseAgent):
    name = "CurriculumAgent"
    description = "检索培养方案，计算毕业要求达成度"

    def _execute(self, context: dict[str, Any]) -> dict[str, Any]:
        profile = context["profile"]
        major = profile["major"]

        # 1. 知识库检索
        #
        # 设计原则：结构化事实不走 RAG。
        # 学分要求、先修关系、开课学期这类信息已经存在数据库里，
        # 查表是 O(1) 且 100% 准确；用 RAG 去检索反而会因分块切断
        # 而丢失信息。RAG 只负责「这门课讲什么」「选课要注意什么」
        # 这类叙述性内容，作为原文引用兜底。
        query = f"{major} 培养方案 模块说明 修读建议"
        kb_hits = retriever.search(query, top_k=5)
        context["kb_hits"] = kb_hits

        # 2. 按模块统计已修学分（结构化查询，不依赖检索）
        transcript = get_transcript(profile["student_id"])
        earned_by_module: dict[str, float] = {}
        for t in transcript:
            if t["status"] != "passed":
                continue
            earned_by_module[t["module"]] = (
                earned_by_module.get(t["module"], 0.0) + t["credits"]
            )

        # 3. 计算缺口
        requirements = get_requirements(major)
        modules = []
        for req in requirements:
            module = req["module"]
            required = req["required_credits"]
            earned = round(earned_by_module.get(module, 0.0), 1)
            gap = round(max(required - earned, 0.0), 1)
            modules.append(
                {
                    "module": module,
                    "required": required,
                    "earned": earned,
                    "gap": gap,
                    "status": "已达成" if gap <= 0 else "未达成",
                    "note": req.get("note") or "",
                }
            )

        overall_gap = round(sum(m["gap"] for m in modules), 1)

        # 4. 进度判断：已过学期占比 vs 已修学分占比
        elapsed_semesters = self._elapsed_semesters(
            profile["current_semester"], profile["grade"]
        )
        progress_expected = elapsed_semesters / TOTAL_SEMESTERS
        progress_actual = (
            profile["credits_earned"] / profile["credits_required"]
            if profile["credits_required"]
            else 0.0
        )
        on_track = progress_actual >= progress_expected - 0.10

        context["diagnosis"] = {
            "modules": modules,
            "overall_gap": overall_gap,
            "on_track": on_track,
            "progress_expected": round(progress_expected, 3),
            "progress_actual": round(progress_actual, 3),
            "elapsed_semesters": elapsed_semesters,
            "remaining_semesters": max(TOTAL_SEMESTERS - elapsed_semesters, 1),
        }

        hit_titles = "、".join(sorted({h["title"] for h in kb_hits})) or "无"
        summary = f"缺口 {overall_gap} 学分，RAG 命中 {len(kb_hits)} 个分块（{hit_titles}）"
        return {"summary": summary}

    @staticmethod
    def _elapsed_semesters(current_semester: str, grade: str = "") -> int:
        """按入学年份推算已过学期数，避免硬编码年级。"""
        try:
            start_year = int(current_semester.split("-")[0])
            term = int(current_semester.split("-")[2])
        except (IndexError, ValueError):
            return 4
        try:
            enroll_year = int(grade)
        except (TypeError, ValueError):
            enroll_year = start_year - 2
        # 学年跨度 * 2 + 当前学期序号
        year_offset = (start_year - enroll_year) * 2
        return max(1, min(year_offset + term, TOTAL_SEMESTERS))
