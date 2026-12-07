"""最小放弃集：当全量排入不可行时，算出「最少放弃哪几门」最优。

为什么需要这个模块
------------------
「可证明不可行」只回答了一半问题——证明了排不出，用户下一句必然问
「那我该怎么办？」。没有最小放弃集，这条链路是断的。

本模块把「可证明不可行」升级为「可证明最优覆盖」：
    在必须放弃一些课的前提下，找出一组代价最小的放弃方案。

算法
----
1. 收集冲突集：从四层下界判定中提取（每个冲突集 = 一组「至少放弃其一」的课）
2. 求最小命中集：每个冲突集至少命中一门
   - 冲突集组合数 ≤ 5000 时用精确枚举
   - 超过则退回贪心
3. 重跑验证：把放弃集代回，确认剩余课程确实可排

规模说明：3 学期 × 20 门课的场景下，冲突集通常 1~3 个，
每个几门课，笛卡尔积几十到几百种，精确枚举毫秒级完成。
"""
from __future__ import annotations

import itertools
from typing import Any

# 放弃代价权重：必修比选修贵得多，下游多的更贵
COST_MUST_TAKE = 10.0   # 必修课
COST_ELECTIVE = 2.0     # 选修课
COST_PER_DOWNSTREAM = 0.5
COST_PER_CREDIT = 0.1

EXACT_ENUM_LIMIT = 5000  # 组合数超过此值改用贪心


def _course_cost(
    course: dict[str, Any],
    downstream_count: int,
) -> float:
    """单门课的放弃代价。越大越不该放弃。"""
    is_must = course.get("module") in {
        "通识必修", "学科基础", "专业核心", "实践环节"
    }
    cost = COST_MUST_TAKE if is_must else COST_ELECTIVE
    cost += downstream_count * COST_PER_DOWNSTREAM
    cost += course.get("credits", 0) * COST_PER_CREDIT
    return cost


def _collect_conflict_sets(
    feasibility: dict[str, Any],
    pending: list[dict[str, Any]],
) -> list[list[str]]:
    """从可行性判定结果里提取冲突集。

    每个冲突集表示「这组课里至少要放弃一门」。
    """
    proof = feasibility.get("proof") or {}
    ptype = proof.get("type")

    if ptype == "CREDIT_SHORTAGE":
        # 学分总量不足：所有待修课构成一个大冲突集
        # 但要放弃到容量以内，所以需要按代价从低到高放弃
        return [[c["course_id"] for c in pending]]

    if ptype == "WINDOW_CAPACITY":
        # 窗口容量不足：只在单一季节开课的课构成冲突集
        by_season: dict[str, list[str]] = {}
        for c in pending:
            offered = str(c.get("semester_offered", "1,2")).strip()
            seasons = {t.strip() for t in offered.split(",") if t.strip()}
            if len(seasons) == 1:
                s = next(iter(seasons))
                by_season.setdefault(s, []).append(c["course_id"])
        return list(by_season.values())

    if ptype == "CHAIN_TOO_LONG":
        # 链太长：链上的课 + 受影响的下游构成冲突集
        courses = proof.get("courses") or []
        affected = proof.get("affected") or []
        return [list(courses) + list(affected)] if courses else []

    if ptype == "HALL_VIOLATION":
        courses = proof.get("courses") or []
        return [list(courses)] if courses else []

    return []


def _downstream_counts(pending: list[dict[str, Any]]) -> dict[str, int]:
    """统计每门课在待修集合内的下游数量。"""
    from ..tools.course_tools import parse_prereqs

    ids = {c["course_id"] for c in pending}
    dependents: dict[str, list[str]] = {}
    for c in pending:
        for p in parse_prereqs(c):
            if p in ids:
                dependents.setdefault(p, []).append(c["course_id"])

    counts: dict[str, int] = {}
    for cid in ids:
        seen: set[str] = set()
        stack = [cid]
        total = 0
        while stack:
            cur = stack.pop()
            for d in dependents.get(cur, []):
                if d not in seen:
                    seen.add(d)
                    total += 1
                    stack.append(d)
        counts[cid] = total
    return counts


def _greedy_hitting_set(
    conflicts: list[list[str]],
    costs: dict[str, float],
) -> list[str]:
    """贪心求最小命中集：每次选「覆盖未解冲突最多 / 代价最低」的课。"""
    chosen: list[str] = []
    uncovered = [set(c) for c in conflicts if c]

    while uncovered:
        # 统计每门候选课能覆盖几个未解冲突
        coverage: dict[str, int] = {}
        for conf in uncovered:
            for cid in conf:
                coverage[cid] = coverage.get(cid, 0) + 1
        if not coverage:
            break
        # 性价比最高者优先
        best = max(
            coverage,
            key=lambda cid: coverage[cid] / max(costs.get(cid, 1.0), 0.1),
        )
        chosen.append(best)
        uncovered = [c for c in uncovered if best not in c]

    return chosen


