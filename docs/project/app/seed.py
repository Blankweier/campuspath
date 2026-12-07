"""演示数据生成：45 门课程 + 3 个学生 + 成绩单 + 培养方案 + 知识库。

可重复执行（先清空再写入），不手写 SQL。
"""
from __future__ import annotations

import random
from pathlib import Path

from .config import config
from .db import get_conn, init_db

MAJOR = "计算机科学与技术"

# (课程代码, 课程名, 学分, 模块, 开课学期, 先修, 难度, 学时)
COURSES: list[tuple] = [
    # ---------- 通识必修 10 门 ----------
    ("GE101", "思想道德与法治", 3, "通识必修", "1,2", "", 1, 48),
    ("GE102", "中国近现代史纲要", 3, "通识必修", "1,2", "", 1, 48),
    ("GE103", "马克思主义基本原理", 3, "通识必修", "1,2", "", 2, 48),
    ("GE104", "毛泽东思想和中国特色社会主义理论体系概论", 3, "通识必修", "1,2", "", 2, 48),
    ("GE105", "形势与政策", 2, "通识必修", "1,2", "", 1, 32),
    ("GE106", "大学英语I", 3, "通识必修", "1", "", 2, 48),
    ("GE107", "大学英语II", 3, "通识必修", "2", "GE106", 2, 48),
    ("GE108", "大学英语III", 3, "通识必修", "1", "GE107", 3, 48),
    ("GE109", "大学英语IV", 3, "通识必修", "2", "GE108", 3, 48),
    ("GE110", "体育I-IV", 4, "通识必修", "1,2", "", 1, 128),
    ("GE111", "大学语文", 2, "通识必修", "1,2", "", 1, 32),
    ("GE112", "军事理论", 2, "通识必修", "1", "", 1, 32),
    ("GE113", "大学生心理健康教育", 2, "通识必修", "1,2", "", 1, 32),
    # ---------- 学科基础 8 门 ----------
    ("MA101", "高等数学A1", 5, "学科基础", "1", "", 4, 80),
    ("MA102", "高等数学A2", 5, "学科基础", "2", "MA101", 4, 80),
    ("MA103", "线性代数", 3, "学科基础", "1", "MA101", 3, 48),
    ("MA104", "概率论与数理统计", 3, "学科基础", "2", "MA102", 4, 48),
    ("MA105", "离散数学", 3, "学科基础", "1", "MA103", 3, 48),
    ("CS101", "程序设计基础", 4, "学科基础", "1", "", 3, 64),
    ("CS102", "面向对象程序设计", 3, "学科基础", "2", "CS101", 3, 48),
    ("CS103", "计算机导论", 2, "学科基础", "1", "", 1, 32),
    # ---------- 专业核心 12 门 ----------
    ("CS201", "数据结构", 4, "专业核心", "1", "CS101,MA105", 4, 64),
    ("CS202", "计算机组成原理", 4, "专业核心", "2", "CS101", 4, 64),
    ("CS203", "操作系统", 4, "专业核心", "1", "CS201,CS202", 4, 64),
    ("CS204", "计算机网络", 3, "专业核心", "2", "CS201", 3, 48),
    ("CS205", "数据库原理", 3, "专业核心", "1", "CS201", 3, 48),
    ("CS206", "算法设计与分析", 3, "专业核心", "2", "CS201,MA105", 5, 48),
    ("CS207", "软件工程", 3, "专业核心", "1", "CS102", 3, 48),
    ("CS208", "编译原理", 3, "专业核心", "2", "CS206", 5, 48),
    ("CS209", "人工智能导论", 3, "专业核心", "1", "MA104,CS206", 4, 48),
    ("CS210", "机器学习", 3, "专业核心", "2", "CS209,MA104", 5, 48),
    ("CS211", "信息安全基础", 3, "专业核心", "1", "CS204", 3, 48),
    ("CS212", "计算机体系结构", 3, "专业核心", "2", "CS202", 4, 48),
    # ---------- 专业选修 8 门 ----------
    ("CS301", "深度学习", 3, "专业选修", "1", "CS210", 5, 48),
    ("CS302", "自然语言处理", 3, "专业选修", "2", "CS210", 5, 48),
    ("CS303", "计算机视觉", 3, "专业选修", "1", "CS210", 5, 48),
    ("CS304", "Web前端开发", 3, "专业选修", "1,2", "CS205", 2, 48),
    ("CS305", "后端服务开发", 3, "专业选修", "2", "CS205,CS204", 3, 48),
    ("CS306", "移动应用开发", 3, "专业选修", "1", "CS304", 3, 48),
    ("CS307", "大数据技术", 3, "专业选修", "2", "CS205", 4, 48),
    ("CS308", "云计算与分布式系统", 3, "专业选修", "1", "CS203,CS204", 4, 48),
    # ---------- 实践环节 4 门 ----------
    ("PR401", "程序设计综合实践", 2, "实践环节", "2", "CS101", 2, 2),
    ("PR402", "数据结构课程设计", 2, "实践环节", "2", "CS201", 3, 2),
    ("PR403", "数据库课程设计", 2, "实践环节", "2", "CS205", 3, 2),
    ("PR404", "毕业设计", 8, "实践环节", "1", "CS207", 5, 16),
    # ---------- 素质拓展 6 门 ----------
    ("QE501", "创新创业基础", 2, "素质拓展", "1,2", "", 1, 32),
    ("QE502", "职业发展与就业指导", 1, "素质拓展", "2", "", 1, 16),
    ("QE503", "艺术鉴赏", 1, "素质拓展", "1,2", "", 1, 16),
    ("QE504", "社会实践与志愿服务", 2, "素质拓展", "1,2", "", 1, 32),
    ("QE505", "学科竞赛与创新实践", 2, "素质拓展", "1,2", "", 2, 32),
    ("QE506", "中国传统文化概论", 2, "素质拓展", "1,2", "", 1, 32),
]

