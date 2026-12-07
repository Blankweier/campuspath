"""编排器：调度 5 个 Agent，含校验回退循环。

核心流程
--------
画像 → 培养方案 → [规划 → 校验] × 最多 3 轮 → 说明

校验不通过时把 issues 转成 feedback 打回规划 Agent 重排，
形成"生成-校验-修正"的闭环。这是本作品的核心创意点：
让 Agent 具备自我纠错能力，而不是一次生成、错了也不知道。

防死循环设计（三条机制）
------------------------
1. **封闭修复动作集**：只有「后移一个学期」一类动作，不由 LLM 生成，
   避免 LLM 反复绕圈。
2. **势函数单调**：每轮用 `_potential()` 计算违规严重度，若本轮势未严格
   下降则立即终止，不再空转。
3. **三级预算**：max_rounds（迭代上限）+ 势函数单调性（无改善即停）
   + 不可修复问题直接退出。
"""
from __future__ import annotations

import json
from typing import Any

from ..db import get_conn
from .advisor_agent import AdvisorAgent
from .curriculum_agent import CurriculumAgent
from .planner_agent import PlannerAgent
from .profile_agent import ProfileAgent
from .validator_agent import ValidatorAgent

MAX_ROUNDS = 3

# 各违规类型的严重度权重，用于计算势函数
ISSUE_WEIGHTS = {
    "先修顺序错误": 10.0,
    "先修缺失": 12.0,
    "学分超限": 8.0,
    "开课学期不符": 9.0,
    "重复排课": 7.0,
    "毕业学分不足": 5.0,
    "模块学分不足": 4.0,
}


class Orchestrator:
    def __init__(self) -> None:
        self.profile_agent = ProfileAgent()
        self.curriculum_agent = CurriculumAgent()
        self.planner_agent = PlannerAgent()
        self.validator_agent = ValidatorAgent()
        self.advisor_agent = AdvisorAgent()

    @staticmethod
    def _potential(validation: dict[str, Any]) -> float:
        """势函数：违规严重度加权和。每轮修复必须使其严格下降。"""
        total = 0.0
        for issue in validation.get("issues", []):
            total += ISSUE_WEIGHTS.get(issue.get("type", ""), 3.0)
        return round(total, 2)

    def generate_plan(self, student_id: str) -> dict[str, Any]:
        context: dict[str, Any] = {"student_id": student_id, "_trace": []}

        # 阶段 1-2：画像 + 培养方案诊断
        self.profile_agent.run(context)
        if "profile" not in context:
            raise ValueError("画像分析失败，请检查学生数据是否完整")

        self.curriculum_agent.run(context)
        if "diagnosis" not in context:
            raise ValueError("培养方案诊断失败")

        # 阶段 3-4：规划 + 校验，最多 3 轮
        rounds = 0
        prev_potential: float | None = None
        repair_log: list[dict[str, Any]] = []

        for round_idx in range(MAX_ROUNDS):
            rounds = round_idx + 1
            self.planner_agent.run(context)
            if "plan" not in context:
                break

            self.validator_agent.run(context)
            validation = context.get("validation", {})
            if validation.get("passed"):
                break

            potential = self._potential(validation)

            # 势函数单调性检查：本轮未改善则停止，避免无效循环
            if prev_potential is not None and potential >= prev_potential:
                repair_log.append(
                    {
                        "round": rounds,
                        "potential_before": prev_potential,
                        "potential_after": potential,
                        "stopped_reason": "势函数未下降，判定为无效修复，提前终止",
                    }
                )
                break
            prev_potential = potential

            fixable = validation.get("fixable_count", 0)
            if fixable == 0:
                repair_log.append(
                    {
                        "round": rounds,
                        "potential_after": potential,
                        "stopped_reason": "问题不可自动修复",
                    }
                )
                break

            if round_idx < MAX_ROUNDS - 1:
                # 封闭动作集：只把"可修复"问题转成 feedback
                context["feedback"] = [
                    i
                    for i in validation.get("issues", [])
                    if i.get("type")
                    in {"先修顺序错误", "学分超限", "开课学期不符", "重复排课"}
                ]
                repair_log.append(
                    {
                        "round": rounds,
                        "potential_after": potential,
                        "fixable": len(context["feedback"]),
                    }
                )
                self.planner_agent.trace_retry(
                    context,
                    f"第 {rounds + 1} 轮重排：收到 {len(context['feedback'])} 条修正建议"
                    f"（势 {potential}）",
                )

        # 阶段 5：生成说明
        self.advisor_agent.run(context)

        validation = context.get("validation", {})
        result = {
            "student_id": student_id,
            "profile": self._strip_internal(context.get("profile", {})),
            "diagnosis": context.get("diagnosis", {}),
            "plan": context.get("plan", {}),
            "validation": validation,
            "agent_trace": context.get("_trace", []),
            "kb_hits": context.get("kb_hits", []),
            "explanation": context.get("explanation", ""),
            "rounds": rounds,
            "repair_log": repair_log,
            "needs_manual_review": not validation.get("passed", False),
            "errors": context.get("errors", []),
        }

        self._save_plan(result)
        return result

    def chat(self, student_id: str, question: str) -> dict[str, Any]:
        """对话式追问：复用已生成的计划，但画像与诊断重新计算（纯算法，开销极小）。"""
        context: dict[str, Any] = {"student_id": student_id, "_trace": []}

        # 画像与诊断是纯计算，重新跑一遍保证上下文完整
        self.profile_agent.run(context)
        if "profile" not in context:
            raise ValueError("画像分析失败，请检查学生数据是否完整")
        self.curriculum_agent.run(context)

        # 计划优先复用历史存档，没有则现算
        saved = self._load_latest_plan(student_id)
        if saved:
            context["plan"] = saved["plan"]
            context["validation"] = saved["validation"]
        else:
            self.planner_agent.run(context)
            self.validator_agent.run(context)

        context["question"] = question
        self.advisor_agent.run(context)

        return {
            "answer": context.get("answer", ""),
            "agent_trace": context.get("_trace", []),
            "kb_hits": context.get("kb_hits", [])[:3],
        }

    # ------------------------------------------------------------------
    @staticmethod
    def _strip_internal(profile: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in profile.items() if not k.startswith("_")}

    @staticmethod
    def _save_plan(result: dict[str, Any]) -> None:
        from datetime import datetime

        try:
            with get_conn() as conn:
                conn.execute(
                    "INSERT INTO plans (student_id,plan_json,validation_json,created_at) "
                    "VALUES (?,?,?,?)",
                    (
                        result["student_id"],
                        json.dumps(result["plan"], ensure_ascii=False),
                        json.dumps(result["validation"], ensure_ascii=False),
                        datetime.now().isoformat(timespec="seconds"),
                    ),
                )
        except Exception:  # noqa: BLE001
            # 存档失败不影响主流程
            pass

    @staticmethod
    def _load_latest_plan(student_id: str) -> dict[str, Any] | None:
        try:
            with get_conn() as conn:
                row = conn.execute(
                    "SELECT plan_json, validation_json FROM plans "
                    "WHERE student_id = ? ORDER BY id DESC LIMIT 1",
                    (student_id,),
                ).fetchone()
            if not row:
                return None
            return {
                "plan": json.loads(row["plan_json"]),
                "validation": json.loads(row["validation_json"]),
            }
        except Exception:  # noqa: BLE001
            return None


orchestrator = Orchestrator()
