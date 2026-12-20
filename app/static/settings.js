/* Andy V2 · 设置页：默认提前量、默认提示音、长期偏好（一句话抽取候选 + 手动添加） */
(function () {
  "use strict";

  const PREF_KINDS = ["作息", "提醒偏好", "其他"];
  const MAX_LEADS = 20;
  const MIN_LEAD = 1;
  const MAX_LEAD = 43200; // 30 天
  const UNITS = { minute: 1, hour: 60, day: 1440 };

  const state = {
    loaded: false,
    loading: false,
    saving: false,
    extracting: false,
    confirming: false,
    addingManual: false,
    deleting: false,
    leads: [],
    sound: "默认",
    prefs: [],
    candidate: null,
    pendingDeleteId: null,
  };
  let loadPromise = null;
  let statusTimer = null;

  function el(id) {
    return document.getElementById(id);
  }

  function setText(id, text) {
    const node = el(id);
    if (node) node.textContent = text;
  }

  function setStatus(text) {
    const node = el("settings-status");
    if (!node) return;
    node.textContent = text;
    node.classList.toggle("show", Boolean(text));
    if (statusTimer) window.clearTimeout(statusTimer);
    if (text) {
      statusTimer = window.setTimeout(() => {
        node.textContent = "";
        node.classList.remove("show");
      }, 3200);
    }
  }

  async function api(path, options) {
    const opts = options || {};
    const headers = Object.assign({ Accept: "application/json" }, opts.headers || {});
    if (opts.body && !headers["Content-Type"]) headers["Content-Type"] = "application/json";
    const resp = await fetch(path, Object.assign({}, opts, { headers }));
    if (resp.status === 204) return null;
    let data = null;
    try {
      data = await resp.json();
    } catch (_err) {
      data = null;
    }
    if (!resp.ok) {
      const message = data && data.message ? data.message : `请求失败（${resp.status}）`;
      const err = new Error(message);
      err.status = resp.status;
      throw err;
    }
    return data;
  }

  function formatTime(iso) {
    if (!iso) return "";
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return String(iso);
    const pad = (v) => String(v).padStart(2, "0");
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
  }

  function minutesToRow(minutes) {
    // 1440 分钟（默认 24 小时）按「24 小时」展示；2 天及以上才用「天」，更符合日常读法。
    if (minutes >= 2880 && minutes % 1440 === 0) return { amount: minutes / 1440, unit: "day" };
    if (minutes % 60 === 0) return { amount: minutes / 60, unit: "hour" };
    return { amount: minutes, unit: "minute" };
  }

  function rowsToMinutes() {
    const result = [];
    const seen = new Set();
    for (let i = 0; i < state.leads.length; i += 1) {
      const row = state.leads[i];
      const raw = String(row.amount == null ? "" : row.amount).trim();
      if (!/^\d+$/.test(raw)) {
        throw new Error(`第 ${i + 1} 个提前量请填正整数`);
      }
      const amount = Number(raw);
      const factor = UNITS[row.unit] || 1;
      const minutes = amount * factor;
      if (!Number.isSafeInteger(minutes) || minutes < MIN_LEAD || minutes > MAX_LEAD) {
        throw new Error(`第 ${i + 1} 个提前量需在 1 分钟到 30 天（43200 分钟）之间`);
      }
      if (seen.has(minutes)) {
        throw new Error(`提前量不能重复（第 ${i + 1} 个与前面重复）`);
      }
      seen.add(minutes);
      result.push(minutes);
    }
    if (result.length < 1 || result.length > MAX_LEADS) {
      throw new Error("默认提前量需要保留 1–20 个");
    }
    return result;
  }

  function renderLeadRows() {
    const box = el("lead-rows");
    if (!box) return;
    box.replaceChildren();
    state.leads.forEach((row, index) => {
      const line = document.createElement("div");
      line.className = "lead-row";

      const prefix = document.createElement("span");
      prefix.className = "lead-prefix";
      prefix.textContent = "截止前";

      const input = document.createElement("input");
      input.type = "number";
      input.className = "lead-amount";
      input.min = "1";
      input.step = "1";
      input.inputMode = "numeric";
      input.value = row.amount == null ? "" : String(row.amount);
      input.setAttribute("aria-label", `第 ${index + 1} 个提前量的数量`);
      input.addEventListener("input", () => {
        row.amount = input.value;
        setText("leads-error", "");
        setText("settings-error", "");
      });

      const select = document.createElement("select");
      select.className = "lead-unit";
      select.setAttribute("aria-label", `第 ${index + 1} 个提前量的单位`);
      [
        ["minute", "分钟"],
        ["hour", "小时"],
        ["day", "天"],
      ].forEach(([value, label]) => {
        const option = document.createElement("option");
        option.value = value;
        option.textContent = label;
        select.append(option);
      });
      select.value = UNITS[row.unit] ? row.unit : "minute";
      select.addEventListener("change", () => {
        row.unit = select.value;
        setText("leads-error", "");
        setText("settings-error", "");
      });

      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "lead-remove";
      remove.textContent = "删除";
      remove.disabled = state.leads.length <= 1;
      remove.setAttribute("aria-label", `删除第 ${index + 1} 个提前量`);
      remove.addEventListener("click", () => {
        if (state.leads.length <= 1) return;
        state.leads.splice(index, 1);
        setText("leads-error", "");
        setText("settings-error", "");
        renderLeadRows();
      });

      const suffix = document.createElement("span");
      suffix.className = "lead-suffix";
      suffix.textContent = "提醒";
      line.append(prefix, input, select, suffix, remove);
      box.append(line);
    });
    setText("leads-count", `${state.leads.length}/${MAX_LEADS}`);
    const addBtn = el("add-lead-btn");
    if (addBtn) addBtn.disabled = state.leads.length >= MAX_LEADS;
  }

  function syncSoundRadios() {
    document.querySelectorAll('input[name="remind_sound_default"]').forEach((radio) => {
      radio.checked = radio.value === state.sound;
    });
  }

  function renderPrefs() {
    const list = el("pref-list");
    if (!list) return;
    list.replaceChildren();
    setText("prefs-count", `${state.prefs.length} 条`);
    const empty = el("pref-empty");
    if (empty) empty.hidden = state.prefs.length !== 0;

    state.prefs.forEach((item) => {
      const row = document.createElement("article");
      row.className = "pref-item";

      const main = document.createElement("div");
      main.className = "pref-main";

      const kind = document.createElement("span");
      kind.className = "pref-kind";
      kind.dataset.kind = PREF_KINDS.includes(item.kind) ? item.kind : "其他";
      kind.textContent = item.kind;

      const content = document.createElement("p");
      content.className = "pref-content";
      content.textContent = item.content;

      const time = document.createElement("span");
      time.className = "pref-time";
      time.textContent = formatTime(item.created_at);

      main.append(kind, content, time);

      const actions = document.createElement("div");
      actions.className = "pref-actions";

      if (state.pendingDeleteId === item.id) {
        const confirmBtn = document.createElement("button");
        confirmBtn.type = "button";
        confirmBtn.className = "danger";
        confirmBtn.textContent = state.deleting ? "删除中…" : "确认删除";
        confirmBtn.disabled = state.deleting;
        confirmBtn.addEventListener("click", () => deletePreference(item.id));

        const cancelBtn = document.createElement("button");
        cancelBtn.type = "button";
        cancelBtn.textContent = "取消";
        cancelBtn.disabled = state.deleting;
        cancelBtn.addEventListener("click", () => {
          state.pendingDeleteId = null;
          renderPrefs();
        });

        actions.append(confirmBtn, cancelBtn);
      } else {
        const removeBtn = document.createElement("button");
        removeBtn.type = "button";
        removeBtn.textContent = "删除";
        removeBtn.addEventListener("click", () => {
          state.pendingDeleteId = item.id;
          setText("prefs-error", "");
          renderPrefs();
        });
        actions.append(removeBtn);
      }

      row.append(main, actions);
      list.append(row);
    });
  }

  async function deletePreference(id) {
    if (state.deleting) return;
    state.deleting = true;
    setText("prefs-error", "");
    renderPrefs();
    try {
      await api(`/api/preferences/${encodeURIComponent(id)}`, { method: "DELETE" });
      state.prefs = state.prefs.filter((item) => item.id !== id);
      state.pendingDeleteId = null;
      renderPrefs();
      setStatus("偏好已删除");
    } catch (err) {
      setText("prefs-error", err.message || "删除失败，请稍后重试");
    } finally {
      state.deleting = false;
      if (state.pendingDeleteId !== null) renderPrefs();
    }
  }

  function renderAll() {
    renderLeadRows();
    syncSoundRadios();
    renderPrefs();
  }

  function showLoadError(message) {
    const box = el("settings-load-error");
    const text = el("settings-load-error-text");
    if (text) text.textContent = message;
    if (box) box.hidden = false;
  }

  function loadAll() {
    if (state.loading) return loadPromise;
    state.loading = true;
    if (!state.loaded) {
      const loading = el("settings-loading");
      if (loading) loading.hidden = false;
      const content = el("settings-content");
      if (content) content.hidden = true;
    }
    const errorBox = el("settings-load-error");
    if (errorBox) errorBox.hidden = true;

    loadPromise = (async () => {
      try {
        const [settings, prefs] = await Promise.all([
          api("/api/settings"),
          api("/api/preferences"),
        ]);
        const leads = Array.isArray(settings.remind_lead_minutes)
          ? settings.remind_lead_minutes
          : [];
        state.leads = leads.map(minutesToRow);
        state.sound = settings.remind_sound_default === "静音" ? "静音" : "默认";
        state.prefs = prefs && Array.isArray(prefs.items) ? prefs.items : [];
        state.pendingDeleteId = null;
        state.loaded = true;
        const loading = el("settings-loading");
        if (loading) loading.hidden = true;
        const content = el("settings-content");
        if (content) content.hidden = false;
        renderAll();
      } catch (err) {
        showLoadError(err.message || "设置加载失败，请重试");
        if (!state.loaded) {
          const loading = el("settings-loading");
          if (loading) loading.hidden = true;
          const content = el("settings-content");
          if (content) content.hidden = true;
        }
      } finally {
        state.loading = false;
      }
    })();
    return loadPromise;
  }

  function clearCandidate() {
    state.candidate = null;
    const card = el("candidate-card");
    if (card) card.hidden = true;
    setText("candidate-error", "");
    setText("candidate-message", "");
  }

  function updateExtractCount() {
    const input = el("extract-text");
    if (!input) return;
    setText("extract-count", `${input.value.length}/500`);
  }

  function initSettingsForm() {
    const form = el("settings-form");
    if (!form) return;

    document.querySelectorAll('input[name="remind_sound_default"]').forEach((radio) => {
      radio.addEventListener("change", () => {
        if (radio.checked) {
          state.sound = radio.value;
          setText("settings-error", "");
        }
      });
    });

    const addBtn = el("add-lead-btn");
    if (addBtn) {
      addBtn.addEventListener("click", () => {
        if (state.leads.length >= MAX_LEADS) return;
        state.leads.push({ amount: 1, unit: "hour" });
        setText("leads-error", "");
        setText("settings-error", "");
        renderLeadRows();
      });
    }

    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (state.saving) return;
      setText("leads-error", "");
      setText("settings-error", "");
      let leads;
      try {
        leads = rowsToMinutes();
      } catch (err) {
        setText("leads-error", err.message);
        return;
      }
      const btn = el("save-settings-btn");
      state.saving = true;
      if (btn) {
        btn.disabled = true;
        btn.textContent = "保存中…";
      }
      try {
        const saved = await api("/api/settings", {
          method: "PUT",
          body: JSON.stringify({
            remind_lead_minutes: leads,
            remind_sound_default: state.sound,
          }),
        });
        state.leads = (saved.remind_lead_minutes || leads).map(minutesToRow);
        state.sound = saved.remind_sound_default === "静音" ? "静音" : "默认";
        renderLeadRows();
        syncSoundRadios();
        setStatus("已保存");
      } catch (err) {
        setText("settings-error", err.message || "保存失败，请稍后重试");
      } finally {
        state.saving = false;
        if (btn) {
          btn.disabled = false;
          btn.textContent = "保存设置";
        }
      }
    });
  }

  function initExtractForm() {
    const form = el("extract-form");
    const input = el("extract-text");
    if (!form || !input) return;

    input.addEventListener("input", () => {
      updateExtractCount();
      setText("extract-error", "");
    });

    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (state.extracting) return;
      setText("extract-error", "");
      const resultNode = el("extract-result");
      if (resultNode) resultNode.hidden = true;
      const text = input.value.trim();
      if (!text) {
        setText("extract-error", "请输入一句话");
        input.focus();
        return;
      }
      if (text.length > 500) {
        setText("extract-error", "文本过长，请控制在 500 字以内");
        return;
      }
      clearCandidate();
      const btn = el("extract-btn");
      state.extracting = true;
      if (btn) {
        btn.disabled = true;
        btn.textContent = "识别中…";
      }
      try {
        const data = await api("/api/preferences/extract", {
          method: "POST",
          body: JSON.stringify({ text }),
        });
        const candidate = data && data.candidate;
        if (candidate && PREF_KINDS.includes(candidate.kind) && candidate.content) {
          state.candidate = { kind: candidate.kind, content: candidate.content };
          const kindSelect = el("candidate-kind");
          const contentInput = el("candidate-content");
          if (kindSelect) kindSelect.value = candidate.kind;
          if (contentInput) contentInput.value = candidate.content;
          setText("candidate-message", data.message || "请确认后添加");
          setText("candidate-error", "");
          const card = el("candidate-card");
          if (card) card.hidden = false;
          if (contentInput) contentInput.focus();
        } else {
          state.candidate = null;
          const message = (data && data.message) || "没有识别到偏好";
          if (resultNode) {
            resultNode.textContent = message;
            resultNode.hidden = false;
          } else {
            setText("extract-error", message);
          }
        }
      } catch (err) {
        setText("extract-error", err.message || "识别失败，请稍后重试");
      } finally {
        state.extracting = false;
        if (btn) {
          btn.disabled = false;
          btn.textContent = "识别偏好";
        }
      }
    });

    const confirmBtn = el("candidate-confirm");
    if (confirmBtn) {
      confirmBtn.addEventListener("click", async () => {
        if (!state.candidate || state.confirming) return;
        setText("candidate-error", "");
        const kindSelect = el("candidate-kind");
        const contentInput = el("candidate-content");
        const kind = kindSelect ? kindSelect.value : "";
        const content = contentInput ? contentInput.value.trim() : "";
        if (!PREF_KINDS.includes(kind)) {
          setText("candidate-error", "偏好类型只能是 作息 / 提醒偏好 / 其他");
          return;
        }
        if (!content) {
          setText("candidate-error", "偏好内容不能为空");
          if (contentInput) contentInput.focus();
          return;
        }
        if (content.length > 200) {
          setText("candidate-error", "偏好内容不超过 200 字");
          return;
        }
        state.confirming = true;
        confirmBtn.disabled = true;
        confirmBtn.textContent = "添加中…";
        try {
          const created = await api("/api/preferences", {
            method: "POST",
            body: JSON.stringify({ kind, content }),
          });
          state.prefs.unshift(created);
          state.pendingDeleteId = null;
          clearCandidate();
          input.value = "";
          updateExtractCount();
          const resultNode = el("extract-result");
          if (resultNode) resultNode.hidden = true;
          renderPrefs();
          setStatus("偏好已添加");
        } catch (err) {
          setText("candidate-error", err.message || "添加失败，请稍后重试");
        } finally {
          state.confirming = false;
          confirmBtn.disabled = false;
          confirmBtn.textContent = "确认添加";
        }
      });
    }

    const cancelBtn = el("candidate-cancel");
    if (cancelBtn) {
      cancelBtn.addEventListener("click", () => {
        clearCandidate();
      });
    }

    ["candidate-kind", "candidate-content"].forEach((id) => {
      const node = el(id);
      if (node) {
        node.addEventListener("input", () => setText("candidate-error", ""));
        node.addEventListener("change", () => setText("candidate-error", ""));
      }
    });
  }

  function initManualAdd() {
    const toggle = el("manual-toggle");
    const form = el("manual-form");
    if (!toggle || !form) return;

    toggle.addEventListener("click", () => {
      const willOpen = form.hidden;
      form.hidden = !willOpen;
      toggle.setAttribute("aria-expanded", willOpen ? "true" : "false");
      toggle.textContent = willOpen ? "收起手动添加" : "＋ 手动添加";
      if (willOpen) {
        const input = el("manual-content");
        if (input) input.focus();
      }
    });

    ["manual-kind", "manual-content"].forEach((id) => {
      const node = el(id);
      if (node) {
        node.addEventListener("input", () => setText("manual-error", ""));
        node.addEventListener("change", () => setText("manual-error", ""));
      }
    });

    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (state.addingManual) return;
      setText("manual-error", "");
      const kindSelect = el("manual-kind");
      const contentInput = el("manual-content");
      const kind = kindSelect ? kindSelect.value : "";
      const content = contentInput ? contentInput.value.trim() : "";
      if (!PREF_KINDS.includes(kind)) {
        setText("manual-error", "偏好类型只能是 作息 / 提醒偏好 / 其他");
        return;
      }
      if (!content) {
        setText("manual-error", "偏好内容不能为空");
        if (contentInput) contentInput.focus();
        return;
      }
      if (content.length > 200) {
        setText("manual-error", "偏好内容不超过 200 字");
        return;
      }
      const btn = el("manual-submit");
      state.addingManual = true;
      if (btn) {
        btn.disabled = true;
        btn.textContent = "添加中…";
      }
      try {
        const created = await api("/api/preferences", {
          method: "POST",
          body: JSON.stringify({ kind, content }),
        });
        state.prefs.unshift(created);
        state.pendingDeleteId = null;
        renderPrefs();
        if (contentInput) contentInput.value = "";
        setStatus("偏好已添加");
      } catch (err) {
        setText("manual-error", err.message || "添加失败，请稍后重试");
      } finally {
        state.addingManual = false;
        if (btn) {
          btn.disabled = false;
          btn.textContent = "添加偏好";
        }
      }
    });
  }

  function init() {
    const shell = el("tab-settings");
    if (!shell) return;

    initSettingsForm();
    initExtractForm();
    initManualAdd();
    updateExtractCount();

    const retry = el("settings-retry");
    if (retry) retry.addEventListener("click", () => loadAll());

    window.addEventListener("andy:tab-shown", (event) => {
      if (event.detail && event.detail.tab === "settings") loadAll();
    });

    if (!shell.hidden) loadAll();
  }

  init();
})();
