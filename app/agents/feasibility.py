"""可行性判定：三态输出 + 可验算的证明。

背景
----
排课算法是贪心的。贪心有个根本缺陷：它排不出时，你无法区分
「问题真的不可行」和「启发式没找到解」。把两者混为一谈会导致
把算法缺陷误报成客观事实。

解法是**三态输出**，而不是二态：
    FEASIBLE   找到可行解
    INFEASIBLE 已证明无解，附带可手算验证的证明
    UNKNOWN    未能判定（预算耗尽）

以及**由廉价到昂贵的四层判定**，每层都是 sound 下界
（只会漏判，不会把可行误判成不可行）：

1. 算术下界        —— 总学分 > 总容量，一秒判死
2. 窗口容量下界    —— 只在单一季节开课的课，超出该季节容量
3. 先修链长度下界  —— 链长 > 剩余学期数
4. Hall 容量条件   —— 学期子集容量不足（捕获「单学期都放得下但联合放不下」）

前三层纯算术，覆盖绝大多数极端情况；第四层枚举 2^n 个子集，
3 个学期只有 8 种，成本可忽略。
"""
from __future__ import annotations

from itertools import combinations
from typing import Any

MAX_CREDITS_PER_SEMESTER = 24

# 证明类型
CREDIT_SHORTAGE = "CREDIT_SHORTAGE"
WINDOW_CAPACITY = "WINDOW_CAPACITY"
CHAIN_TOO_LONG = "CHAIN_TOO_LONG"
HALL_VIOLATION = "HALL_VIOLATION"

PROOF_TEXT = {
    CREDIT_SHORTAGE: "总学分需求超过全部学期容量之和",
    WINDOW_CAPACITY: "仅在单一季节开课的课程超出该季节容量",
    CHAIN_TOO_LONG: "先修链长度超过剩余学期数",
    HALL_VIOLATION: "某些课程只能落在同一批学期，但这些学期容量不足",
}


def _season_of(semester_label: str) -> str:
    return semester_label.split("-")[-1]


def check_credit_lower_bound(
    pending: list[dict[str, Any]], semesters: list[str]
) -> dict[str, Any] | None:
    """第一层：总学分 > 总容量 → 不可行。"""
    need = sum(c.get("credits", 0) for c in pending)
    capacity = len(semesters) * MAX_CREDITS_PER_SEMESTER
    if need > capacity + 1e-6:
        return {
            "type": CREDIT_SHORTAGE,
            "detail": (
                f"待修 {round(need, 1)} 学分，"
                f"剩余 {len(semesters)} 学期 × {MAX_CREDITS_PER_SEMESTER} 学分"
                f" = {capacity} 学分容量，缺口 {round(need - capacity, 1)} 学分"
            ),
            "verifiable": True,
        }
    return None


def check_window_capacity(
    pending: list[dict[str, Any]], semesters: list[str]
) -> dict[str, Any] | None:
    """第二层：仅在单一季节开课的课程，超出该季节容量。

    例如所有「仅秋季」课程共 30 学分，而剩余只有 1 个秋季学期（容量 24），
    则无论怎么排都不可能放下。
    """
    season_capacity: dict[str, int] = {}
    for s in semesters:
        season = _season_of(s)
        season_capacity[season] = season_capacity.get(season, 0) + MAX_CREDITS_PER_SEMESTER

    season_need: dict[str, float] = {}
    for c in pending:
        offered = str(c.get("semester_offered", "1,2")).strip()
        seasons = {t.strip() for t in offered.split(",") if t.strip()}
        # 只在单一季节开课，且该季节明确
        if len(seasons) == 1:
            season = next(iter(seasons))
            season_need[season] = season_need.get(season, 0) + c.get("credits", 0)

    for season, need in season_need.items():
        cap = season_capacity.get(season, 0)
        if need > cap + 1e-6:
            label = "秋季" if season == "1" else "春季" if season == "2" else season
            return {
                "type": WINDOW_CAPACITY,
                "detail": (
                    f"仅{label}开课的课程共 {round(need, 1)} 学分，"
                    f"但剩余只有 {cap // MAX_CREDITS_PER_SEMESTER} 个{label}学期，"
                    f"容量 {cap} 学分"
                ),
                "verifiable": True,
            }
    return None


