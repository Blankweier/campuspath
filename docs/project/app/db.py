"""SQLite 数据层：标准库实现，无 ORM，双击即跑。"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from typing import Any, Iterator

from .config import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS courses (
    course_id         TEXT PRIMARY KEY,
    name              TEXT NOT NULL,
    credits           REAL NOT NULL,
    module            TEXT NOT NULL,
    semester_offered  TEXT NOT NULL DEFAULT '1,2',
    prerequisites     TEXT NOT NULL DEFAULT '',
    difficulty        INTEGER NOT NULL DEFAULT 3,
    hours             INTEGER NOT NULL DEFAULT 48,
    description       TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS curriculum_requirements (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    major             TEXT NOT NULL,
    module            TEXT NOT NULL,
    required_credits  REAL NOT NULL,
    min_courses       INTEGER,
    note              TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS students (
    student_id  TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    major       TEXT NOT NULL,
    grade       TEXT NOT NULL,
    interests   TEXT DEFAULT '',
    goal        TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS transcripts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id  TEXT NOT NULL,
    course_id   TEXT NOT NULL,
    score       REAL NOT NULL,
    semester    TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'passed',
    UNIQUE(student_id, course_id)
);

CREATE TABLE IF NOT EXISTS plans (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id      TEXT NOT NULL,
    plan_json       TEXT NOT NULL,
    validation_json TEXT NOT NULL,
    created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS kb_documents (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT NOT NULL,
    category    TEXT NOT NULL,
    content     TEXT NOT NULL,
    chunk_index INTEGER NOT NULL DEFAULT 0,
    heading_path TEXT DEFAULT '',
    parent_id   INTEGER DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_transcripts_student ON transcripts(student_id);
CREATE INDEX IF NOT EXISTS idx_kb_title ON kb_documents(title);

-- meta 表：存 seed 版本号与 schema 版本。
-- 用「版本标记」替代「文件是否存在」判断数据库状态：
-- 空库、半初始化的库、旧版本库都能被识别并自愈，
-- 而 if not exist xxx.db 这类判断无法处理这几种情况。
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

SEED_VERSION = "2026.11.15"
SCHEMA_VERSION = "2"


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    """自动提交/回滚/关闭。"""
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    """幂等建表，重复调用安全。"""
    with get_conn() as conn:
        conn.executescript(SCHEMA)


def rows_to_dicts(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [dict(r) for r in rows]


def get_meta(key: str) -> str | None:
    try:
        with get_conn() as conn:
            row = conn.execute(
                "SELECT value FROM meta WHERE key = ?", (key,)
            ).fetchone()
        return row["value"] if row else None
    except sqlite3.Error:
        return None


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)", (key, value)
    )


def is_seeded() -> bool:
    """数据库是否处于「已初始化且版本匹配」状态。

    判断依据是版本标记，不是文件存在性或行数——
    后者无法区分「空库」「半初始化的库」「旧版本库」。
    """
    return get_meta("seed_version") == SEED_VERSION
