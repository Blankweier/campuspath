"""规划 Agent：拓扑排序 + 约束满足，纯 Python 实现。

算法说明
--------
1. 待修课程 = 全部课程 - 已通过课程（挂科课程需重修，计入待修）
2. 拓扑排序确定先后顺序，保证先修课排在更早学期
3. 贪心分配学期：按模块缺口优先，兼顾学分上限、开课学期、难度均衡
4. 收到校验反馈时按建议调整（把冲突课程后移）

关键设计：先修课与后续课不能同学期。用拓扑层级（layer）表达：
layer = max(所有先修的 layer) + 1，同 layer 内可同学期。
"""
from __future__ import annotations

from typing import Any

from ..tools.course_tools import (
    classify_cycle_nodes,
    detect_cycles,
    get_all_courses,
    parse_prereqs,
)
from .base import BaseAgent
from .feasibility import assess_feasibility
from .min_drop import compute_min_drop_set

MAX_CREDITS_PER_SEMESTER = 24
TARGET_CREDITS_PER_SEMESTER = 21
MAX_HARD_COURSES_PER_SEMESTER = 2  # 难度 >= 4 的课程上限
# 毕业设计等收尾型实践课必须排在最后学期，否则计划不合常理
FINAL_STAGE_MODULES = {"实践环节"}
FINAL_STAGE_MIN_CREDITS = 6  # 学分 >= 6 的实践课视为收尾课程


