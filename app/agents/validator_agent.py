"""校验 Agent：5 项硬校验，产出具体可执行的修正建议。

设计意图
--------
大多数 AI 排课方案是"一次生成，错了也不知道"。本 Agent 的存在让
规划结果具备可验证性：校验不通过时产出结构化建议，由编排器打回
规划 Agent 重排，形成闭环。这是"多 Agent 协同"相比"单次生成"的
本质差异，也是本作品的核心创意点。
"""
from __future__ import annotations

from typing import Any

from ..tools.course_tools import parse_prereqs
from .base import BaseAgent

MAX_CREDITS_PER_SEMESTER = 24


class ValidatorAgent(BaseAgent):
    name = "ValidatorAgent"
    description = "校验计划的先修、学分、达成度"

    def _execute(self, context: dict[str, Any]) -> dict[str, Any]:
        plan = context["plan"]
        profile = context["profile"]
        diagnosis = context["diagnosis"]

        semesters = plan["semesters"]
        passed = set(profile["passed_course_ids"])
        checks: list[dict[str, Any]] = []
        issues: list[dict[str, Any]] = []

        # 建立 课程 -> 学期索引 映射
        course_sem: dict[str, int] = {}
        for idx, sem in enumerate(semesters):
            for c in sem["courses"]:
                course_sem[c["course_id"]] = idx

        # ---------- 数据异常前置检查 ----------
        # 关键原则：数据错误必须在排课之前拦截，而不是排完之后靠报告分类去补救。
        # 若环内课程进入了排课流程，无论排到哪个学期都会违反先修约束，
        # 最终被误报成「排课顺序错误」，让使用者以为算法有 bug。
        data_errors = plan.get("data_errors", {})
        cycle_courses = data_errors.get("cycle_courses", [])
        blocked_courses = data_errors.get("blocked_courses", [])
        cycle_paths = data_errors.get("cycle_paths", [])

        if cycle_courses or blocked_courses:
            detail_parts = []
            if cycle_courses:
                detail_parts.append(f"{len(cycle_courses)} 门课程先修关系自相矛盾")
            if blocked_courses:
                detail_parts.append(f"{len(blocked_courses)} 门因上游异常无法修读")
            checks.append(
                {
                    "name": "数据完整性",
                    "passed": False,
                    "detail": "；".join(detail_parts) + "（已从排课中剔除）",
                }
            )
            for path in cycle_paths[:3]:
                issues.append(
                    {
                        "type": "数据异常",
                        "category": "DATA",
                        "course_id": path[0] if path else "",
                        "course_name": " → ".join(path) if path else "",
                        "suggestion": (
                            f"先修关系成环：{' → '.join(path)}。"
                            f"请检查课程库的 prerequisites 字段是否录入错误。"
                            f"这类问题无法通过调整学期解决。"
                        ),
                    }
                )
            if blocked_courses:
                issues.append(
                    {
                        "type": "数据异常",
                        "category": "DATA",
                        "suggestion": (
                            f"{len(blocked_courses)} 门课程（如 "
                            f"{'、'.join(blocked_courses[:3])}）因上游先修异常无法修读，"
                            f"修复课程库后可自动恢复。"
                        ),
                    }
                )
        else:
            checks.append(
                {"name": "数据完整性", "passed": True, "detail": "先修图无环"}
            )

        # ---------- 校验 1：先修关系 ----------
        prereq_issues = []
        for idx, sem in enumerate(semesters):
            for c in sem["courses"]:
                for p in parse_prereqs(c):
                    if p in passed:
                        continue
                    if p not in course_sem:
                        # 先修课既没修也没排，属于漏排
                        prereq_issues.append(
                            {
                                "type": "先修缺失",
                                "category": "DATA",
                                "course_id": c["course_id"],
                                "course_name": c["name"],
                                "semester": sem["semester"],
                                "suggestion": f"先修课 {p} 未修读也未排入计划，需补排",
                            }
                        )
                        continue
                    if course_sem[p] >= idx:
                        prereq_issues.append(
                            {
                                "type": "先修顺序错误",
                                "category": "PLANNER_BUG",
                                "course_id": c["course_id"],
                                "course_name": c["name"],
                                "semester": sem["semester"],
                                "suggestion": (
                                    f"先修课 {p} 排在 {semesters[course_sem[p]]['semester']}，"
                                    f"不早于本课程，需将 {c['course_id']} 后移"
                                ),
                            }
                        )
        checks.append(
            {
                "name": "先修关系",
                "passed": not prereq_issues,
                "detail": "全部满足" if not prereq_issues else f"{len(prereq_issues)} 项冲突",
            }
        )
        issues.extend(prereq_issues)

        # ---------- 校验 2：学分上限 ----------
        credit_issues = []
        for sem in semesters:
            if sem["total_credits"] > MAX_CREDITS_PER_SEMESTER:
                credit_issues.append(
                    {
                        "type": "学分超限",
                        "category": "PLANNER_BUG",
                        "semester": sem["semester"],
                        "suggestion": (
                            f"{sem['semester']} 共 {sem['total_credits']} 学分，"
                            f"超过 {MAX_CREDITS_PER_SEMESTER} 学分上限，需后移部分课程"
                        ),
                    }
                )
        checks.append(
            {
                "name": "学分上限",
                "passed": not credit_issues,
                "detail": (
                    f"每学期 ≤ {MAX_CREDITS_PER_SEMESTER} 学分"
                    if not credit_issues
                    else f"{len(credit_issues)} 个学期超限"
                ),
            }
        )
        issues.extend(credit_issues)

        # ---------- 校验 3：毕业达成 ----------
        planned_credits = sum(sem["total_credits"] for sem in semesters)
        projected = profile["credits_earned"] + planned_credits
        required = profile["credits_required"]
        gap_after = round(required - projected, 1)

        achieved_issues = []
        if gap_after > 0:
            achieved_issues.append(
                {
                    "type": "毕业学分不足",
                    "category": "INFEASIBLE",
                    "suggestion": (
                        f"计划完成后总学分 {round(projected, 1)}，"
                        f"距毕业要求 {required} 还差 {gap_after} 学分"
                    ),
                }
            )
        checks.append(
            {
                "name": "毕业达成",
                "passed": gap_after <= 0,
                "detail": (
                    f"计划完成后 {round(projected, 1)}/{required} 学分"
                    + ("" if gap_after <= 0 else f"，缺口 {gap_after}")
                ),
            }
        )
        issues.extend(achieved_issues)

        # ---------- 校验 4：开课学期 ----------
        offered_issues = []
        for idx, sem in enumerate(semesters):
            term = sem["semester"].split("-")[-1]
            for c in sem["courses"]:
                offered = (c.get("semester_offered") or "1,2").strip()
                allowed = {s.strip() for s in offered.split(",") if s.strip()}
                if term not in allowed and "1,2" not in allowed:
                    offered_issues.append(
                        {
                            "type": "开课学期不符",
                            "category": "PLANNER_BUG",
                            "course_id": c["course_id"],
                            "course_name": c["name"],
                            "semester": sem["semester"],
                            "suggestion": (
                                f"{c['name']} 仅在学期 {offered} 开设，"
                                f"不在 {sem['semester']}，需调整学期"
                            ),
                        }
                    )
        checks.append(
            {
                "name": "开课学期",
                "passed": not offered_issues,
                "detail": "全部符合" if not offered_issues else f"{len(offered_issues)} 项不符",
            }
        )
        issues.extend(offered_issues)

        # ---------- 校验 5：重复修读 ----------
        seen: dict[str, str] = {}
        dup_issues = []
        for sem in semesters:
            for c in sem["courses"]:
                cid = c["course_id"]
                if cid in seen:
                    dup_issues.append(
                        {
                            "type": "重复排课",
                            "category": "PLANNER_BUG",
                            "course_id": cid,
                            "course_name": c["name"],
                            "suggestion": f"{c['name']} 同时排在 {seen[cid]} 和 {sem['semester']}",
                        }
                    )
                else:
                    seen[cid] = sem["semester"]
        checks.append(
            {
                "name": "重复修读",
                "passed": not dup_issues,
                "detail": "无重复" if not dup_issues else f"{len(dup_issues)} 门重复",
            }
        )
        issues.extend(dup_issues)

        # ---------- 校验 6：模块达成 ----------
        module_issues = []
        planned_by_module: dict[str, float] = {}
        for sem in semesters:
            for c in sem["courses"]:
                planned_by_module[c["module"]] = (
                    planned_by_module.get(c["module"], 0.0) + c["credits"]
                )
        for m in diagnosis["modules"]:
            projected_module = m["earned"] + planned_by_module.get(m["module"], 0.0)
            if projected_module + 1e-6 < m["required"]:
                module_issues.append(
                    {
                        "type": "模块学分不足",
                        "category": "INFEASIBLE",
                        "module": m["module"],
                        "suggestion": (
                            f"{m['module']} 计划完成后 {round(projected_module, 1)} 学分，"
                            f"要求 {m['required']} 学分"
                        ),
                    }
                )
        checks.append(
            {
                "name": "模块达成",
                "passed": not module_issues,
                "detail": (
                    "各模块达标" if not module_issues else f"{len(module_issues)} 个模块不足"
                ),
            }
        )
        issues.extend(module_issues)

        # ---------- 校验 7：完整性（completeness） ----------
        # 关键区分：前 6 项是「合法性」——已排入的课是否合规；
        # 这一项是「完整性」——该排的课是否都排了。
        #
        # 只有合法性没有完整性，会出现「6 项全部通过」但实际有课排不进
        # 的自相矛盾结论。两者必须分开报告：局部合法 ≠ 整体完成。
        impossible = plan.get("impossible", [])
        planned_ids = {
            c["course_id"] for sem in semesters for c in sem["courses"]
        }
        pending_ids = set()
        # 待修 = 全部课程 - 已通过（与规划器口径一致）
        from ..tools.course_tools import get_all_courses

        for c in get_all_courses():
            if c["course_id"] not in passed:
                pending_ids.add(c["course_id"])

        missing = sorted(pending_ids - planned_ids)
        completeness_issues = []
        if missing:
            names = [
                c["name"] for c in impossible if c.get("course_id") in missing
            ][:5]
            completeness_issues.append(
                {
                    "type": "课程未全部排入",
                    "category": "COMPLETENESS",
                    "suggestion": (
                        f"应排 {len(pending_ids)} 门，实排 "
                        f"{len(pending_ids) - len(missing)} 门，"
                        f"缺 {len(missing)} 门"
                        + (f"（{'、'.join(names)}）" if names else "")
                        + "。此项与「合法性校验」是两个维度："
                        "已排入的课程可能全部合规，但整体未完成。"
                    ),
                }
            )
        checks.append(
            {
                "name": "完整性",
                "passed": not completeness_issues,
                "detail": (
                    f"应排 {len(pending_ids)} 门，全部排入"
                    if not completeness_issues
                    else f"应排 {len(pending_ids)} 门，缺 {len(missing)} 门"
                ),
            }
        )
        issues.extend(completeness_issues)

        # 只有"可修复"的问题才触发重排，避免无效循环
        fixable_types = {"先修顺序错误", "学分超限", "开课学期不符", "重复排课"}
        fixable = [i for i in issues if i.get("type") in fixable_types]

        # ---------- 根因诊断 ----------
        # 关键区分："毕业学分不足"是症状，"没有学期可放"才是根因。
        # 直接展示"差 N 学分"会让人误以为多修就行，实际上是无处可排。
        root_cause = self._diagnose_root_cause(
            semesters, profile, diagnosis, issues, plan
        )

        context["validation"] = {
            "passed": len(issues) == 0,
            "checks": checks,
            "issues": issues,
            "fixable_count": len(fixable),
            "projected_credits": round(projected, 1),
            "gap_after_plan": gap_after,
            "root_cause": root_cause,
        }

        # summary 用动态计数，避免校验项增减后文案与实际不符
        total_checks = len(checks)
        if not issues:
            summary = f"{total_checks} 项校验全部通过"
        else:
            passed_checks = sum(1 for c in checks if c["passed"])
            summary = (
                f"{total_checks} 项校验通过 {passed_checks} 项，"
                f"{len(issues)} 项问题（{len(fixable)} 项可自动修正）"
            )
        return {"summary": summary}

    # ------------------------------------------------------------------
    def _diagnose_root_cause(
        self,
        semesters: list[dict[str, Any]],
        profile: dict[str, Any],
        diagnosis: dict[str, Any],
        issues: list[dict[str, Any]],
        plan: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """区分症状与根因，产出可读的因果链和可行动项。

        核心判断：如果"毕业学分不足"，要问的是——
        是"没课可修"，还是"有课但没学期可放"？后者才是真不可行。
        """
        plan = plan or {}
        # 排不进去的课程（来自规划器的 impossible 列表），这才是"无学期可放"的证据
        impossible = plan.get("impossible", [])
        impossible_count = len(impossible)
        blocked_names = [c.get("name", "") for c in impossible]

        # 统计每学期负载，找出瓶颈学期
        loads = [
            {"semester": s["semester"], "credits": s["total_credits"],
             "courses": len(s["courses"])}
            for s in semesters
        ]
        full_sems = [l for l in loads if l["credits"] >= MAX_CREDITS_PER_SEMESTER - 3]

        # 挂科传导分析：挂科课程是否为多条链的起点
        failed = profile.get("failed_courses", [])
        failed_names = [f["name"] for f in failed]

        gap_after = round(
            profile["credits_required"]
            - (profile["credits_earned"]
               + sum(s["total_credits"] for s in semesters)),
            1,
        )

        if not issues:
            return {
                "type": "none",
                "title": "计划可执行",
                "cause": "",
                "chain": [],
                "actions": [],
            }

        # 类型判定
        if failed and gap_after > 0 and impossible_count > 0:
            rc_type = "retake_cascade"
            title = "挂科导致下游时间窗塌缩"
            cause = (
                f"{'、'.join(failed_names)} 未通过，需要重修。"
                f"该课程是多门后续课程的先修，重修占用了当前学期的学分与课程槽，"
                f"导致下游 {impossible_count} 门课程被推后，最终超出剩余学期容量。"
            )
        elif gap_after > 0 and impossible_count > 0:
            rc_type = "capacity"
            title = "剩余学期容量不足"
            cause = (
                f"剩余 {len(semesters)} 个学期，受先修关系和开课学期限制，"
                f"{impossible_count} 门课程无法找到可排学期。"
                f"这不是「少修了 N 学分」，而是「没有学期可以放」。"
            )
        elif gap_after > 0:
            rc_type = "credits"
            title = "学分总量不足"
            cause = f"计划完成后仍差 {gap_after} 学分。"
        else:
            rc_type = "other"
            title = "存在其他约束冲突"
            cause = "详见问题清单。"

        # 因果链（面向学生和评委，逐步展开）
        chain: list[str] = []
        if failed:
            for f in failed:
                chain.append(
                    f"{f['name']}（{f['score']} 分，未通过）需重修"
                )
        if full_sems:
            worst = max(full_sems, key=lambda x: x["credits"])
            chain.append(
                f"{worst['semester']} 已排 {worst['credits']} 学分，"
                f"接近 {MAX_CREDITS_PER_SEMESTER} 学分上限"
            )
        if impossible_count:
            chain.append(f"导致 {impossible_count} 门下游课程无学期可排")
        if gap_after > 0:
            chain.append(f"最终毕业学分缺口 {gap_after} 学分")

        # 可行动项
        actions: list[str] = []
        if rc_type == "retake_cascade" and failed:
            actions.append(
                f"暑期重修 {failed[0]['name']}，提前一个窗口完成，下游链可恢复"
            )
            actions.append("延毕一学期，为下游课程释放完整学期")
            actions.append("申请替代课程或学分认定（需院系审批）")
        elif rc_type == "capacity":
            actions.append("延毕一学期，增加可用学期")
            actions.append("申请提高某学期学分上限（需教学院长审批）")
            actions.append("调整专业选修方向，选择开课窗口更宽的课程")
        elif rc_type == "credits":
            actions.append("增加每学期修读学分")
            actions.append("选修开课窗口更灵活的课程")

        return {
            "type": rc_type,
            "title": title,
            "cause": cause,
            "chain": chain,
            "actions": actions,
            "blocked_courses": blocked_names[:10],
            "bottleneck_semesters": [
                {"semester": l["semester"], "credits": l["credits"]}
                for l in full_sems
            ],
        }
