// SPDX-License-Identifier: AGPL-3.0-or-later
var paperReady = false;
function install() {}
function uninstall() {}
async function startup({ id, rootURI }) {
  await Zotero.initializationPromise;
  for (let file of ["zotero.js", "ui.js"]) {
    Services.scriptloader.loadSubScriptWithOptions(rootURI + file, {
      target: globalThis, ignoreCache: true, charset: "UTF-8"
    });
  }
  try {
    await PaperDSH.start();
    Zotero.PaperDSH = PaperDSH;
    await PaperUI.init(PaperDSH, rootURI, id);
    paperReady = true;
  } catch (error) {
    Zotero.logError(error);
    try { PaperUI.destroy(); } catch (_) {}
    await PaperDSH.stop();
    delete Zotero.PaperDSH;
    throw error;
  }
}
function onMainWindowLoad({ window }) { if (paperReady) PaperUI.add?.(window); }
function onMainWindowUnload({ window }) { if (paperReady) PaperUI.remove?.(window); }
async function shutdown() {
  if (!paperReady) return;
  paperReady = false;
  try { await PaperUI.destroy(); } finally {
    delete Zotero.PaperDSH;
    await PaperDSH.stop();
  }
}