REQUIREMENTS = [
    ("通识必修", 36, None, "含思政、英语、体育"),
    ("学科基础", 28, None, "数学与程序设计基础"),
    ("专业核心", 39, None, "含毕业设计前置课程"),
    ("专业选修", 18, None, "至少选修 6 门"),
    ("实践环节", 14, None, "含毕业设计 8 学分"),
    ("素质拓展", 8, None, "创新创业、职业发展等"),
]

STUDENTS = [
    ("S2023001", "张三", MAJOR, "2023", "人工智能,前端开发", "考研"),
    ("S2023002", "李四", MAJOR, "2023", "后端开发,云计算", "就业"),
    ("S2024003", "王五", MAJOR, "2024", "算法竞赛,出国", "出国"),
]

# 当前学期统一为 2025-2026-1（大三上 / 大二上）
# 2023 级：已过 5 学期，剩余 3 学期（大三下、大四上、大四下）
# 2024 级：已过 3 学期，剩余 5 学期

# 张三：32 门，97 学分，无挂科，成绩中上
ZHANGSAN_PASSED = [
    # 大一上
    ("GE101", 88, "2023-2024-1"), ("GE102", 85, "2023-2024-1"),
    ("GE105", 91, "2023-2024-1"), ("GE106", 76, "2023-2024-1"),
    ("GE110", 86, "2023-2024-1"), ("MA101", 68, "2023-2024-1"),
    ("CS101", 92, "2023-2024-1"), ("CS103", 90, "2023-2024-1"),
    # 大一下
    ("GE103", 82, "2023-2024-2"), ("GE104", 79, "2023-2024-2"),
    ("GE107", 81, "2023-2024-2"), ("MA102", 65, "2023-2024-2"),
    ("MA103", 77, "2023-2024-2"), ("MA105", 83, "2023-2024-2"),
    ("CS102", 87, "2023-2024-2"),
    # 大二上
    ("GE108", 74, "2024-2025-1"), ("GE111", 85, "2024-2025-1"),
    ("CS201", 84, "2024-2025-1"), ("CS202", 78, "2024-2025-1"),
    ("QE501", 85, "2024-2025-1"),
    # 大二下
    ("CS204", 85, "2024-2025-2"), ("CS207", 83, "2024-2025-2"),
    ("CS304", 94, "2024-2025-2"), ("PR401", 90, "2024-2025-2"),
    ("GE112", 88, "2024-2025-2"),
    # 大三上
    ("MA104", 71, "2025-2026-1"), ("CS205", 88, "2025-2026-1"),
    ("CS209", 89, "2025-2026-1"), ("CS206", 76, "2025-2026-1"),
    ("CS211", 82, "2025-2026-1"), ("PR402", 86, "2025-2026-1"),
    ("GE113", 90, "2025-2026-1"),
]

