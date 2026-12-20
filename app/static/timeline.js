/* Andy V2 · 时间轨（G3.5 修正）：墨白主题、统一今日/本周/逾期/时间轨视图 + 本周/本月/本年/全部/自定义 */
(function () {
  "use strict";

  const DAY = 24 * 3600 * 1000;
  const HOUR = 3600 * 1000;
  const WEEKDAYS = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"];
  const COLORS = ["#2B55D9", "#B96A16", "#0E7C66", "#D93A2B", "#6E56CF", "#8B908C"];
  const RAIL_W = 200;
  const LABEL_GAP = 172;
  const VIEW_SPECS = {
    today: { container: "timeline-today", empty: "今天没有任务" },
    week: { container: "timeline-week", empty: "本周没有任务" },
    overdue: { container: "timeline-overdue", empty: "没有逾期的任务" },
    timeline: { container: "timeline-all", empty: "" },
  };

  const state = {
    tab: "tasks",
    rangeKind: "all",
    selectedId: null,
    seq: 0,
    last: null,
  };

  let drawer = null;
  let drawerContent = null;
  let drawerGoal = null;

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function pad(value) {
    return String(value).padStart(2, "0");
  }

  function hhmm(date) {
    return `${pad(date.getHours())}:${pad(date.getMinutes())}`;
  }

  function parseStamp(iso) {
    if (!iso) return null;
    const stamp = Date.parse(iso);
    return Number.isNaN(stamp) ? null : stamp;
  }

  function startOfDay(date) {
    return new Date(date.getFullYear(), date.getMonth(), date.getDate());
  }

  function addDays(date, days) {
    return new Date(date.getFullYear(), date.getMonth(), date.getDate() + days);
  }

  function sameDay(a, b) {
    return (
      a.getFullYear() === b.getFullYear() &&
      a.getMonth() === b.getMonth() &&
      a.getDate() === b.getDate()
    );
  }

  function dayDiff(a, b) {
    return Math.round((startOfDay(a) - startOfDay(b)) / DAY);
  }

  function relDay(date, now) {
    const diff = dayDiff(date, now);
    if (diff === 0) return "今天";
    if (diff === -1) return "昨天";
    if (diff === 1) return "明天";
    return WEEKDAYS[date.getDay()];
  }

  function inputValue(date) {
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
  }

  function clamp(value, min, max) {
    return Math.min(max, Math.max(min, value));
  }

  function ratioOf(stamp, range) {
    return clamp((stamp - range[0]) / (range[1] - range[0] || 1), 0, 1);
  }

  function isOverdue(task, now) {
    const due = parseStamp(task.due_at);
    return due !== null && due < now && (task.status === "未开始" || task.status === "在做");
  }

  function mondayOf(date) {
    const base = startOfDay(date);
    const offset = (base.getDay() + 6) % 7;
    return addDays(base, -offset);
  }

  function rangeForPreset(kind, now) {
    if (kind === "week") {
      const start = mondayOf(now);
      return { start, end: addDays(start, 7) };
    }
    if (kind === "month") {
      const start = new Date(now.getFullYear(), now.getMonth(), 1);
      return { start, end: new Date(now.getFullYear(), now.getMonth() + 1, 1) };
    }
    if (kind === "year") {
      const start = new Date(now.getFullYear(), 0, 1);
      return { start, end: new Date(now.getFullYear() + 1, 0, 1) };
    }
    return null;
  }

  function queryRangeForPreset(kind, now) {
    const range = rangeForPreset(kind, now);
    if (!range) return {};
    const last = new Date(range.end.getTime() - 60 * 1000);
    return { from: inputValue(range.start), to: inputValue(last) };
  }

  function buildQuery(params) {
    const search = new URLSearchParams();
    if (params.from) search.set("from", params.from);
    if (params.to) search.set("to", params.to);
    const text = search.toString();
    return text ? `?${text}` : "";
  }

  async function fetchTimeline(params) {
    const res = await fetch(`/api/timeline${buildQuery(params || {})}`);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.message || "时间轨加载失败");
    return data;
  }

  function computedRange(data, now) {
    const stamps = [];
    (data.lanes || []).forEach((lane) => {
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
    let min = stamps.length ? Math.min(...stamps) : now - 14 * DAY;
    let max = stamps.length ? Math.max(...stamps) : now + 14 * DAY;
    if (!(max > min)) {
      min = now - 7 * DAY;
      max = now + 7 * DAY;
    }
    const padMs = Math.max((max - min) * 0.05, 12 * HOUR);
    return [min - padMs, max + padMs];
  }

  function computeDisplayRange(mode, rangeKind, data, now) {
    if (mode === "day") {
      const start = startOfDay(now);
      return [start.getTime(), addDays(start, 1).getTime()];
    }
    if (mode === "week") {
      const start = mondayOf(now);
      return [start.getTime(), addDays(start, 7).getTime()];
    }
    if (mode === "month" || mode === "year") {
      const r = rangeForPreset(mode, now);
      return [r.start.getTime(), r.end.getTime()];
    }
    if (mode === "overdue") {
      const dues = (data.lanes || [])
        .flatMap((lane) => lane.tasks || [])
        .map((task) => parseStamp(task.due_at))
        .filter((value) => value !== null);
      const todayStart = startOfDay(now).getTime();
      const earliest = dues.length ? Math.min(...dues) : todayStart - 4 * DAY;
      const start = Math.min(startOfDay(new Date(earliest)).getTime(), todayStart - 4 * DAY);
      return [start, addDays(startOfDay(now), 1).getTime()];
    }
    if (mode === "custom") {
      const fromInput = document.getElementById("timeline-from");
      const toInput = document.getElementById("timeline-to");
      const from = fromInput && fromInput.value ? parseStamp(fromInput.value) : null;
      const to = toInput && toInput.value ? parseStamp(toInput.value) : null;
      if (from !== null && to !== null && to > from) return [from, to + 60 * 1000];
      const auto = computedRange(data, now);
      if (from !== null && to === null) return [from, Math.max(auto[1], from + DAY)];
      if (to !== null && from === null) return [Math.min(auto[0], to - DAY), to + 60 * 1000];
      return auto;
    }
    return computedRange(data, now);
  }

  function filterOverdueData(data, now) {
    const tasks = [];
    (data.lanes || []).forEach((lane) => {
      (lane.tasks || []).forEach((task) => {
        if (isOverdue(task, now)) tasks.push(task);
      });
    });
    tasks.sort((a, b) => (parseStamp(a.due_at) || 0) - (parseStamp(b.due_at) || 0) || a.id - b.id);
    return { lanes: [{ kind: "overdue", title: "逾期未结", tasks }] };
  }

  function filterEmptyLanes(data, mode, keepEmpty) {
    const lanes = data.lanes || [];
    if (keepEmpty || mode === "all" || mode === "custom") return lanes;
    const kept = lanes.filter((lane) => (lane.tasks || []).length > 0);
    if (kept.length) return kept;
    return lanes.filter((lane) => lane.kind === "single");
  }

  function axisModel(range, mode, now) {
    const ticks = [];
    const grids = [];
    let todayBand = null;
    const spanDays = (range[1] - range[0]) / DAY;

    function addTick(ratio, main, sub, extraClass) {
      const pct = clamp(ratio * 100, 4, 96);
      ticks.push({ left: pct, main, sub, className: extraClass || "" });
    }
    function addGrid(ratio) {
      if (ratio > 0.005 && ratio < 0.995) grids.push(ratio * 100);
    }

    if (mode === "day") {
      for (let h = 0; h <= 24; h += 4) {
        const ratio = h / 24;
        addTick(ratio, `${pad(h)}:00`, "", "ax-time");
        if (h > 0 && h < 24) addGrid(ratio);
      }
      return { ticks, grids, todayBand };
    }

    if (mode === "week") {
      const start = new Date(range[0]);
      for (let i = 0; i < 7; i += 1) {
        const day = addDays(startOfDay(start), i);
        const dayStart = day.getTime();
        const ratio = (dayStart + DAY / 2 - range[0]) / (range[1] - range[0]);
        const today = sameDay(day, now);
        addTick(ratio, String(day.getDate()), today ? `今天 · ${WEEKDAYS[day.getDay()]}` : WEEKDAYS[day.getDay()], today ? "is-today" : "");
        if (i > 0) addGrid((dayStart - range[0]) / (range[1] - range[0]));
        if (today) todayBand = [(dayStart - range[0]) / (range[1] - range[0]), (dayStart + DAY - range[0]) / (range[1] - range[0])];
      }
      return { ticks, grids, todayBand };
    }

    if (mode === "month") {
      const start = startOfDay(new Date(range[0]));
      const days = Math.round(spanDays);
      let lastWeekStart = -1;
      for (let i = 0; i < days; i += 1) {
        const day = addDays(start, i);
        const dayStart = day.getTime();
        if (day.getDay() === 1) {
          const ratio = (dayStart - range[0]) / (range[1] - range[0]);
          addGrid(ratio);
          const centerRatio = (dayStart + DAY / 2 - range[0]) / (range[1] - range[0]);
          addTick(centerRatio, String(day.getDate()), `${day.getMonth() + 1}月 · ${WEEKDAYS[day.getDay()]}`, sameDay(day, now) ? "is-today" : "");
          lastWeekStart = i;
        }
        if (i === 0) {
          const centerRatio = (dayStart + DAY / 2 - range[0]) / (range[1] - range[0]);
          addTick(centerRatio, String(day.getDate()), `${day.getMonth() + 1}月 · ${WEEKDAYS[day.getDay()]}`, sameDay(day, now) ? "is-today" : "");
        }
        if (sameDay(day, now)) {
          todayBand = [(dayStart - range[0]) / (range[1] - range[0]), (dayStart + DAY - range[0]) / (range[1] - range[0])];
        }
      }
      if (lastWeekStart < 0) {
        const fallback = addDays(start, days - 1);
        addTick((fallback.getTime() + DAY / 2 - range[0]) / (range[1] - range[0]), String(fallback.getDate()), `${fallback.getMonth() + 1}月 · ${WEEKDAYS[fallback.getDay()]}`, "");
      }
      return { ticks, grids, todayBand };
    }

    if (mode === "year") {
      const start = new Date(range[0]);
      for (let m = 0; m < 12; m += 1) {
        const monthStart = new Date(start.getFullYear(), m, 1);
        const monthEnd = new Date(start.getFullYear(), m + 1, 1);
        const ratio = (monthStart.getTime() - range[0]) / (range[1] - range[0]);
        if (m > 0) addGrid(ratio);
        addTick(
          (monthStart.getTime() + (monthEnd - monthStart) / 2 - range[0]) / (range[1] - range[0]),
          `${m + 1}月`,
          m === 0 ? String(start.getFullYear()) : "",
          ""
        );
      }
      const todayStart = startOfDay(now).getTime();
      if (todayStart >= range[0] && todayStart < range[1]) {
        todayBand = [(todayStart - range[0]) / (range[1] - range[0]), (todayStart + DAY - range[0]) / (range[1] - range[0])];
      }
      return { ticks, grids, todayBand };
    }

    // all / custom：按跨度选刻度
    if (spanDays <= 2) {
      for (let h = 0; h <= 24; h += 4) {
        const ratio = h / 24;
        addTick(ratio, `${pad(h)}:00`, "", "ax-time");
        if (h > 0 && h < 24) addGrid(ratio);
      }
      return { ticks, grids, todayBand };
    }
    if (spanDays <= 14) {
      const start = startOfDay(new Date(range[0]));
      const days = Math.max(1, Math.ceil(spanDays));
      for (let i = 0; i < days; i += 1) {
        const day = addDays(start, i);
        const dayStart = day.getTime();
        const centerRatio = (dayStart + DAY / 2 - range[0]) / (range[1] - range[0]);
        if (centerRatio < 0 || centerRatio > 1) continue;
        const today = sameDay(day, now);
        addTick(centerRatio, String(day.getDate()), today ? `今天 · ${WEEKDAYS[day.getDay()]}` : WEEKDAYS[day.getDay()], today ? "is-today" : "");
        if (centerRatio > 0.02) addGrid((dayStart - range[0]) / (range[1] - range[0]));
        if (today) todayBand = [(dayStart - range[0]) / (range[1] - range[0]), (dayStart + DAY - range[0]) / (range[1] - range[0])];
      }
      return { ticks, grids, todayBand };
    }
    if (spanDays <= 150) {
      const start = startOfDay(new Date(range[0]));
      const step = Math.max(1, Math.round(spanDays / 8));
      const days = Math.ceil(spanDays);
      for (let i = 0; i < days; i += step) {
        const day = addDays(start, i);
        const dayStart = day.getTime();
        const centerRatio = (dayStart + DAY / 2 - range[0]) / (range[1] - range[0]);
        if (centerRatio < 0 || centerRatio > 1) continue;
        addTick(centerRatio, `${day.getMonth() + 1}.${day.getDate()}`, WEEKDAYS[day.getDay()], sameDay(day, now) ? "is-today" : "");
        if (i > 0) addGrid((dayStart - range[0]) / (range[1] - range[0]));
      }
      return { ticks, grids, todayBand };
    }
    const first = new Date(range[0]);
    let cursor = new Date(first.getFullYear(), first.getMonth(), 1);
    while (cursor.getTime() < range[1]) {
      const next = new Date(cursor.getFullYear(), cursor.getMonth() + 1, 1);
      const ratio = (cursor.getTime() - range[0]) / (range[1] - range[0]);
      if (ratio > 0.01) addGrid(ratio);
      addTick(
        (cursor.getTime() + (next - cursor) / 2 - range[0]) / (range[1] - range[0]),
        `${cursor.getMonth() + 1}月`,
        String(cursor.getFullYear()),
        ""
      );
      cursor = next;
    }
    return { ticks, grids, todayBand };
  }

  function nodeMarkup(task, overdue, selected) {
    const status = task.status;
    let s = '<svg viewBox="0 0 44 44" width="44" height="44" aria-hidden="true">';
    s += '<circle cx="22" cy="22" r="15.5" fill="var(--paper)"/>';
    if (selected) {
      s += '<circle cx="22" cy="22" r="19" fill="none" stroke="var(--ink)" stroke-width="1.1" stroke-dasharray="2 3" opacity=".55"/>';
    }
    if (overdue) {
      s += '<circle cx="22" cy="22" r="14.2" fill="none" stroke="var(--crimson)" stroke-width="1.2" opacity=".38"/>';
    }
    if (status === "在做") {
      s += '<circle class="pulse" cx="22" cy="22" r="10.6" fill="none" stroke="var(--teal)" stroke-width="1.4"/>';
      s += '<circle cx="22" cy="22" r="10.6" fill="var(--paper-2)"/>';
      s += '<path d="M22 11.4 A10.6 10.6 0 0 0 22 32.6 Z" fill="var(--teal)"/>';
      s += `<circle cx="22" cy="22" r="10.6" fill="none" stroke="${overdue ? "var(--crimson)" : "var(--teal)"}" stroke-width="2.2"/>`;
    } else if (status === "已提交") {
      s += '<circle cx="22" cy="22" r="9.6" fill="var(--ink)"/>';
      s += '<path d="M18.2 25.8 L25.8 18.2 M19.4 18.2 H25.8 V24.6" fill="none" stroke="var(--paper-2)" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/>';
    } else if (status === "已完成") {
      s += '<circle cx="22" cy="22" r="9.8" fill="var(--green)"/>';
      s += '<path d="M17.4 22.6 L20.6 25.8 L26.8 18.6" fill="none" stroke="var(--paper-2)" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/>';
    } else if (status === "已取消") {
      s += '<circle cx="22" cy="22" r="9.4" fill="none" stroke="var(--ink)" stroke-width="1.6" stroke-dasharray="3 3" opacity=".55"/>';
      s += '<line x1="17" y1="27" x2="27" y2="17" stroke="var(--ink)" stroke-width="1.6" opacity=".55"/>';
    } else {
      s += `<circle cx="22" cy="22" r="9.3" fill="var(--paper-2)" stroke="${overdue ? "var(--crimson)" : "var(--ink)"}" stroke-width="1.9"/>`;
    }
    if (task.priority === "高" && (status === "未开始" || status === "在做")) {
      s += '<circle cx="36.5" cy="7.5" r="6.6" fill="var(--crimson)"/>';
      s += '<text x="36.5" y="11.4" text-anchor="middle" font-size="10.5" font-weight="800" fill="var(--paper-2)" font-family="Arial, sans-serif">!</text>';
    }
    s += "</svg>";
    return s;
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

  function laneProgress(lane, now) {
    const phases = milestoneRanges(lane);
    if (!phases.length) return null;
    let index = phases.findIndex((phase) => now >= phase.start && now < phase.end);
    if (index < 0) index = now < phases[0].start ? 0 : phases.length - 1;
    return {
      phases,
      index,
      sub: `阶段 ${index + 1} / ${phases.length} · ${phases[index].title}`,
      bar: phases.map((_, i) => (i < index ? "on" : i === index ? "cur" : "")).join("|"),
    };
  }

  function metaLine(task, mode, now) {
    const due = new Date(parseStamp(task.due_at));
    const od = isOverdue(task, now);
    if (mode === "day") return `${hhmm(due)} · ${task.category}`;
    if (mode === "overdue") return `逾期 ${Math.max(1, dayDiff(now, due))} 天 · ${relDay(due, now)} ${hhmm(due)}`;
    if (od) return `逾期 ${Math.max(1, dayDiff(now, due))} 天 · ${relDay(due, now)} ${hhmm(due)}`;
    return `${relDay(due, now)} ${hhmm(due)} · ${WEEKDAYS[due.getDay()]}`;
  }

  function subtitleFor(mode, range, rangeKind) {
    const start = new Date(range[0]);
    if (mode === "day") return `${start.getMonth() + 1}月${start.getDate()}日 · ${WEEKDAYS[start.getDay()]}`;
    if (mode === "week") {
      const end = addDays(start, 6);
      const prefix = rangeKind === "week" && state.tab === "timeline" ? "本周 · " : "";
      return `${prefix}${start.getMonth() + 1}.${start.getDate()} — ${end.getMonth() + 1}.${end.getDate()}`;
    }
    if (mode === "month") {
      const end = addDays(new Date(range[1]), -1);
      return `本月 · ${start.getFullYear()}.${pad(start.getMonth() + 1)}.${pad(start.getDate())} — ${pad(end.getMonth() + 1)}.${pad(end.getDate())}`;
    }
    if (mode === "year") return `本年 · ${start.getFullYear()}年1月 — 12月`;
    if (mode === "overdue") {
      const end = new Date(range[1] - 1);
      return `${start.getMonth() + 1}.${start.getDate()} — ${end.getMonth() + 1}.${end.getDate()}`;
    }
    if (mode === "custom") return `自定义 · ${start.getMonth() + 1}.${start.getDate()} — ${new Date(range[1]).getMonth() + 1}.${new Date(range[1]).getDate()}`;
    return "全部任务 · 按截止时间定位";
  }

  function titleFor(mode) {
    if (mode === "day") return "今天";
    if (mode === "week" && state.tab === "week") return "本周";
    if (mode === "overdue") return "逾期";
    if (mode === "week") return "时间轨 · 本周";
    if (mode === "month") return "时间轨 · 本月";
    if (mode === "year") return "时间轨 · 本年";
    if (mode === "custom") return "时间轨 · 自定义";
    return "时间轨 · 全部";
  }

  function makeLegend() {
    const footer = el("footer", "legend");
    const group = el("div", "legend-group");
    const items = [
      ["未开始", '<svg width="16" height="16" viewBox="0 0 16 16"><circle cx="8" cy="8" r="5.5" fill="#fff" stroke="currentColor" stroke-width="1.4"/></svg>'],
      ["在做", '<svg width="16" height="16" viewBox="0 0 16 16"><circle cx="8" cy="8" r="5.5" fill="#fff" stroke="#0E7C66" stroke-width="1.5"/><path d="M8 2.5 A5.5 5.5 0 0 0 8 13.5 Z" fill="#0E7C66"/></svg>'],
      ["已提交", '<svg width="16" height="16" viewBox="0 0 16 16"><circle cx="8" cy="8" r="5.5" fill="#101211"/><path d="M5.6 9.6 L10.4 6.4 M6.8 6.4 H10.4 V10" fill="none" stroke="#fff" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round"/></svg>'],
      ["已完成", '<svg width="16" height="16" viewBox="0 0 16 16"><circle cx="8" cy="8" r="5.5" fill="#12805C"/><path d="M5.4 8.2 L7.1 9.9 L10.6 6.3" fill="none" stroke="#fff" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round"/></svg>'],
      ["已取消", '<svg width="16" height="16" viewBox="0 0 16 16"><circle cx="8" cy="8" r="5.2" fill="none" stroke="currentColor" stroke-width="1.3" stroke-dasharray="2.5 2.5"/><line x1="5.4" y1="10.6" x2="10.6" y2="5.4" stroke="currentColor" stroke-width="1.3"/></svg>'],
    ];
    items.forEach(([label, svg]) => {
      const span = el("span", "lg");
      span.innerHTML = svg;
      span.appendChild(document.createTextNode(label));
      group.appendChild(span);
    });
    const sep = el("span", "lg-sep");
    group.appendChild(sep);
    const lineItems = [
      ["已经过的时间", '<span class="lg-line solid"></span>'],
      ["还没到的时间", '<span class="lg-line dotted"></span>'],
      ["逾期", '<span class="lg-ring"></span>'],
      ["高优先级", '<span class="lg-priority">!</span>'],
    ];
    lineItems.forEach(([label, mark]) => {
      const span = el("span", "lg");
      span.innerHTML = mark;
      span.appendChild(document.createTextNode(label));
      group.appendChild(span);
    });
    footer.appendChild(group);
    const tip = el("div", "legend-tip");
    tip.innerHTML = "点一个<b>站点</b>，看「<b>上次做到哪</b>」";
    footer.appendChild(tip);
    return footer;
  }

  function buildModel(tab, data, now) {
    let mode = tab;
    let rangeKind = "all";
    if (tab === "today") mode = "day";
    if (tab === "week") mode = "week";
    if (tab === "overdue") mode = "overdue";
    if (tab === "timeline") {
      rangeKind = state.rangeKind;
      if (rangeKind === "week") mode = "week";
      else if (rangeKind === "month") mode = "month";
      else if (rangeKind === "year") mode = "year";
      else if (rangeKind === "custom") mode = "custom";
      else mode = "all";
    }
    let working = data;
    if (mode === "overdue") working = filterOverdueData(data, now);
    const visibleLanes = filterEmptyLanes(working, mode, tab === "timeline");
    const range = computeDisplayRange(mode, rangeKind, working, now);
    const lanes = visibleLanes.map((lane, index) => {
      const tasks = (lane.tasks || []).slice().sort((a, b) => (parseStamp(a.due_at) || 0) - (parseStamp(b.due_at) || 0) || a.id - b.id);
      const color =
        lane.kind === "overdue" ? COLORS[3] : lane.kind === "single" ? COLORS[5] : COLORS[index % 5];
      return { ...lane, tasks, color, phases: milestoneRanges(lane) };
    });
    return {
      tab,
      mode,
      rangeKind,
      range,
      lanes,
      rangeLabel: rangeKind,
    };
  }

  function layoutLanes(lanes, range, mode, plotWidth, laneAreaHeight) {
    let cursorTop = 0;
    const laidOut = lanes.map((lane) => {
      const rows = [];
      const items = lane.tasks.map((task) => {
        const due = parseStamp(task.due_at) || range[0];
        const x = ratioOf(due, range) * plotWidth;
        let row = 0;
        while (rows[row] && rows[row].some((px) => Math.abs(px - x) < LABEL_GAP)) row += 1;
        rows[row] = rows[row] || [];
        rows[row].push(x);
        return { task, due, x, row };
      });
      const rowCount = Math.max(1, rows.length);
      const minH = mode === "overdue" ? 240 : 178;
      const height = Math.max(minH, 110 + rowCount * 46 + 24);
      const top = cursorTop;
      cursorTop += height;
      return { ...lane, items, rowCount, top, height, lineY: top + (mode === "overdue" ? 120 : 76) };
    });
    const total = Math.max(cursorTop, laneAreaHeight);
    const offset = Math.max(0, (total - cursorTop) / 2);
    laidOut.forEach((lane) => {
      lane.top = lane.top + offset;
      lane.lineY = lane.lineY + offset;
    });
    return { lanes: laidOut, totalHeight: total };
  }

  function renderStage(container, model, now) {
    const tab = model.tab;
    const spec = VIEW_SPECS[tab] || VIEW_SPECS.timeline;
    const tasksCount = model.lanes.reduce((sum, lane) => sum + lane.tasks.length, 0);

    if ((tab === "today" || tab === "week" || tab === "overdue") && tasksCount === 0) {
      container.replaceChildren();
      const empty = el("div", "empty-state");
      empty.appendChild(el("h1", "", tab === "today" ? "今天" : tab === "week" ? "本周" : "逾期"));
      empty.appendChild(el("p", "", spec.empty));
      container.appendChild(empty);
      return;
    }

    const stage = el("div", "stage");
    const stageHead = el("div", "stage-head");
    const headline = el("div", "headline");
    const title = titleFor(model.mode);
    headline.appendChild(el("h1", "", title));
    const sub = el("p");
    sub.appendChild(el("span", "", subtitleFor(model.mode, model.range, model.rangeKind)));
    let second = `${model.lanes.length} 条轨道 · ${tasksCount} 个站点`;
    if (model.mode === "overdue") {
      const dues = model.lanes.flatMap((lane) => lane.tasks.map((task) => parseStamp(task.due_at) || now));
      const maxOd = dues.length ? Math.max(...dues.map((due) => Math.max(1, dayDiff(now, new Date(due))))) : 0;
      second = `${tasksCount} 件未结 · 最早逾期 ${maxOd} 天`;
    }
    sub.appendChild(el("span", "", second));
    headline.appendChild(sub);
    stageHead.appendChild(headline);

    const plotHead = el("div", "plot-head");
    const axis = axisModel(model.range, model.mode, now);
    axis.ticks.forEach((tick) => {
      const node = el("div", `ax ${tick.className}`.trim());
      node.style.left = `${tick.left.toFixed(1)}%`;
      if (tick.sub) node.appendChild(el("i", "", tick.sub));
      node.appendChild(el("b", "", tick.main));
      plotHead.appendChild(node);
    });
    stageHead.appendChild(plotHead);
    stage.appendChild(stageHead);

    const stageWidth = container.clientWidth || 1200;
    const plotWidth = Math.max(320, stageWidth - RAIL_W);
    const laneAreaHeight = model.mode === "overdue" ? 360 : model.lanes.length <= 1 ? 430 : 520;
    const layout = layoutLanes(model.lanes, model.range, model.mode, plotWidth, laneAreaHeight);

    const map = el("div", "map");
    map.style.height = `${layout.totalHeight}px`;
    const rail = el("div", "rail-col");
    const plot = el("div", "plot");

    // 网格、过去底色、今天列带
    const gridLayer = el("div", "plot-grid");
    if (axis.todayBand) {
      const band = el("div", "today-band");
      band.style.left = `${clamp(axis.todayBand[0], 0, 1) * 100}%`;
      band.style.width = `${Math.max(0.2, (clamp(axis.todayBand[1], 0, 1) - clamp(axis.todayBand[0], 0, 1)) * 100)}%`;
      gridLayer.appendChild(band);
    }
    const nowRatio = ratioOf(now.getTime(), model.range);
    if (now.getTime() > model.range[0]) {
      const past = el("div", "past-overlay");
      past.style.width = `${clamp((Math.min(now.getTime(), model.range[1]) - model.range[0]) / (model.range[1] - model.range[0]), 0, 1) * 100}%`;
      gridLayer.appendChild(past);
    }
    axis.grids.forEach((pct) => {
      const line = el("div", "grid-line");
      line.style.left = `${pct}%`;
      gridLayer.appendChild(line);
    });
    plot.appendChild(gridLayer);

    // 每个轨道
    layout.lanes.forEach((lane, laneIndex) => {
      const head = el("div", "lane-h");
      head.style.top = `${lane.top}px`;
      head.style.height = `${lane.height}px`;
      head.style.setProperty("--c", lane.color);
      const row = el("div", "lh-row");
      const swatch = el("span", "lh-swatch");
      swatch.style.setProperty("--c", lane.color);
      row.appendChild(swatch);
      row.appendChild(el("span", "lh-title", lane.title));
      head.appendChild(row);

      const progress = lane.kind === "goal" ? laneProgress(lane, now) : null;
      let laneSub = "";
      if (lane.kind === "overdue") laneSub = `${lane.tasks.length} 件`;
      else if (lane.kind === "single") laneSub = `未挂目标 · ${lane.tasks.length} 件`;
      else if (progress) laneSub = progress.sub;
      else laneSub = `目标 · ${lane.tasks.length} 件`;
      head.appendChild(el("div", "lh-sub", laneSub));
      if (progress) {
        const bar = el("span", "lh-bar");
        bar.style.setProperty("--c", lane.color);
        progress.bar.split("|").forEach((cls) => {
          const i = el("i", cls);
          bar.appendChild(i);
        });
        head.appendChild(bar);
      }
      rail.appendChild(head);

      // 阶段带
      lane.phases.forEach((phase) => {
        if (phase.end < model.range[0] || phase.start > model.range[1]) return;
        const left = ratioOf(clamp(phase.start, model.range[0], model.range[1]), model.range) * 100;
        const right = ratioOf(clamp(phase.end, model.range[0], model.range[1]), model.range) * 100;
        const band = el("div", "phase-band");
        band.style.left = `${left}%`;
        band.style.width = `${Math.max(1.5, right - left)}%`;
        band.style.top = `${lane.top + 8}px`;
        band.style.setProperty("--band-line", lane.color);
        band.appendChild(el("span", "phase-label", `阶段：${phase.title}`));
        plot.appendChild(band);
      });

      // 轨道线：过去实线 + 未来虚线
      const line = el("div", "lane-line");
      line.style.top = `${lane.lineY}px`;
      line.style.setProperty("--c", lane.color);
      const solidEnd = clamp(nowRatio, 0, 1);
      if (solidEnd > 0.001) {
        const past = el("span", "line-past");
        past.style.width = `${solidEnd * 100}%`;
        line.appendChild(past);
      }
      if (solidEnd < 0.999) {
        const future = el("span", "line-future");
        future.style.left = `${solidEnd * 100}%`;
        future.style.width = `${(1 - solidEnd) * 100}%`;
        line.appendChild(future);
      }
      plot.appendChild(line);

      // 节点与标签
      lane.items.forEach((item) => {
        const task = item.task;
        const overdue = isOverdue(task, now);
        const node = el("button", "node");
        node.type = "button";
        node.dataset.id = String(task.id);
        if (state.selectedId === task.id) node.classList.add("is-sel");
        node.style.left = `${item.x.toFixed(1)}px`;
        node.style.top = `${lane.lineY}px`;
        node.innerHTML = `<span class="node-inner">${nodeMarkup(task, overdue, state.selectedId === task.id)}</span>`;
        const aria = `${task.title}，${task.status}${overdue ? `，逾期 ${Math.max(1, dayDiff(now, new Date(item.due)))} 天` : ""}，截止 ${relDay(new Date(item.due), now)} ${hhmm(new Date(item.due))}`;
        node.setAttribute("aria-label", aria);
        node.addEventListener("click", (event) => {
          event.stopPropagation();
          openDrawer(task, lane, now);
        });

        const label = el("button", "lbl timeline-label");
        label.type = "button";
        label.dataset.id = String(task.id);
        if (state.selectedId === task.id) label.classList.add("is-sel");
        const labelX = clamp(item.x, 88, plotWidth - 88);
        label.style.left = `${labelX.toFixed(1)}px`;
        label.style.top = `${lane.lineY + 25 + item.row * 46}px`;
        label.appendChild(el("span", "lbl-t", task.title));
        const meta = el("span", `lbl-m${overdue ? " is-od" : ""}`, metaLine(task, model.mode, now));
        label.appendChild(meta);
        label.addEventListener("click", (event) => {
          event.stopPropagation();
          openDrawer(task, lane, now);
        });

        const hoverIn = () => {
          node.classList.add("is-hover");
          label.classList.add("is-hover");
        };
        const hoverOut = () => {
          node.classList.remove("is-hover");
          label.classList.remove("is-hover");
        };
        node.addEventListener("mouseenter", hoverIn);
        node.addEventListener("mouseleave", hoverOut);
        label.addEventListener("mouseenter", hoverIn);
        label.addEventListener("mouseleave", hoverOut);

        plot.appendChild(node);
        plot.appendChild(label);
      });

      if (!lane.items.length) {
        const empty = el("span", "lane-empty", "暂无任务");
        empty.style.top = `${lane.lineY + 18}px`;
        plot.appendChild(empty);
      }
    });

    // 现在线
    if (now.getTime() >= model.range[0] && now.getTime() <= model.range[1]) {
      const line = el("div", "now-line");
      line.style.left = `${nowRatio * 100}%`;
      plot.appendChild(line);
      const pill = el("div", "now-pill");
      const pillPos = clamp(nowRatio * plotWidth, 48, plotWidth - 48);
      pill.style.left = `${pillPos}px`;
      pill.textContent = `现在 ${hhmm(now)}`;
      plot.appendChild(pill);
    }

    map.appendChild(rail);
    map.appendChild(plot);
    stage.appendChild(map);
    stage.appendChild(makeLegend());

    container.replaceChildren(stage);
  }

  function renderCurrent(model, now) {
    const containerId = VIEW_SPECS[model.tab].container;
    const container = document.getElementById(containerId);
    if (!container) return;
    renderStage(container, model, now);
  }

  async function refreshOverdueBadge() {
    try {
      const res = await fetch("/api/views/overdue");
      if (!res.ok) return;
      const data = await res.json();
      const badge = document.getElementById("overdue-badge");
      if (!badge) return;
      const count = (data.items || []).length;
      badge.hidden = count === 0;
      badge.textContent = String(count);
    } catch (_err) {
      // 角标非关键信息
    }
  }

  async function loadForTab(tab) {
    if (!VIEW_SPECS[tab]) return;
    state.tab = tab;
    const seq = ++state.seq;
    const now = new Date();
    const spec = VIEW_SPECS[tab];
    let params = {};
    let working = null;

    if (tab === "today") {
      const start = startOfDay(now);
      const end = addDays(start, 1);
      params = { from: inputValue(start), to: inputValue(new Date(end.getTime() - 60 * 1000)) };
    } else if (tab === "week") {
      params = queryRangeForPreset("week", now);
    } else if (tab === "timeline") {
      if (state.rangeKind === "week" || state.rangeKind === "month" || state.rangeKind === "year") {
        params = queryRangeForPreset(state.rangeKind, now);
      } else if (state.rangeKind === "custom") {
        const fromEl = document.getElementById("timeline-from");
        const toEl = document.getElementById("timeline-to");
        params = { from: fromEl ? fromEl.value : "", to: toEl ? toEl.value : "" };
      }
    }

    try {
      const data = await fetchTimeline(params);
      if (seq !== state.seq) return;
      if (tab === "overdue") {
        working = filterOverdueData(data, now);
        state.last = { tab, data: working, now };
      } else {
        state.last = { tab, data, now };
      }
      const model = buildModel(tab, state.last.data, now);
      renderCurrent(model, now);
      if (tab === "overdue") refreshOverdueBadge();
    } catch (err) {
      if (seq !== state.seq) return;
      const container = document.getElementById(spec.container);
      if (!container) return;
      container.replaceChildren(el("div", "empty-state", err.message || "时间轨加载失败"));
    }
  }

  function updateSelectedClasses(id) {
    state.selectedId = id;
    document.querySelectorAll(".node, .lbl").forEach((node) => {
      node.classList.toggle("is-sel", node.dataset.id === String(id));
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
    updateSelectedClasses(null);
  }

  function countdownInfo(task, due, now) {
    if (task.status === "已完成") return { text: "已完成", tone: "done" };
    if (task.status === "已提交") return { text: "已提交 · 等结果", tone: "calm" };
    const diff = due - now;
    if (diff < 0) return { text: `已逾期 ${Math.max(1, dayDiff(new Date(now), new Date(due)))} 天`, tone: "danger" };
    const mins = Math.floor(diff / 60000);
    const hours = Math.floor(mins / 60);
    const days = Math.floor(hours / 24);
    const text = days >= 1 ? `还剩 ${days} 天 ${hours % 24} 小时` : hours >= 1 ? `还剩 ${hours} 小时 ${mins % 60} 分` : `只剩 ${mins} 分钟`;
    return { text, tone: diff <= DAY ? "soon" : "calm" };
  }

  function renderDrawer(task, lane, now, detail) {
    ensureDrawer();
    if (!drawer || !drawerContent) return;
    const dueStamp = parseStamp(task.due_at) || now;
    const due = new Date(dueStamp);
    const overdue = isOverdue(task, now);
    const cd = countdownInfo(task, dueStamp, now);

    drawerGoal.replaceChildren();
    const chipDot = el("i");
    chipDot.style.background = lane.color || "var(--slate)";
    drawerGoal.appendChild(chipDot);
    drawerGoal.appendChild(document.createTextNode(lane.kind === "goal" ? `目标 · ${lane.title}` : lane.kind === "overdue" ? "逾期未结" : "单件任务"));

    drawerContent.replaceChildren();
    drawerContent.appendChild(el("h2", "d-title", task.title));

    const dueRow = el("div", "d-due");
    const dueText = el("span", "", overdue ? "原定截止 " : "截止 ");
    dueText.appendChild(el("strong", "", `${relDay(due, new Date(now))} ${hhmm(due)}`));
    dueText.appendChild(document.createTextNode(` · ${formatFullDate(due)}`));
    dueRow.appendChild(dueText);
    dueRow.appendChild(el("span", `count count-${cd.tone}`, cd.text));
    dueRow.appendChild(el("span", "d-status", task.status));
    drawerContent.appendChild(dueRow);

    const noteSec = el("section", "d-sec");
    const noteHead = el("div", "sec-k");
    noteHead.appendChild(el("span", "", "上次做到哪"));
    noteSec.appendChild(noteHead);
    const noteText = detail && detail.progress_note ? detail.progress_note : "";
    noteSec.appendChild(el("p", noteText ? "d-note" : "d-note is-empty", noteText || "还没记过"));
    drawerContent.appendChild(noteSec);

    const statusSec = el("section", "d-sec");
    const statusHead = el("div", "sec-k");
    statusHead.appendChild(el("span", "", "状态"));
    statusHead.appendChild(el("span", "sec-extra", task.status));
    statusSec.appendChild(statusHead);
    const steps = el("ol", "steps");
    const statuses = ["未开始", "在做", "已提交", "已完成"];
    const cur = statuses.indexOf(task.status);
    statuses.forEach((name, index) => {
      const li = el("li");
      if (index < cur) li.classList.add("done");
      if (index === cur) li.classList.add("cur");
      li.appendChild(el("i"));
      li.appendChild(el("span", "", name));
      steps.appendChild(li);
    });
    statusSec.appendChild(steps);
    drawerContent.appendChild(statusSec);

    const infoSec = el("section", "d-sec");
    const infoHead = el("div", "sec-k");
    infoHead.appendChild(el("span", "", "任务信息"));
    infoSec.appendChild(infoHead);
    const attrs = el("dl", "d-attrs");
    const rows = [
      ["分类 / 优先级", `${task.category} / ${task.priority}`],
      ["来源", detail && detail.source ? detail.source : "—"],
      ["提交方式", detail && detail.submit_method ? detail.submit_method : "—"],
      ["标签", detail && detail.tags && detail.tags.length ? detail.tags.join("、") : "无"],
    ];
    rows.forEach(([label, value]) => {
      const wrap = el("div");
      wrap.appendChild(el("dt", "", label));
      wrap.appendChild(el("dd", "", value || "—"));
      attrs.appendChild(wrap);
    });
    infoSec.appendChild(attrs);
    drawerContent.appendChild(infoSec);

    const hint = el(
      "p",
      "d-readonly",
      "需要改状态、编辑字段或更新进度？点下方「在任务页编辑」，会直接打开这条任务。",
    );
    drawerContent.appendChild(hint);
    const drawerActions = el("div", "d-actions");
    const editLink = el("button", "ghost-btn d-edit-link", "在任务页编辑");
    editLink.type = "button";
    editLink.addEventListener("click", () => {
      const taskId = task.id;
      closeDrawer();
      if (typeof window.andyOpenTask === "function") {
        window.andyOpenTask(taskId);
      } else if (typeof window.andyShowTab === "function") {
        window.andyShowTab("tasks");
      }
    });
    drawerActions.appendChild(editLink);
    drawerContent.appendChild(drawerActions);
  }

  function formatFullDate(date) {
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${hhmm(date)}`;
  }

  async function openDrawer(task, lane, now) {
    ensureDrawer();
    updateSelectedClasses(task.id);
    renderDrawer(task, lane, now, null);
    if (drawer) drawer.hidden = false;
    try {
      const res = await fetch(`/api/tasks/${task.id}`);
      if (!res.ok) return;
      const detail = await res.json();
      if (state.selectedId === task.id && drawer && !drawer.hidden) renderDrawer(task, lane, now, detail);
    } catch (_err) {
      // 详情加载失败时保留时间轨已有字段
    }
  }

  function setActiveRange(kind) {
    state.rangeKind = kind;
    document.querySelectorAll(".range-presets button").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.range === kind);
    });
    const custom = document.getElementById("timeline-filter");
    if (custom) custom.hidden = kind !== "custom";
  }

  function showCustomRange() {
    setActiveRange("custom");
  }

  // 事件绑定
  document.querySelectorAll(".range-presets button").forEach((btn) => {
    btn.addEventListener("click", () => {
      const kind = btn.dataset.range;
      if (kind === "custom") {
        showCustomRange();
        return;
      }
      setActiveRange(kind);
      if (state.tab === "timeline") loadForTab("timeline");
    });
  });

  const filterForm = document.getElementById("timeline-filter");
  if (filterForm) {
    filterForm.addEventListener("submit", (event) => {
      event.preventDefault();
      setActiveRange("custom");
      loadForTab("timeline");
    });
  }
  const cancelCustom = document.getElementById("timeline-cancel");
  if (cancelCustom) {
    cancelCustom.addEventListener("click", () => {
      const custom = document.getElementById("timeline-filter");
      if (custom) custom.hidden = true;
      setActiveRange("all");
      if (state.tab === "timeline") loadForTab("timeline");
    });
  }

  window.addEventListener("andy:tab-shown", (event) => {
    const tab = event.detail && event.detail.tab;
    if (!tab) return;
    // 最高级交互原则（用户确认）：视图绑定的卡片不能跨界面残留；切换界面先关闭时间轨抽屉
    closeDrawer();
    if (tab === "timeline") {
      const filter = document.getElementById("timeline-filters");
      if (filter) filter.hidden = false;
      if (!state.rangeKind) state.rangeKind = "all";
      setActiveRange(state.rangeKind);
    }
    if (VIEW_SPECS[tab]) loadForTab(tab);
  });

  window.addEventListener("resize", () => {
    if (!state.last) return;
    const last = state.last;
    if (!VIEW_SPECS[last.tab]) return;
    const now = new Date();
    const model = buildModel(last.tab, last.data, now);
    renderCurrent(model, now);
  });

  refreshOverdueBadge();
})();
