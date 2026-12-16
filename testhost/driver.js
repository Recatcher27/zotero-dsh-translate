function install(){}
function uninstall(){}
function shutdown(){}
function startup() {return run()}
function nap(ms){return new Promise(resolve=>setTimeout(resolve,ms))}
async function run(){
 const report={};
 const save=async phase=>{
  report.phase=phase;
  await IOUtils.writeUTF8(fixture.root+'\\state.json',JSON.stringify(report));
 };
 try{
  const env=Components.classes["@mozilla.org/process/environment;1"].getService(Components.interfaces.nsIEnvironment);
  report.hasLocalAppData=!!env.get("LOCALAPPDATA");
  report.hasSystemRoot=!!env.get("SystemRoot");
  report.profile=Zotero.Profile.dir;
  report.data=Zotero.DataDirectory.dir;
  if(report.profile!==fixture.profile||report.data!==fixture.data)throw Error('Isolation failed');
  await save('driver');
  await Zotero.initializationPromise;
  await save('ready');
  if(!fixture.smoke) await integration(report,save);
  await save('ok');
 }catch(e){
  report.error=String(e);report.stack=String(e.stack);
  try{if(!fixture.live)report.console=Services.console.getMessageArray().map(x=>x.message).filter(x=>x.length<1600&&/paper-dsh|test-paper|[Ee]rror/.test(x)&&!x.includes('addons.xpi')).slice(-12)}catch(_){}
  await save('error');
 }finally{
  if(Zotero.Profile.dir===fixture.profile && Zotero.DataDirectory.dir===fixture.data) setTimeout(()=>Services.startup.quit(2),1300);
 }
}
async function integration(report,save){
 const wait=async (check,ms=12000,err='timeout')=>{
  let until=Date.now()+ms;
  while(Date.now()<until){const value=await check();if(value)return value;await nap(200)}
  throw Error(err);
 };
 const P=await wait(()=>Zotero.PaperDSH,8000,'Plugin missing');
 const api=await wait(()=>Zotero.PaperDSHUI,8000,'UI missing');
 await wait(()=>Zotero.getMainWindow()?.document?.readyState==='complete');
 const models=await P.models();
 report.modelMatches=models.some(x=>x.provider===fixture.provider&&x.model===fixture.model);
 if(!report.modelMatches)throw Error('Model missing');
 P.setPrefs({auto:true,notify:fixture.extended||fixture.notifyDemo,provider:fixture.provider,model:fixture.model,effort:'highest'});
 await save('models');
 const openPanel=async()=>{
  api.open();
  const dlg=await wait(()=>Array.from(Services.wm.getEnumerator(null)).find(w=>!w.closed&&w.location.href.includes('paperdshui/content/panel.xhtml')),5000,'No dialog');
  await wait(()=>dlg.document.getElementById('connection')?.className==='online',6000,'Panel not connected');
  return dlg;
 };
 if(!fixture.live){
  try {
   report.toolMenu=Zotero.MenuManager._menuManager.getCustomMenuOptions("main/menubar/tools").some(o=>o.pluginID==="paper-dsh@local.zotero");
   report.pane=Zotero.PreferencePanes.pluginPanes.some(p=>p.id==="paper-dsh-preferences");
  }catch(e){report.menuError=String(e)}
  const dlg=await openPanel();
  const get=id=>dlg.document.getElementById(id);
  report.window={ready:dlg.document.readyState,html:dlg.document.documentElement?.outerHTML?.slice(0,170),connected:get("connection")?.textContent,load:!!get("auto")?.onchange};
  if(get('provider'))report.panel={provider:get('provider').value,model:get('model').value,effort:get('effort').value,auto:get('auto').checked,connected:get('connection').textContent};
  if(!report.panel.auto||report.panel.provider!=='test'||report.panel.model!=='mock'||report.panel.effort!=='highest')throw Error('UI loaded but controls do not match current settings');
  if(fixture.extended){
   const limit=get('concurrency');
   report.panel.concurrency=P.getPrefs().concurrency;
   if(report.panel.concurrency!==2||limit?.value!=='2')throw Error('Default limit must be 2 in the core and UI');
   const menu=get('choices');
   report.pickers=[];
   for(const id of ['provider','model','effort','concurrency']){
    const btn=get(id+'Button');
    if(!btn||!get(id).hidden)throw Error('Native select still visible: '+id);
    if(get('save').getBoundingClientRect().bottom>btn.getBoundingClientRect().top)throw Error('Save button below controls');
    btn.click();
    const opts=Array.from(menu.querySelectorAll('[role="option"]'));
    if(menu.hidden||!opts.length||btn.getAttribute('aria-expanded')!=='true')throw Error('Cannot expand '+id);
    for(const el of [menu,...opts]){
     const style=dlg.getComputedStyle(el);
     if(!style.backgroundColor.startsWith('rgb(')||style.opacity!=='1')throw Error('Transparent '+id+' '+style.backgroundColor);
    }
    const rect=menu.getBoundingClientRect();
    if(rect.width<40||rect.height<10||rect.right>dlg.innerWidth||rect.bottom>dlg.innerHeight)throw Error('List out of view: '+id);
    report.pickers.push([id,opts.length,dlg.getComputedStyle(menu).backgroundColor]);
    btn.click();
    if(!menu.hidden)throw Error('Cannot close '+id);
   }
   for(const n of [1,5,2]){
    get('concurrencyButton').click();
    menu.children[n-1].click();
    if(!menu.hidden||!get('concurrencyButton').textContent.startsWith(String(n)))throw Error('Stale concurrency label');
    get('save').click();
    await wait(()=>P.getPrefs().concurrency===n,3000,'Cannot set parallelism to '+n);
    const v=P.getPrefs();
    if(!v.auto||!v.notify||v.provider!=='test'||v.model!=='mock'||v.effort!=='highest')throw Error('Parallelism changed existing preferences');
   }
   get('provider').value='test2';get('provider').onchange();
   get('model').value='mock2';get('model').onchange();
   get('save').click();
   await wait(()=>P.getPrefs().provider==='test2'&&P.getPrefs().model==='mock2',3000,'Cannot choose second model');
   get('provider').value='test';get('provider').onchange();
   get('model').value='mock';get('model').onchange();
   get('save').click();
   await wait(()=>P.getPrefs().provider==='test'&&P.getPrefs().model==='mock',3000,'Cannot switch back');
   if(P.getPrefs().concurrency!==2)throw Error('Model change reset the concurrency preference');
   report.modelSwitch=true;
   await P.pause();
  }
  dlg.close();
  await save('ui');
 }
 const parent=new Zotero.Item('journalArticle');
 parent.setField('title',fixture.title);parent.setField('language','en');parent.setField('extra','titleTranslation: '+fixture.zhTitle);
 await parent.saveTx();
 const a=await Zotero.Attachments.importFromFile({file:fixture.source,parentItemID:parent.id,title:'Attachment',contentType:'application/pdf'});
 report.id=a.id;
 await save('item');
 if(fixture.extended){
  const add=async({title,source,zhTitle:cn},lang)=>{
   const p=new Zotero.Item('journalArticle');p.setField('title',title);p.setField('language',lang);if(cn)p.setField('extra','titleTranslation: '+cn);
   await p.saveTx();
   const file=await Zotero.Attachments.importFromFile({file:source,parentItemID:p.id,title:'Attachment',contentType:'application/pdf'});
   return {parent:p,file};
  };
  const entries=[{parent,file:a}];
  for(const article of fixture.papers.slice(1))entries.push(await add(article,'en'));
  const skipped=await add({title:'中文论文不翻译',source:fixture.source},'zh');
  await nap(4400);
  if(P.jobs().some(j=>j.posted))throw Error('Job submitted while paused');
  report.paused=true;
  await P.resume();
  const current=()=>entries.map(item=>P.jobs().find(j=>j.attachmentID===item.file.id));
  const waitBatch=async (check,timeout,reason)=>wait(()=>{
   const jobs=current();
   report.jobs=P.jobs();
   const failed=jobs.find(j=>j?.status==='error');
   if(failed)throw Error(failed.title+' '+failed.message);
   return check(jobs);
  },timeout,reason);
  await waitBatch(([first,second,third])=>first?.status==='running'&&second?.status==='done'&&third?.status==='done',
   34000,'B and C were not archived while A was running');
  if(parent.getAttachments().length!==1||entries.slice(1).some(item=>item.parent.getAttachments().length!==2))
   throw Error('Unexpected archive state while A is held');
  if(Zotero.testBatches.length)throw Error('Notified before the entire batch completed');
  report.parallel={heldFirst:true,records:[]};
  await save('parallel');
  await IOUtils.writeUTF8(fixture.root+'\\release-first','ok');
  await waitBatch(jobs=>jobs.every(j=>j?.status==='done')&&P.jobs().some(j=>j.status==='skipped'&&j.attachmentID===skipped.file.id),
   10000,'Batch did not finish');
  await wait(()=>Zotero.testBatches.length>0,7500,'No notification after batch');
  const batches=Zotero.testBatches;
  if(batches.length!==1||!current().every(j=>batches[0].filter(id=>id===j.id).length===1))throw Error('Notifications not coalesced');
  report.batch=Zotero.testBatches.slice();
  if(skipped.parent.getAttachments().length!==1)throw Error('Unexpected Chinese translation');
  for(const [idx,{parent:p,file}] of entries.entries()){
   const article=fixture.papers[idx];
   const job=current()[idx];
   const files=await Zotero.Items.getAsync(p.getAttachments());
   if(p.getField('title')!==article.title||!p.getField('extra').includes(article.zhTitle)||
      job.parentID!==p.id||job.parentKey!==p.key||files.length!==2)throw Error('Wrong parent for '+article.title);
   const record={parent:p.key};
   for(const f of files){
    const source=f.id===file.id;
    const title=source?article.title:article.zhTitle;
    if(f.parentID!==p.id||f.getField('title')!==title||f.attachmentFilename!==title+'.pdf'||
       (!source&&(f.id!==job.outputID||f.key!==job.outputKey)))throw Error('Wrong attachment for '+article.title);
    record[source?'source':'translated']=await f.getFilePathAsync();
   }
   if(!record.source||!record.translated)throw Error('Missing attachment');
   report.parallel.records.push(record);
  }
  await P.enqueue([a]);
  await wait(()=>P.jobs().filter(j=>j.status==='skipped').length===2,7000,'Duplicate attempt not skipped');
  report.noDuplicate=parent.getAttachments().length===2;
  if(!report.noDuplicate)throw Error('Duplicate output');
  await save('batch');
 }
 let message='';
 await wait(async ()=>{
   const jobs=P.jobs();
   report.jobs=jobs;
   if(jobs?.length&&message!==jobs[0].message){message=jobs[0].message;await save('state '+jobs[0].status+' '+message)}
   return jobs.find(j=>['error','done','cancelled','skipped'].includes(j.status));
 },(fixture.timeout-11)*1000,'No completed job');
 if (fixture.notifyDemo) {
   await wait(()=>P.jobs().some(j=>j.notified),12000,'Completion notice was not triggered');
   await save('notification');
   await nap(7000);
 } else await nap(2300);
 report.jobs=P.jobs();
 if(fixture.extended&&Zotero.testBatches.length!==1)throw Error('Duplicate notifications');
 report.title=parent.getField('title');
 report.extra=parent.getField('extra');
 const files=await Zotero.Items.getAsync(parent.getAttachments());
 report.attachments=[];
 for(const f of files){
  report.attachments.push({id:f.id,title:f.getField('title'),filename:f.attachmentFilename,path:await f.getFilePathAsync()});
 }
 if(!fixture.extended&&(report.jobs.length!==1||report.jobs[0].status!=='done'))throw Error('Unexpected translation job count/status');
 if(report.title!==fixture.title||!report.extra.includes(fixture.zhTitle))throw Error('Parent modified');
 if(files.length!==2||!files.some(f=>f.id===a.id))throw Error('Attachment mismatch');
 for(let f of files){
  const expected=f.id===a.id?fixture.title:fixture.zhTitle;
  if(f.getField('title')!==expected||f.attachmentFilename!==expected+'.pdf')throw Error('Title or file name mismatch');
  if(!await IOUtils.exists(await f.getFilePathAsync()))throw Error('Missing file');
 }
 if(fixture.extended&&!fixture.live){
  // Include a cancelled row without dispatching another translation.
  await P.pause();
  await P.enqueue([a]);
  const pending=P.jobs().find(j=>j.attachmentID===a.id&&j.status==='pending');
  if(!pending)throw Error('No pending task for cancellation');
  await P.cancel(pending.id);
  await P.resume();
  await wait(()=>P.jobs().every(j=>j.notified&&!j.cleanup&&!j.cancelPending),9000,'Unsettled history');
  const ids=()=>P.jobs().map(j=>j.id).sort().join(',');
  const before=ids(), count=P.jobs().length;
  if(count!==6||!P.jobs().some(j=>j.id===pending.id&&j.status==='cancelled'))throw Error('Incorrect history fixture');
  let panel=await openPanel();
  const get=id=>panel.document.getElementById(id);
  const empty=()=>!P.jobs().length&&!get('empty').hidden&&!get('jobs').childElementCount&&get('clearHistory').disabled;
  get('clearHistory').click();
  if(get('historyOverlay').hidden||get('historyDialog').getAttribute('role')!=='dialog'||
     !['clearDone','clearCancelled','clearSkipped'].every(id=>get(id).checked&&!get(id).disabled)||
     get('confirmClear').textContent.trim()!=='清理 '+count+' 项')throw Error('Wrong history dialog defaults');
  get('clearDone').click();
  if(get('confirmClear').textContent.trim()!=='清理 3 项')throw Error('Incorrect filtered count');
  get('clearCancelled').click();
  get('clearSkipped').click();
  if(!get('confirmClear').disabled)throw Error('Empty selection allows cleanup');
  get('cancelClear').click();
  if(!get('historyOverlay').hidden||ids()!==before||get('jobs').childElementCount!==count)
   throw Error('Cancelling changed history');
  get('clearHistory').click();
  get('confirmClear').click();
  await wait(()=>get('historyOverlay').hidden&&empty(),5000,'History not cleared');
  if(!get('historyStatus').textContent.includes(String(count)))throw Error('Missing cleanup result');
  panel.close();
  await wait(()=>panel.closed,3000,'Panel did not close');
  panel=await openPanel();
  if(!empty())throw Error('Cleared rows reappeared');
  panel.close();
  for(const record of report.parallel.records){
   const job=report.jobs.find(j=>j.status==='done'&&j.parentKey===record.parent);
   const p=await Zotero.Items.getAsync(job.parentID);
   const pair=await Zotero.Items.getAsync(p.getAttachments());
   if(p.deleted||p.key!==record.parent||p.getField('title')!==job.title||
      !p.getField('extra').includes(job.zhTitle)||pair.length!==2)throw Error('History cleanup changed a parent');
   for(const [id,key,title,path] of [[job.attachmentID,job.key,job.title,record.source],[job.outputID,job.outputKey,job.zhTitle,record.translated]]){
    const f=pair.find(item=>item.id===id);
    if(!f||f.deleted||f.key!==key||f.parentID!==p.id||f.getField('title')!==title||f.attachmentFilename!==title+'.pdf'||
       await f.getFilePathAsync()!==path||!await IOUtils.exists(path))throw Error('History cleanup changed a PDF');
   }
  }
  if(await P.enqueue([files.find(f=>f.id!==a.id)])!==0||P.jobs().length)throw Error('Requeued a translated PDF after cleanup');
  await P.enqueue([a]);
  await wait(()=>P.jobs().length===1&&P.jobs()[0].status==='skipped',7000,'Duplicate attempt not skipped after cleanup');
  if(parent.getAttachments().length!==2)throw Error('Duplicate output after cleanup');
  report.history={cleared:count,cancelPreserved:true,reopenedEmpty:true,pairsVerified:report.parallel.records.length,noDuplicate:true};
  await save('history');
  await delayedMetadata(P,wait,report,save);
 }
}

