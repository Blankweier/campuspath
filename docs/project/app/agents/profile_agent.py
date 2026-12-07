"""画像分析 Agent：纯计算，不依赖 LLM。"""
from __future__ import annotations

from typing import Any

from ..tools.course_tools import (
    get_course,
    get_requirements,
    get_student,
    get_transcript,
    score_to_gpa,
)
from .base import BaseAgent


class ProfileAgent(BaseAgent):
    name = "ProfileAgent"
    description = "解析成绩单，生成学生画像"

    def _execute(self, context: dict[str, Any]) -> dict[str, Any]:
        student_id = context["student_id"]
        student = get_student(student_id)
        if not student:
            raise ValueError(f"学生 {student_id} 不存在")

        transcript = get_transcript(student_id)
        passed = [t for t in transcript if t["status"] == "passed"]
        failed = [t for t in transcript if t["status"] == "failed"]

        # 已修学分：只算通过的
        credits_earned = sum(t["credits"] for t in passed)

        # GPA：按学分加权
        total_weight = sum(t["credits"] for t in passed)
        if total_weight > 0:
            weighted = sum(score_to_gpa(t["score"]) * t["credits"] for t in passed)
            gpa = round(weighted / total_weight, 2)
        else:
            gpa = 0.0

        # 薄弱科目：60-70 分，按分数升序
        weak = sorted(
            [
                {"course_id": t["course_id"], "name": t["name"], "score": t["score"]}
                for t in passed
                if t["score"] < 70
            ],
            key=lambda x: x["score"],
        )

        requirements = get_requirements(student["major"])
        credits_required = sum(r["required_credits"] for r in requirements)

        # 已修课程 ID 集合
        passed_ids = {t["course_id"] for t in passed}
        failed_ids = {t["course_id"] for t in failed}

        # 当前学期进度：按已修课程的最晚学期推算
        current_semester = self._estimate_semester(transcript)

        context["profile"] = {
            "student_id": student_id,
            "name": student["name"],
            "major": student["major"],
            "grade": student["grade"],
            "goal": student["goal"],
            "interests": [i for i in (student["interests"] or "").split(",") if i],
            "gpa": gpa,
            "credits_earned": round(credits_earned, 1),
            "credits_required": round(credits_required, 1),
            "credits_remaining": round(credits_required - credits_earned, 1),
            "courses_passed": len(passed),
            "courses_failed": len(failed),
            "weak_subjects": weak,
            "failed_courses": [
                {
                    "course_id": t["course_id"],
                    "name": t["name"],
                    "score": t["score"],
                    "credits": t["credits"],
                }
                for t in failed
            ],
            "passed_course_ids": sorted(passed_ids),
            "failed_course_ids": sorted(failed_ids),
            "current_semester": current_semester,
        }

        summary = f"解析 {len(transcript)} 门课程，GPA {gpa}"
        if failed:
            summary += f"，{len(failed)} 门待重修"
        return {"summary": summary}

    @staticmethod
    def _estimate_semester(transcript: list[dict[str, Any]]) -> str:
        """从成绩单最晚学期推算当前所处学期。"""
        if not transcript:
            return "2024-2025-1"
        semesters = sorted({t["semester"] for t in transcript})
        return semesters[-1]
