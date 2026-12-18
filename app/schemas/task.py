"""任务相关请求模型（字段语义见 docs/P3_接口与数据契约.md §2.1 与 openapi.yaml）。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

TaskStatus = Literal["未开始", "在做", "已提交", "已完成", "已取消"]
TaskSource = Literal["学习通", "QQ群", "微信群", "口述", "手动"]
TaskCategory = Literal["学习", "生活", "工作", "其他"]
TaskPriority = Literal["高", "中", "低"]
RemindSound = Literal["默认", "静音"]


class TaskCreateRequest(BaseModel):
    title: str
    due_at: str | None = None
    source: TaskSource = "手动"
    source_text: str | None = None
    submit_method: str | None = None
    category: TaskCategory = "其他"
    priority: TaskPriority = "中"
    tags: list[str] = Field(default_factory=list)
    progress_note: str | None = None
    goal_id: int | None = None
    remind_at: str | None = None
    remind_leads: list[int] | None = None
    remind_sound: RemindSound = "默认"


class TaskUpdateRequest(BaseModel):
    """所有字段可选；只更新出现的字段（通过 model_fields_set 判断）。"""

    title: str | None = None
    due_at: str | None = None
    source: TaskSource | None = None
    source_text: str | None = None
    submit_method: str | None = None
    category: TaskCategory | None = None
    priority: TaskPriority | None = None
    tags: list[str] | None = None
    status: TaskStatus | None = None
    progress_note: str | None = None
    goal_id: int | None = None
    remind_at: str | None = None
    remind_leads: list[int] | None = None
    remind_sound: RemindSound | None = None
