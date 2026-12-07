"""启动前检查：数据库状态检测与自动修复。

设计要点（来自实际踩坑与评审）
------------------------------
1. **用版本标记判断，不用文件存在性**
   `if not exist xxx.db` 无法区分「空库」「半初始化的库」「旧版本库」。
   改为在 meta 表里存 seed_version，不匹配就重跑 seed。

2. **退出码语义极简**
   bat 的 `if errorlevel N` 是「≥ N」而非「== N」，用它做精细分派必然出错。
   所以只保留两个语义，把「怎么修」的决策全部留在 Python 里：
     0 = 可以启动（已就绪，或已自动修复成功）
     1 = 无法启动（环境不满足 / 数据损坏且不可修复 / 未预期异常）

3. **中文输出放这里**
   bat 文件里写中文会被 cmd 按 GBK 解析 UTF-8 多字节字符，导致逻辑错乱。
   所有中文提示统一由本脚本输出，bat 保持纯 ASCII。
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

# 脚本位于 scripts/ 下，需把项目根目录加入 sys.path 才能 import app
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

DB = PROJECT_ROOT / "campuspath.db"
REQUIRED_TABLES = (
    "courses", "students", "transcripts",
    "curriculum_requirements", "kb_documents", "meta",
)


def _check_python_version() -> bool:
    if sys.version_info < (3, 10):
        print(
            f"      [错误] Python 版本过低：当前 {sys.version.split()[0]}，"
            f"需要 3.10 或更高版本。"
        )
        return False
    return True


def _table_ok(table: str) -> bool:
    try:
        conn = sqlite3.connect(str(DB))
        try:
            conn.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone()
            return True
        finally:
            conn.close()
    except sqlite3.Error:
        return False


def _diagnose() -> str:
    """判断数据库状态，返回 ready / empty / partial / stale。"""
    if not DB.exists():
        return "empty"

    missing = [t for t in REQUIRED_TABLES if not _table_ok(t)]
    if len(missing) == len(REQUIRED_TABLES):
        return "empty"
    if missing:
        return "partial"

    # 表齐全，检查版本标记
    try:
        from app.db import SEED_VERSION, get_meta

        if get_meta("seed_version") != SEED_VERSION:
            return "stale"
    except Exception:  # noqa: BLE001
        return "partial"
    return "ready"


def _repair() -> bool:
    """执行 seed 修复，返回是否成功。"""
    try:
        from app.seed import seed_all

        stats = seed_all(force=True)
        print(
            f"      已生成：{stats.get('courses', 0)} 门课程、"
            f"{stats.get('students', 0)} 名学生、"
            f"{stats.get('transcripts', 0)} 条成绩、"
            f"{stats.get('kb_chunks', 0)} 个知识库分块"
        )
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"      [错误] 数据初始化失败：{exc}")
        print("      请确认 kb_docs 目录存在且包含 markdown 文件。")
        return False


def main() -> int:
    if not _check_python_version():
        return 1

    state = _diagnose()

    if state == "ready":
        from app.db import get_meta

        print(f"      数据已就绪（seed 版本 {get_meta('seed_version')}）")
        return 0

    messages = {
        "empty": "数据库不存在，正在生成演示数据...",
        "partial": "数据库结构不完整，正在重新初始化...",
        "stale": "数据版本已过期，正在重新生成...",
    }
    print(f"      {messages.get(state, '正在检查数据...')}")

    return 0 if _repair() else 1


if __name__ == "__main__":
    sys.exit(main())
