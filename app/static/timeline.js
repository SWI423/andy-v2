/* Andy V2 · 时间轨（只读）：每个目标一条轨道 + 末尾「单件任务」轨道 */
(function () {
  "use strict";

  function formatTime(iso) {
    return iso ? iso.slice(0, 16).replace("T", " ") : "";
  }

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function computeRange(data) {
    if (data.from && data.to) {
      const from = Date.parse(data.from);
      const to = Date.parse(data.to);
      if (!Number.isNaN(from) && !Number.isNaN(to) && to > from) return [from, to];
    }
    const stamps = [];
    data.lanes.forEach((lane) => lane.tasks.forEach((task) => stamps.push(Date.parse(task.due_at))));
    if (!stamps.length) return null;
    let min = Math.min(...stamps);
    let max = Math.max(...stamps);
    if (min === max) {
      min -= 12 * 3600 * 1000;
      max += 12 * 3600 * 1000;
    }
    return [min, max];
  }

  function renderLane(lane, range) {
    const row = el("div", "timeline-lane");
    const head = el("div", "lane-head");
    head.appendChild(el("strong", "lane-title", lane.title));
    head.appendChild(el("span", "badge", lane.kind === "single" ? "单件" : "目标"));
    row.appendChild(head);

    const track = el("div", "lane-track");
    if (!lane.tasks.length) {
      track.appendChild(el("span", "lane-empty", "暂无任务"));
    } else if (range) {
      const [min, max] = range;
      const span = max - min || 1;
      lane.tasks.forEach((task, index) => {
        const stamp = Date.parse(task.due_at);
        const ratio = Math.min(1, Math.max(0, (stamp - min) / span));
        const chip = el("div", "timeline-chip", `${task.title} · ${formatTime(task.due_at)}`);
        chip.style.left = `${(ratio * 100).toFixed(2)}%`;
        chip.style.top = `${(index % 3) * 32}px`;
        chip.title = `${task.title}｜${formatTime(task.due_at)}｜${task.status}｜${task.category}/${task.priority}`;
        track.appendChild(chip);
      });
    }
    row.appendChild(track);
    return row;
  }

  function renderTimeline(data) {
    const lanes = document.getElementById("timeline-lanes");
    lanes.replaceChildren();
    const range = computeRange(data);
    data.lanes.forEach((lane) => lanes.appendChild(renderLane(lane, range)));
    document.getElementById("timeline-meta").textContent = data.from || data.to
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
      errorEl.textContent = err.message || "时间轨加载失败";
    }
  }

  document.getElementById("timeline-filter").addEventListener("submit", (event) => {
    event.preventDefault();
    loadTimeline();
  });
  document.getElementById("timeline-clear").addEventListener("click", () => {
    document.getElementById("timeline-filter").reset();
    loadTimeline();
  });
  window.addEventListener("andy:tab-shown", (event) => {
    if (event.detail && event.detail.tab === "timeline") loadTimeline();
  });
})();
