"""课程相关工具：Agent 通过工具查询，不靠 LLM 编造课程数据。"""
from __future__ import annotations

from typing import Any

from ..db import get_conn


def get_all_courses() -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM courses ORDER BY course_id").fetchall()
    return [dict(r) for r in rows]


def get_course(course_id: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM courses WHERE course_id = ?", (course_id,)
        ).fetchone()
    return dict(row) if row else None


def parse_prereqs(course: dict[str, Any]) -> list[str]:
    """兼容两种形态：数据库里的逗号分隔字符串，以及计划里的已解析列表。"""
    raw = course.get("prerequisites")
    if isinstance(raw, list):
        return [str(p).strip() for p in raw if str(p).strip()]
    if not raw:
        return []
    return [p.strip() for p in str(raw).split(",") if p.strip()]


def get_prereq_chain(course_id: str, depth: int = 3) -> dict[str, Any]:
    """递归查询先修链，返回树状结构。"""
    course = get_course(course_id)
    if not course:
        return {}

    def walk(cid: str, level: int) -> dict[str, Any]:
        c = get_course(cid)
        if not c:
            return {"course_id": cid, "name": cid, "missing": True}
        node = {
            "course_id": c["course_id"],
            "name": c["name"],
            "credits": c["credits"],
            "module": c["module"],
            "children": [],
        }
        if level < depth:
            for p in parse_prereqs(c):
                node["children"].append(walk(p, level + 1))
        return node

    return walk(course_id, 0)


def get_requirements(major: str) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM curriculum_requirements WHERE major = ?", (major,)
        ).fetchall()
    return [dict(r) for r in rows]


def get_student(student_id: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM students WHERE student_id = ?", (student_id,)
        ).fetchone()
    return dict(row) if row else None


def get_transcript(student_id: str) -> list[dict[str, Any]]:
    """成绩单，附带课程名、学分、模块。"""
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT t.course_id, t.score, t.semester, t.status,
                   c.name, c.credits, c.module, c.difficulty, c.prerequisites
            FROM transcripts t
            JOIN courses c ON c.course_id = t.course_id
            WHERE t.student_id = ?
            ORDER BY t.semester, t.course_id
            """,
            (student_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def score_to_gpa(score: float) -> float:
    """4.0 制绩点换算。"""
    if score >= 90:
        return 4.0
    if score >= 85:
        return 3.7
    if score >= 82:
        return 3.3
    if score >= 78:
        return 3.0
    if score >= 75:
        return 2.7
    if score >= 72:
        return 2.3
    if score >= 68:
        return 2.0
    if score >= 64:
        return 1.5
    if score >= 60:
        return 1.0
    return 0.0


def detect_cycles(courses: list[dict[str, Any]]) -> list[list[str]]:
    """检测先修关系中的环。返回环路径列表。"""
    graph: dict[str, list[str]] = {
        c["course_id"]: parse_prereqs(c) for c in courses
    }
    WHITE, GRAY, BLACK = 0, 1, 2
    color = {cid: WHITE for cid in graph}
    cycles: list[list[str]] = []
    stack: list[str] = []

    def dfs(node: str) -> None:
        color[node] = GRAY
        stack.append(node)
        for nxt in graph.get(node, []):
            if nxt not in color:
                continue
            if color[nxt] == GRAY:
                idx = stack.index(nxt)
                cycles.append(stack[idx:] + [nxt])
            elif color[nxt] == WHITE:
                dfs(nxt)
        stack.pop()
        color[node] = BLACK

    for cid in graph:
        if color[cid] == WHITE:
            dfs(cid)
    return cycles


def classify_cycle_nodes(
    courses: list[dict[str, Any]],
) -> tuple[set[str], set[str]]:
    """区分「环内节点」与「环的后继」。

    为什么必须分开：Kahn 拓扑排序的 residual 集合 = 环内节点 + 环的所有后继。
    如果把 residual 整片当成环报出去，会误报一批数据其实正常的课程。

    返回 (cycle_nodes, blocked_nodes)：
    - cycle_nodes：先修关系自相矛盾，数据错误，不应进入排课
    - blocked_nodes：本身数据正常，但因上游在环内而永远无法满足先修
    """
    cycles = detect_cycles(courses)
    cycle_nodes: set[str] = set()
    for cyc in cycles:
        # detect_cycles 返回的路径首尾重复，去掉末尾
        cycle_nodes.update(cyc[:-1] if len(cyc) > 1 else cyc)

    if not cycle_nodes:
        return set(), set()

    # 反向邻接表：课程 -> 依赖它的课程
    dependents: dict[str, list[str]] = {c["course_id"]: [] for c in courses}
    for c in courses:
        for p in parse_prereqs(c):
            if p in dependents:
                dependents[p].append(c["course_id"])

    # 从环内节点沿下游级联标记受阻
    blocked: set[str] = set()
    stack = list(cycle_nodes)
    while stack:
        cur = stack.pop()
        for d in dependents.get(cur, []):
            if d not in cycle_nodes and d not in blocked:
                blocked.add(d)
                stack.append(d)

    return cycle_nodes, blocked
