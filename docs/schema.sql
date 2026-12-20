-- Andy V2 · P3 数据模型建表脚本（SQLite 3）
-- 生成日期：2026-12-16
-- 约定：
--   1) 所有时间列存 TEXT，ISO 8601 带 +08:00 偏移，如 2026-12-20T23:59:00+08:00（同偏移下字典序=时间序）
--   2) JSON 列存 TEXT（json_valid 校验）；向量 embedding 存 BLOB（1024 × float32 小端，4096 字节）
--   3) 枚举值用 CHECK 约束兜底；长度/业务校验在应用层（Pydantic）做
--   4) 主键统一 INTEGER AUTOINCREMENT（preview_id / session_id 是令牌，用 TEXT）
--   5) LangGraph 的 checkpointer 会在同一数据库自建 checkpoints / writes 表，不在此脚本内

PRAGMA foreign_keys = ON;

-- ---------------------------------------------------------------------------
-- 1. 目标
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS goal (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT NOT NULL,
    background  TEXT NOT NULL,
    deadline    TEXT NOT NULL,
    milestones  TEXT NOT NULL CHECK (json_valid(milestones)),  -- JSON 数组，至少 1 项
    status      TEXT NOT NULL DEFAULT '进行中'
                CHECK (status IN ('进行中', '已完成', '已放弃')),
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

-- ---------------------------------------------------------------------------
-- 2. 任务
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS task (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    title           TEXT NOT NULL,
    due_at          TEXT,                                      -- 空 = 不上时间轨，进「闹铃」视图
    source          TEXT NOT NULL DEFAULT '手动'
                    CHECK (source IN ('学习通', 'QQ群', '微信群', '口述', '手动')),
    source_text     TEXT,
    submit_method   TEXT,
    category        TEXT NOT NULL DEFAULT '其他'
                    CHECK (category IN ('学习', '生活', '工作', '其他')),
    priority        TEXT NOT NULL DEFAULT '中'
                    CHECK (priority IN ('高', '中', '低')),
    tags            TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(tags)),      -- JSON 字符串数组
    status          TEXT NOT NULL DEFAULT '未开始'
                    CHECK (status IN ('未开始', '在做', '已提交', '已完成', '已取消')),
    progress_note   TEXT CHECK (progress_note IS NULL OR length(progress_note) <= 160),
    goal_id         INTEGER REFERENCES goal(id) ON DELETE SET NULL,
    remind_at       TEXT,                                      -- 无截止任务的一次性闹铃
    remind_leads    TEXT CHECK (remind_leads IS NULL OR json_valid(remind_leads)), -- JSON int 数组（分钟）；NULL=用全局默认
    remind_sound    TEXT NOT NULL DEFAULT '默认'
                    CHECK (remind_sound IN ('默认', '静音')),
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    CHECK (goal_id IS NULL OR due_at IS NOT NULL)              -- 属于目标的任务必须带截止时间
);

CREATE INDEX IF NOT EXISTS idx_task_due    ON task(due_at);
CREATE INDEX IF NOT EXISTS idx_task_goal   ON task(goal_id);
CREATE INDEX IF NOT EXISTS idx_task_status ON task(status);

-- ---------------------------------------------------------------------------
-- 3. 任务依赖（task_id 依赖 depends_on_task_id；删除前置时级联删依赖行，后置任务保留）
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS task_dependency (
    task_id            INTEGER NOT NULL REFERENCES task(id) ON DELETE CASCADE,
    depends_on_task_id INTEGER NOT NULL REFERENCES task(id) ON DELETE CASCADE,
    PRIMARY KEY (task_id, depends_on_task_id),
    CHECK (task_id <> depends_on_task_id)
);

CREATE INDEX IF NOT EXISTS idx_dep_reverse ON task_dependency(depends_on_task_id);

-- ---------------------------------------------------------------------------
-- 4. 运行日志 run_log
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS run_log (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at    TEXT NOT NULL,
    run_type      TEXT NOT NULL
                  CHECK (run_type IN ('抽取', '分解', '后续', '排序', '周报', '日报', '资料库问答', '其他')),
    input_summary TEXT NOT NULL,                               -- 摘要，不存 Key / 不存超长原文
    tool_calls    TEXT CHECK (tool_calls IS NULL OR json_valid(tool_calls)), -- [{"tool": "...", "ok": true}]
    tokens_in     INTEGER NOT NULL DEFAULT 0,
    tokens_out    INTEGER NOT NULL DEFAULT 0,
    tokens_total  INTEGER NOT NULL DEFAULT 0,
    duration_ms   INTEGER NOT NULL DEFAULT 0,
    model         TEXT NOT NULL,
    is_fallback   INTEGER NOT NULL DEFAULT 0 CHECK (is_fallback IN (0, 1)),
    result        TEXT NOT NULL
                  CHECK (result IN ('成功', '失败', '失败后有降级')),
    error_summary TEXT                                         -- AC-77：失败原因摘要
);

CREATE INDEX IF NOT EXISTS idx_runlog_created ON run_log(created_at);
CREATE INDEX IF NOT EXISTS idx_runlog_fallback ON run_log(is_fallback);