async function delayedMetadata(P,wait,report,save){
 if(!fixture.extended||fixture.live||Zotero.Profile.dir!==fixture.profile||
    Zotero.DataDirectory.dir!==fixture.data)throw Error('Metadata test requires an isolated profile');
 const article=fixture.metadata;
 const file=await Zotero.Attachments.importFromFile({
  file:article.source,title:'Attachment',contentType:'application/pdf'
 });
 const tracked=()=>P.jobs().filter(j=>j.attachmentID===file.id);
 const initial=await wait(()=>tracked()[0],6000,'Standalone PDF not tracked');
 if(file.parentID||file.synced||initial.posted||initial.manual)throw Error('Invalid standalone PDF fixture');

 // Age only this brand-new fixture in the disposable profile, with the writer
 // stopped. This exercises restart recovery without a two-minute real delay.
 await P.stop();
 const path=PathUtils.join(fixture.profile,'paper-dsh-queue.json');
 const queue=JSON.parse(await IOUtils.readUTF8(path));
 const row=queue.find(j=>j.id===initial.id&&j.key===file.key);
 if(!row||row.posted)throw Error('Missing persisted standalone PDF');
 row.created=Date.now()-125000;
 row.next=0;
 await IOUtils.writeUTF8(path,JSON.stringify(queue));
 await P.start();
 const held=await wait(()=>{
  const j=tracked()[0];
  if(j?.posted)throw Error('Submitted a PDF without a parent');
  return j&&(j.status!==initial.status||j.updated!==initial.updated||j.next>0)&&j;
 },7500,'No metadata check after restart');
 report.metadata={agedSeconds:125,waitingState:held.status};
 await save('metadata');

 // Mimic recognition: save a new bibliographic record, then reparent the
 // existing attachment. There is no new PDF "add" event and no manual enqueue.
 const parent=new Zotero.Item('journalArticle');
 parent.setField('title',article.title);
 parent.setField('language','en');
 parent.setField('extra','titleTranslation: '+article.zhTitle);
 await parent.saveTx();
 file.parentID=parent.id;
 await file.saveTx();
 const job=await wait(()=>{
  const j=tracked()[0];
  if(j?.status==='error')throw Error('Delayed recognition failed: '+j.message);
  return j?.status==='done'&&j;
 },24000,'Late metadata did not automatically translate the PDF');
 if(job.id!==initial.id||job.manual||job.parentID!==parent.id||job.parentKey!==parent.key)
  throw Error('Late metadata lost the original job or parent');
 parent.setField('abstractNote','A subsequent metadata edit must not translate the PDF again.');
 await parent.saveTx();
 await wait(()=>tracked()[0]?.notified&&!tracked()[0]?.cleanup,8500,'Recognition job did not settle');
 const pair=await Zotero.Items.getAsync(parent.getAttachments());
 const output=pair.find(f=>f.id===job.outputID&&f.key===job.outputKey);
 if(tracked().length!==1||P.jobs().some(j=>j.attachmentID===job.outputID)||
    pair.length!==2||!pair.some(f=>f.id===file.id)||!output||
    file.parentID!==parent.id||output.parentID!==parent.id||
    file.attachmentFilename!==article.title+'.pdf'||output.attachmentFilename!==article.zhTitle+'.pdf')
  throw Error('Missing, misplaced or duplicate PDF after delayed recognition');
 Object.assign(report.metadata,{parent:parent.key,source:await file.getFilePathAsync(),
  translated:await output.getFilePathAsync(),automatic:true,noDuplicate:true});
 await save('recognized');
}




