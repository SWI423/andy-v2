"""T02 数据层测试：对应 docs/schema.sql（无 AC 编号，按契约文件核对）。"""

from __future__ import annotations

import sqlite3
import struct
from pathlib import Path

import pytest

from app.db.models import ALL_TABLES, Base
from app.db.session import init_db

NOW = "2026-12-17T10:00:00+08:00"


def _connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _insert_goal(conn: sqlite3.Connection) -> int:
    cur = conn.execute(
        "INSERT INTO goal "
        "(title, background, deadline, milestones, status, created_at, updated_at) "
        "VALUES (?,?,?,?,?,?,?)",
        (
            "蓝桥杯",
            "基础一般",
            "2027-04-01T00:00:00+08:00",
            '[{"title":"第一周"}]',
            "进行中",
            NOW,
            NOW,
        ),
    )
    conn.commit()
    return int(cur.lastrowid or 0)


def _insert_task(
    conn: sqlite3.Connection,
    title: str,
    *,
    due_at: str | None = NOW,
    goal_id: int | None = None,
) -> int:
    cur = conn.execute(
        "INSERT INTO task (title, due_at, goal_id, created_at, updated_at) VALUES (?,?,?,?,?)",
        (title, due_at, goal_id, NOW, NOW),
    )
    conn.commit()
    return int(cur.lastrowid or 0)


def test_schema_tables__13(db_path: Path) -> None:
    init_db(db_path)
    conn = _connect(db_path)
    try:
        names = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
            if not r[0].startswith("sqlite_")
        }
    finally:
        conn.close()
    assert names == set(ALL_TABLES)
    assert len(names) == 13
    # ORM 模型声明的表集合与 schema.sql 一致
    assert set(Base.metadata.tables.keys()) == set(ALL_TABLES)


def test_setting_seed_row(db_path: Path) -> None:
    init_db(db_path)
    conn = _connect(db_path)
    try:
        rows = conn.execute(
            "SELECT id, remind_lead_minutes, remind_sound_default, updated_at FROM setting"
        ).fetchall()
    finally:
        conn.close()
    assert len(rows) == 1
    assert rows[0][0] == 1
    assert rows[0][1] == "[1440, 60]"
    assert rows[0][2] == "默认"
    assert rows[0][3].endswith("+08:00")


def test_init_db_idempotent(db_path: Path) -> None:
    init_db(db_path)
    conn = _connect(db_path)
    try:
        conn.execute("UPDATE setting SET remind_sound_default='静音' WHERE id=1")
        conn.commit()
    finally:
        conn.close()
    init_db(db_path)  # 第二次不应报错，也不覆盖已有值
    conn = _connect(db_path)
    try:
        count = conn.execute("SELECT COUNT(*) FROM setting").fetchone()[0]
        sound = conn.execute("SELECT remind_sound_default FROM setting WHERE id=1").fetchone()[0]
    finally:
        conn.close()
    assert count == 1
    assert sound == "静音"


def test_task_goal_requires_due_at(db_path: Path) -> None:
    init_db(db_path)
    conn = _connect(db_path)
    try:
        goal_id = _insert_goal(conn)
        with pytest.raises(sqlite3.IntegrityError):
            _insert_task(conn, "没截止的目标任务", due_at=None, goal_id=goal_id)
        conn.rollback()
        assert conn.execute("SELECT COUNT(*) FROM task").fetchone()[0] == 0
        task_id = _insert_task(conn, "有截止的目标任务", due_at=NOW, goal_id=goal_id)
        assert task_id > 0
    finally:
        conn.close()


def test_delete_prerequisite_cascades_dependency_only(db_path: Path) -> None:
    init_db(db_path)
    conn = _connect(db_path)
    try:
        a = _insert_task(conn, "A")
        b = _insert_task(conn, "B")
        c = _insert_task(conn, "C")
        conn.executemany(
            "INSERT INTO task_dependency (task_id, depends_on_task_id) VALUES (?,?)",
            [(c, a), (c, b)],
        )
        conn.commit()
        conn.execute("DELETE FROM task WHERE id=?", (a,))
        conn.commit()
        rows = conn.execute("SELECT task_id, depends_on_task_id FROM task_dependency").fetchall()
        assert rows == [(c, b)]
        assert conn.execute("SELECT COUNT(*) FROM task WHERE id=?", (c,)).fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM task WHERE id=?", (a,)).fetchone()[0] == 0
    finally:
        conn.close()


def test_reminder_unique_indexes(db_path: Path) -> None:
    init_db(db_path)
    conn = _connect(db_path)
    try:
        task_id = _insert_task(conn, "写报告")
        add = (
            "INSERT INTO reminder_record (task_id, kind, lead_minutes, planned_at, status) "
            "VALUES (?,?,?,?,?)"
        )
        conn.execute(add, (task_id, "截止提前", 1440, NOW, "已发送"))
        conn.commit()
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(add, (task_id, "截止提前", 1440, NOW, "已发送"))
        conn.rollback()
        conn.execute(add, (task_id, "截止提前", 60, NOW, "已发送"))
        conn.commit()
        conn.execute(add, (task_id, "闹铃", None, NOW, "已发送"))
        conn.commit()
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(add, (task_id, "闹铃", None, NOW, "已发送"))
        conn.rollback()
    finally:
        conn.close()


def test_reminder_kind_matches_lead_minutes(db_path: Path) -> None:
    init_db(db_path)
    conn = _connect(db_path)
    try:
        task_id = _insert_task(conn, "写报告")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO reminder_record (task_id, kind, lead_minutes, planned_at, status) "
                "VALUES (?,?,?,?,?)",
                (task_id, "闹铃", 60, NOW, "已发送"),
            )
        conn.rollback()
    finally:
        conn.close()


def test_chunk_embedding_blob_roundtrip(db_path: Path) -> None:
    init_db(db_path)
    conn = _connect(db_path)
    try:
        now = NOW
        cur = conn.execute("INSERT INTO library (name, created_at) VALUES (?,?)", ("考研", now))
        lib_id = int(cur.lastrowid or 0)
        cur = conn.execute(
            "INSERT INTO document "
            "(library_id, filename, file_type, size_bytes, status, stored_path, uploaded_at) "
            "VALUES (?,?,?,?,?,?,?)",
            (lib_id, "a.md", "md", 10, "已就绪", "data/local/a.md", now),
        )
        doc_id = int(cur.lastrowid or 0)
        vector = [float(i) for i in range(1024)]
        raw = struct.pack("<1024f", *vector)
        conn.execute(
            "INSERT INTO chunk (document_id, chunk_index, content, embedding) VALUES (?,?,?,?)",
            (doc_id, 0, "片段", raw),
        )
        conn.commit()
        got = conn.execute("SELECT embedding FROM chunk WHERE document_id=?", (doc_id,)).fetchone()[
            0
        ]
        assert len(got) == 4096
        assert list(struct.unpack("<1024f", got)) == pytest.approx(vector)
    finally:
        conn.close()


def test_time_text_sorting(db_path: Path) -> None:
    init_db(db_path)
    conn = _connect(db_path)
    try:
        times = [
            "2026-12-18T09:00:00+08:00",
            "2026-12-17T23:59:00+08:00",
            "2026-12-19T00:00:00+08:00",
        ]
        ids = [_insert_task(conn, f"T{i}", due_at=t) for i, t in enumerate(times)]
        rows = conn.execute("SELECT id FROM task ORDER BY due_at ASC").fetchall()
        assert [r[0] for r in rows] == [ids[1], ids[0], ids[2]]
    finally:
        conn.close()
