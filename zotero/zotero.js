// SPDX-License-Identifier: AGPL-3.0-or-later
// PDF product classification and head/tail validation adapted from
// guaguastandup/zotero-pdf2zh v4.3.0, plugin/src/modules/pdf2zhAttachmentUtils.ts.
var PaperDSH = (() => {
  "use strict";
  const PREFIX = "extensions.zotero.paperDsh.";
  const DEFAULTS = { auto: false, provider: "", model: "", effort: "highest", notify: true, paused: false, concurrency: 2 };
  const limit = n => Number.isInteger(n) ? Math.max(1,Math.min(5,n)) : DEFAULTS.concurrency;
  const END = new Set(["done", "error", "skipped", "cancelled"]);
  const CLEARABLE = new Set(["done", "cancelled", "skipped"]);
  const OLD_METADATA_SKIP = "等待 Zotero 识别父条目及标题，暂不翻译";
  const METADATA_WAIT = "等待 Zotero 补全父条目和标题，识别后自动翻译";
  const METADATA_POLL = 60000;
  const OUTPUT_KEYS = PREFIX + "translatedAttachmentKeys";
  let translatedKeys = new Set();
  const product = /(?:[-.](?:(?:mono|dual)(?:-cut)?|(?:crop-)?compare|cut|(?:lr|tb)_dual)|[._-](?:zh(?:-cn)?|translated))\.pdf$/i;
  const han = /[\u3400-\u9fff]/u;
  const outputHint = /中文译文|中文翻译|译文版|中文版|中英对照|^\[中文\]|^翻译版|^Translated\s*[(（]/i;
  const pauseMS = ms => new Promise(resolve => setTimeout(resolve, ms));
  let prefs = { ...DEFAULTS }, queue = [], timer, observerID, inflight, files, port, testMode;
  let active = false, saving = Promise.resolve(), lastLaunch = 0, lastChange = 0, syncedConcurrency = 0;
  const queuePath = () => PathUtils.join(Zotero.Profile.dir, "paper-dsh-queue.json");
  const dir = (...segments) => PathUtils.join(files, ...segments);
  const env = name => Components.classes["@mozilla.org/process/environment;1"]
    .getService(Components.interfaces.nsIEnvironment).get(name);
  const current = job => active && !END.has(job.status);
  const scheduled = job => current(job) && job.status !== "metadata";
  const held = job => prefs.paused || job.pausedByUser;
  // A posted job keeps its slot during backend backoff or memory pressure.
  // Retrying and resuming a stopped job must wait for a free slot.
  const occupiesSlot = j => current(j) && j.posted && j.status !== "paused" && !j.resume;
  const errorWith = (message, props = {}) => Object.assign(new Error(message), props);
  const brief = error => String(error?.message || error || "未知错误").slice(0, 300);
  const log = e => Zotero.logError(e);
  const tidy = text => String(text || "").replace(/<[^>]*>/g, "").replace(/&amp;/g, "&")
    .replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&nbsp;/g, " ")
    .replace(/\s+/g, " ").trim();
  function fileBase(title, path = "") {
    let clean = Zotero.File.getValidFileName(tidy(title).replace(/[\\/:*?"<>|]+/g, " ")
      .replace(/\.pdf$/i, "").replace(/[\u0000-\u001f]/g, "").replace(/\s+/g, " ").trim());
    if (/^(?:CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])(?:\.|$)/i.test(clean)) clean = "_" + clean;
    const room = path ? 244 - PathUtils.parent(path).length - 5 : 180;
    if (room < 8) throw new Error("附件存储目录过长，无法安全重命名");
    let s = "", n = 0;
    for (let c of clean) {
      n += c.charCodeAt(0) < 128 ? 1 : c.charCodeAt(0) < 2048 ? 2 : 3;
      if (n > 240 || s.length >= room) break;
      s += c;
    }
    return s.replace(/[. ]+$/g, "") || "_";
  }
  function zhTitle(parent) {
    let result;
    try {
      result = Zotero.PDFTranslate?.data?.ztoolkit?.ExtraField?.getExtraField(parent, "titleTranslation");
    } catch (_) {}
    if (typeof result !== "string" || !han.test(result)) {
      result = String(parent.getField("extra") || "").match(/^\s*(?:titleTranslation|Title Translation|标题翻译)\s*[:：]\s*(.+)$/im)?.[1];
    }
    return han.test(result || "") ? tidy(result) : "";
  }
  function isLocalPDF(a) {
    return !!(a && !a.deleted && a.libraryID === Zotero.Libraries.userLibraryID
      && a.isPDFAttachment() && a.isEditable());
  }
  function isOutput(a) {
    return product.test(a.attachmentFilename || "") || outputHint.test(a.getField("title") || "")
      || translatedKeys.has(a.key) || queue.some(j => j.outputKey === a.key && j.outputKey);
  }
  async function validPDF(path) {
    const { size } = await IOUtils.stat(path);
    if (size < 16) return false;
    const decoder = new TextDecoder();
    const first = await IOUtils.read(path, { maxBytes: Math.min(1024, size) });
    const last = await IOUtils.read(path, { offset: Math.max(0, size - 65536) });
    return decoder.decode(first).includes("%PDF-") && decoder.decode(last).includes("%%EOF");
  }
  function selected(source) {
    const {provider, model, effort} = source;
    if (typeof provider !== "string" || !provider.trim() || typeof model !== "string" || !model.trim())
      throw new Error("请先在“PDF 全文翻译（DSH）”中选择提供商和翻译模型");
    return { provider, model, effort: String(effort || "highest") };
  }
  function setPrefs(patch) {
    const p = { ...prefs };
    for (let k of Object.keys(DEFAULTS)) {
      if (typeof patch[k] === typeof DEFAULTS[k] && k !== "paused") p[k] = patch[k];
    }
    p.concurrency = limit(p.concurrency);
    if (p.auto) selected(p);
    prefs = p;
    if (prefs.auto) markForCheck();
    savePrefs();
    wake(0);
  }
  function savePrefs() {
    Services.prefs.setStringPref(PREFIX + "settings", JSON.stringify(prefs));
    render();
  }
  function render() {
    try { if (active) PaperUI.render?.(); } catch (e) { log(e); }
  }
  // Keep only the attachment identifiers for duplicate detection, even if a
  // translated PDF is later renamed. Never alter Zotero items to clear history.
  function hideHistory(rows) {
    const keys = new Set(translatedKeys);
    for (const j of rows) if (j.outputKey) keys.add(j.outputKey);
    if (keys.size !== translatedKeys.size) {
      Services.prefs.setStringPref(OUTPUT_KEYS, JSON.stringify([...keys]));
      translatedKeys = keys;
    }
    for (const j of rows) j.historyCleared = true;
  }
  function persist() {
    // A cancelled worker may still need to acknowledge cancellation. Keep its
    // hidden state across restarts until cleanup and batch notification finish.
    const retired = new Set(queue.filter(j => j.historyCleared && j.notified && !j.cancelPending && !j.cleanup));
    const data = JSON.stringify(retired.size ? queue.filter(j => !retired.has(j)) : queue);
    saving = saving.catch(log).then(async () => {
      await IOUtils.writeUTF8(queuePath(), data, { tmpPath: queuePath() + ".tmp" });
      if (retired.size) queue = queue.filter(j => !retired.has(j));
    });
    saving.catch(log);
    render();
    return saving;
  }
  async function clearHistory(ids) {
    if (!active || !Array.isArray(ids) || !ids.length) return 0;
    const selected = new Set(ids);
    const rows = queue.filter(j => selected.has(j.id) && !j.historyCleared && !j.archiving && CLEARABLE.has(j.status));
    if (!rows.length) return 0;
    hideHistory(rows);
    try {
      await persist();
    } catch (error) {
      for (const j of rows) delete j.historyCleared;
      render();
      throw errorWith("清理记录未能保存，原记录已保留。" + brief(error));
    }
    return rows.length;
  }
  function change(job, status, message, progress = job.progress, patch = {}) {
    // A file check or HTTP round trip can finish after the user cancelled it.
    if (END.has(job.status) && !patch.reopen && !(job.status === "error" && status === "cancelled")) return;
    if (job.pausedByUser && !job.posted && !END.has(status) && status !== "paused") return;
    delete patch.reopen;
    if (job.status === status && job.message === message && progress === job.progress && !Object.keys(patch).length) return;
    lastChange = Date.now();
    Object.assign(job, patch, { status, message, progress, updated: lastChange });
    persist();
  }
  const finish = (job, status, message) => change(job, status, message, status === "done" ? 100 : job.progress);
  async function launchServer() {
    if (testMode || Date.now() - lastLaunch < 25000) return;
    lastLaunch = Date.now();
    const python = dir("app","python","pythonw.exe");
    const service = dir("app","service.py");
    if (await IOUtils.exists(python) && await IOUtils.exists(service)) {
      Zotero.Utilities.Internal.exec(python,["-E","-s","-B","-X","utf8",service]).catch(log);
    } else {
      // Preserve the developer installation created by tools/prepare.ps1.
      const script = dir("start.vbs");
      if (!await IOUtils.exists(script)) throw new Error("找不到本地排版服务，请重新运行双端安装包");
      Zotero.Utilities.Internal.exec(PathUtils.join(env("SystemRoot"), "System32", "wscript.exe"),
        ["//B", "//Nologo", script]).catch(log);
    }
    await pauseMS(1600);
  }
  async function request(route, body, allowLaunch = true) {
    const token = await IOUtils.readUTF8(dir("token.txt")).then(s=>s.trim(), ()=>"");
    if (!token) throw new Error("译页未配对. 请先运行 GitHub 发布页的 Windows 安装包. 如已从两个市场安装插件, 勾选仅安装本地排版服务.");
    let response;
    try {
      response = await Zotero.HTTP.request(body ? "POST" : "GET", "http://127.0.0.1:" + port + route, {
        headers: { Authorization: "Bearer " + token, "Content-Type": "application/json" },
        body: body ? JSON.stringify(body) : undefined, logBodyLength: 0,
        timeout: route === "/models" ? 16000 : 6000, noCache: true,
        followRedirects: false, successCodes: false, errorDelayMax: 0, responseType: "text"
      });
      if (!response.status) throw new Error("offline");
    } catch (_) {
      syncedConcurrency = 0;
      if (allowLaunch && active && !testMode && Date.now() - lastLaunch > 25000) {
        await launchServer();
        if (route.startsWith("/jobs/") && !body) await syncConcurrency(false);
        return request(route, body, false);
      }
      throw errorWith("等待本地 PDF2zh 服务连接", {offline: true});
    }
    let value;
    try { value = JSON.parse(response.responseText); } catch (_) { value = {}; }
    if (response.status < 200 || response.status >= 300 || !value || typeof value !== "object")
      throw errorWith(String(value?.error || "本地翻译服务返回 " + response.status).slice(0, 300),
        { http: response.status, offline: [502,503,504].includes(response.status) });
    return value;
  }
  async function syncConcurrency(allowLaunch = true) {
    const concurrency = prefs.concurrency;
    if (syncedConcurrency === concurrency) return;
    try {
      await request("/concurrency", {concurrency}, allowLaunch);
      syncedConcurrency = concurrency;
    } catch (e) {
      // A pre-upgrade service may still be draining a job. Keep polling it.
      syncedConcurrency = e.http === 404 ? concurrency : 0;
    }
  }
  async function models() {
    const data = await request("/models");
    if (!Array.isArray(data.models)) throw new Error("无法读取模型列表，请检查 DSH 连接");
    return data.models;
  }
  function add(a, opts, manual) {
    if (!isLocalPDF(a) || isOutput(a) || queue.some(j => j.key === a.key && !END.has(j.status))) return false;
    if (!manual && !a.isStoredFileAttachment()) return false;
    const t = Date.now();
    const id = a.key + "_" + t.toString(36) + "_" + Array.from(crypto.getRandomValues(new Uint8Array(6)),
      x => x.toString(16).padStart(2, "0")).join("");
    const job = {
      id, attachmentID:a.id, key:a.key, parentID:a.parentID || 0, parentKey:"", manual, ...opts,
      linkedPath: a.isLinkedFileAttachment() ? a.attachmentPath : "",
      title:tidy(a.getField("title")) || a.attachmentFilename, zhTitle:"",
      status:"pending", progress:0, message:"等待 PDF 和条目信息", posted:false, notified:false,
      created:t, updated:t, next:t + (manual ? 0 : 3200)
    };
    queue.push(job);
    lastChange = t;
    persist(); wake(100);
    return true;
  }
  async function enqueue(items, override) {
    const opts = selected(override || prefs);
    let count = 0;
    for (let it of items) {
      const a = it.isRegularItem() ? await it.getBestAttachment() : it;
      if (!isLocalPDF(a) || isOutput(a) || queue.some(j => j.key === a.key && !END.has(j.status))) continue;
      if (a.isLinkedFileAttachment() && !Services.prompt.confirm(
        Zotero.getMainWindow(), "翻译链接的 PDF",
        "归档时会按英文标题重命名 Zotero 库外的原文件，其他软件的链接可能失效。\n\n"
          + (await a.getFilePathAsync() || a.attachmentFilename) + "\n\n是否继续翻译并允许重命名该文件？"
      )) continue;
      if (add(a, opts, true)) count++;
    }
    return count;
  }
  // Metadata changes may arrive after an arbitrary delay. Only follow the
  // exact local attachment that was registered on add, never a whole library.
  function markForCheck(ids) {
    const touched = ids && new Set(ids.map(Number));
    let dirty = false;
    for (const j of queue) {
      if (j.status !== "metadata" || (touched && !touched.has(j.attachmentID) && !touched.has(j.parentID))) continue;
      j.next = 0;
      dirty = true;
    }
    return dirty;
  }
  function notifyItems(event, type, ids, extra = {}) {
    if (!active || !prefs.auto || !prefs.provider || !prefs.model || type !== "item") return;
    if (["add","modify","trash","delete"].includes(event) && markForCheck(ids)) wake(400);
    if (event !== "add" || extra?.skipAutoSync) return;
    const opts = selected(prefs);
    // Never rename, import or dispatch a job while Zotero is still delivering its add event.
    for (const id of ids) {
      if (extra?.[id]?.paperDshImport || extra?.[id]?.skipAutoSync) continue;
      Zotero.Items.getAsync(id).then(item => {
        if (active && prefs.auto && item && !item.synced) add(item, opts, false);
      }).catch(log);
    }
  }
  function legacyMetadata() {
    const latest = new Map(queue.map(j => [j.key,j]));
    return new Set([...latest.values()].filter(j => j.status === "skipped" && j.manual === false &&
      !j.historyCleared && !j.posted && !j.outputKey && j.message === OLD_METADATA_SKIP));
  }
  async function recheckMetadata(ids) {
    if (!active || !Array.isArray(ids) || !ids.length) return 0;
    if (!prefs.auto) throw new Error("请先开启并保存自动翻译");
    const selected = new Set(ids);
    const rows = [...legacyMetadata()].filter(j => selected.has(j.id));
    if (!rows.length) return 0;
    for (const job of rows) Object.assign(job, {
      status:"metadata", message:METADATA_WAIT, next:0, notified:true, updated:Date.now()
    });
    await persist();
    wake(0);
    return rows.length;
  }
  async function checkMetadata(job) {
    job.next = Date.now() + METADATA_POLL;
    const a = await Zotero.Items.getAsync(job.attachmentID);
    const parent = a?.parentID ? await Zotero.Items.getAsync(a.parentID) : null;
    if (!active || job.status !== "metadata" || !prefs.auto || held(job)) return;
    if (!a || a.key !== job.key || a.deleted || parent?.deleted)
      return finish(job,"skipped","原附件或条目已移除，已停止等待");
    if (!isLocalPDF(a) || !a.isStoredFileAttachment() || isOutput(a))
      return finish(job,"skipped","非本地原文 PDF，已停止等待");
    if (job.parentID !== (a.parentID || 0)) {
      job.parentID = a.parentID || 0;
      persist();
    }
    if (!parent || !parent.isRegularItem() || !tidy(parent.getField("title"))) return;
    // Re-enter normal eligibility checks after the parent transaction settles.
    change(job,"pending","元数据已补全，正在检查 PDF",0,{
      next:Date.now()+500, notified:false, readyAt:Date.now()
    });
  }
  function waitFor(job, message, maxWait) {
    if (Date.now() - (job.readyAt || job.created) > maxWait) return finish(job, "skipped", message + "，暂不翻译");
    job.next = Date.now() + 3500;
    change(job, "pending", message);
  }
  const doiOf = item => String((item && item.getField("DOI")) || "").trim().toLowerCase()
    .replace(/^(?:doi:\s*|https?:\/\/(?:dx\.)?doi\.org\/)/,"");
  async function replacementMatches(job, a, parent) {
    // Metadata plugins can merge away the parent during a long translation.
    // Never follow a move solely because the PDF is now attached elsewhere.
    if (!parent || !job.parentID || !job.title || parent.libraryID !== a.libraryID ||
        !a.isStoredFileAttachment() || tidy(parent.getField("title")) !== job.title) return false;
    const doi = doiOf(parent);
    if (!/^10\.\d{4,9}\/\S+$/.test(doi) || (job.doi && job.doi !== doi)) return false;
    const previous = await Zotero.Items.getAsync(job.parentID);
    if (previous && (!previous.deleted || previous.key !== job.parentKey ||
        (doiOf(previous) && doiOf(previous) !== doi))) return false;
    const path = await a.getFilePathAsync();
    const stat = path && await IOUtils.stat(path);
    if (!stat || stat.size !== job.bytes || stat.lastModified !== job.mtime) return false;
    if (!job.doi && !doiOf(previous)) {
      // Pre-upgrade jobs have no stored DOI. Verify against the first PDF page.
      const page = await Zotero.PDFWorker.getFullText(a.id,1,false);
      const text = (page?.text || "").toLowerCase().replace(/\s+/g,"");
      const at = text.indexOf(doi);
      if (at < 0 || /\d/.test(text[at+doi.length] || "")) return false;
    }
    return a.parentID === parent.id && !parent.deleted && doiOf(parent) === doi &&
      tidy(parent.getField("title")) === job.title;
  }
  async function items(job) {
    const a = await Zotero.Items.getAsync(job.attachmentID);
    if (!isLocalPDF(a) || a.key !== job.key) throw new Error("原附件已移除或无法编辑");
    if (!a.isStoredFileAttachment() && (!job.manual || !job.linkedPath || job.linkedPath !== a.attachmentPath))
      throw new Error("原文的链接位置有变，请手动重新添加任务");
    const parent = a.parentID ? await Zotero.Items.getAsync(a.parentID) : null;
    if (parent && (parent.deleted || !parent.isRegularItem() || !parent.isEditable()))
      throw new Error("文献条目已删除或无法编辑");
    if (job.parentKey && parent?.key !== job.parentKey) {
      if (!await replacementMatches(job,a,parent)) throw new Error("原文献的归属已变更");
      Object.assign(job,{parentID:parent.id,parentKey:parent.key,doi:doiOf(parent)});
    }
    return {a, parent};
  }
  async function existing(parent, job) {
    const ids = parent.getAttachments();
    const others = ids.length ? await Zotero.Items.getAsync(ids) : [];
    return others.find(a => a && a.key !== job.key && a.isPDFAttachment() && !a.deleted && (
      job.outputKey === a.key || isOutput(a) || (job.zhTitle && (
        tidy(a.getField("title")) === job.zhTitle || a.attachmentFilename === fileBase(job.zhTitle)+".pdf"
      )) || han.test(a.getField("title") || "") && han.test(a.attachmentFilename || "")
    ));
  }
  function skipExisting(job, output) {
    job.outputID = output.id;
    job.outputKey = output.key;
    job.zhTitle = tidy(output.getField("title")) || job.zhTitle;
    if (job.posted) job.cleanup = true;
    finish(job,"skipped","该条目已有译文，已跳过，未覆盖");
  }
  async function prepare(job) {
    const {a,parent} = await items(job);
    if (!current(job) || held(job)) return;
    if (!parent || !tidy(parent.getField("title"))) {
      if (job.manual) return waitFor(job, "等待 Zotero 识别父条目及标题", 8000);
      if (!prefs.auto) return finish(job,"cancelled","已关闭自动翻译");
      return change(job,"metadata",METADATA_WAIT,0,{
        parentID:a.parentID || 0, notified:true, next:Date.now()+METADATA_POLL
      });
    }
    const title = tidy(parent.getField("title"));
    Object.assign(job, { title, zhTitle:zhTitle(parent), parentID:parent.id, parentKey:parent.key, doi:doiOf(parent) });
    const lang = String(parent.getField("language") || "").trim().toLowerCase();
    if (isOutput(a) || han.test(title) || /^(?:zh|chi|zho|chinese|中文|汉语)/i.test(lang))
      return finish(job, "skipped", "中文条目或已有翻译文件");
    if (!job.manual) {
      const best = await parent.getBestAttachment();
      if (!current(job) || held(job)) return;
      if (!best) return waitFor(job, "等待 Zotero 更新主附件", 300000);
      if (best.id !== a.id) return finish(job, "skipped", "非主 PDF 附件");
    }
    const prior = await existing(parent, job);
    if (prior) return skipExisting(job, prior);
    const path = await a.getFilePathAsync();
    if (!path || !await validPDF(path)) return waitFor(job, "等待 PDF 下载完成", 300000);
    const {size,lastModified} = await IOUtils.stat(path);
    if (job.bytes !== size || job.mtime !== lastModified) {
      job.bytes = size; job.mtime = lastModified; job.next = Date.now() + 1500;
      return change(job,"pending","检查 PDF 是否已下载完成");
    }
    const sample = (await Zotero.PDFWorker.getFullText(a.id, 3, false))?.text || "";
    if (!current(job) || held(job)) return;
    if (sample.trim().length < 10) throw new Error("未提取到正文，请检查扫描件或加密文件");
    const chinese = (sample.match(/[\u3400-\u9fff]/gu)||[]).length;
    const latin = (sample.match(/[a-z]/gi)||[]).length;
    if (chinese > Math.max(8, latin * .12) || latin < 8)
      return finish(job,"skipped","PDF 正文非英文");
    if (!job.manual && /^(?:ja|jpn|ko|kor|fr|fra|de|deu|ge[rm]|es|spa|ru|rus|pt|por|it|ita|ar|ara)(?:\b|_)/i.test(lang))
      return finish(job,"skipped","元数据标记为非英文论文");
    if (!job.manual && !/^en(?:g|glish)?(?:\b|_)/i.test(lang)
      && !/\b(the|and|results?|for|of|after|at|in|under|with|is|study|show|was|were|alloy|this)\b/i.test(sample + " " + job.title))
      return finish(job,"skipped","未识别为英文论文，可手动选择翻译");
    if (!job.manual && !prefs.auto) return finish(job,"cancelled","已关闭自动翻译");
    change(job, "queued", "已排队");
  }
  async function archive(job, data) {
    const {a,parent} = await items(job);
    job.zhTitle = zhTitle(parent) || tidy(data.zhTitle) || job.zhTitle;
    if (!han.test(job.zhTitle)) throw new Error("缺少中文标题，请补全标题翻译后重试归档");
    const expected = dir("jobs",job.id,"result.pdf");
    if (String(data.output || "").replaceAll("/","\\").toLowerCase() !== expected.toLowerCase()
      || !await validPDF(expected)) throw new Error("未找到完整的单语译文 PDF");
    if (tidy(parent.getField("title")) !== job.title) throw new Error("父条目英文标题已修改，请检查后重新提交");
    const path = await a.getFilePathAsync();
    const stat = path && await IOUtils.stat(path);
    if (!stat || stat.size !== job.bytes || stat.lastModified !== job.mtime)
      throw new Error("原文文件在翻译期间发生变化，已停止归档");
    if (!current(job) || held(job)) return;
    job.archiving = true;
    try {
      change(job,"running","正在命名并归档",99);
      const old = await existing(parent,job);
      if (old && !job.importing && !job.outputKey) return skipExisting(job, old);
      const name = fileBase(job.title, path) + ".pdf";
      if (PathUtils.filename(path) !== name) {
        const ok = await a.renameAttachmentFile(name,{overwrite:false,unique:false,updateTitle:false});
        if (ok !== true) throw new Error(ok === -1 ? "同名文件已存在，未覆盖。请处理后重试" : "原文件重命名失败，请关闭占用文件的程序后重试");
        if (job.linkedPath) job.linkedPath = a.attachmentPath;
      }
      if (a.getField("title") !== job.title) {
        a.setField("title",job.title);
        await a.saveTx({skipSelect:true});
      }
      if (!current(job)) return;
      if (a.parentID !== parent.id || parent.deleted) throw new Error("归档时父条目已变更，请重试");
      if (!old) {
        job.importing = true;
        await persist();
      }
      const output = old || await Zotero.Attachments.importFromFile({
        file: expected, parentItemID: parent.id, title:job.zhTitle,
        fileBaseName:fileBase(job.zhTitle), contentType:"application/pdf",
        saveOptions:{skipSelect:true, notifierData:{paperDshImport:true}}
      });
      job.outputID = output.id;
      job.outputKey = output.key;
      if (output.parentID !== parent.id || !await output.getFilePathAsync())
        throw new Error("译文导入异常，请检查附件再重试");
      job.usage = data.usage;
      job.actualEffort = data.actualEffort;
      delete job.importing;
      job.cleanup = true;
      finish(job,"done","已生成中文 PDF 并归档");
      await persist();
    } finally {
      delete job.archiving;
      render();
    }
  }
  async function suspend(job) {
    // Reading a job may schedule recovery on a fresh server. Pause it directly
    // under the server's job lock instead of waking it with a GET first.
    if (job.posted && !job.resume) {
      try { await request("/jobs/"+job.id+"/pause",{}); }
      catch (e) { if (e.http !== 404) throw e; }
    }
    if (!current(job)) return;
    if (!held(job)) {
      job.resume = true;
      return change(job,"queued","等待继续");
    }
    change(job,"paused",job.pausedByUser ? "已暂停" : "队列已暂停");
  }
  async function dispatch(job) {
    if (held(job)) return suspend(job);
    const url = "/jobs/" + job.id;
    let data;
    if (job.posted) {
      try { data = await request(url); }
      catch (e) { if (e.http !== 404) throw e; }
      if (data && data.id !== job.id) throw new Error("本地服务返回了不匹配的任务");
      // The local service may have restarted entirely between two polls.
      if (data?.serverConcurrency && data.serverConcurrency !== prefs.concurrency) {
        syncedConcurrency = 0;
        await syncConcurrency();
      }
    }
    if (!current(job)) return;
    if (held(job)) return suspend(job);
    if (!data) {
      if (!job.manual && !prefs.auto) return finish(job,"cancelled","已关闭自动翻译");
      const {a,parent} = await items(job);
      const prior = await existing(parent,job);
      if (prior) return skipExisting(job,prior);
      const path = await a.getFilePathAsync();
      const info = path && await IOUtils.stat(path);
      if (!current(job) || held(job)) return;
      if (!info || info.size !== job.bytes || info.lastModified !== job.mtime)
        throw new Error("PDF 文件已更改，请重新添加任务");
      job.zhTitle = zhTitle(parent) || job.zhTitle;
      job.posted = true;
      await persist();
      if (!current(job) || held(job)) return;
      const {id, title, zhTitle: zh, provider, model, effort} = job;
      const concurrency = prefs.concurrency;
      data = await request("/jobs",{id,source:path,title,zhTitle:zh,provider,model,effort,concurrency});
      syncedConcurrency = concurrency;
    }
    if (job.status === "cancelled") { job.cancelPending = true; await persist(); return; }
    if (data.id !== job.id) throw new Error("本地服务返回了不匹配的任务");
    if (!current(job)) return;
    if (held(job)) return suspend(job);
    if (job.retry && ["error","cancelled"].includes(data.status)) data = await request(url+"/retry",{});
    if (data.status === "paused" && current(job) && !held(job)) data = await request(url+"/resume",{});
    delete job.retry; delete job.resume;
    if (!current(job)) return;
    if (held(job)) return suspend(job);
    if (data.id !== job.id) throw new Error("本地服务返回了不匹配的任务");
    const status = data.status;
    if (status === "done") return archive(job,data);
    if (status === "cancelled") job.cleanup = true;
    if (status === "error" || status === "cancelled")
      return finish(job,status,data.error || data.stage || "任务未完成");
    if (!["queued","running","paused"].includes(status)) throw new Error("本地服务返回了未知进度");
    change(job,status,data.stage || "等待 DSH", Math.min(98,Math.max(0,Number(data.progress)||0)));
  }
  async function settle(job, process) {
    try { await process(job); }
    catch (e) {
      if (!current(job)) return;
      if (e.offline) {
        syncedConcurrency = 0;
        change(job,"queued",brief(e));
      }
      else finish(job, "error", brief(e));
    }
  }
  async function clean(job) {
    try {
      if (job.cancelPending) {
        await request("/jobs/"+job.id+"/cancel",{});
        job.cancelPending=false;
        job.cleanup=true;
      }
      if (active && END.has(job.status)) {
        await request("/jobs/"+job.id+"/cleanup",{});
        job.cleanup=false;
      }
    } catch (e) {
      if (e.http===404) { job.cancelPending=false;job.cleanup=false; }
      else job.nextClean = Date.now() + (job.cancelPending ? 3000 : 15000);
    }
    persist();
  }
  async function tick() {
    if (!active) return;
    const due = queue.filter(j => (j.cancelPending || j.cleanup) && END.has(j.status)
      && (!j.nextClean || j.nextClean < Date.now()));
    // Free cancelled workers first. Do not make a paused job start on recovery.
    for (const j of due.sort((a,b)=>Number(!!b.cancelPending)-Number(!!a.cancelPending)).slice(0,5)) {
      if (active && END.has(j.status)) await clean(j);
    }
    if (queue.some(j => current(j) && j.posted && !held(j))) await syncConcurrency();
    // Only the backend runs translations in parallel. Poll every live job, even
    // after lowering the limit, and serialize attachment imports in Zotero.
    for (const j of [...queue]) {
      if (occupiesSlot(j) || (current(j) && held(j) && j.posted && j.status !== "paused"))
        await settle(j,dispatch);
    }
    if (!prefs.paused && active) {
      if (prefs.auto) {
        const dueMetadata = queue.filter(j => j.status === "metadata" && j.next <= Date.now());
        for (const j of dueMetadata) {
          if (current(j) && !held(j) && prefs.auto) await settle(j,checkMetadata);
        }
      }
      const candidates = queue.filter(j => j.status === "pending" && j.next <= Date.now())
        .sort((a,b) => a.next-b.next);
      for (const j of candidates.slice(0,prefs.concurrency)) {
        if (current(j) && !held(j)) await settle(j,prepare);
      }
      const waiting = queue.filter(j => !occupiesSlot(j) &&
        (j.status === "queued" || (j.posted && j.status === "paused")));
      for (const j of waiting) {
        if (!active || prefs.paused || queue.filter(occupiesSlot).length >= prefs.concurrency) break;
        // A parent can only receive one Chinese attachment. Reserve it even
        // while its first translation is paused. Once archived, existing()
        // will skip any other PDF of that parent before sending it to DSH.
        if (j.parentKey && queue.some(x => x !== j && current(x) && x.parentKey === j.parentKey
          && (occupiesSlot(x) || (!j.posted && x.posted)))) continue;
        if (current(j) && !held(j)) {
          // Reserve the slot even if the response to a retry/resume is lost.
          delete j.resume;
          await settle(j,dispatch);
        }
      }
    }
    if (active && !queue.some(scheduled) && Date.now()-lastChange > 3300) {
      const batch = queue.filter(j=>!j.notified && j.status !== "metadata");
      if (batch.length) {
        batch.forEach(j=>{j.notified = true;});
        if (prefs.notify && batch.some(j=>j.status === "done" || j.status === "error")) {
          try { await PaperUI.notify(batch.map(j=>({...j}))); } catch (e) { log(e); }
        }
        const visible = queue.filter(j => !j.historyCleared);
        if (visible.length > 240) hideHistory(visible.slice(0,-240).filter(j =>
          CLEARABLE.has(j.status) && j.notified && !j.archiving && !j.cleanup && !j.cancelPending));
        persist();
      }
    }
  }
  function wake(delay=1300) {
    if (!active || inflight) return;
    clearTimeout(timer);
    timer = setTimeout(()=>{
      if (!active || inflight) return;
      inflight = tick().catch(log).finally(()=>{
        inflight = null;
        if (queue.some(j=>scheduled(j) || !j.notified || j.cleanup || j.cancelPending)) wake(prefs.paused ? 5000 : 1300);
        else if (prefs.auto && !prefs.paused) {
          const waiting = queue.filter(j=>j.status === "metadata");
          if (waiting.length) wake(Math.max(100,Math.min(...waiting.map(j=>j.next))-Date.now()));
        }
      });
    }, delay);
  }
  async function pause(id) {
    if (id) {
      const j = queue.find(x => x.id === id && current(x));
      if (!j || j.pausedByUser || j.status === "metadata") return;
      if (j.archiving) throw new Error("正在导入译文，请等待归档完成");
      if (!j.posted) j.pausedFrom = j.status;
      const stopping = j.posted && j.status !== "paused";
      change(j,stopping ? j.status : "paused",stopping ? "正在暂停" : "已暂停",j.progress,{pausedByUser:true});
    } else {
      prefs.paused = true; savePrefs();
    }
    wake(0);
  }
  async function resume(id) {
    if (!id) { prefs.paused = false; markForCheck(); savePrefs(); }
    syncedConcurrency = 0;
    for (const j of queue.filter(current)) {
      if (id ? j.id !== id : j.pausedByUser) continue;
      delete j.pausedByUser;
      if (j.status === "paused") {
        if (j.posted) j.resume = true;
        change(j,j.pausedFrom || "queued","等待继续");
        delete j.pausedFrom;
      }
    }
    await persist(); wake(0);
  }
  async function retry(id) {
    for (let j of queue) {
      if (j.historyCleared) continue;
      if ((id && j.id !== id) || (!id && j.status !== "error") || !["error","cancelled","paused"].includes(j.status)) continue;
      if (queue.some(x => x.key === j.key && x !== j && current(x))) continue;
      if (j.cancelPending) throw new Error("等待后端确认取消后再重试");
      delete j.pausedByUser; delete j.pausedFrom;
      j.cleanup = false;
      j.notified = false;
      j.next = Date.now();
      j.retry = true; j.resume = true;
      change(j,j.posted ? "queued":"pending","等待重试",0,{reopen:true});
    }
    wake(0);
  }
  async function cancel(id) {
    const j = queue.find(x => x.id === id && (current(x) || x.status === "error"));
    if (!j) return;
    if (j.archiving) throw new Error("正在导入译文，请等待归档完成");
    delete j.pausedByUser; delete j.pausedFrom;
    j.cancelPending = j.posted;
    j.cleanup = j.posted;
    finish(j,"cancelled","已取消");
    wake(0);
  }
  async function start() {
    if (active) return;
    const testHome = Services.prefs.getStringPref(PREFIX+"testHome","");
    const testPort = Services.prefs.getIntPref(PREFIX+"testPort",0);
    testMode = !!(testHome && testPort > 1024 && testPort < 65536);
    files = testMode ? testHome : PathUtils.join(env("USERPROFILE"),".paper-translate-dsh");
    port = testMode ? testPort : 19381;
    prefs = { ...DEFAULTS, ...JSON.parse(Services.prefs.getStringPref(PREFIX+"settings","{}")) };
    const keys = JSON.parse(Services.prefs.getStringPref(OUTPUT_KEYS,"[]"));
    translatedKeys = new Set(Array.isArray(keys) ? keys.filter(k => typeof k === "string" && k) : []);
    prefs.concurrency = limit(prefs.concurrency);
    syncedConcurrency = 0;
    if (await IOUtils.exists(queuePath())) {
      queue = JSON.parse(await IOUtils.readUTF8(queuePath()));
      if (!Array.isArray(queue) || queue.some(j=> !/^[a-zA-Z0-9_-]{1,100}$/.test(j?.id))) throw new Error("翻译队列格式错误，请检查 paper-dsh-queue.json");
      for (let j of queue) {
        delete j.archiving;
        if (!CLEARABLE.has(j.status)) delete j.historyCleared;
      }
    }
    active = true;
    markForCheck();
    observerID = Zotero.Notifier.registerObserver({notify:notifyItems},["item"],"paperDSH");
    wake(1400);
  }
  async function stop() {
    active = false;
    clearTimeout(timer);
    if (observerID) Zotero.Notifier.unregisterObserver(observerID);
    if (inflight) await inflight;
    await saving;
  }
  function jobs() {
    const legacy = legacyMetadata();
    return queue.filter(j=>!j.historyCleared).map(j=>({...j,canRecheckMetadata:legacy.has(j)})).reverse();
  }
  return { start,stop,getPrefs:()=>({...prefs}),setPrefs,models,enqueue,pause,resume,retry,cancel,clearHistory,
    recheckMetadata,jobs };
})();