# 李四：73 学分，数据结构挂科，进度落后（演示风险预警）
LISI_PASSED = [
    ("GE101", 80, "2023-2024-1"), ("GE102", 78, "2023-2024-1"),
    ("GE105", 85, "2023-2024-1"), ("GE106", 70, "2023-2024-1"),
    ("GE110", 82, "2023-2024-1"), ("MA101", 62, "2023-2024-1"),
    ("CS101", 76, "2023-2024-1"), ("CS103", 80, "2023-2024-1"),
    ("GE103", 75, "2023-2024-2"), ("GE104", 73, "2023-2024-2"),
    ("GE107", 72, "2023-2024-2"), ("MA102", 61, "2023-2024-2"),
    ("MA103", 70, "2023-2024-2"), ("MA105", 72, "2023-2024-2"),
    ("CS102", 74, "2023-2024-2"),
    ("GE108", 68, "2024-2025-1"), ("CS202", 67, "2024-2025-1"),
    ("QE501", 76, "2024-2025-1"),
    ("CS207", 68, "2024-2025-2"), ("CS304", 80, "2024-2025-2"),
    ("PR401", 78, "2024-2025-2"), ("GE111", 75, "2024-2025-2"),
    ("MA104", 65, "2025-2026-1"), ("GE112", 78, "2025-2026-1"),
]
# 数据结构挂科：阻断操作系统、数据库、算法、编译原理、人工智能等下游课程
LISI_FAILED = [("CS201", 52, "2025-2026-1")]

# 王五：58 学分，大一/大二进度正常，无挂科
WANGWU_PASSED = [
    ("GE101", 84, "2024-2025-1"), ("GE105", 88, "2024-2025-1"),
    ("GE106", 79, "2024-2025-1"), ("GE110", 90, "2024-2025-1"),
    ("MA101", 86, "2024-2025-1"), ("CS101", 91, "2024-2025-1"),
    ("CS103", 87, "2024-2025-1"),
    ("GE102", 81, "2024-2025-2"), ("GE103", 80, "2024-2025-2"),
    ("GE107", 82, "2024-2025-2"), ("MA102", 78, "2024-2025-2"),
    ("MA103", 88, "2024-2025-2"), ("MA105", 85, "2024-2025-2"),
    ("CS102", 88, "2024-2025-2"),
    ("GE104", 82, "2025-2026-1"), ("GE108", 80, "2025-2026-1"),
    ("CS201", 86, "2025-2026-1"), ("QE501", 82, "2025-2026-1"),
    ("CS202", 84, "2025-2026-1"), ("QE502", 88, "2025-2026-1"),
    ("MA104", 83, "2025-2026-1"), ("GE111", 85, "2025-2026-1"),
]


def _seed_courses(conn) -> int:
    conn.executemany(
        "INSERT OR REPLACE INTO courses "
        "(course_id,name,credits,module,semester_offered,prerequisites,difficulty,hours,description) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        [
            (cid, name, cr, mod, sem, pre, diff, hrs,
             f"{name}，{mod}课程，{cr}学分。")
            for cid, name, cr, mod, sem, pre, diff, hrs in COURSES
        ],
    )
    return len(COURSES)


