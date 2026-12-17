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
    """建库（幂等）：执行 schema.sql，建 13 张表 + 写入 setting 种子行。"""
    path = Path(db_path) if db_path is not None else get_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    schema = SCHEMA_PATH.read_text(encoding="utf-8")
    conn = sqlite3.connect(path)
    try:
        conn.executescript(schema)
        conn.commit()
    finally:
        conn.close()
    return path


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
