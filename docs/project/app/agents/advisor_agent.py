"""咨询 Agent：带完整上下文的对话式追问。"""
from __future__ import annotations

import json
from typing import Any

from ..llm import get_llm
from .base import BaseAgent

SYSTEM_PROMPT = """你是东莞城市学院的学业规划顾问，名字叫"智学领航"。

你的职责是基于系统给出的学生数据回答学业规划问题。规则：
1. 只使用提供的学生数据，不要编造课程名、学分或政策
2. 回答要具体，给出可执行的建议，不要说空话
3. 涉及先修关系、学分计算时，以系统数据为准
4. 语气专业但不生硬，像一位耐心的学长/老师
5. 回答控制在 300 字以内，重点突出

以下是当前学生的结构化数据（JSON）：
{context_json}
"""


class AdvisorAgent(BaseAgent):
    name = "AdvisorAgent"
    description = "生成规划说明与对话回答"

    def _execute(self, context: dict[str, Any]) -> dict[str, Any]:
        question = context.get("question")

        if question:
            answer = self._answer(context, question)
            context["answer"] = answer
            return {"summary": f"回答：{question[:20]}..."}

        explanation = self._explain(context)
        context["explanation"] = explanation
        return {"summary": "已生成规划说明"}

    # ------------------------------------------------------------------
    def _build_context_json(self, context: dict[str, Any]) -> str:
        profile = context.get("profile", {})
        diagnosis = context.get("diagnosis", {})
        plan = context.get("plan", {})

        payload = {
            "name": profile.get("name"),
            "major": profile.get("major"),
            "grade": profile.get("grade"),
            "goal": profile.get("goal"),
            "gpa": profile.get("gpa"),
            "credits_earned": profile.get("credits_earned"),
            "credits_required": profile.get("credits_required"),
            "weak_subjects": [
                w.get("name") for w in profile.get("weak_subjects", [])
            ],
            "failed_courses": [
                {"name": f.get("name"), "score": f.get("score")}
                for f in profile.get("failed_courses", [])
            ],
            "modules": diagnosis.get("modules", []),
            "overall_gap": diagnosis.get("overall_gap"),
            "semesters": [
                {
                    "semester": s.get("semester"),
                    "total_credits": s.get("total_credits"),
                    "courses": [
                        {"name": c.get("name"), "credits": c.get("credits")}
                        for c in s.get("courses", [])
                    ],
                }
                for s in plan.get("semesters", [])
            ],
        }
        return json.dumps(payload, ensure_ascii=False)

    def _answer(self, context: dict[str, Any], question: str) -> str:
        llm = get_llm()
        messages = [
            {
                "role": "system",
                "content": SYSTEM_PROMPT.format(
                    context_json=self._build_context_json(context)
                ),
            },
            {"role": "user", "content": question},
        ]
        try:
            result = llm.chat(messages)
            return result.get("content") or "抱歉，我暂时无法回答这个问题。"
        except Exception as exc:  # noqa: BLE001
            # LLM 失败时兜底，保证界面不白屏
            return (
                f"抱歉，AI 服务暂时不可用（{type(exc).__name__}）。"
                "你可以查看「规划结果」页的校验报告，那里有逐项诊断信息。"
            )

    def _explain(self, context: dict[str, Any]) -> str:
        """生成整体规划说明（说明"这份计划怎么排的"，而非回答具体提问）。"""
        profile = context.get("profile", {})
        diagnosis = context.get("diagnosis", {})
        plan = context.get("plan", {})
        validation = context.get("validation", {})

        llm = get_llm()
        # 关键：明确要求"总结规划方案"，避免被当成普通提问
        prompt = (
            "请总结这份学业规划方案，面向学生本人，150 字以内。\n"
            "必须包含：①主要学分缺口在哪 ②计划分几个学期、每学期大致安排 "
            "③有什么风险提示。\n"
            "不要回答考研、选课等具体问题，只总结这份计划本身。\n"
            f"学生数据：{self._build_context_json(context)}"
        )
        try:
            result = llm.chat(
                [
                    {
                        "role": "system",
                        "content": "你是学业规划顾问，负责总结规划方案，回答简洁具体。",
                    },
                    {"role": "user", "content": prompt},
                ]
            )
            content = result.get("content") or ""
            # 规则引擎可能误判意图，用关键词做一次校验
            if content.strip() and ("这份计划" in content or "规划" in content[:60]):
                return content
        except Exception:  # noqa: BLE001
            pass

        # 纯模板兜底：不依赖 LLM，保证说明永远与计划一致
        name = profile.get("name", "同学")
        gap = diagnosis.get("overall_gap", 0)
        semesters = plan.get("semesters", [])
        n_sem = len(semesters)
        passed = validation.get("passed", False)

        gaps = [m for m in diagnosis.get("modules", []) if m.get("gap", 0) > 0]
        gap_desc = (
            "、".join(f"{m['module']}（差 {m['gap']}）" for m in gaps[:3])
            if gaps else "各模块均已达标"
        )

        parts = [
            f"{name}，你的整体学分缺口是 {gap} 学分，"
            f"主要集中在{gap_desc}。"
            f"系统已为你安排 {n_sem} 个学期的修读计划。"
        ]
        if diagnosis.get("on_track") is False:
            parts.append("目前进度落后于培养方案要求，建议适当增加每学期修读学分。")
        else:
            parts.append("整体进度与培养方案要求基本同步。")

        if semesters:
            loads = "、".join(
                f"{s['total_credits']}" for s in semesters
            )
            parts.append(f"各学期学分分布为 {loads} 学分，已按先修关系排序并控制难度均衡。")

        if profile.get("failed_courses"):
            names = "、".join(f["name"] for f in profile["failed_courses"])
            parts.append(f"注意 {names} 需要重修，已优先排入计划最前学期。")

        if plan.get("impossible"):
            parts.append(
                f"另有 {len(plan['impossible'])} 门课程受先修或学期限制无法排入，详见「无法排入的课程」。"
            )

        parts.append("校验结果：" + ("6 项全部通过，计划可执行。" if passed else "存在待关注问题，见校验报告。"))
        return "".join(parts)