-- ---------------------------------------------------------------------------
-- 5. 提醒记录（去重：同一任务同一提前量只 1 条；闹铃只 1 条）
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS reminder_record (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id      INTEGER NOT NULL REFERENCES task(id) ON DELETE CASCADE,
    kind         TEXT NOT NULL CHECK (kind IN ('截止提前', '闹铃')),
    lead_minutes INTEGER,                                      -- 仅 kind=截止提前 时有值
    planned_at   TEXT NOT NULL,
    fired_at     TEXT,
    status       TEXT NOT NULL CHECK (status IN ('已发送', '失败', '被偏好抑制', '已跳过')),
    CHECK (
        (kind = '截止提前' AND lead_minutes IS NOT NULL) OR
        (kind = '闹铃'     AND lead_minutes IS NULL)
    )
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_reminder_lead  ON reminder_record(task_id, lead_minutes) WHERE kind = '截止提前';
CREATE UNIQUE INDEX IF NOT EXISTS uq_reminder_alarm ON reminder_record(task_id)               WHERE kind = '闹铃';
CREATE INDEX IF NOT EXISTS idx_reminder_task ON reminder_record(task_id);

-- ---------------------------------------------------------------------------
-- 5.1 提醒延后（交互弹窗「稍后再提醒」的持久化策略；由 M3/弹窗内部读写）
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS reminder_snooze (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id      INTEGER NOT NULL REFERENCES task(id) ON DELETE CASCADE,
    kind         TEXT NOT NULL CHECK (kind IN ('截止提前', '闹铃')),
    lead_minutes INTEGER,
    snooze_until TEXT NOT NULL,                               -- 下一次再弹的时刻（+08:00）
    status       TEXT NOT NULL DEFAULT '待提醒' CHECK (status IN ('待提醒', '已提醒')),
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL,
    CHECK (
        (kind = '截止提前' AND lead_minutes IS NOT NULL) OR
        (kind = '闹铃'     AND lead_minutes IS NULL)
    )
);

CREATE INDEX IF NOT EXISTS idx_snooze_due  ON reminder_snooze(status, snooze_until);
CREATE INDEX IF NOT EXISTS idx_snooze_task ON reminder_snooze(task_id);

-- ---------------------------------------------------------------------------
-- 6. 长期偏好
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS preference (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    kind       TEXT NOT NULL CHECK (kind IN ('作息', '提醒偏好', '其他')),
    content    TEXT NOT NULL,
    created_at TEXT NOT NULL
);

-- ---------------------------------------------------------------------------
-- 7. 设置（单行表：id 恒为 1）
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS setting (
    id                   INTEGER PRIMARY KEY CHECK (id = 1),
    remind_lead_minutes  TEXT NOT NULL DEFAULT '[1440, 60]' CHECK (json_valid(remind_lead_minutes)),
    remind_sound_default TEXT NOT NULL DEFAULT '默认' CHECK (remind_sound_default IN ('默认', '静音')),
    updated_at           TEXT NOT NULL
);

INSERT OR IGNORE INTO setting (id, remind_lead_minutes, remind_sound_default, updated_at)
VALUES (1, '[1440, 60]', '默认', strftime('%Y-%m-%dT%H:%M:%S+08:00', 'now', '+8 hours'));

-- ---------------------------------------------------------------------------
-- 8. 资料库 / 文档 / 文本片段（R11）
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS library (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS document (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    library_id  INTEGER NOT NULL REFERENCES library(id) ON DELETE CASCADE,
    filename    TEXT NOT NULL,
    file_type   TEXT NOT NULL CHECK (file_type IN ('pdf', 'docx', 'md', 'txt')),
    size_bytes  INTEGER NOT NULL DEFAULT 0 CHECK (size_bytes >= 0 AND size_bytes <= 20971520),
    status      TEXT NOT NULL DEFAULT '待解析' CHECK (status IN ('待解析', '已就绪', '失败')),
    error       TEXT,
    stored_path TEXT NOT NULL,                                 -- 本机存储路径（不对外暴露）
    uploaded_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_document_library ON document(library_id);

CREATE TABLE IF NOT EXISTS chunk (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id INTEGER NOT NULL REFERENCES document(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL DEFAULT 0,
    content     TEXT NOT NULL,
    embedding   BLOB NOT NULL,                                 -- 1024 × float32 小端（qwen3.7-text-embedding）
    UNIQUE (document_id, chunk_index)
);

CREATE INDEX IF NOT EXISTS idx_chunk_document ON chunk(document_id);

-- ---------------------------------------------------------------------------
-- 9. 抽取预览（preview_id 即幂等键，AC-08）
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS extract_preview (
    id           TEXT PRIMARY KEY,                             -- 如 pv_3f9a2c7d...
    payload      TEXT NOT NULL CHECK (json_valid(payload)),    -- JSON：预览任务数组（含提醒设置）
    status       TEXT NOT NULL DEFAULT '待确认'
                 CHECK (status IN ('待确认', '已确认', '已取消')),
    result_json  TEXT CHECK (result_json IS NULL OR json_valid(result_json)), -- 首次确认产生的任务（幂等重放用）
    created_at   TEXT NOT NULL,
    confirmed_at TEXT
);

-- ---------------------------------------------------------------------------
-- 10. 完成后后续候选（AC-38～AC-40）
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS followup_candidate (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id         INTEGER NOT NULL REFERENCES task(id) ON DELETE CASCADE,
    title           TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT '待确认'
                    CHECK (status IN ('待确认', '已加入', '已忽略')),
    created_task_id INTEGER REFERENCES task(id) ON DELETE SET NULL,
    created_at      TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_followup_task ON followup_candidate(task_id);

-- ---------------------------------------------------------------------------
-- 11. 目标分解会话（多会话；LangGraph 的 thread_id = goal_session.id）
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS goal_session (
    id         TEXT PRIMARY KEY,                               -- 如 gs_9b1e4a02...
    title      TEXT,
    goal_id    INTEGER REFERENCES goal(id) ON DELETE SET NULL, -- 确认入库后回填
    status     TEXT NOT NULL DEFAULT '进行中'
               CHECK (status IN ('进行中', '已确认', '已取消')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