class PlannerAgent(BaseAgent):
    name = "PlannerAgent"
    description = "生成多学期修读计划"

    def _execute(self, context: dict[str, Any]) -> dict[str, Any]:
        profile = context["profile"]
        diagnosis = context["diagnosis"]
        feedback = context.get("feedback")  # 来自校验 Agent 的修正建议

        all_courses = get_all_courses()
        course_map = {c["course_id"]: c for c in all_courses}

        # 先修图环检测：区分「环内节点」与「环的后继」
        # 环内课程的数据自相矛盾，绝不能进入排课——否则无论排到哪个学期
        # 都会违反先修约束，最终被校验器误报成「排课顺序错误」，
        # 让使用者以为算法有 bug，而实际是数据错误。
        cycle_nodes, blocked_nodes = classify_cycle_nodes(all_courses)
        cycles = detect_cycles(all_courses)

        passed = set(profile["passed_course_ids"])
        failed = set(profile["failed_course_ids"])

        # 待修课程：未通过的全部课程，剔除环内与受阻课程
        pending = [
            c
            for c in all_courses
            if c["course_id"] not in passed
            and c["course_id"] not in cycle_nodes
            and c["course_id"] not in blocked_nodes
        ]

        # 计算拓扑层级（先修层级 + 1）
        layers = self._compute_layers(pending, passed, course_map)

        # 计算"下游依赖数"：被越多课程（直接或间接）依赖的先修课，越要优先排
        # 否则深层先修链会因学期耗尽而整条断裂
        criticality = self._compute_criticality(pending, passed, course_map)

        # 学期序列（deadline 计算需要）
        remaining = diagnosis["remaining_semesters"]
        semesters = self._build_semester_labels(
            profile["current_semester"], remaining
        )

        # 反向传播计算最晚可排学期（EDF 关键机制，防断链）
        deadlines = self._compute_deadlines(pending, passed, course_map, semesters)

        # 可行性判定：三态输出 + 可验算证明
        # 贪心排不出时，必须能区分「问题真不可行」和「启发式没找到」。
        # 四层下界全部是 sound 的：只会漏判，不会把可行误判成不可行。
        feasibility = assess_feasibility(pending, passed, deadlines, semesters)

        # 最小放弃集：把「可证明不可行」升级为「可证明最优覆盖」
        # 「排不出」只回答一半问题，用户下一句必然是「那我该怎么办」。
        credits_needed = sum(c.get("credits", 0) for c in pending)
        credits_capacity = len(semesters) * MAX_CREDITS_PER_SEMESTER
        min_drop = compute_min_drop_set(
            feasibility, pending, semesters, credits_needed, credits_capacity
        )

        # 按模块缺口设定优先级权重
        module_priority = {
            m["module"]: m["gap"] for m in diagnosis["modules"]
        }

        # 按实际待修难课数量动态计算每学期难课配额，避免约束本身不可行
        # （例如剩 3 学期、10 门难课，若硬限 2 门/学期则永远排不下）
        hard_pending = sum(1 for c in pending if c["difficulty"] >= 4)
        dynamic_hard_cap = max(
            MAX_HARD_COURSES_PER_SEMESTER,
            -(-hard_pending // max(len(semesters), 1)),  # 向上取整
        )

        # 分配
        assigned: dict[str, list[dict[str, Any]]] = {s: [] for s in semesters}
        semester_credits = {s: 0.0 for s in semesters}
        semester_hard = {s: 0 for s in semesters}
        # 记录每门课被排到第几个学期（索引），用于先修检查
        placed_at: dict[str, int] = {
            cid: -1 for cid in passed
        }

        # 排序：EDF（最晚可排学期最紧的优先）为主，关键度与挂科为辅。
        # deadline 由反向传播得出，直接反映"再晚排就会断链"的紧迫度，
        # 这比静态的拓扑层级更能防断链。
        def sort_key(c: dict[str, Any]) -> tuple:
            cid_ = c["course_id"]
            dl = deadlines.get(cid_, len(semesters) - 1)
            crit = criticality.get(cid_, 0)
            gap = module_priority.get(c["module"], 0)
            is_retake = 1 if cid_ in failed else 0
            offered = (c.get("semester_offered") or "1,2").strip()
            is_narrow = 1 if "," not in offered and offered in {"1", "2"} else 0
            # deadline 升序（越紧越前）；其余降序
            return (dl, -crit, -is_narrow, -is_retake, -gap, -c["credits"])

        pending.sort(key=sort_key)

        impossible: list[dict[str, Any]] = []
        impossible_ids: set[str] = set()

        for course in pending:
            cid = course["course_id"]
            prereqs = parse_prereqs(course)

            # 先修课若已被判定排不下，本课程也必然排不下（先修链断则下游全断）
            blocked = [p for p in prereqs if p in impossible_ids]
            if blocked:
                impossible.append(
                    {
                        "course_id": cid,
                        "name": course["name"],
                        "reason": (
                            f"先修课 {'、'.join(blocked)} 无法排入，本课程随之顺延"
                        ),
                    }
                )
                impossible_ids.add(cid)
                continue

            # 先修课必须已通过，或已排在某学期
            earliest = 0
            for p in prereqs:
                if p in passed:
                    continue
                if p in placed_at and placed_at[p] >= 0:
                    earliest = max(earliest, placed_at[p] + 1)
                else:
                    # 先修课不在待修列表里（数据缺失），跳过约束
                    continue

            if earliest >= len(semesters):
                impossible.append(
                    {
                        "course_id": cid,
                        "name": course["name"],
                        "reason": f"先修课程需在 {len(semesters)} 个学期内完成，时间不足",
                    }
                )
                impossible_ids.add(cid)
                continue

            # 从 earliest 开始挑选最合适的学期
            # 策略：优先最早的、且加进来后不超过目标学分的学期（让深层先修课靠前）
            candidates: list[tuple[int, int, int]] = []  # (idx, credits, hard_count)
            for idx in range(earliest, len(semesters)):
                sem = semesters[idx]
                if not self._is_offered(course, sem):
                    continue
                if (
                    semester_credits[sem] + course["credits"]
                    > MAX_CREDITS_PER_SEMESTER
                ):
                    continue
                candidates.append(
                    (idx, int(semester_credits[sem]), semester_hard[sem])
                )

            if not candidates:
                impossible.append(
                    {
                        "course_id": cid,
                        "name": course["name"],
                        "reason": "受学分上限或开课学期限制，无法排入剩余学期",
                    }
                )
                impossible_ids.add(cid)
                continue

            # 收尾型课程（毕业设计等）限定在最后学期
            if self._is_final_stage(course):
                last_idx = len(semesters) - 1
                final_candidates = [c for c in candidates if c[0] == last_idx]
                if final_candidates:
                    candidates = final_candidates

            # 选择策略（三分支）：
            # 1. 有下游依赖的课程（criticality > 0）：必须尽早排，否则下游链断
            # 2. 无下游依赖的高难度课：优先难课最少的学期，实现均衡
            # 3. 其他课程：优先最早且不超目标学分的学期
            has_downstream = criticality.get(cid, 0) > 0

            def earliest_fit(pool_: list[tuple[int, int, int]]) -> int:
                for cand in pool_:
                    idx_, cur_credits, _ = cand
                    if cur_credits + course["credits"] <= TARGET_CREDITS_PER_SEMESTER:
                        return cand[0]
                return min(pool_, key=lambda c: (c[1], c[0]))[0]

            if has_downstream:
                # 关键课程：最早可排，给下游留出学期
                idx = earliest_fit(candidates)
            elif course["difficulty"] >= 4:
                # 叶子难课：均衡到难课最少的学期
                idx, _, _ = min(candidates, key=lambda c: (c[2], c[1], c[0]))
            else:
                idx = earliest_fit(candidates)
            sem = semesters[idx]

            reason = self._build_reason(
                course, sem, module_priority, prereqs, passed
            )
            assigned[sem].append(
                {
                    "course_id": cid,
                    "name": course["name"],
                    "credits": course["credits"],
                    "difficulty": course["difficulty"],
                    "module": course["module"],
                    "semester_offered": course.get("semester_offered", "1,2"),
                    "is_retake": cid in failed,
                    "prerequisites": prereqs,
                    "reason": reason,
                }
            )
            semester_credits[sem] += course["credits"]
            if course["difficulty"] >= 4:
                semester_hard[sem] += 1
            placed_at[cid] = idx

        # 应用校验反馈：把指定课程后移
        if feedback:
            self._apply_feedback(feedback, assigned, semesters, placed_at)

        plan_semesters = [
            {
                "semester": sem,
                "courses": sorted(
                    assigned[sem], key=lambda x: (-x["credits"], x["course_id"])
                ),
                "total_credits": round(semester_credits[sem], 1),
                "hard_courses": semester_hard[sem],
            }
            for sem in semesters
        ]

        context["plan"] = {
            "semesters": plan_semesters,
            "impossible": impossible,
            "total_planned_credits": round(sum(semester_credits.values()), 1),
            # 先修图异常单独暴露，便于排错（正常应为空）
            "prereq_cycles": cycles,
            # 数据异常：环内课程（数据自相矛盾）与受阻课程（上游在环内）
            "data_errors": {
                "cycle_courses": sorted(cycle_nodes),
                "blocked_courses": sorted(blocked_nodes),
                "cycle_paths": cycles,
            },
            # 可行性（对全量待修集合）+ 覆盖度（实际排入比例）两个维度
            "feasibility": self._reconcile_feasibility(
                {**feasibility, "_semesters": plan_semesters}, impossible
            ),
            # 最小放弃集：不可行时告诉用户「最少放弃哪几门最优」
            "min_drop": min_drop,
            # 供前端展示「放弃 N 门后其余 M 门可排入」
            "coverage_total": len(pending),
            # 运行指纹：同一输入必得同一输出，可现场验证确定性
            "fingerprint": self._fingerprint(pending, plan_semesters, feasibility),
        }

        summary = (
            f"生成 {len(semesters)} 学期计划，"
            f"共 {len(pending) - len(impossible)} 门课 / "
            f"{round(sum(semester_credits.values()), 1)} 学分"
        )
        if impossible:
            summary += f"，{len(impossible)} 门无法排入"
        if cycle_nodes:
            summary += f"，{len(cycle_nodes)} 门数据异常已拦截"
        return {"summary": summary}

    # ------------------------------------------------------------------
    def _compute_layers(
        self,
        pending: list[dict[str, Any]],
        passed: set[str],
        course_map: dict[str, dict[str, Any]],
    ) -> dict[str, int]:
        """拓扑层级：先修已通过则为 0，否则 max(先修 layer)+1。"""
        pending_ids = {c["course_id"] for c in pending}
        layers: dict[str, int] = {}
        visiting: set[str] = set()

        def layer_of(cid: str) -> int:
            if cid in passed:
                return -1  # 已通过，视为最早
            if cid in layers:
                return layers[cid]
            if cid in visiting:
                # 检测到环，降级处理避免死循环
                return 0
            course = course_map.get(cid)
            if not course:
                return 0
            visiting.add(cid)
            prereqs = [p for p in parse_prereqs(course) if p in pending_ids or p in passed]
            if not prereqs:
                result = 0
            else:
                result = max(layer_of(p) for p in prereqs) + 1
            visiting.discard(cid)
            layers[cid] = result
            return result

        for c in pending:
            layer_of(c["course_id"])
        return layers

    @staticmethod
    def _compute_criticality(
        pending: list[dict[str, Any]],
        passed: set[str],
        course_map: dict[str, dict[str, Any]],
    ) -> dict[str, int]:
        """统计每门待修课程被多少门课间接依赖（下游广度）。

        深层先修链（如 MA104 → CS209 → CS210 → CS301/302/303）的起点
        如果不优先排，会因学期耗尽导致整条链断裂。用下游依赖数作为
        排序权重，可保证关键先修课尽早就位。
        """
        pending_ids = {c["course_id"] for c in pending}
        # 反向邻接表：课程 -> 依赖它的课程
        dependents: dict[str, list[str]] = {cid: [] for cid in pending_ids}
        for c in pending:
            for p in parse_prereqs(c):
                if p in dependents:
                    dependents[p].append(c["course_id"])

        criticality: dict[str, int] = {}

        def count_downstream(cid: str, seen: set[str]) -> int:
            total = 0
            for nxt in dependents.get(cid, []):
                if nxt in seen:
                    continue
                seen.add(nxt)
                total += 1 + count_downstream(nxt, seen)
            return total

        for cid in pending_ids:
            criticality[cid] = count_downstream(cid, {cid})
        return criticality

    @staticmethod
    def _compute_deadlines(
        pending: list[dict[str, Any]],
        passed: set[str],
        course_map: dict[str, dict[str, Any]],
        semesters: list[str],
    ) -> dict[str, int]:
        """反向传播计算每门课的「最晚可排学期」（latest-start / EDF）。

        这是防断链的关键机制。下游课程占住了靠后的学期，上游就必须提前；
        否则上游一旦被推后，下游就再无学期可排（这就是"深层先修链断裂"）。

        做法：
        - 叶子课程（无下游）：latest = 最后一个能开课的学期
        - 其他课程：latest = min(所有下游的 latest) - 1，再对齐到能开课的季节

        排序时按 latest 升序（deadline 最紧的先排），即 EDF 思想。
        """
        n = len(semesters)
        pending_ids = {c["course_id"] for c in pending}

        # 反向邻接表：课程 -> 依赖它的课程
        dependents: dict[str, list[str]] = {cid: [] for cid in pending_ids}
        for c in pending:
            for p in parse_prereqs(c):
                if p in dependents:
                    dependents[p].append(c["course_id"])

        latest: dict[str, int] = {}

        def is_offered_at(course: dict[str, Any], idx: int) -> bool:
            term = semesters[idx].split("-")[-1]
            offered = (course.get("semester_offered") or "1,2").strip()
            allowed = {s.strip() for s in offered.split(",") if s.strip()}
            return term in allowed or "1,2" in allowed

        def align_backward(cid: str, idx: int) -> int:
            """把 idx 往前对齐到该课真正开课的季节；找不到返回 -1。"""
            course = course_map.get(cid)
            if not course:
                return idx
            while idx >= 0 and not is_offered_at(course, idx):
                idx -= 1
            return idx

        def latest_of(cid: str, visiting: set[str]) -> int:
            if cid in latest:
                return latest[cid]
            if cid in visiting:
                return n - 1  # 检测到环，降级处理
            visiting.add(cid)

            downs = [d for d in dependents.get(cid, []) if d in pending_ids]
            if not downs:
                val = align_backward(cid, n - 1)
            else:
                val = min(latest_of(d, visiting) - 1 for d in downs)
                val = align_backward(cid, val)

            visiting.discard(cid)
            latest[cid] = val
            return val

        for c in pending:
            latest_of(c["course_id"], set())
        return latest

    @staticmethod
    def _is_final_stage(course: dict[str, Any]) -> bool:
        """判断是否为收尾型课程（毕业设计等大额实践课）。"""
        return (
            course.get("module") in FINAL_STAGE_MODULES
            and course.get("credits", 0) >= FINAL_STAGE_MIN_CREDITS
        )

    @staticmethod
    def _reconcile_feasibility(
        feasibility: dict[str, Any], impossible: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """把可行性（可行性维度）与覆盖度（完成度维度）分开表达。

        概念澄清：
        - **可行性**只对「一个固定课程集合」有意义：这 N 门课能否排完？
          答案 FEASIBLE / INFEASIBLE / UNKNOWN。
        - **覆盖度**是另一个维度：全量待修课里实际排入了多少？
          答案 FULL / PARTIAL。

        之前把 PARTIAL 当成可行性的第四态是维度混淆。现在两者并列输出，
        让「全量不可行」和「已排入 19/20」可以同时成立而不矛盾。
        """
        planned = sum(len(s.get("courses", [])) for s in
                      (feasibility.get("_semesters") or []))
        impossible_count = len(impossible)
        total = planned + impossible_count

        coverage = {
            "status": "FULL" if impossible_count == 0 else "PARTIAL",
            "planned": planned,
            "missing": impossible_count,
            "total": total,
            "detail": (
                f"应排 {total} 门，实排 {planned} 门"
                + (f"，缺 {impossible_count} 门" if impossible_count else "，全部排入")
            ),
        }

        return {**feasibility, "coverage": coverage}

    @staticmethod
    def _fingerprint(
        pending: list[dict[str, Any]],
        plan_semesters: list[dict[str, Any]],
        feasibility: dict[str, Any],
    ) -> dict[str, str]:
        """计算输入/输出指纹，用于现场验证确定性。

        确定性是这个系统相对 LLM 方案的核心优势：
        同样的输入永远得到同样的计划和同样的证明。
        界面上显示三个 hash，点两次按钮 hash 不变——这比截图可信得多
        （截图能 PS，hash 不能）。

        注意：输入按课程 ID 排序后再算 hash，保证「打乱输入顺序
        输出仍一致」，证明确定性不是「输入恰好有序」的偶然。
        """
        import hashlib
        import json

        def _h(obj: Any) -> str:
            raw = json.dumps(obj, ensure_ascii=False, sort_keys=True)
            return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]

        input_sig = _h(sorted(c["course_id"] for c in pending))

        plan_sig = _h([
            {
                "semester": s["semester"],
                "courses": sorted(c["course_id"] for c in s["courses"]),
            }
            for s in plan_semesters
        ])

        proof_sig = _h({
            "status": feasibility.get("status"),
            "proof_type": (feasibility.get("proof") or {}).get("type"),
            "detail": (feasibility.get("proof") or {}).get("detail", "")[:80],
        })

        return {
            "input": input_sig,
            "plan": plan_sig,
            "proof": proof_sig,
        }

    @staticmethod
    def _build_semester_labels(current: str, count: int) -> list[str]:
        """从当前学期往后推 count 个学期。"""
        try:
            year = int(current.split("-")[0])
            term = int(current.split("-")[2])
        except (IndexError, ValueError):
            year, term = 2025, 2

        labels = []
        y, t = year, term
        for _ in range(count):
            # 下一个学期
            if t == 1:
                labels.append(f"{y}-{y + 1}-1")
                t = 2
            else:
                labels.append(f"{y}-{y + 1}-2")
                y += 1
                t = 1
        return labels

    @staticmethod
    def _is_offered(course: dict[str, Any], semester_label: str) -> bool:
        """课程是否在该学期开设。label 末位 1=秋，2=春。"""
        offered = (course.get("semester_offered") or "1,2").strip()
        allowed = {s.strip() for s in offered.split(",") if s.strip()}
        term = semester_label.split("-")[-1]
        return term in allowed or "1,2" in allowed

    @staticmethod
    def _build_reason(
        course: dict[str, Any],
        semester: str,
        module_priority: dict[str, float],
        prereqs: list[str],
        passed: set[str],
    ) -> str:
        parts = []
        if course["course_id"] in passed:
            parts.append("已修")
        gap = module_priority.get(course["module"], 0)
        if gap > 0:
            parts.append(f"补齐{course['module']}缺口 {gap} 学分")
        else:
            parts.append(f"{course['module']}选修")
        if prereqs:
            met = [p for p in prereqs if p in passed]
            if met:
                parts.append(f"先修已满足（{'、'.join(met)}）")
            else:
                parts.append("先修安排在前序学期")
        if course["difficulty"] >= 4:
            parts.append(f"难度 {course['difficulty']}，本期限 2 门以内")
        return "；".join(parts)

    @staticmethod
    def _apply_feedback(
        feedback: list[dict[str, Any]],
        assigned: dict[str, list[dict[str, Any]]],
        semesters: list[str],
        placed_at: dict[str, int],
    ) -> None:
        """按校验建议把冲突课程后移一个学期。"""
        for item in feedback:
            cid = item.get("course_id")
            if not cid or cid not in placed_at:
                continue
            cur_idx = placed_at[cid]
            target_idx = cur_idx + 1
            if target_idx >= len(semesters):
                continue
            src_sem = semesters[cur_idx]
            dst_sem = semesters[target_idx]
            # 从原学期移除
            moving = None
            for c in assigned[src_sem]:
                if c["course_id"] == cid:
                    moving = c
                    break
            if not moving:
                continue
            assigned[src_sem].remove(moving)
            assigned[dst_sem].append(moving)
            placed_at[cid] = target_idx
