/* Andy V2 · 闹铃视图（G5）：未来会发出的所有提醒清单 + 未设提醒任务补设一次性闹铃 */
(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const state = {
    taskId: null,
    taskTitle: "",
    hasReminder: false,
    statusTimer: null,
  };

  async function request(method, url, body) {
    const res = await fetch(url, {
      method,
      headers: body ? { "Content-Type": "application/json" } : {},
      body: body ? JSON.stringify(body) : undefined,
    });
    if (res.status === 204) return null;
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.message || "请求失败");
    return data;
  }

  function formatDateTime(value) {
    if (!value) return "未设置";
    const match = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})/.exec(value);
    return match
      ? `${match[1]}-${match[2]}-${match[3]} ${match[4]}:${match[5]}`
      : value;
  }

  function leadLabel(minutes) {
    if (minutes % 1440 === 0) return `${minutes / 1440}天`;
    if (minutes % 60 === 0) return `${minutes / 60}小时`;
    return `${minutes}分钟`;
  }

  function setStatus(message) {
    const el = $("alarm-status");
    if (!el) return;
    el.textContent = message || "";
    if (state.statusTimer) window.clearTimeout(state.statusTimer);
    if (message) {
      state.statusTimer = window.setTimeout(() => {
        el.textContent = "";
      }, 4000);
    }
  }

  function showError(message) {
    $("alarm-editor-error").textContent = message || "";
  }

  function closeEditor() {
    $("alarm-editor").hidden = true;
    showError("");
    state.taskId = null;
    state.taskTitle = "";
    state.hasReminder = false;
  }

  function openEditor(task, hasReminder) {
    state.taskId = task.id;
    state.taskTitle = task.title;
    state.hasReminder = hasReminder;
    $("alarm-editor-title").textContent = `为「${task.title}」设置闹铃`;
    $("alarm-remind-at").value = task.remind_at || "";
    $("alarm-editor-clear").hidden = !task.remind_at;
    showError("");
    $("alarm-editor").hidden = false;
    $("alarm-editor").scrollIntoView({ block: "nearest", behavior: "smooth" });
  }

  function setBusy(busy) {
    $("alarm-editor-save").disabled = busy;
    $("alarm-editor-clear").disabled = busy;
    $("alarm-editor-save").textContent = busy ? "保存中…" : "保存闹铃";
  }

  async function patchRemindAt(payload) {
    if (state.taskId === null) return;
    setBusy(true);
    try {
      await request("PATCH", `/api/tasks/${state.taskId}`, payload);
      closeEditor();
      setStatus(payload.remind_at ? "已保存闹铃" : "已清除提醒");
      await loadAlarm();
    } catch (err) {
      showError(err.message);
    } finally {
      setBusy(false);
    }
  }

  function openTaskPage(taskId) {
    if (typeof window.andyOpenTask === "function") {
      window.andyOpenTask(taskId);
    } else if (typeof window.andyShowTab === "function") {
      window.andyShowTab("tasks");
    }
  }

  function kindLabel(kind) {
    if (kind === "截止提前") return "截止提醒";
    if (kind === "闹铃") return "一次性闹铃";
    if (kind === "延后") return "延后提醒";
    return kind;
  }

  function triggerText(item) {
    const when = formatDateTime(item.trigger_at);
    if (item.kind === "截止提前") {
      return `将在 ${when} 响（截止前 ${leadLabel(item.lead_minutes)}）`;
    }
    if (item.kind === "延后") {
      return `将在 ${when} 响（延后提醒）`;
    }
    return `将在 ${when} 响（一次性闹铃）`;
  }

  function buildUpcomingItem(item) {
    const el = document.createElement("article");
    el.className = "alarm-item";
    el.dataset.taskId = String(item.task_id);

    const main = document.createElement("div");
    main.className = "alarm-item-main";

    const top = document.createElement("div");
    top.className = "alarm-item-top";
    const kind = document.createElement("span");
    kind.className = "alarm-item-kind";
    kind.textContent = kindLabel(item.kind);
    const title = document.createElement("span");
    title.className = "alarm-item-title";
    title.textContent = item.task_title;
    const status = document.createElement("span");
    status.className = "alarm-item-status";
    status.textContent = item.status;
    top.append(kind, title, status);

    const time = document.createElement("p");
    time.className = "alarm-item-time";
    time.textContent = triggerText(item);

    main.append(top, time);

    const actions = document.createElement("div");
    actions.className = "alarm-item-actions";
    const editBtn = document.createElement("button");
    editBtn.type = "button";
    editBtn.className = "ghost-btn";
    editBtn.textContent = "去编辑";
    editBtn.addEventListener("click", () => openTaskPage(item.task_id));
    actions.append(editBtn);

    el.append(main, actions);
    return el;
  }

  function buildWithoutItem(task) {
    const item = document.createElement("article");
    item.className = "alarm-item";
    item.dataset.taskId = String(task.id);

    const main = document.createElement("div");
    main.className = "alarm-item-main";

    const top = document.createElement("div");
    top.className = "alarm-item-top";
    const title = document.createElement("span");
    title.className = "alarm-item-title";
    title.textContent = task.title;
    const status = document.createElement("span");
    status.className = "alarm-item-status";
    status.textContent = task.status;
    top.append(title, status);

    const meta = document.createElement("p");
    meta.className = "alarm-item-meta";
    meta.textContent = `${task.category} · 优先级${task.priority}`;

    const time = document.createElement("p");
    time.className = "alarm-item-time";
    time.textContent = "尚未设置闹铃";

    main.append(top, meta, time);

    const actions = document.createElement("div");
    actions.className = "alarm-item-actions";
    const setBtn = document.createElement("button");
    setBtn.type = "button";
    setBtn.className = "ghost-btn";
    setBtn.textContent = "设置提醒";
    setBtn.addEventListener("click", () => openEditor(task, false));
    actions.append(setBtn);

    item.append(main, actions);
    return item;
  }

  function renderUpcoming(items) {
    const list = $("alarm-upcoming-list");
    const empty = $("alarm-upcoming-empty");
    const count = $("alarm-upcoming-count");
    list.replaceChildren();
    count.textContent = `${items.length} 条`;
    empty.hidden = items.length > 0;
    items.forEach((item) => list.appendChild(buildUpcomingItem(item)));
  }

  function renderWithout(items) {
    const list = $("alarm-without-list");
    const empty = $("alarm-without-empty");
    const count = $("alarm-without-count");
    list.replaceChildren();
    count.textContent = `${items.length} 条`;
    empty.hidden = items.length > 0;
    items.forEach((task) => list.appendChild(buildWithoutItem(task)));
  }

  async function loadAlarm() {
    $("alarm-loading").hidden = false;
    $("alarm-load-error").hidden = true;
    $("alarm-content").hidden = true;
    try {
      const data = await request("GET", "/api/views/alarm");
      renderUpcoming(Array.isArray(data.upcoming) ? data.upcoming : []);
      renderWithout(Array.isArray(data.without_reminder) ? data.without_reminder : []);
      $("alarm-content").hidden = false;
    } catch (err) {
      $("alarm-load-error-text").textContent = err.message || "加载闹铃失败";
      $("alarm-load-error").hidden = false;
    } finally {
      $("alarm-loading").hidden = true;
    }
  }

  $("alarm-editor-form").addEventListener("submit", (event) => {
    event.preventDefault();
    showError("");
    const value = $("alarm-remind-at").value;
    if (!value) {
      showError("请选择闹铃日期和时间");
      return;
    }
    patchRemindAt({ remind_at: value });
  });
  $("alarm-editor-clear").addEventListener("click", () => patchRemindAt({ remind_at: null }));
  $("alarm-editor-cancel").addEventListener("click", closeEditor);
  $("alarm-editor-close").addEventListener("click", closeEditor);
  $("alarm-retry").addEventListener("click", loadAlarm);
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !$("alarm-editor").hidden) closeEditor();
  });
  window.addEventListener("andy:tab-shown", (event) => {
    if (event.detail && event.detail.tab === "alarm") loadAlarm();
  });
})();
