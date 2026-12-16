// SPDX-License-Identifier: AGPL-3.0-or-later
// The panel only knows Zotero items and the local queue. Model credentials never enter it.
var PaperUI = (() => {
  "use strict";
  const ns = "http://www.w3.org/1999/xhtml";
  const title = "PDF 全文翻译（DSH）";
  const active = new Set(["pending", "queued", "running", "paused", "metadata"]);
  const historyFields = new Map([["done", "clearDone"], ["cancelled", "clearCancelled"], ["skipped", "clearSkipped"]]);
  const canClear = job => historyFields.has(job.status) && !job.archiving;
  const canRecheck = job => job.status === "skipped" && job.canRecheckMetadata && !job.archiving;
  const names = {pending:"等待附件", metadata:"待识别", queued:"排队中", running:"翻译中", paused:"已暂停",
    done:"已归档", error:"失败", skipped:"已跳过", cancelled:"已取消"};
  let core, chrome, paneID, base, panel, toast, toastTimer, syncPickers;
  let menuKeys = [], tempItems, draft, connected, models, busy, readIndex = 0, lastJobs;
  const doc = () => panel?.document;
  const $ = id => doc().getElementById(id);
  const opened = () => !!panel && !panel.closed && !!$("jobs");
  const prefs = () => core.getPrefs();
  const show = (id, on) => { $(id).hidden = !on; };
  function el(tag, text, cls) {
    let x = doc().createElementNS(ns, tag);
    if (text != null) x.textContent = text;
    if (cls) x.className = cls;
    return x;
  }
  function feedback(text, bad = false) {
    if (!opened()) return;
    $("feedback").textContent = text;
    $("feedback").className = bad ? "bad" : "";
    show("feedback", !!text);
  }
  function report(error) {
    Zotero.logError(error);
    const text = String(error?.message || error).slice(0, 300);
    if (opened()) feedback(text, true);
    else Services.prompt.alert(Zotero.getMainWindow(), title, text);
  }
  const handle = fun => (...args) => Promise.resolve().then(() => fun(...args)).catch(report);
  function registerMenus(id) {
    function entry(caption, callback) {
      return {
        menuType: "menuitem",
        onShowing: (_ev, ctx) => ctx.menuElem.setAttribute("label", caption),
        onCommand: handle((_ev, ctx) => callback(Array.from(ctx.items || [])))
      };
    }
    function add(target, key, menu) {
      const uid = Zotero.MenuManager.registerMenu({
        menuID: "paper-dsh-" + key, pluginID: id, target, menus: [menu]
      });
      if (uid) menuKeys.push(uid);
      else Zotero.logError(new Error("无法注册翻译菜单 " + key));
    }
    add("main/menubar/tools", "tools", {...entry(title + "…", () => open()), icon: base + "mark.svg"});
    add("main/library/item", "item", {
      menuType: "submenu", icon: base + "mark.svg",
      onShowing(_ev, ctx) {
        ctx.menuElem.setAttribute("label", title);
        ctx.setVisible(!!ctx.items?.some(i => i.isRegularItem?.() || i.isPDFAttachment?.()));
      },
      menus: [
        entry("翻译所选文献", items => submitDefault(items)),
        entry("指定模型翻译…", items => open(items)),
        {menuType: "separator"},
        entry("任务与设置…", () => open())
      ]
    });
  }
  async function submitDefault(items) {
    if (!items.length) return;
    const p = prefs();
    if (!(p.model && p.provider)) return open(items);
    const count = await core.enqueue(items);
    open(null, queuedText(count));
  }
  function queuedText(count) {
    if (!count) return "没有新增任务。请确认原条目下有英文 PDF，且尚未翻译或入队。";
    return "已加入 " + count + " 个翻译任务" + (prefs().paused ? "，恢复队列后开始处理。" : "。");
  }

  // Gecko's native popups can be transparent in Zotero chrome dialogs.
  // The hidden selects store values only. A single in-document list handles all four fields.
  function setupPickers(win) {
    const menu = $("choices");
    let owner, index = -1;
    function close() {
      if (!owner) return;
      owner.setAttribute("aria-expanded", "false");
      owner.removeAttribute("aria-activedescendant");
      owner = null;
      menu.hidden = true;
      menu.replaceChildren();
      index = -1;
    }
    function focus(i, scroll = true) {
      menu.children[index]?.classList.remove("focused");
      index = Math.max(0, Math.min(i, menu.children.length - 1));
      const row = menu.children[index];
      row.classList.add("focused");
      owner.setAttribute("aria-activedescendant", row.id);
      if (scroll) row.scrollIntoView({block:"nearest"});
    }
    function place() {
      if (!owner) return;
      const box = owner.getBoundingClientRect();
      const {clientHeight:h, clientWidth:w} = win.document.documentElement;
      const above = box.top - 12, below = h - box.bottom - 12;
      const up = below < 220 && above > below;
      menu.style.maxHeight = Math.min(280, Math.max(32, up ? above : below)) + "px";
      menu.style.minWidth = Math.min(box.width, w - 16) + "px";
      menu.style.left = Math.max(8, Math.min(box.left, w - menu.offsetWidth - 8)) + "px";
      menu.style.top = (up ? box.top - menu.offsetHeight - 4 : box.bottom + 4) + "px";
    }
    function build(id) {
      const select = $(id), button = el("button", "", "picker");
      const caption = select.parentElement.firstChild.textContent.trim();
      button.id = id + "Button";
      button.setAttribute("role", "combobox");
      button.setAttribute("aria-label", caption);
      button.setAttribute("aria-controls", "choices");
      button.setAttribute("aria-expanded", "false");
      button.setAttribute("aria-haspopup", "listbox");
      select.after(button);
      function choose(option) {
        close();
        button.focus();
        if (select.value === option.value) return;
        select.value = option.value;
        select.onchange();
      }
      function expand() {
        close();
        const options = Array.from(select.options).filter(o => !o.disabled);
        if (!options.length) return;
        owner = button;
        button.focus();
        button.setAttribute("aria-expanded", "true");
        menu.setAttribute("aria-label", caption);
        options.forEach((option, i) => {
          const row = el("div", option.textContent);
          row.id = "choice-" + i;
          row.setAttribute("role", "option");
          row.setAttribute("aria-selected", String(option.selected));
          row.onmousemove = () => focus(i, false);
          row.onclick = () => choose(option);
          menu.append(row);
        });
        menu.hidden = false;
        place();
        focus(options.findIndex(o => o.selected));
      }
      button.onclick = () => owner === button ? close() : expand();
      button.onkeydown = e => {
        if (e.key === "Tab") return close();
        if (!["ArrowDown","ArrowUp","Home","End","Enter"," "].includes(e.key)) return;
        e.preventDefault();
        const wasOpen = owner === button;
        if (!wasOpen) expand();
        if (!owner) return;
        if (e.key === "Home") focus(0);
        else if (e.key === "End") focus(menu.children.length - 1);
        else if (wasOpen && e.key === "ArrowDown") focus(index + 1);
        else if (wasOpen && e.key === "ArrowUp") focus(index - 1);
        else if (wasOpen) menu.children[index].click();
      };
      return () => {
        button.disabled = select.disabled;
        button.textContent = select.selectedOptions[0]?.textContent || "";
        button.title = select.title || button.textContent;
      };
    }
    const refresh = ["provider","model","effort","concurrency"].map(build);
    win.addEventListener("keydown", e => {
      if (e.key !== "Escape" || !$("historyOverlay").hidden) return;
      if (!owner) return win.close();
      e.preventDefault();
      e.stopPropagation();
      close();
    }, true);
    win.addEventListener("pointerdown", e => {
      if (owner && !owner.contains(e.target) && !menu.contains(e.target)) close();
    }, true);
    menu.onmousedown = e => e.preventDefault();
    win.addEventListener("blur", close);
    win.addEventListener("resize", place);
    win.addEventListener("scroll", place);
    return () => { close(); refresh.forEach(sync => sync()); };
  }

  function setupQueueDialogs(win) {
    const overlay = $("historyOverlay"), status = $("historyStatus");
    const background = doc().querySelectorAll("header, .setup, .queue");
    const checks = Array.from(historyFields.values(), id => $(id));
    const history = {
      trigger: $("clearHistory"), dialog: $("historyDialog"), cancel: $("cancelClear"),
      confirm: $("confirmClear"), eligible: canClear, controls: checks
    };
    const metadata = {
      trigger: $("recheckMetadata"), dialog: $("metadataDialog"), cancel: $("cancelMetadata"),
      confirm: $("confirmMetadata"), eligible: canRecheck, controls: []
    };
    let current, snapshot = [], submitting = false, timer;
    function selectedIDs() {
      return snapshot.filter(j => current === metadata || $(historyFields.get(j.status)).checked).map(j => j.id);
    }
    function updateCount() {
      const n = selectedIDs().length;
      current.confirm.disabled = !n || submitting;
      if (current === metadata) {
        $("metadataHint").textContent = "仅检查因等待 Zotero 识别条目信息而跳过的 " + n + " 项。";
        current.confirm.textContent = submitting ? "正在检查…" : "确认补译";
      } else current.confirm.textContent = submitting ? "正在清理…" : "清理 " + n + " 项";
    }
    function close() {
      if (submitting || !current) return;
      const {trigger, dialog} = current;
      current = null;
      overlay.hidden = true;
      dialog.hidden = true;
      snapshot = [];
      background.forEach(node => { node.inert = false; });
      (trigger.hidden || trigger.disabled ? $("pause") : trigger).focus();
    }
    function openDialog(action) {
      if (current || action.trigger.disabled) return;
      // Capture values, not live job objects. Finishing a translation cannot add it to this selection.
      snapshot = Array.from(core.jobs()).filter(action.eligible).map(({id, status}) => ({id, status}));
      if (!snapshot.length) return render();
      current = action;
      status.textContent = "";
      if (action === history) for (const [state, id] of historyFields) {
        const input = $(id), n = snapshot.filter(j => j.status === state).length;
        input.checked = n > 0;
        input.disabled = !n;
        input.parentElement.setAttribute("aria-disabled", String(!n));
        $(id + "Count").textContent = n + " 项";
      }
      updateCount();
      background.forEach(node => { node.inert = true; });
      overlay.hidden = false;
      action.dialog.hidden = false;
      action.cancel.focus();
    }
    for (const check of checks) check.onchange = updateCount;
    overlay.onclick = e => { if (e.target === overlay) close(); };
    win.addEventListener("keydown", e => {
      if (overlay.hidden) return;
      if (e.key === "Escape") {
        e.preventDefault();
        close();
      } else if (e.key === "Tab") {
        const controls = [...current.controls, current.cancel, current.confirm].filter(node => !node.disabled);
        const first = controls[0], last = controls[controls.length - 1];
        if (submitting || e.target === (e.shiftKey ? first : last)) {
          e.preventDefault();
          (e.shiftKey ? last : first)?.focus();
        }
      }
    }, true);
    async function submit(action) {
      if (current !== action || submitting || action.confirm.disabled) return;
      const ids = selectedIDs();
      if (!ids.length) return;
      submitting = true;
      action.cancel.disabled = true;
      for (const check of action.controls) check.disabled = true;
      updateCount();
      try {
        const n = action === metadata ? await core.recheckMetadata(ids) : await core.clearHistory(ids);
        if (panel !== win || win.closed) return;
        if (action === metadata) status.textContent = n ? "已提交 " + n + " 项重新检查元数据。" : "没有需要重新检查的任务。";
        else status.textContent = n ? "已清理 " + n + " 条翻译记录。" : "没有可清理的记录。";
        win.clearTimeout(timer);
        timer = win.setTimeout(() => { status.textContent = ""; }, 4000);
      } finally {
        submitting = false;
        action.cancel.disabled = false;
        if (panel === win && !win.closed) { render(); close(); }
      }
    }
    for (const action of [history, metadata]) {
      action.trigger.onclick = () => openDialog(action);
      action.cancel.onclick = close;
      action.confirm.onclick = handle(() => submit(action));
    }
  }

  function open(items = null, message = "") {
    const main = Zotero.getMainWindow();
    if (!main || !core) return;
    tempItems = items?.length ? Array.from(items) : null;
    if (opened()) {
      panel.focus();
      reset(message);
      return;
    }
    if (panel && !panel.closed) return;
    const width = Math.min(830, main.screen.availWidth - 28);
    const height = Math.min(690, main.screen.availHeight - 72);
    const win = main.openDialog(base + "panel.xhtml", "paper-dsh-tasks",
      "chrome,centerscreen,resizable,dialog=no,width=" + width + ",height=" + height);
    panel = win;
    let initialized = false;
    const loaded = () => {
      // Some Gecko builds create an about:blank document before the chrome page.
      if (initialized || panel !== win || !opened()) return;
      initialized = true;
      win.removeEventListener("load", loaded);
      win.removeEventListener("DOMContentLoaded", loaded);
      win.addEventListener("unload", () => {
        if (panel === win) {
          syncPickers = null;
          panel = null;
          tempItems = null;
          readIndex++;
        }
      }, {once:true});
      $("provider").onchange = () => {
        draft.provider = $("provider").value;
        draft.model = ""; draft.effort = "highest";
        feedback(""); selectors();
      };
      $("model").onchange = () => {
        draft.model = $("model").value;
        draft.effort = "highest";
        feedback(""); selectors();
      };
      $("effort").onchange = () => {
        draft.effort = $("effort").value;
        feedback(""); selectors();
      };
      $("concurrency").onchange = () => {
        draft.concurrency = Number($("concurrency").value);
        feedback(""); updateSave();
      };
      for (const key of ["auto", "notify"]) $(key).onchange = () => {
        draft[key] = $(key).checked;
        feedback(""); updateSave();
      };
      $("back").onclick = () => open();
      $("refresh").onclick = handle(refresh);
      $("save").onclick = handle(save);
      $("pause").onclick = handle(async () => {
        if (prefs().paused) await core.resume();
        else await core.pause();
        render();
      });
      $("retry").onclick = handle(async () => { await core.retry(); render(); });
      syncPickers = setupPickers(win);
      setupQueueDialogs(win);
      reset(message);
    };
    win.addEventListener("load", loaded);
    win.addEventListener("DOMContentLoaded", loaded);
    loaded();
    // A new top-level document can discard listeners attached to its initial window.
    let attempts = 0;
    const waitForPanel = () => {
      if (initialized || panel !== win || win.closed) return;
      loaded();
      if (!initialized && ++attempts < 40) setTimeout(waitForPanel, 100);
      else if (!initialized) report(new Error("任务面板加载失败，请重新打开。"));
    };
    if (!initialized) setTimeout(waitForPanel, 100);
  }
  function reset(message) {
    draft = {concurrency:2, ...prefs()};
    lastJobs = null; busy = false;
    show("temporary", !!tempItems);
    show("concurrencyLabel", !tempItems);
    show("autoLabel", !tempItems); show("notifyLabel", !tempItems); show("tempHint", !!tempItems);
    if (tempItems) {
      const label = tempItems.length === 1 ? tempItems[0].getField("title") : tempItems.length + " 个条目";
      $("selection").textContent = "指定模型翻译 · " + label;
    }
    $("auto").checked = draft.auto;
    $("notify").checked = draft.notify;
    $("concurrency").value = String(draft.concurrency);
    feedback(message || "");
    render();
    refresh().catch(report);
  }
  function options(id, entries, value, hint) {
    const node = $(id);
    function option(val, label, disabled) {
      const o = el("option", label);
      o.value = val;
      o.disabled = !!disabled;
      return o;
    }
    const choices = entries.map(([v, l]) => option(v, l));
    if (!value || !entries.some(([v]) => v === value)) {
      choices.unshift(option(value || "", value ? value + "（不可用）" : hint, true));
    }
    node.replaceChildren(...choices);
    node.value = value || "";
    node.title = node.selectedOptions[0]?.textContent || "";
    node.disabled = !connected || !entries.length;
  }
  function target() {
    return models.find(m => m.provider === draft.provider && m.model === draft.model);
  }
  function valid() {
    const entry = target();
    return connected && entry && (draft.effort === "highest" || entry.efforts?.includes(draft.effort));
  }
  function selectors() {
    const routes = Array.from(new Set(models.map(m => m.provider)));
    if (!draft.provider && routes.length === 1) draft.provider = routes[0];
    options("provider", routes.map(x => [x, x]), draft.provider, "选择提供方");
    const matches = models.filter(m => m.provider === draft.provider);
    options("model", matches.map(m => [m.model,
      !m.label || m.label === m.model ? m.model : m.label + " · " + m.model]), draft.model, "选择翻译模型");
    const entries = target()?.efforts || [];
    const highest = entries.length ? "最高（" + entries[entries.length - 1] + "）" : "最高可用";
    options("effort", [["highest", highest], ...entries.map(x => [x, x])], draft.effort);
    $("effort").disabled = !connected || !entries.length;
    if (connected) {
      const warn = !models.length ? "DSH 暂无可用模型，请在 DSH 中启用模型后刷新。"
        : draft.model && !valid() ? "原模型或推理档位不可用，请重新选择。系统不会自动切换模型。" : "";
      $("problem").textContent = warn;
      show("problem", !!warn);
    }
    updateSave();
  }
  function updateSave() {
    syncPickers();
    const saved = prefs();
    // Queue preferences remain editable while DSH is offline. Retain the last valid model.
    const offlineSafe = !tempItems && (!draft.auto || saved.auto) &&
      (draft.auto !== saved.auto || draft.notify !== saved.notify ||
        draft.concurrency !== (saved.concurrency ?? 2));
    $("auto").disabled = !valid() && !draft.auto;
    $("save").disabled = busy || (!valid() && !offlineSafe);
    $("save").textContent = tempItems ? "开始翻译" : "保存设置";
  }
  async function refresh() {
    const n = ++readIndex;
    connected = false; models = [];
    $("refresh").disabled = true;
    $("connection").className = "";
    $("connection").textContent = "正在连接 DSH";
    show("problem", false);
    selectors();
    try {
      const entries = await core.models();
      if (n !== readIndex || !opened()) return;
      models = entries.filter(m => m.provider && m.model);
      connected = true;
      $("connection").className = "online";
      $("connection").textContent = "DSH 已连接 · " + models.length + " 个模型";
    } catch (e) {
      if (n !== readIndex || !opened()) return;
      $("connection").className = "offline";
      $("connection").textContent = "连接失败";
      $("problem").textContent = "请检查 DSH 及本地 PDF 翻译服务。" + String(e?.message || e).slice(0, 180);
      show("problem", true);
    } finally {
      if (n === readIndex && opened()) {
        $("refresh").disabled = false;
        selectors();
      }
    }
  }
  async function save() {
    if (busy || $("save").disabled) return;
    busy = true;
    updateSave();
    const {provider, model, effort, auto, notify, concurrency} = draft;
    try {
      const chosen = {provider, model, effort};
      if (tempItems) {
        const count = await core.enqueue(tempItems, chosen);
        if (opened() && count) open(null, queuedText(count));
        else feedback(queuedText(count), true);
      } else {
        const queue = {auto, notify, concurrency};
        await core.setPrefs(valid() ? {...chosen, ...queue} : queue);
        feedback("设置已保存，最多同时翻译 " + concurrency + " 篇。" +
          (auto ? "新增英文 PDF 将自动加入队列。" : "可右键手动翻译。"));
      }
    } finally {
      busy = false;
      if (opened()) { updateSave(); render(); }
    }
  }

  async function locate(job, translated) {
    const main = Zotero.getMainWindow();
    let id = translated ? job.outputID : job.parentID || job.attachmentID;
    if (!translated && job.attachmentID) {
      const attachment = await Zotero.Items.getAsync(job.attachmentID);
      if (attachment?.key === job.key && !attachment.deleted) id = attachment.parentID || attachment.id;
    }
    if (!id || !main) return;
    if (main.windowState === main.STATE_MINIMIZED) main.restore();
    main.focus();
    if (translated) await main.ZoteroPane.viewAttachment(id);
    else await main.ZoteroPane.selectItem(id);
  }
  function action(text, run) {
    const b = el("button", text);
    b.onclick = handle(async () => {
      b.disabled = true;
      try { await run(); }
      finally { b.disabled = false; render(); }
    });
    return b;
  }
  function jobRow(j, paused, auto) {
    const row = el("div", null, "job " + j.status);
    row.setAttribute("role", "listitem");
    const body = el("div", null, "body");
    const name = el("div", j.zhTitle || j.title || "未命名 PDF", "name");
    name.title = [j.zhTitle, j.title].filter(Boolean).join("\n");
    const pct = Math.max(0, Math.min(100, Math.round(j.progress || 0)));
    const message = j.status === "metadata" && !auto
      ? "自动翻译已关闭，开启后继续检查条目信息。" : j.message || j.stage;
    const detail = [j.model, message].filter(Boolean).join(" · ");
    body.append(name);
    if (detail) body.append(el("div", detail, "info"));
    if (j.status === "running") {
      const track = el("div", null, "track");
      track.setAttribute("role", "progressbar");
      track.setAttribute("aria-label", name.textContent);
      track.setAttribute("aria-valuenow", String(pct));
      const bar = el("div");
      bar.style.width = pct + "%";
      track.append(bar);
      body.append(track);
    }
    row.append(el("span", j.status === "running" ? pct + "%" : names[j.status] || j.status, "state"), body);
    if (j.status === "error" || j.status === "cancelled") row.append(action("重试", () => core.retry(j.id)));
    if (j.status === "error") row.append(action("放弃", () => core.cancel(j.id)));
    if (active.has(j.status) && !j.archiving) {
      if (!paused && j.status !== "metadata") {
        if (j.status === "paused" || j.pausedByUser) row.append(action("继续", () => core.resume(j.id)));
        else row.append(action("暂停", () => core.pause(j.id)));
      }
      row.append(action("取消", () => core.cancel(j.id)));
    }
    if (["done", "skipped"].includes(j.status) && j.outputID) row.append(action("打开译文", () => locate(j, true)));
    if (j.parentID || j.attachmentID) row.append(action("定位", () => locate(j, false)));
    return row;
  }
  function render() {
    if (!opened()) return;
    const jobs = Array.from(core.jobs());
    const {paused, auto} = prefs();
    const key = JSON.stringify([paused, auto, jobs.map(j => [j.id, j.status, j.progress, j.message || j.stage,
      j.updated, j.parentID, j.attachmentID, j.outputID, j.pausedByUser, j.archiving, j.canRecheckMetadata])]);
    if (key === lastJobs) return;
    lastJobs = key;
    const running = jobs.filter(j => j.status === "running").length;
    const waiting = jobs.filter(j => j.status === "pending" || j.status === "queued").length;
    const metadata = jobs.filter(j => j.status === "metadata").length;
    const recheck = jobs.filter(canRecheck).length;
    const suspended = jobs.filter(j => j.status === "paused").length;
    const failed = jobs.filter(j => j.status === "error").length;
    $("count").textContent = [paused && "队列已暂停", running && running + " 进行中", waiting && waiting + " 等待",
      metadata && metadata + " 待识别", !paused && suspended && suspended + " 已暂停",
      failed && failed + " 失败", jobs.length && "共 " + jobs.length + " 项"].filter(Boolean).join(" · ");
    $("pause").textContent = paused ? "恢复队列" : "暂停队列";
    $("clearHistory").disabled = !jobs.some(canClear);
    show("recheckMetadata", !!recheck);
    if (recheck) {
      const action = $("recheckMetadata");
      action.textContent = "补译漏项（" + recheck + "）";
      action.disabled = !auto;
      action.title = auto ? "重新检查因等待元数据而跳过的任务" : "需先开启并保存自动翻译";
    }
    show("retry", !!failed);
    show("empty", !jobs.length);
    show("jobs", !!jobs.length);
    const list = $("jobs");
    const top = list.scrollTop;
    const rank = j => j.status === "running" ? 0 : j.status === "paused" ? 2 :
      j.status === "metadata" ? 3 : active.has(j.status) ? 1 : 4;
    jobs.sort((a, b) => rank(a) - rank(b) || (active.has(a.status) ? a.created - b.created : b.updated - a.updated));
    list.replaceChildren(...jobs.map(j => jobRow(j, paused, auto)));
    list.scrollTop = top;
  }
  function closeToast() {
    clearTimeout(toastTimer);
    try { toast?.hidePopup(); toast?.remove(); } catch (_) {}
    toast = null;
  }
  function fallback(caption, text, click) {
    const main = Zotero.getMainWindow();
    if (!main) return;
    const d = main.document;
    closeToast();
    const p = toast = d.createXULElement("panel");
    p.setAttribute("noautofocus", "true");
    p.setAttribute("noautohide", "true");
    p.setAttribute("type", "arrow");
    const box = d.createElementNS(ns, "div");
    box.style.cssText = "width:310px;max-height:135px;overflow:hidden;cursor:pointer;padding:16px;line-height:1.6";
    const h = d.createElementNS(ns, "strong");
    h.textContent = caption;
    const msg = d.createElementNS(ns, "div");
    msg.textContent = text;
    box.append(h, msg);
    p.appendChild(box);
    p.addEventListener("click", () => { closeToast(); click(); }, {once:true});
    (d.getElementById("mainPopupSet") || d.documentElement).appendChild(p);
    const s = main.screen;
    p.openPopupAtScreen(s.availLeft + s.availWidth - 380, s.availTop + s.availHeight - 185, false);
    toastTimer = setTimeout(closeToast, 8800);
  }
  function notify(jobs) {
    if (!core || !prefs().notify || !jobs?.length) return;
    jobs = jobs.filter(j => j.status !== "metadata");
    const done = jobs.filter(j => j.status === "done");
    const failed = jobs.filter(j => j.status === "error").length;
    const skip = jobs.length - done.length - failed;
    if (!done.length && !failed) return;
    const single = jobs.length === 1 && done.length === 1;
    const caption = failed ? "PDF 全文翻译 · 有 " + failed + " 项失败" : "PDF 全文翻译完成";
    const text = single
      ? (done[0].zhTitle || done[0].title || "中文 PDF 已归档").slice(0, 85) + " · 点击打开译文"
      : ["已归档 " + done.length + " 篇", failed && failed + " 项失败", skip && skip + " 项跳过或取消", "点击查看任务"].filter(Boolean).join(" · ");
    const click = handle(async () => {
      if (!core) return;
      if (single && done[0].outputID) await locate(done[0], true);
      else open();
    });
    try {
      const {classes:Cc, interfaces:Ci} = Components;
      const alerts = Cc["@mozilla.org/alerts-service;1"].getService(Ci.nsIAlertsService);
      const observer = {observe(_subject, topic) { if (topic === "alertclickcallback") click(); }};
      const alert = Cc["@mozilla.org/alert-notification;1"].createInstance(Ci.nsIAlertNotification);
      alert.init("paper-dsh-" + Date.now(), "", caption, text, true, "paper-dsh-batch",
        null, "zh-CN", null, Services.scriptSecurityManager.getSystemPrincipal(), false, false);
      alerts.showAlert(alert, observer);
    } catch (_) {
      try { fallback(caption, text, click); }
      catch (err) { Zotero.logError(err); }
    }
  }
  async function init(value, rootURI, pluginID) {
    core = value;
    const {classes:Cc, interfaces:Ci} = Components;
    const aom = Cc["@mozilla.org/addons/addon-manager-startup;1"].getService(Ci.amIAddonManagerStartup);
    chrome = aom.registerChrome(Services.io.newURI(rootURI + "manifest.json"), [["content","paperdshui",rootURI]]);
    base = "chrome://paperdshui/content/";
    registerMenus(pluginID);
    Zotero.PaperDSHUI = {open, render};
    try {
      paneID = await Zotero.PreferencePanes.register({pluginID, id:"paper-dsh-preferences",
        label:"PDF 全文翻译", image:base + "mark.svg", src:base + "preferences.xhtml"});
    } catch (e) { Zotero.logError(e); }
  }
  function destroy() {
    readIndex++;
    closeToast();
    if (panel && !panel.closed) panel.close();
    panel = null;
    if (paneID) Zotero.PreferencePanes.unregister(paneID);
    for (const key of menuKeys) Zotero.MenuManager.unregisterMenu(key);
    menuKeys = [];
    delete Zotero.PaperDSHUI;
    chrome?.destruct();
    chrome = null;
    core = null;
  }
  return {init, destroy, open, render, notify};
})();
