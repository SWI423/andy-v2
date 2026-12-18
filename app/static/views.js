/* Andy V2 · 顶部标签切换与三视图（今日 / 本周 / 逾期），只读展示 */
(function () {
  "use strict";

  const VIEWS = {
    today: { url: "/api/views/today", list: "today-list", empty: "today-empty", meta: "today-meta", error: "today-error" },
    week: { url: "/api/views/week", list: "week-list", empty: "week-empty", meta: "week-meta", error: "week-error" },
    overdue: { url: "/api/views/overdue", list: "overdue-list", empty: "overdue-empty", meta: "overdue-meta", error: "overdue-error" },
  };
  function showError(id, message) {
    document.getElementById(id).textContent = message || "";
  }

  function formatTime(iso) {
    return iso ? iso.slice(0, 16).replace("T", " ") : "未设置";
  }

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function appendNote(card, note) {
    const p = el("p", note ? "task-note" : "task-note muted", note || "还没记过");
    if (note) {
      p.classList.add("is-clamped");
      card.appendChild(p);
      if (note.length > 40) {
        const toggle = el("button", "note-toggle", "展开全文");
        toggle.type = "button";
        toggle.addEventListener("click", () => {
          const expanded = p.classList.toggle("is-expanded");
          p.classList.toggle("is-clamped", !expanded);
          toggle.textContent = expanded ? "收起" : "展开全文";
        });
        card.appendChild(toggle);
      }
    } else {
      card.appendChild(p);
    }
  }

  function renderCard(task) {
    const card = el("article", "task-card");
    const head = el("div", "task-card-head");
    head.appendChild(el("strong", "task-title", task.title));
    head.appendChild(el("span", "badge", task.status));
    card.appendChild(head);

    const meta = el("div", "task-meta");
    meta.appendChild(el("span", "", `截止：${formatTime(task.due_at)}`));
    meta.appendChild(el("span", "", `${task.category} / ${task.priority}`));
    card.appendChild(meta);

    appendNote(card, task.progress_note);
    return card;
  }

  function renderView(name, data) {
    const spec = VIEWS[name];
    const list = document.getElementById(spec.list);
    const empty = document.getElementById(spec.empty);
    const meta = document.getElementById(spec.meta);
    list.replaceChildren();

    if (name === "today") meta.textContent = `${data.date} · 共 ${data.items.length} 条`;
    if (name === "week") {
      meta.textContent = `${formatTime(data.week_start)} 至 ${formatTime(data.week_end)} · 共 ${data.items.length} 条`;
    }
    if (name === "overdue") meta.textContent = `共 ${data.items.length} 条`;

    data.items.forEach((task) => list.appendChild(renderCard(task)));
    empty.hidden = data.items.length > 0;
  }

  async function loadView(name) {
    const spec = VIEWS[name];
    showError(spec.error, "");
    try {
      const res = await fetch(spec.url);
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.message || "加载失败");
      renderView(name, data);
    } catch (err) {
      showError(spec.error, err.message || "加载失败");
    }
  }

  function showTab(name) {
    document.querySelectorAll(".tab").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.tab === name);
    });
    document.querySelectorAll(".tab-panel").forEach((panel) => {
      panel.hidden = panel.id !== `tab-${name}`;
    });
    if (VIEWS[name]) loadView(name);
    window.dispatchEvent(new CustomEvent("andy:tab-shown", { detail: { tab: name } }));
  }

  document.querySelectorAll(".tab").forEach((btn) => {
    btn.addEventListener("click", () => showTab(btn.dataset.tab));
  });
  document.querySelectorAll("[data-refresh]").forEach((btn) => {
    btn.addEventListener("click", () => loadView(btn.dataset.refresh));
  });
})();