def _seed_requirements(conn) -> int:
    conn.execute("DELETE FROM curriculum_requirements")
    conn.executemany(
        "INSERT INTO curriculum_requirements (major,module,required_credits,min_courses,note) "
        "VALUES (?,?,?,?,?)",
        [(MAJOR, mod, cr, mc, note) for mod, cr, mc, note in REQUIREMENTS],
    )
    return len(REQUIREMENTS)


def _seed_students(conn) -> int:
    conn.executemany(
        "INSERT OR REPLACE INTO students (student_id,name,major,grade,interests,goal) "
        "VALUES (?,?,?,?,?,?)",
        STUDENTS,
    )
    return len(STUDENTS)


def _seed_transcripts(conn) -> int:
    conn.execute("DELETE FROM transcripts")
    rows = []
    for sid, records in (
        ("S2023001", ZHANGSAN_PASSED),
        ("S2023002", LISI_PASSED),
        ("S2024003", WANGWU_PASSED),
    ):
        for cid, score, sem in records:
            rows.append((sid, cid, score, sem, "passed"))
    for cid, score, sem in LISI_FAILED:
        rows.append(("S2023002", cid, score, sem, "failed"))
    conn.executemany(
        "INSERT OR REPLACE INTO transcripts (student_id,course_id,score,semester,status) "
        "VALUES (?,?,?,?,?)",
        rows,
    )
    return len(rows)


def _seed_knowledge(conn) -> int:
    """把 kb_docs/ 下的 markdown 按标题层级 + 句子边界分块入库。"""
    from .rag.chunker import chunk_document

    conn.execute("DELETE FROM kb_documents")
    kb_dir = Path(config.KB_DIR)
    if not kb_dir.exists():
        return 0

    total = 0
    category_map = {
        "培养方案": "培养方案",
        "选课指南": "选课指南",
        "常见问题": "常见问题",
    }
    for path in sorted(kb_dir.glob("*.md")):
        title = path.stem
        category = "培养方案"
        for key, val in category_map.items():
            if key in title:
                category = val
                break
        text = path.read_text(encoding="utf-8")
        for idx, chunk in enumerate(chunk_document(text)):
            conn.execute(
                "INSERT INTO kb_documents "
                "(title,category,content,chunk_index,heading_path,parent_id) "
                "VALUES (?,?,?,?,?,?)",
                (title, category, chunk.text, idx,
                 chunk.heading_path, chunk.parent_id),
            )
            total += 1
    return total


def seed_all(force: bool = False) -> dict[str, int]:
    """初始化演示数据。

    幂等设计：整个 seed 在一个事务里完成，成功后才写入 seed_version。
    这样即使中途失败，数据库也不会留下「半初始化」状态——
    下次启动时版本标记不存在，会自动重跑。

    force=True 时无条件重新生成（用于开发调试）。
    """
    from .db import SCHEMA_VERSION, SEED_VERSION, is_seeded, set_meta

    init_db()

    if not force and is_seeded():
        return {"skipped": 1}

    with get_conn() as conn:
        stats = {
            "courses": _seed_courses(conn),
            "requirements": _seed_requirements(conn),
            "students": _seed_students(conn),
            "transcripts": _seed_transcripts(conn),
            "kb_chunks": _seed_knowledge(conn),
        }
        # 数据全部写入成功后才标记版本，保证事务原子性
        set_meta(conn, "seed_version", SEED_VERSION)
        set_meta(conn, "schema_version", SCHEMA_VERSION)
    return stats


if __name__ == "__main__":
    random.seed(42)
    result = seed_all(force=True)
    print("=" * 46)
    print("演示数据生成完成")
    print("=" * 46)
    for key, val in result.items():
        print(f"  {key:<16} {val:>6} 条")
    print("=" * 46)
    print(f"数据库位置: {config.DB_PATH}")