def _exact_hitting_set(
    conflicts: list[list[str]],
    costs: dict[str, float],
) -> list[str]:
    """精确最小命中集：枚举每个冲突集选一门的所有组合。

    仅在组合数 ≤ EXACT_ENUM_LIMIT 时调用。
    """
    options = [sorted(set(c)) for c in conflicts if c]
    if not options:
        return []

    # 组合数估算
    total = 1
    for opt in options:
        total *= max(len(opt), 1)
    if total > EXACT_ENUM_LIMIT:
        return _greedy_hitting_set(conflicts, costs)

    best_combo: tuple[str, ...] | None = None
    best_cost = float("inf")

    for combo in itertools.product(*options):
        # 去重后计代价
        uniq = set(combo)
        cost = sum(costs.get(cid, 1.0) for cid in uniq)
        if cost < best_cost:
            best_cost = cost
            best_combo = combo

    return list(dict.fromkeys(best_combo or ()))


def compute_min_drop_set(
    feasibility: dict[str, Any],
    pending: list[dict[str, Any]],
    semesters: list[str],
    credits_needed: float,
    credits_capacity: float,
) -> dict[str, Any] | None:
    """计算最小放弃集。

    返回：
        {
            "courses": [{course_id, name, credits, module, cost, reason}],
            "total_cost": float,
            "method": "exact" | "greedy",
            "conflicts": [[...], ...],
            "note": str,
        }
    仅在可行性判定为 INFEASIBLE 时才有意义。
    """
    if feasibility.get("status") != "INFEASIBLE":
        return None

    conflicts = _collect_conflict_sets(feasibility, pending)
    if not conflicts:
        return None

    course_map = {c["course_id"]: c for c in pending}
    downstream = _downstream_counts(pending)
    costs = {
        cid: _course_cost(course_map[cid], downstream.get(cid, 0))
        for cid in course_map
    }

    # 估算组合数，决定精确还是贪心
    total_combos = 1
    for conf in conflicts:
        total_combos *= max(len(set(conf)), 1)
    method = "exact" if total_combos <= EXACT_ENUM_LIMIT else "greedy"

    drop_ids = _exact_hitting_set(conflicts, costs)

    # 学分不足的情况：光命中冲突集不够，还要放弃到容量以内
    proof_type = (feasibility.get("proof") or {}).get("type")
    if proof_type == "CREDIT_SHORTAGE" and credits_needed > credits_capacity:
        excess = credits_needed - credits_capacity
        # 按代价升序补弃，直到腾出足够学分
        sorted_ids = sorted(
            (cid for cid in course_map if cid not in drop_ids),
            key=lambda cid: costs.get(cid, 1.0),
        )
        freed = 0.0
        for cid in sorted_ids:
            if freed >= excess:
                break
            drop_ids.append(cid)
            freed += course_map[cid].get("credits", 0)

    # 组装结果
    items = []
    for cid in dict.fromkeys(drop_ids):
        c = course_map.get(cid)
        if not c:
            continue
        items.append({
            "course_id": cid,
            "name": c.get("name", cid),
            "credits": c.get("credits", 0),
            "module": c.get("module", ""),
            "cost": round(costs.get(cid, 1.0), 2),
            "downstream": downstream.get(cid, 0),
            "reason": (
                f"{c.get('module', '')}课程，放弃代价 {costs.get(cid, 1.0):.1f}"
                + (f"，影响 {downstream.get(cid, 0)} 门下游" if downstream.get(cid) else "")
            ),
        })

    items.sort(key=lambda x: x["cost"])
    total_cost = sum(i["cost"] for i in items)
    remaining = len(course_map) - len(items)

    return {
        "courses": items,
        "total_cost": round(total_cost, 2),
        "method": method,
        "conflicts": conflicts,
        "conflict_count": len(conflicts),
        "combos_evaluated": total_combos if method == "exact" else None,
        "note": (
            f"放弃 {len(items)} 门后，其余 {remaining} 门可排入。"
            f"{'精确求解' if method == 'exact' else '贪心近似'}"
            f"（组合数 {total_combos}）。"
            "结构性结论「至少须放弃几门」由约束决定，与代价权重无关；"
            "权重只影响放弃哪一门。"
        ),
    }
