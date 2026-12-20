/* Andy V2 · 最小任务面板（G2）：录入、详情、状态、进度留痕、二次确认删除 */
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

  function showError(el, message) {
    el.textContent = message || "";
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

  async function openDetail(id) {
    try {
      const task = await api.get(id);
      currentId = id;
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
    try {
      const { task } = await api.patch(currentId, payload);
      const item = created.find((t) => t.id === currentId);
      if (item) Object.assign(item, task);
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
      $("detail").hidden = true;
      $("detail-empty").hidden = false;
      renderList();
    } catch (err) {
      showError($("detail-error"), err.message);
    }
  });
})();
