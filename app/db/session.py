"""SQLite 连接与初始化：以 docs/schema.sql 为准建库，SQLAlchemy 负责 ORM 会话。"""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = PROJECT_ROOT / "docs" / "schema.sql"
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "andy.db"


def get_db_path() -> Path:
    """库文件路径：环境变量 ANDY_DB_PATH 优先，其次默认 data/andy.db。"""
    override = os.environ.get("ANDY_DB_PATH")
    if override:
        return Path(override)
    return DEFAULT_DB_PATH


def init_db(db_path: str | Path | None = None) -> Path:
    """建库（幂等）：执行 schema.sql 建表 + 写入 setting 种子行 + 轻量迁移。"""
    path = Path(db_path) if db_path is not None else get_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    schema = SCHEMA_PATH.read_text(encoding="utf-8")
    conn = sqlite3.connect(path)
    try:
        conn.executescript(schema)
        _migrate_reminder_status(conn)
        conn.commit()
    finally:
        conn.close()
    return path


def _migrate_reminder_status(conn: sqlite3.Connection) -> None:
    """把 reminder_record 的 status 枚举扩到含「已跳过」（老库重建该表，幂等）。"""
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='reminder_record'"
    ).fetchone()
    if row is None or "'已跳过'" in (row[0] or ""):
        return
    conn.executescript(
        """
        ALTER TABLE reminder_record RENAME TO reminder_record_old;
        CREATE TABLE reminder_record (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id      INTEGER NOT NULL REFERENCES task(id) ON DELETE CASCADE,
            kind         TEXT NOT NULL CHECK (kind IN ('截止提前', '闹铃')),
            lead_minutes INTEGER,
            planned_at   TEXT NOT NULL,
            fired_at     TEXT,
            status       TEXT NOT NULL CHECK (status IN ('已发送', '失败', '被偏好抑制', '已跳过')),
            CHECK (
                (kind = '截止提前' AND lead_minutes IS NOT NULL) OR
                (kind = '闹铃'     AND lead_minutes IS NULL)
            )
        );
        INSERT INTO reminder_record (id, task_id, kind, lead_minutes, planned_at, fired_at, status)
            SELECT id, task_id, kind, lead_minutes, planned_at, fired_at, status
            FROM reminder_record_old;
        DROP TABLE reminder_record_old;
        CREATE UNIQUE INDEX IF NOT EXISTS uq_reminder_lead
            ON reminder_record(task_id, lead_minutes) WHERE kind = '截止提前';
        CREATE UNIQUE INDEX IF NOT EXISTS uq_reminder_alarm
            ON reminder_record(task_id) WHERE kind = '闹铃';
        CREATE INDEX IF NOT EXISTS idx_reminder_task ON reminder_record(task_id);
        """
    )
    conn.commit()


def make_engine(db_path: str | Path | None = None) -> Engine:
    path = Path(db_path) if db_path is not None else get_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{path}", future=True)

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection: object, _connection_record: object) -> None:
        # SQLite 默认不启用外键，必须每条连接显式打开，ON DELETE CASCADE 才生效
        cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    return engine


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False, future=True)


@contextmanager
def session_scope(factory: sessionmaker[Session]) -> Iterator[Session]:
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