def check_chain_length(
    pending: list[dict[str, Any]],
    passed: set[str],
    deadlines: dict[str, int],
    semesters: list[str],
) -> dict[str, Any] | None:
    """第三层：先修链长度 > 剩余学期数。

    复用已有的 latest-start 计算：若某门课的 deadline 为 -1，
    说明它的下游已占满所有可用学期，链长超出容量。

    注意：deadline 为 -1 的课程本身未必是排不进去的那门——
    往往是它的下游先排不下。所以 detail 里要同时列出
    「链上超限的课」和「实际受影响的下游」，避免两处说法不一致。
    """
    broken = [cid for cid, dl in deadlines.items() if dl < 0]
    if not broken:
        return None

    # 找出这些课的下游（实际排不进去的往往是它们）
    from ..tools.course_tools import get_all_courses, parse_prereqs

    dependents: dict[str, list[str]] = {}
    for c in get_all_courses():
        for p in parse_prereqs(c):
            dependents.setdefault(p, []).append(c["course_id"])

    affected: list[str] = []
    stack = list(broken)
    seen = set(broken)
    while stack:
        cur = stack.pop()
        for d in dependents.get(cur, []):
            if d not in seen:
                seen.add(d)
                affected.append(d)
                stack.append(d)

    detail = (
        f"{len(broken)} 门课程的先修链超出剩余 {len(semesters)} 个学期"
        f"（{'、'.join(broken[:3])}）"
    )
    if affected:
        detail += f"，连带影响其下游 {len(affected)} 门（{'、'.join(affected[:3])}）"

    return {
        "type": CHAIN_TOO_LONG,
        "detail": detail,
        "courses": broken[:10],
        "affected": affected[:10],
        "verifiable": True,
    }


def check_hall_condition(
    pending: list[dict[str, Any]], semesters: list[str]
) -> dict[str, Any] | None:
    """第四层：Hall 容量条件（容量推广版）。

    枚举学期子集 T，取「可行学期完全被 T 包含」的课程集合 S_T，
    若 S_T 的学分和 > T 的容量和，则不可行。

    这一层能捕获「每个单学期都放得下，但两个学期加起来不够」的情况，
    是前三层漏掉的盲区。3 个学期只有 2^3-1 = 7 个子集，成本可忽略。
    """
    n = len(semesters)
    if n == 0 or n > 12:  # 子集枚举上限保护
        return None

    # 每门课的可行学期集合
    domains: dict[str, set[int]] = {}
    for c in pending:
        cid = c["course_id"]
        offered = str(c.get("semester_offered", "1,2")).strip()
        seasons = {t.strip() for t in offered.split(",") if t.strip()}
        dom = {
            i for i, s in enumerate(semesters)
            if "1,2" in offered or _season_of(s) in seasons
        }
        domains[cid] = dom

    credits = {c["course_id"]: c.get("credits", 0) for c in pending}

    for size in range(1, n + 1):
        for subset in combinations(range(n), size):
            subset_set = set(subset)
            # 可行学期完全被 subset 包含的课程
            confined = [
                cid for cid, dom in domains.items()
                if dom and dom.issubset(subset_set)
            ]
            if not confined:
                continue
            need = sum(credits[cid] for cid in confined)
            cap = size * MAX_CREDITS_PER_SEMESTER
            if need > cap + 1e-6:
                labels = [semesters[i] for i in subset]
                return {
                    "type": HALL_VIOLATION,
                    "detail": (
                        f"{len(confined)} 门课程只能落在 "
                        f"{'、'.join(labels)} 这 {size} 个学期，"
                        f"共 {round(need, 1)} 学分，超出容量 {cap} 学分"
                    ),
                    "courses": confined[:10],
                    "semesters": labels,
                    "verifiable": True,
                }
    return None


def assess_feasibility(
    pending: list[dict[str, Any]],
    passed: set[str],
    deadlines: dict[str, int],
    semesters: list[str],
) -> dict[str, Any]:
    """四层判定，返回三态结果。

    返回结构：
        {
            "status": "FEASIBLE" | "INFEASIBLE" | "UNKNOWN",
            "proof": {...} | None,      # INFEASIBLE 时必有
            "checked_layers": [...],    # 跑了哪几层，便于追溯
        }
    """
    layers_checked: list[str] = []

    checks = [
        ("credit_lower_bound", lambda: check_credit_lower_bound(pending, semesters)),
        ("window_capacity", lambda: check_window_capacity(pending, semesters)),
        ("chain_length", lambda: check_chain_length(pending, passed, deadlines, semesters)),
        ("hall_condition", lambda: check_hall_capacity_wrapper(pending, semesters)),
    ]

    for name, fn in checks:
        layers_checked.append(name)
        result = fn()
        if result:
            return {
                "status": "INFEASIBLE",
                "proof": {**result, "layer": name, "text": PROOF_TEXT.get(result["type"], "")},
                "checked_layers": layers_checked,
            }

    # 四层都过：不能证明不可行。
    # 注意：这不等于「一定可行」——贪心仍可能排不出。
    # 所以状态是 UNKNOWN 而不是 FEASIBLE，避免把「没证明不可行」
    # 误说成「已证明可行」。
    return {
        "status": "UNKNOWN",
        "proof": None,
        "checked_layers": layers_checked,
        "note": "四层下界均未证明不可行；若实际排不出，属启发式局限而非问题不可行",
    }


def check_hall_capacity_wrapper(
    pending: list[dict[str, Any]], semesters: list[str]
) -> dict[str, Any] | None:
    return check_hall_condition(pending, semesters)
