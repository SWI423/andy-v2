/* Andy V2 · 共用日期时间选择器（G3.5a）：日历 + 24 小时钟面，输出 YYYY-MM-DDTHH:mm */
(function () {
  "use strict";

  const WEEKDAYS = ["日", "一", "二", "三", "四", "五", "六"];
  const state = {
    input: null,
    year: 2026,
    month: 12,
    day: 19,
    hour: 20,
    minute: 0,
    mode: "hour",
  };
  let popover = null;
  const el = {};

  function pad(value) {
    return String(value).padStart(2, "0");
  }

  function daysInMonth(year, month) {
    return new Date(year, month, 0).getDate();
  }

  function nowParts() {
    const d = new Date();
    return {
      year: d.getFullYear(),
      month: d.getMonth() + 1,
      day: d.getDate(),
      hour: d.getHours(),
      minute: Math.floor(d.getMinutes() / 5) * 5,
    };
  }

  function parseValue(text) {
    // 输出/接受格式：YYYY-MM-DDTHH:mm（也兼容空格分隔）
    const match = /^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})/.exec(text || "");
    if (!match) return null;
    const parts = {
      year: Number(match[1]),
      month: Number(match[2]),
      day: Number(match[3]),
      hour: Number(match[4]),
      minute: Number(match[5]),
    };
    if (parts.year < 2000 || parts.year > 2100) return null;
    if (parts.month < 1 || parts.month > 12) return null;
    if (parts.day < 1 || parts.day > daysInMonth(parts.year, parts.month)) return null;
    if (parts.hour < 0 || parts.hour > 23) return null;
    if (parts.minute < 0 || parts.minute > 59) return null;
    return parts;
  }

  function syncFromInput() {
    const parsed = parseValue(state.input ? state.input.value : "") || nowParts();
    state.year = parsed.year;
    state.month = parsed.month;
    state.day = parsed.day;
    state.hour = parsed.hour;
    state.minute = parsed.minute;
    state.mode = "hour";
  }

  function clampState() {
    state.year = Math.min(2100, Math.max(2000, Number(state.year) || 2026));
    state.month = Math.min(12, Math.max(1, Number(state.month) || 1));
    const maxDay = daysInMonth(state.year, state.month);
    state.day = Math.min(maxDay, Math.max(1, Number(state.day) || 1));
    state.hour = Math.min(23, Math.max(0, Number(state.hour) || 0));
    state.minute = Math.min(59, Math.max(0, Number(state.minute) || 0));
  }

  function valueText() {
    return `${state.year}-${pad(state.month)}-${pad(state.day)}T${pad(state.hour)}:${pad(state.minute)}`;
  }

  function buildPopover() {
    popover = document.createElement("div");
    popover.className = "dt-popover";
    popover.hidden = true;
    popover.setAttribute("role", "dialog");
    popover.setAttribute("aria-label", "选择日期时间");
    popover.innerHTML = `
      <div class="dt-head">
        <span class="dt-title" data-el="title"></span>
        <span class="dt-sub">选择日期与时间</span>
      </div>
      <div class="dt-date-fields">
        <label>年 <input type="number" data-el="year" min="2000" max="2100" aria-label="年份" /></label>
        <label>月 <select data-el="month" aria-label="月份"></select></label>
        <label>日 <select data-el="day" aria-label="日期"></select></label>
      </div>
      <div class="dt-cal-nav">
        <button type="button" data-el="prev" aria-label="上个月">‹ 上月</button>
        <span data-el="monthLabel"></span>
        <button type="button" data-el="next" aria-label="下个月">下月 ›</button>
      </div>
      <div class="dt-weekdays">${WEEKDAYS.map((d) => `<span>${d}</span>`).join("")}</div>
      <div class="dt-days" data-el="days"></div>
      <div class="dt-time-panel">
        <div class="dt-time-readout">
          <input type="number" min="0" max="23" data-el="hourInput" aria-label="小时" />
          <span>:</span>
          <input type="number" min="0" max="59" data-el="minuteInput" aria-label="分钟" />
          <span class="dt-sub" style="font-family:var(--sans);font-size:12px;margin-left:6px">24 小时制</span>
        </div>
        <div class="dt-mode-tabs">
          <button type="button" data-el="hourMode">选小时</button>
          <button type="button" data-el="minuteMode">选分钟</button>
        </div>
        <div class="clock-face" data-el="clock">
          <div class="clock-hand" data-el="hand"></div>
          <div class="clock-center"></div>
        </div>
      </div>
      <div class="dt-actions">
        <button type="button" class="dt-clear" data-el="clear">清空</button>
        <button type="button" data-el="cancel">取消</button>
        <button type="button" class="primary" data-el="ok">确定</button>
      </div>
    `;
    document.body.appendChild(popover);
    popover.querySelectorAll("[data-el]").forEach((node) => {
      el[node.dataset.el] = node;
    });

    const monthSelect = el.month;
    for (let m = 1; m <= 12; m += 1) {
      const option = document.createElement("option");
      option.value = String(m);
      option.textContent = `${m} 月`;
      monthSelect.appendChild(option);
    }

    el.year.addEventListener("change", () => {
      state.year = Number(el.year.value);
      clampState();
      renderAll();
    });
    el.month.addEventListener("change", () => {
      state.month = Number(el.month.value);
      clampState();
      renderAll();
    });
    el.day.addEventListener("change", () => {
      state.day = Number(el.day.value);
      clampState();
      renderAll();
    });
    el.prev.addEventListener("click", () => {
      state.month -= 1;
      if (state.month < 1) {
        state.month = 12;
        state.year -= 1;
      }
      clampState();
      renderAll();
    });
    el.next.addEventListener("click", () => {
      state.month += 1;
      if (state.month > 12) {
        state.month = 1;
        state.year += 1;
      }
      clampState();
      renderAll();
    });
    el.hourInput.addEventListener("change", () => {
      state.hour = Number(el.hourInput.value);
      clampState();
      renderAll();
    });
    el.minuteInput.addEventListener("change", () => {
      state.minute = Number(el.minuteInput.value);
      clampState();
      renderAll();
    });
    el.hourMode.addEventListener("click", () => {
      state.mode = "hour";
      renderClock();
    });
    el.minuteMode.addEventListener("click", () => {
      state.mode = "minute";
      renderClock();
    });
    el.clear.addEventListener("click", () => {
      commit("");
      close();
    });
    el.cancel.addEventListener("click", close);
    el.ok.addEventListener("click", () => {
      clampState();
      commit(valueText());
      close();
    });
    popover.addEventListener("click", (event) => event.stopPropagation());
    document.addEventListener("click", () => close());
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") close();
    });
  }

  function renderTitle() {
    el.title.textContent = `${state.year}年${state.month}月${state.day}日 ${pad(state.hour)}:${pad(state.minute)}`;
  }

  function renderDateFields() {
    el.year.value = String(state.year);
    el.month.value = String(state.month);
    const total = daysInMonth(state.year, state.month);
    el.day.replaceChildren();
    for (let d = 1; d <= total; d += 1) {
      const option = document.createElement("option");
      option.value = String(d);
      option.textContent = `${d} 日`;
      el.day.appendChild(option);
    }
    el.day.value = String(state.day);
    el.monthLabel.textContent = `${state.year}年${state.month}月`;
  }

  function renderCalendar() {
    const days = el.days;
    days.replaceChildren();
    const firstWeekday = new Date(state.year, state.month - 1, 1).getDay();
    for (let i = 0; i < firstWeekday; i += 1) {
      const blank = document.createElement("button");
      blank.type = "button";
      blank.className = "dt-day is-empty";
      blank.tabIndex = -1;
      days.appendChild(blank);
    }
    const today = nowParts();
    const total = daysInMonth(state.year, state.month);
    for (let d = 1; d <= total; d += 1) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "dt-day";
      btn.textContent = String(d);
      if (state.year === today.year && state.month === today.month && d === today.day) {
        btn.classList.add("is-today");
      }
      if (d === state.day) btn.classList.add("is-selected");
      btn.addEventListener("click", () => {
        state.day = d;
        renderAll();
      });
      days.appendChild(btn);
    }
  }

  function renderClock() {
    const face = el.clock;
    face.querySelectorAll(".clock-btn").forEach((node) => node.remove());
    const center = 112;
    const radius = 78;
    const isHour = state.mode === "hour";
    const count = isHour ? 24 : 12;
    const selected = isHour ? state.hour : Math.round(state.minute / 5) * 5;
    for (let i = 0; i < count; i += 1) {
      const value = isHour ? i : i * 5;
      const deg = (i / count) * 360 - 90;
      const rad = (deg * Math.PI) / 180;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "clock-btn";
      btn.textContent = pad(value);
      btn.style.left = `${center + Math.cos(rad) * radius}px`;
      btn.style.top = `${center + Math.sin(rad) * radius}px`;
      if (value === selected) btn.classList.add("is-selected");
      btn.addEventListener("click", () => {
        if (isHour) {
          state.hour = value;
          state.mode = "minute";
        } else {
          state.minute = value;
        }
        renderAll();
      });
      face.appendChild(btn);
    }
    const selectedIndex = isHour ? state.hour : Math.round(state.minute / 5) * 5;
    const handDeg = (selectedIndex / count) * 360 - 90;
    el.hand.style.transform = `rotate(${handDeg}deg)`;
    el.hourMode.classList.toggle("active", isHour);
    el.minuteMode.classList.toggle("active", !isHour);
  }

  function renderAll() {
    renderTitle();
    renderDateFields();
    renderCalendar();
    el.hourInput.value = pad(state.hour);
    el.minuteInput.value = pad(state.minute);
    renderClock();
  }

  function commit(value) {
    if (!state.input) return;
    state.input.value = value;
    state.input.dispatchEvent(new Event("input", { bubbles: true }));
    state.input.dispatchEvent(new Event("change", { bubbles: true }));
  }

  function positionPopover() {
    const rect = state.input.getBoundingClientRect();
    const popHeight = popover.offsetHeight || 480;
    const popWidth = Math.min(356, window.innerWidth - 16);
    let left = rect.left + window.scrollX;
    left = Math.min(left, window.scrollX + window.innerWidth - popWidth - 8);
    left = Math.max(window.scrollX + 8, left);
    let top = rect.bottom + window.scrollY + 6;
    if (rect.bottom + popHeight + 12 > window.innerHeight && rect.top > popHeight) {
      top = rect.top + window.scrollY - popHeight - 6;
    }
    popover.style.left = `${left}px`;
    popover.style.top = `${Math.max(window.scrollY + 8, top)}px`;
  }

  function openFor(input) {
    if (!popover) buildPopover();
    state.input = input;
    syncFromInput();
    renderAll();
    popover.hidden = false;
    positionPopover();
  }

  function close() {
    if (popover) popover.hidden = true;
  }

  function init() {
    document.querySelectorAll("input[data-datetime-picker]").forEach((input) => {
      input.setAttribute("aria-haspopup", "dialog");
      input.addEventListener("click", (event) => {
        event.stopPropagation();
        openFor(input);
      });
      input.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          openFor(input);
        }
      });
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
