"""SQLAlchemy 模型：与 docs/schema.sql 的 13 张表一一对应。

约束/索引以 docs/schema.sql 为准（init_db 执行该脚本建库）；本文件供 ORM 读写使用。
"""

from __future__ import annotations

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Goal(Base):
    __tablename__ = "goal"
    __table_args__ = (
        CheckConstraint("json_valid(milestones)", name="ck_goal_milestones_json"),
        CheckConstraint("status IN ('进行中', '已完成', '已放弃')", name="ck_goal_status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    background: Mapped[str] = mapped_column(Text, nullable=False)
    deadline: Mapped[str] = mapped_column(Text, nullable=False)
    milestones: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'进行中'"))
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class Task(Base):
    __tablename__ = "task"
    __table_args__ = (
        CheckConstraint(
            "source IN ('学习通', 'QQ群', '微信群', '口述', '手动')", name="ck_task_source"
        ),
        CheckConstraint("category IN ('学习', '生活', '工作', '其他')", name="ck_task_category"),
        CheckConstraint("priority IN ('高', '中', '低')", name="ck_task_priority"),
        CheckConstraint("json_valid(tags)", name="ck_task_tags_json"),
        CheckConstraint(
            "status IN ('未开始', '在做', '已提交', '已完成', '已取消')", name="ck_task_status"
        ),
        CheckConstraint(
            "progress_note IS NULL OR length(progress_note) <= 160",
            name="ck_task_progress_note_len",
        ),
        CheckConstraint(
            "remind_leads IS NULL OR json_valid(remind_leads)", name="ck_task_remind_leads_json"
        ),
        CheckConstraint("remind_sound IN ('默认', '静音')", name="ck_task_remind_sound"),
        CheckConstraint("goal_id IS NULL OR due_at IS NOT NULL", name="ck_task_goal_needs_due"),
        Index("idx_task_due", "due_at"),
        Index("idx_task_goal", "goal_id"),
        Index("idx_task_status", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    due_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'手动'"))
    source_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    submit_method: Mapped[str | None] = mapped_column(Text, nullable=True)
    category: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'其他'"))
    priority: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'中'"))
    tags: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'[]'"))
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'未开始'"))
    progress_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    goal_id: Mapped[int | None] = mapped_column(
        ForeignKey("goal.id", ondelete="SET NULL"), nullable=True
    )
    remind_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    remind_leads: Mapped[str | None] = mapped_column(Text, nullable=True)
    remind_sound: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'默认'"))
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class TaskDependency(Base):
    __tablename__ = "task_dependency"
    __table_args__ = (
        CheckConstraint("task_id <> depends_on_task_id", name="ck_dep_not_self"),
        Index("idx_dep_reverse", "depends_on_task_id"),
    )

    task_id: Mapped[int] = mapped_column(
        ForeignKey("task.id", ondelete="CASCADE"), primary_key=True
    )
    depends_on_task_id: Mapped[int] = mapped_column(
        ForeignKey("task.id", ondelete="CASCADE"), primary_key=True
    )


class RunLog(Base):
    __tablename__ = "run_log"
    __table_args__ = (
        CheckConstraint(
            "run_type IN ('抽取', '分解', '后续', '排序', '周报', '日报', '资料库问答', '其他')",
            name="ck_runlog_type",
        ),
        CheckConstraint(
            "tool_calls IS NULL OR json_valid(tool_calls)", name="ck_runlog_tool_calls_json"
        ),
        CheckConstraint("result IN ('成功', '失败', '失败后有降级')", name="ck_runlog_result"),
        Index("idx_runlog_created", "created_at"),
        Index("idx_runlog_fallback", "is_fallback"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    run_type: Mapped[str] = mapped_column(Text, nullable=False)
    input_summary: Mapped[str] = mapped_column(Text, nullable=False)
    tool_calls: Mapped[str | None] = mapped_column(Text, nullable=True)
    tokens_in: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    tokens_out: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    tokens_total: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    model: Mapped[str] = mapped_column(Text, nullable=False)
    is_fallback: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    result: Mapped[str] = mapped_column(Text, nullable=False)
    error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)


class ReminderRecord(Base):
    __tablename__ = "reminder_record"
    __table_args__ = (
        CheckConstraint(
            "(kind = '截止提前' AND lead_minutes IS NOT NULL) OR "
            "(kind = '闹铃' AND lead_minutes IS NULL)",
            name="ck_reminder_kind_lead",
        ),
        CheckConstraint(
            "status IN ('已发送', '失败', '被偏好抑制', '已跳过')",
            name="ck_reminder_status",
        ),
        Index(
            "uq_reminder_lead",
            "task_id",
            "lead_minutes",
            unique=True,
            sqlite_where=text("kind = '截止提前'"),
        ),
        Index(
            "uq_reminder_alarm",
            "task_id",
            unique=True,
            sqlite_where=text("kind = '闹铃'"),
        ),
        Index("idx_reminder_task", "task_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("task.id", ondelete="CASCADE"), nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    lead_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    planned_at: Mapped[str] = mapped_column(Text, nullable=False)
    fired_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False)


class ReminderSnooze(Base):
    """交互提醒的「稍后再提醒」策略：弹窗点延后写一行，调度器到点再弹并置已提醒。"""

    __tablename__ = "reminder_snooze"
    __table_args__ = (
        CheckConstraint(
            "(kind = '截止提前' AND lead_minutes IS NOT NULL) OR "
            "(kind = '闹铃' AND lead_minutes IS NULL)",
            name="ck_snooze_kind_lead",
        ),
        CheckConstraint("status IN ('待提醒', '已提醒')", name="ck_snooze_status"),
        Index("idx_snooze_due", "status", "snooze_until"),
        Index("idx_snooze_task", "task_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("task.id", ondelete="CASCADE"), nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    lead_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    snooze_until: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'待提醒'"))
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class Preference(Base):
    __tablename__ = "preference"
    __table_args__ = (CheckConstraint("kind IN ('作息', '提醒偏好', '其他')", name="ck_pref_kind"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)


class Setting(Base):
    __tablename__ = "setting"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_setting_single_row"),
        CheckConstraint("json_valid(remind_lead_minutes)", name="ck_setting_leads_json"),
        CheckConstraint("remind_sound_default IN ('默认', '静音')", name="ck_setting_sound"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    remind_lead_minutes: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'[1440, 60]'")
    )
    remind_sound_default: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'默认'")
    )
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class Library(Base):
    __tablename__ = "library"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)


class Document(Base):
    __tablename__ = "document"
    __table_args__ = (
        CheckConstraint("file_type IN ('pdf', 'docx', 'md', 'txt')", name="ck_doc_file_type"),
        CheckConstraint("size_bytes >= 0 AND size_bytes <= 20971520", name="ck_doc_size"),
        CheckConstraint("status IN ('待解析', '已就绪', '失败')", name="ck_doc_status"),
        Index("idx_document_library", "library_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    library_id: Mapped[int] = mapped_column(
        ForeignKey("library.id", ondelete="CASCADE"), nullable=False
    )
    filename: Mapped[str] = mapped_column(Text, nullable=False)
    file_type: Mapped[str] = mapped_column(Text, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'待解析'"))
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    stored_path: Mapped[str] = mapped_column(Text, nullable=False)
    uploaded_at: Mapped[str] = mapped_column(Text, nullable=False)


class Chunk(Base):
    __tablename__ = "chunk"
    __table_args__ = (
        UniqueConstraint("document_id", "chunk_index", name="uq_chunk_doc_index"),
        Index("idx_chunk_document", "document_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_id: Mapped[int] = mapped_column(
        ForeignKey("document.id", ondelete="CASCADE"), nullable=False
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    content: Mapped[str] = mapped_column(Text, nullable=False)
    embedding: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)


class ExtractPreview(Base):
    __tablename__ = "extract_preview"
    __table_args__ = (
        CheckConstraint("json_valid(payload)", name="ck_preview_payload_json"),
        CheckConstraint("status IN ('待确认', '已确认', '已取消')", name="ck_preview_status"),
        CheckConstraint(
            "result_json IS NULL OR json_valid(result_json)", name="ck_preview_result_json"
        ),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    payload: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'待确认'"))
    result_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    confirmed_at: Mapped[str | None] = mapped_column(Text, nullable=True)


class FollowupCandidate(Base):
    __tablename__ = "followup_candidate"
    __table_args__ = (
        CheckConstraint("status IN ('待确认', '已加入', '已忽略')", name="ck_followup_status"),
        Index("idx_followup_task", "task_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("task.id", ondelete="CASCADE"), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'待确认'"))
    created_task_id: Mapped[int | None] = mapped_column(
        ForeignKey("task.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[str] = mapped_column(Text, nullable=False)


class GoalSession(Base):
    __tablename__ = "goal_session"
    __table_args__ = (
        CheckConstraint("status IN ('进行中', '已确认', '已取消')", name="ck_goal_session_status"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    goal_id: Mapped[int | None] = mapped_column(
        ForeignKey("goal.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'进行中'"))
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


ALL_TABLES: tuple[str, ...] = (
    "chunk",
    "document",
    "extract_preview",
    "followup_candidate",
    "goal",
    "goal_session",
    "library",
    "preference",
    "reminder_record",
    "reminder_snooze",
    "run_log",
    "setting",
    "task",
    "task_dependency",
)
