/* Andy V2 · 顶部标签切换、日期时钟与新建入口 */
(function () {
  "use strict";

  const WEEKDAYS = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"];
  const tabs = Array.from(document.querySelectorAll(".tab"));
  const panels = Array.from(document.querySelectorAll(".tab-panel"));
  const timelineFilters = document.getElementById("timeline-filters");

  function pad(value) {
    return String(value).padStart(2, "0");
  }

  function updateClock() {
    const now = new Date();
    const stamp = document.getElementById("today-stamp");
    const clock = document.getElementById("clock");
    if (stamp) {
      stamp.textContent = `${now.getFullYear()}年${now.getMonth() + 1}月${now.getDate()}日 · ${WEEKDAYS[now.getDay()]}`;
    }
    if (clock) clock.textContent = `${pad(now.getHours())}:${pad(now.getMinutes())}`;
  }

  function showTab(name) {
    tabs.forEach((btn) => {
      const active = btn.dataset.tab === name;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });
    panels.forEach((panel) => {
      panel.hidden = panel.id !== `tab-${name}`;
    });
    if (timelineFilters) timelineFilters.hidden = name !== "timeline";
    window.dispatchEvent(new CustomEvent("andy:tab-shown", { detail: { tab: name } }));
  }

  tabs.forEach((btn) => {
    btn.addEventListener("click", () => showTab(btn.dataset.tab));
  });

  const newTaskBtn = document.getElementById("new-task-btn");
  if (newTaskBtn) {
    newTaskBtn.addEventListener("click", () => {
      showTab("tasks");
      const title = document.getElementById("title");
      if (title) title.focus();
      window.scrollTo({ top: 0, behavior: "smooth" });
    });
  }

  updateClock();
  window.setInterval(updateClock, 15000);
  window.andyShowTab = showTab;
})();
