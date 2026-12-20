/* Andy V2 · 任务面板（G2 + G5 修正）：录入、详情、状态、编辑、留痕、删除 */
(function () {
  "use strict";

  const api = {
    async request(method, url, body) {
      const res = await fetch(url, {
        method,
        headers: body ? { "Content-Type": "application/json" } : {},
        body: body ? JSON.stringify(body) : undefined,
      });
      if (res.status === 204) return null;
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.message || "请求失败");
      return data;
    },
    create(payload) { return this.request("POST", "/api/tasks", payload); },
    get(id) { return this.request("GET", `/api/tasks/${id}`); },
    patch(id, payload) { return this.request("PATCH", `/api/tasks/${id}`, payload); },
    remove(id) { return this.request("DELETE", `/api/tasks/${id}`); },
  };

  const $ = (id) => document.getElementById(id);
  const created = [];
  let currentId = null;
  let currentTask = null;
  let editing = false;
  let editSaving = false;

  function showError(el, message) {
    el.textContent = message || "";
  }

  function showDetailStatus(message) {
    const el = $("detail-status");
    el.textContent = message || "";
    el.hidden = !message;
  }

  function trimPickerValue(value) {
    if (!value) return "";
    return String(value).slice(0, 16);
  }

  function splitTags(raw) {
    const parts = raw
      .split(/[,，、\n]+/)
      .map((item) => item.trim())
      .filter(Boolean);
    return Array.from(new Set(parts));
  }

  function parseLeads(raw) {
    const text = raw.trim();
    if (!text) return { value: null };
    const parts = text.split(/[\s,，、]+/).filter(Boolean);
    if (parts.length > 20) return { error: "提前提醒最多 20 个" };
    const numbers = [];
    for (const part of parts) {
      if (!/^\d+$/.test(part)) return { error: `「${part}」不是整数分钟` };
      const value = Number(part);
      if (value < 1 || value > 43200) return { error: "提前提醒需在 1–43200 分钟之间" };
      if (numbers.includes(value)) return { error: "提前提醒不能重复" };
      numbers.push(value);
    }
    return { value: numbers };
  }

  function renderList() {
    const ul = $("task-list");
    ul.innerHTML = "";
    created.forEach((task) => {
      const li = document.createElement("li");
      li.textContent = `${task.title}（${task.status}）`;
      if (task.id === currentId) li.classList.add("active");
      li.addEventListener("click", () => openDetail(task.id));
      ul.appendChild(li);
    });
  }

  function renderDetail(task) {
    currentTask = task;
    $("detail-empty").hidden = true;
    $("detail").hidden = false;
    $("d-title").textContent = task.title;
    $("d-status").textContent = task.status;
    $("d-due").textContent = task.due_at || "未设置";
    $("d-cat").textContent = `${task.category} / ${task.priority}`;
    $("d-source").textContent = task.source;
    $("d-tags").textContent = task.tags.length ? task.tags.join("、") : "无";
    const remind = task.due_at
      ? task.remind_leads
        ? `截止前 ${task.remind_leads.join(" / ")} 分钟`
        : "按全局默认提前量"
      : task.remind_at
        ? `一次性闹铃 ${task.remind_at}`
        : "未设提醒";
    $("d-remind").textContent = `${remind}（${task.remind_sound}）`;
    $("d-note").textContent = task.progress_note || "还没记过";
    $("d-time").textContent = `${task.created_at} / ${task.updated_at}`;
    $("note-input").value = task.progress_note || "";
    $("note-count").textContent = `${($("note-input").value || "").length}/160`;
    $("reopen-btn").hidden = task.status !== "已完成";
    showError($("detail-error"), "");
  }

  function closeEdit() {
    editing = false;
    $("edit-form").hidden = true;
    $("edit-task-btn").setAttribute("aria-expanded", "false");
    showError($("edit-error"), "");
  }

  function openEdit() {
    if (!currentTask) return;
    const task = currentTask;
    $("edit-title").value = task.title || "";
    $("edit-due_at").value = trimPickerValue(task.due_at);
    $("edit-remind_at").value = trimPickerValue(task.remind_at);
    $("edit-category").value = task.category;
    $("edit-priority").value = task.priority;
    $("edit-tags").value = (task.tags || []).join(", ");
    $("edit-remind-leads").value = task.remind_leads ? task.remind_leads.join(", ") : "";
    $("edit-remind-sound").value = task.remind_sound || "默认";
    $("edit-note").value = task.progress_note || "";
    $("edit-note-count").textContent = `${$("edit-note").value.length}/160`;
    showError($("edit-error"), "");
    editing = true;
    $("edit-form").hidden = false;
    $("edit-task-btn").setAttribute("aria-expanded", "true");
    $("edit-title").focus();
  }

  async function openDetail(id) {
    if (currentId !== id) closeEdit();
    try {
      const task = await api.get(id);
      currentId = id;
      showDetailStatus("");
      renderDetail(task);
      renderList();
    } catch (err) {
      showError($("detail-error"), err.message);
    }
  }

  async function refreshCurrent() {
    if (currentId === null) return;
    const task = await api.get(currentId);
    const item = created.find((t) => t.id === currentId);
    if (item) Object.assign(item, task);
    renderDetail(task);
    renderList();
  }

  async function patchCurrent(payload) {
    if (currentId === null) return;
    showDetailStatus("");
    try {
      const { task } = await api.patch(currentId, payload);
      const item = created.find((t) => t.id === currentId);
      if (item) Object.assign(item, task);
      if (editing) closeEdit();
      renderDetail(task);
      renderList();
    } catch (err) {
      showError($("detail-error"), err.message);
    }
  }

  $("create-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    showError($("form-error"), "");
    const payload = {
      title: $("title").value,
      category: $("category").value,
      priority: $("priority").value,
    };
    const due = $("due_at").value;
    if (due) payload.due_at = due;
    const remindAt = $("remind_at").value;
    if (!due && remindAt) payload.remind_at = remindAt;
    const note = $("create-note").value;
    if (note) payload.progress_note = note;
    try {
      const task = await api.create(payload);
      created.push(task);
      currentId = task.id;
      closeEdit();
      showDetailStatus("");
      renderList();
      renderDetail(task);
      $("create-form").reset();
      $("category").value = "其他";
      $("priority").value = "中";
    } catch (err) {
      showError($("form-error"), err.message);
    }
  });

  document.querySelectorAll("[data-status]").forEach((btn) => {
    btn.addEventListener("click", () => patchCurrent({ status: btn.dataset.status }));
  });
  $("reopen-btn").addEventListener("click", () => patchCurrent({ status: "在做" }));
  $("save-note-btn").addEventListener("click", () => {
    const value = $("note-input").value;
    patchCurrent({ progress_note: value === "" ? null : value });
  });
  $("note-input").addEventListener("input", () => {
    $("note-count").textContent = `${$("note-input").value.length}/160`;
  });

  $("edit-task-btn").addEventListener("click", () => {
    if (editing) closeEdit();
    else openEdit();
  });
  $("edit-cancel-btn").addEventListener("click", closeEdit);
  $("edit-note").addEventListener("input", () => {
    $("edit-note-count").textContent = `${$("edit-note").value.length}/160`;
  });
  $("edit-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    if (currentId === null || !currentTask || editSaving) return;
    showError($("edit-error"), "");
    showDetailStatus("");
    const title = $("edit-title").value.trim();
    if (!title) {
      showError($("edit-error"), "任务名不能为空");
      return;
    }
    if (title.length > 200) {
      showError($("edit-error"), "任务名最多 200 字");
      return;
    }
    const note = $("edit-note").value;
    if (note.length > 160) {
      showError($("edit-error"), "「上次做到哪」最多 160 字");
      return;
    }
    const leads = parseLeads($("edit-remind-leads").value);
    if (leads.error) {
      showError($("edit-error"), leads.error);
      return;
    }
    const due = $("edit-due_at").value || null;
    const remindAt = $("edit-remind_at").value || null;
    const payload = {
      title,
      due_at: due,
      remind_at: due ? null : remindAt,
      category: $("edit-category").value,
      priority: $("edit-priority").value,
      tags: splitTags($("edit-tags").value),
      remind_leads: leads.value,
      remind_sound: $("edit-remind-sound").value,
      progress_note: note === "" ? null : note,
    };
    editSaving = true;
    $("edit-save-btn").disabled = true;
    try {
      const { task } = await api.patch(currentId, payload);
      const item = created.find((t) => t.id === currentId);
      if (item) Object.assign(item, task);
      editSaving = false;
      $("edit-save-btn").disabled = false;
      closeEdit();
      renderDetail(task);
      showDetailStatus("已保存修改");
      renderList();
    } catch (err) {
      editSaving = false;
      $("edit-save-btn").disabled = false;
      showError($("edit-error"), err.message);
    }
  });

  $("cancel-btn").addEventListener("click", async () => {
    if (currentId === null) return;
    // 二次确认：取消不调用接口（AC-29）
    if (!window.confirm("确定删除这条任务吗？删除后不可恢复。")) return;
    try {
      const id = currentId;
      await api.remove(id);
      const index = created.findIndex((t) => t.id === id);
      if (index >= 0) created.splice(index, 1);
      currentId = null;
      currentTask = null;
      closeEdit();
      showDetailStatus("");
      $("detail").hidden = true;
      $("detail-empty").hidden = false;
      renderList();
    } catch (err) {
      showError($("detail-error"), err.message);
    }
  });

  // 供时间轨抽屉「在任务页编辑」闭环跳转使用
  window.andyOpenTask = async function (id) {
    if (typeof window.andyShowTab === "function") window.andyShowTab("tasks");
    await openDetail(id);
  };
})();
