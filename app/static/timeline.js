/* Andy V2 · 时间轨（G3.5b）：日期轴 + 今天线 + 阶段带 + 任务节点 + 标签避让 + 只读抽屉 */
(function () {
  "use strict";

  const DAY = 24 * 3600 * 1000;
  const LANE_STYLES = [
    { line: "#3a5f8a", bg: "rgba(58, 95, 138, 0.08)" },
    { line: "#a2622e", bg: "rgba(162, 98, 46, 0.08)" },
    { line: "#2f6e5d", bg: "rgba(47, 110, 93, 0.08)" },
    { line: "#b4402c", bg: "rgba(180, 64, 44, 0.08)" },
    { line: "#3b7a57", bg: "rgba(59, 122, 87, 0.08)" },
    { line: "#918878", bg: "rgba(145, 136, 120, 0.08)" },
  ];
  const WEEKDAYS = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"];
  const STATUS_CLASS = {
    未开始: "status-todo",
    在做: "status-doing",
    已提交: "status-submitted",
    已完成: "status-done",
  };
  const STATUS_GLYPH = {
    未开始: "·",
    在做: "▶",
    已提交: "✓",
    已完成: "✓",
  };

  let drawer = null;
  let drawerContent = null;
  let drawerGoal = null;
  let drawerSeq = 0;

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function pad(value) {
    return String(value).padStart(2, "0");
  }

  function formatTime(iso) {
    return iso ? iso.slice(0, 16).replace("T", " ") : "";
  }

  function formatMeta(iso) {
    const stamp = parseStamp(iso);
    if (stamp === null) return "";
    const d = new Date(stamp);
    return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
  }

  function parseStamp(iso) {
    if (!iso) return null;
    const stamp = Date.parse(iso);
    return Number.isNaN(stamp) ? null : stamp;
  }

  function clamp(value, min, max) {
    return Math.min(max, Math.max(min, value));
  }

  function ratioOf(stamp, range) {
    return clamp((stamp - range[0]) / (range[1] - range[0] || 1), 0, 1);
  }

  function startOfDay(date) {
    return new Date(date.getFullYear(), date.getMonth(), date.getDate());
  }

  function toInputValue(date) {
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
  }

  function computeRange(data) {
    const stamps = [];
    data.lanes.forEach((lane) => {
      (lane.tasks || []).forEach((task) => {
        const stamp = parseStamp(task.due_at);
        if (stamp !== null) stamps.push(stamp);
      });
      (lane.milestones || []).forEach((phase) => {
        [phase.start_at, phase.due_at].forEach((value) => {
          const stamp = parseStamp(value);
          if (stamp !== null) stamps.push(stamp);
        });
      });
      const deadline = parseStamp(lane.deadline);
      if (deadline !== null) stamps.push(deadline);
    });

    const from = parseStamp(data.from);
    const to = parseStamp(data.to);
    if (from !== null && to !== null && to > from) return [from, to];

    const now = Date.now();
    let min = stamps.length ? Math.min(...stamps) : now - 7 * DAY;
    let max = stamps.length ? Math.max(...stamps) : now + 7 * DAY;
    if (from !== null) min = from;
    if (to !== null) max = to;
    if (!(max > min)) {
      const base = Number.isFinite(min) ? min : now;
      min = base - 7 * DAY;
      max = base + 7 * DAY;
    }
    if (stamps.length < 2 && from === null && to === null) {
      min = now - 7 * DAY;
      max = now + 7 * DAY;
    }
    const padMs = Math.max((max - min) * 0.04, 4 * 3600 * 1000);
    return [from === null ? min - padMs : min, to === null ? max + padMs : max];
  }

  function renderAxis(axis, range) {
    axis.replaceChildren();
    const positions = [0.1, 0.3, 0.5, 0.7, 0.9];
    const spanDays = (range[1] - range[0]) / DAY;
    const today = new Date();
    positions.forEach((pos) => {
      const stamp = range[0] + (range[1] - range[0]) * pos;
      const date = new Date(stamp);
      const tick = el("div", "axis-tick");
      tick.style.left = `${pos * 100}%`;
      const sameDay =
        date.getFullYear() === today.getFullYear() &&
        date.getMonth() === today.getMonth() &&
        date.getDate() === today.getDate();
      if (sameDay) tick.classList.add("is-today");
      const main = spanDays <= 2 ? `${pad(date.getHours())}:${pad(date.getMinutes())}` : `${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
      const sub = spanDays <= 2 ? `${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${WEEKDAYS[date.getDay()]}` : WEEKDAYS[date.getDay()];
      tick.appendChild(el("b", "", main));
      tick.appendChild(el("span", "", sub));
      axis.appendChild(tick);
    });
  }

  function milestoneRanges(lane) {
    const milestones = Array.isArray(lane.milestones) ? lane.milestones : [];
    const deadline = parseStamp(lane.deadline);
    const phases = [];
    milestones.forEach((phase, index) => {
      const start = parseStamp(phase.start_at);
      if (start === null) return;
      let end = parseStamp(phase.due_at);
      if (end === null) {
        const next = milestones[index + 1];
        end = next ? parseStamp(next.start_at) : null;
      }
      if (end === null) end = deadline;
      if (end === null || end <= start) end = start + DAY;
      phases.push({ title: phase.title || "阶段", start, end });
    });
    return phases;
  }

  function addPhaseBands(track, lane, range, style) {
    milestoneRanges(lane).forEach((phase) => {
      if (phase.end < range[0] || phase.start > range[1]) return;
      const left = ratioOf(clamp(phase.start, range[0], range[1]), range) * 100;
      const right = ratioOf(clamp(phase.end, range[0], range[1]), range) * 100;
      const width = Math.max(0.6, right - left);
      const band = el("div", "phase-band");
      band.style.left = `${left}%`;
      band.style.width = `${width}%`;
      band.style.setProperty("--band-color", style.bg);
      band.style.setProperty("--band-line", style.line);
      band.appendChild(el("span", "phase-label", `阶段：${phase.title}`));
      track.appendChild(band);
    });
  }

  function buildLane(lane, range, now, laneIndex) {
    const row = el("div", "timeline-row");
    const style = lane.kind === "single" ? { line: "#918878", bg: "rgba(145, 136, 120, 0.08)" } : LANE_STYLES[laneIndex % LANE_STYLES.length];
    row.style.setProperty("--lane-color", style.line);

    const head = el("div", "lane-head");
    const lhRow = el("div", "lh-row");
    lhRow.appendChild(el("span", "lane-swatch"));
    lhRow.appendChild(el("strong", "lane-title", lane.title));
    head.appendChild(lhRow);
    const taskCount = (lane.tasks || []).length;
    const sub =
      lane.kind === "single"
        ? `未挂目标 · ${taskCount} 件`
        : `目标 · ${taskCount} 件${lane.milestones && lane.milestones.length ? ` · ${lane.milestones.length} 个阶段` : ""}`;
    head.appendChild(el("span", "lane-sub", sub));
    row.appendChild(head);

    const track = el("div", "lane-track");
    track.appendChild(el("div", "lane-line"));

    if (now >= range[0] && now <= range[1]) {
      const nowLine = el("div", "now-line");
      nowLine.style.left = `${ratioOf(now, range) * 100}%`;
      nowLine.appendChild(el("span", "", "今天"));
      track.appendChild(nowLine);
    }

    if (lane.kind === "goal") addPhaseBands(track, lane, range, style);

    const items = [];
    if (!taskCount) {
      track.appendChild(el("span", "lane-empty", "暂无任务"));
    } else {
      (lane.tasks || []).forEach((task) => {
        const due = parseStamp(task.due_at);
        if (due === null) return;
        const overdue = due < now && (task.status === "未开始" || task.status === "在做");

        const node = el("button", "timeline-node");
        node.type = "button";
        node.classList.add(STATUS_CLASS[task.status] || "status-todo");
        if (overdue) node.classList.add("is-overdue");
        node.appendChild(el("span", "node-dot", STATUS_GLYPH[task.status] || "·"));
        node.setAttribute("aria-label", `${task.title}，${task.status}，截止 ${formatTime(task.due_at)}`);
        node.addEventListener("click", (event) => {
          event.stopPropagation();
          openDrawer(task, lane);
        });

        const label = el("button", "timeline-label");
        label.type = "button";
        if (overdue) label.classList.add("is-overdue");
        label.appendChild(el("span", "label-title", task.title));
        label.appendChild(el("span", "label-meta", `${formatMeta(task.due_at)}${overdue ? " · 逾期" : ""}`));
        label.addEventListener("click", (event) => {
          event.stopPropagation();
          openDrawer(task, lane);
        });

        track.appendChild(node);
        track.appendChild(label);
        items.push({ task, due, node, label, x: 0, row: 0 });
      });
    }
    track._timelineItems = items;
    row.appendChild(track);
    return row;
  }

  function layoutLane(row, range, now) {
    const track = row.querySelector(".lane-track");
    if (!track) return;
    const width = track.clientWidth || 900;
    const items = track._timelineItems || [];
    if (!items.length) return;

    items.sort((a, b) => a.due - b.due || a.task.id - b.task.id);
    const rows = [];
    items.forEach((item) => {
      const x = ratioOf(item.due, range) * width;
      let rowIndex = 0;
      while (rows[rowIndex] && rows[rowIndex].some((px) => Math.abs(px - x) < 164)) rowIndex += 1;
      rows[rowIndex] = rows[rowIndex] || [];
      rows[rowIndex].push(x);
      item.x = x;
      item.row = rowIndex;
      item.overdue = item.due < now;
    });
    const maxRow = Math.max(0, rows.length - 1);
    track.style.height = `${150 + maxRow * 38}px`;
    items.forEach((item) => {
      const left = `${(item.x / width) * 100}%`;
      item.node.style.left = left;
      item.node.style.top = "42px";
      item.label.style.left = left;
      item.label.style.top = `${74 + item.row * 38}px`;
    });
  }

  function ensureDrawer() {
    if (drawer) return;
    drawer = document.getElementById("task-drawer");
    drawerContent = document.getElementById("drawer-content");
    drawerGoal = document.getElementById("drawer-goal");
    const closeBtn = document.getElementById("drawer-close");
    if (closeBtn) closeBtn.addEventListener("click", closeDrawer);
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") closeDrawer();
    });
  }

  function closeDrawer() {
    if (drawer) drawer.hidden = true;
  }

  function renderDrawer(task, lane, detail) {
    ensureDrawer();
    if (!drawer || !drawerContent) return;
    drawerGoal.textContent = lane.kind === "goal" ? `目标 · ${lane.title}` : "单件任务";
    drawerContent.replaceChildren();

    drawerContent.appendChild(el("h3", "d-title", task.title));
    const meta = el("div", "d-meta");
    const due = el("span", "", `截止：`);
    due.appendChild(el("strong", "", formatTime(task.due_at) || "未设置"));
    meta.appendChild(due);
    meta.appendChild(el("span", "badge", task.status));
    meta.appendChild(el("span", "", `${task.category} / ${task.priority}`));
    drawerContent.appendChild(meta);

    const noteSection = el("div", "d-section");
    noteSection.appendChild(el("h4", "", "上次做到哪"));
    const noteText = detail && detail.progress_note ? detail.progress_note : "";
    noteSection.appendChild(el("p", noteText ? "d-note" : "d-note is-empty", noteText || "还没记过"));
    drawerContent.appendChild(noteSection);

    const attrs = el("dl", "d-attrs");
    const rows = [
      ["分类 / 优先级", `${task.category} / ${task.priority}`],
      ["来源", detail ? detail.source : "—"],
      ["提交方式", detail && detail.submit_method ? detail.submit_method : "—"],
      ["标签", detail && detail.tags && detail.tags.length ? detail.tags.join("、") : "无"],
    ];
    rows.forEach(([label, value]) => {
      const wrap = el("div", "");
      wrap.appendChild(el("dt", "", label));
      wrap.appendChild(el("dd", "", value || "—"));
      attrs.appendChild(wrap);
    });
    drawerContent.appendChild(attrs);
  }

  async function openDrawer(task, lane) {
    ensureDrawer();
    drawerSeq += 1;
    const seq = drawerSeq;
    renderDrawer(task, lane, null);
    drawer.hidden = false;
    try {
      const res = await fetch(`/api/tasks/${task.id}`);
      if (!res.ok) return;
      const detail = await res.json();
      if (seq === drawerSeq && drawer && !drawer.hidden) renderDrawer(task, lane, detail);
    } catch (_err) {
      // 详情加载失败时保留时间轨已有字段
    }
  }

  function renderEmpty(errorText) {
    const lanes = document.getElementById("timeline-lanes");
    lanes.replaceChildren();
    if (errorText) lanes.appendChild(el("div", "empty", errorText));
  }

  function renderTimeline(data) {
    const lanes = document.getElementById("timeline-lanes");
    lanes.replaceChildren();
    const range = computeRange(data);
    const now = Date.now();

    const axisRow = el("div", "timeline-axis-row");
    axisRow.appendChild(el("div", "axis-spacer"));
    const axis = el("div", "timeline-axis");
    renderAxis(axis, range);
    axisRow.appendChild(axis);
    lanes.appendChild(axisRow);

    const rows = [];
    (data.lanes || []).forEach((lane, index) => {
      const row = buildLane(lane, range, now, index);
      row._range = range;
      lanes.appendChild(row);
      rows.push(row);
    });
    rows.forEach((row) => layoutLane(row, range, now));

    document.getElementById("timeline-meta").textContent =
      data.from || data.to
        ? `筛选：${formatTime(data.from) || "不限"} 至 ${formatTime(data.to) || "不限"}（只读）`
        : "按截止时间定位，只读";
  }

  async function loadTimeline() {
    const errorEl = document.getElementById("timeline-error");
    errorEl.textContent = "";
    const params = new URLSearchParams();
    const from = document.getElementById("timeline-from").value;
    const to = document.getElementById("timeline-to").value;
    if (from) params.set("from", from);
    if (to) params.set("to", to);
    const query = params.toString();
    try {
      const res = await fetch(`/api/timeline${query ? `?${query}` : ""}`);
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.message || "时间轨加载失败");
      renderTimeline(data);
    } catch (err) {
      document.getElementById("timeline-meta").textContent = "按截止时间定位，只读";
      renderEmpty("");
      errorEl.textContent = err.message || "时间轨加载失败";
    }
  }

  function setActiveRange(kind) {
    document.querySelectorAll(".range-presets button").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.range === kind);
    });
  }

  function applyPreset(kind) {
    const fromEl = document.getElementById("timeline-from");
    const toEl = document.getElementById("timeline-to");
    setActiveRange(kind);
    if (kind === "all") {
      fromEl.value = "";
      toEl.value = "";
      loadTimeline();
      return;
    }
    const now = new Date();
    let start;
    let end;
    if (kind === "week") {
      start = startOfDay(now);
      const offset = (start.getDay() + 6) % 7; // 周一为一周起点
      start = new Date(start.getFullYear(), start.getMonth(), start.getDate() - offset);
      end = new Date(start.getFullYear(), start.getMonth(), start.getDate() + 7);
    } else {
      start = new Date(now.getFullYear(), now.getMonth(), 1);
      end = new Date(now.getFullYear(), now.getMonth() + 1, 1);
    }
    fromEl.value = toInputValue(start);
    toEl.value = toInputValue(end);
    loadTimeline();
  }

  document.getElementById("timeline-filter").addEventListener("submit", (event) => {
    event.preventDefault();
    setActiveRange("");
    loadTimeline();
  });
  document.getElementById("timeline-clear").addEventListener("click", () => {
    document.getElementById("timeline-filter").reset();
    setActiveRange("all");
    loadTimeline();
  });
  document.querySelectorAll(".range-presets button").forEach((btn) => {
    btn.addEventListener("click", () => applyPreset(btn.dataset.range));
  });
  window.addEventListener("andy:tab-shown", (event) => {
    if (event.detail && event.detail.tab === "timeline") loadTimeline();
  });
  window.addEventListener("resize", () => {
    const lanes = document.getElementById("timeline-lanes");
    if (!lanes || !lanes.children.length) return;
    lanes.querySelectorAll(".timeline-row").forEach((row) => {
      const track = row.querySelector(".lane-track");
      if (!track || !track._timelineItems || !track._timelineItems.length) return;
      const range = row._range;
      if (range) layoutLane(row, range, Date.now());
    });
  });
})();
