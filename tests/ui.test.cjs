const path=require("node:path"),fs=require("node:fs"),url=require("node:url"),assert=require("node:assert");
process.chdir(path.resolve(__dirname, "../zotero"));
const pw=require("playwright");
(async function () {
 let b=await pw.chromium.launch({channel:'msedge',headless:true});
 try {
 let p=await b.newPage({viewport:{width:816,height:643}});
 p.on('console', msg=>console.log(msg.text()));
 p.on('pageerror', e=>console.error(e.message));
 await p.goto(url.pathToFileURL(path.resolve('panel.xhtml')).href);
 await p.evaluate(({source})=>{
 window.Zotero={
   getMainWindow:()=>({screen:window.screen,openDialog(){setTimeout(()=>window.dispatchEvent(new Event("load")),10);return window;}}),
   logError(e){console.error("zotero:"+e.message)},
   MenuManager:{registerMenu(o){(window.menus||=[]).push(o);return o.menuID}},
   PreferencePanes:{async register(){return "ok"}}
 };
 window.Components={classes:{"@mozilla.org/addons/addon-manager-startup;1":{getService:()=>({registerChrome:()=>({})})},
 "@mozilla.org/alerts-service;1":{getService:()=>({showAlert(v,o){window.msg=v;window.observer=o}})},
 "@mozilla.org/alert-notification;1":{createInstance:()=>({init(...args){this.data=args}})}},interfaces:{}};
 window.Services={scriptSecurityManager:{getSystemPrincipal:()=>({})},io:{newURI:x=>x}};
 window.cfg={provider:'',model:'',effort:'highest',auto:false,notify:true,paused:false};
 window.entries=[{provider:"Research",model:"Model_A",label:"DeepSeek V4.1 Flash",efforts:["low","medium","max"]},{provider:"Agency",model:"Model_B",label:"Research Large",efforts:["medium","high"]}];
 window.demoJobs=[];
 window.clearCalls=[];
 window.metadataCalls=[];
 window.core={getPrefs:()=>({...window.cfg}),setPrefs:c=>Object.assign(window.cfg,c),jobs:()=>window.demoJobs,models:async()=>window.entries,enqueue:async(items,o)=>{window.temp=o;return 1},
   async clearHistory(ids){
     clearCalls.push(ids);
     if (window.holdClear) await new Promise(resolve=>{window.finishClear=resolve});
     const before=demoJobs.length;
     window.demoJobs=demoJobs.filter(j=>!ids.includes(j.id));
     return before-demoJobs.length;
   },
   async recheckMetadata(ids){
     metadataCalls.push(ids);
     if (window.holdMetadata) await new Promise(resolve=>{window.finishMetadata=resolve});
     const rows=demoJobs.filter(j=>ids.includes(j.id) && j.canRecheckMetadata && j.status==='skipped');
     for (const row of rows) Object.assign(row,{canRecheckMetadata:false,status:'metadata',message:'等待 Zotero 识别父条目及标题'});
     return rows.length;
   },
   pause(id){if(id) Object.assign(demoJobs.find(j=>j.id===id),{pausedByUser:true,status:'paused'});else cfg.paused=true},
   resume(id){if(id) Object.assign(demoJobs.find(j=>j.id===id),{pausedByUser:false,status:'running'});else cfg.paused=false},
   retry(id){window.retried=id},cancel(id){window.cancelled=id}};
 eval(source+'; window.UI=PaperUI');
 window.UI.init(window.core,'x','paper-id').then(()=>window.UI.open());
 },{source:fs.readFileSync("ui.js","utf8")});
 await p.waitForTimeout(180);
 assert.strictEqual(await p.locator('#concurrency').evaluate(s=>s.value),'2');
 assert.deepStrictEqual(await p.locator('#concurrency option').evaluateAll(opts=>opts.map(o=>o.value)),['1','2','3','4','5']);
 p.setDefaultTimeout(1800);
 assert(await p.locator('#clearHistory').isDisabled());
 const pick=async(id,label)=>{
   await p.locator('#'+id+'Button').click();
   assert(await p.locator('#choices').isVisible());
   assert(await p.locator('#choices').evaluate(e=>/^rgb\(/.test(getComputedStyle(e).backgroundColor)));
   await p.locator('#choices [role=option]').filter({hasText:label}).click();
   assert(await p.locator('#choices').isHidden());
 };
 assert(await p.evaluate(()=>document.querySelector('#save').getBoundingClientRect().bottom<document.querySelector('.selectors').getBoundingClientRect().top));
 assert.strictEqual(await p.locator('select:visible').count(),0);
 await pick('provider','Research');
 await pick('model','Model_A');
 await p.locator('#effortButton').click();
 await p.keyboard.press('Escape');
 assert(await p.locator('#choices').isHidden());
 await p.locator('#providerButton').click();
 await p.locator('h1').click();
 assert(await p.locator('#choices').isHidden());
 await p.locator("#auto").check({timeout:1500});
 await p.locator("#save").click({timeout:1500});
 assert((await p.evaluate(()=>cfg)).auto);
 assert((await p.evaluate(()=>cfg)).effort==="highest");
 assert.strictEqual(await p.evaluate(()=>cfg.concurrency),2);
 const prev=await p.evaluate(()=>cfg);
 await p.locator('#concurrencyButton').focus();
 await p.keyboard.press('Enter');
 await p.keyboard.press('ArrowDown');
 await p.keyboard.press('Enter');
 await p.locator('#save').click();
 assert.deepStrictEqual(await p.evaluate(()=>cfg),{...prev,concurrency:3});
 await p.evaluate(()=>{window.demoJobs=[
 {id:'A1',title:'Annealing behavior and yield strength of high-entropy alloys',status:'running',progress:52,model:'Model_A',message:'翻译第 5 页',parentID:10,updated:11},
 {id:'A2',title:'Microstructural evolution during high-temperature compressive deformation',status:'queued',message:'内存不足，等待可用内存',model:'Model_A',parentID:11,updated:12},
 {id:'A5',title:'Phase stability',status:'running',progress:36,model:'Model_A',message:'翻译第 2 页',parentID:42,updated:14},
 {id:'A3',title:'Grain refinement',zhTitle:'细晶强化与疲劳寿命',status:'done',model:'Model_A',message:'中文 PDF 已归档',parentID:21,outputID:22,updated:10},
 {id:'A4',title:'Diffusion kinetics in metallic glasses',status:'error',message:'请在 DSH 中启用所选模型',model:'Model_A',parentID:89,updated:9}];
 UI.render();
 UI.notify(demoJobs.slice(3));
 });
 assert((await p.evaluate(()=>msg.data[2])).includes('失败'));
 assert((await p.evaluate(()=>menus.map(x=>x.target))).includes('main/library/item'));
 assert((await p.evaluate(()=>menus.map(x=>x.target))).includes('main/menubar/tools'));
 assert(await p.locator('#jobs .job').count()===5);
 assert.match(await p.locator('#count').textContent(),/2 进行中 · 1 等待 · 1 失败/);
 assert.match(await p.locator('.queued .info').textContent(),/等待可用内存/);
 assert.strictEqual(await p.locator('.running [role="progressbar"]').count(),2);
 await p.locator('.running').filter({hasText:'Phase stability'}).getByText('暂停',{exact:true}).click();
 assert.match(await p.locator('#count').textContent(),/1 进行中 · 1 等待 · 1 已暂停/);
 assert.strictEqual(await p.evaluate(()=>cfg.paused),false);
 await p.locator('.paused').getByText('继续',{exact:true}).click();
 assert.strictEqual(await p.locator('.running').count(),2);
 assert(await p.locator('#jobs .job.error').getByText('放弃').count()===1);
 await p.locator("#pause").click({timeout:1200});
 assert((await p.evaluate(()=>cfg)).paused);
 assert.strictEqual(await p.locator('.job').getByText('暂停',{exact:true}).count(),0);
 await p.getByText('重试',{exact:true}).click({timeout:1200});
 assert((await p.evaluate(()=>retried))==='A4');
 await p.getByText('取消',{exact:true}).first().click({timeout:1200});
 assert((await p.evaluate(()=>cancelled))==='A1');
 await p.evaluate(()=>UI.open([{getField:()=>"<script>alert(123)</script>"}]));
 assert(await p.locator('#concurrencyButton').isHidden());
 await pick('provider','Agency');
 await pick('model','Model_B');
 await pick('effort','medium');
 await p.locator("#save").click({timeout:1500});
 assert((await p.evaluate(()=>temp.effort))==="medium");
 assert((await p.evaluate(()=>temp.model))==="Model_B");
 assert((await p.evaluate(()=>cfg.model))==="Model_A");
 assert.strictEqual(await p.evaluate(()=>cfg.concurrency),3);
 assert.strictEqual(await p.evaluate(()=>temp.concurrency),undefined);
 await p.evaluate(()=>{core.models=()=>Promise.reject(Error("离线"));UI.open()});
 await p.waitForTimeout(60);
 assert(await p.locator("#modelButton").isDisabled());
 const offline=await p.evaluate(()=>cfg);
 await pick('concurrency','1 篇');
 await p.locator('#save').click({timeout:1200});
 assert.deepStrictEqual(await p.evaluate(()=>cfg),{...offline,concurrency:1});
 await p.locator("#auto").uncheck({timeout:1500});
 await p.locator("#save").click({timeout:1200});
 assert(!(await p.evaluate(()=>cfg.auto)));
 await p.setViewportSize({width:620,height:590});
 await p.emulateMedia({colorScheme:'dark'});
 for (const w of [816,651,620,500]) {
   await p.setViewportSize({width:w,height:590});
   assert(await p.evaluate(w=>document.body.scrollWidth<=w,w),'overflow at '+w);
   await p.locator('#concurrencyButton').click();
   assert(await p.locator('#choices').evaluate(e=>{
     const r=e.getBoundingClientRect();
     return r.right<=innerWidth && r.bottom<=innerHeight && r.x>=0 && r.y>=0 && /^rgb\(/.test(getComputedStyle(e).backgroundColor);
   }));
   await p.keyboard.press('Escape');
 }
 // The queue is paused, DSH is offline, and only one completed job is eligible.
 const openHistory=()=>p.locator('#clearHistory').click();
 const overlay=p.locator('#historyOverlay'), confirm=p.locator('#confirmClear');
 await openHistory();
 assert(await p.getByRole('dialog',{name:'清理翻译记录'}).isVisible());
 assert(await p.locator('#historyDialog').evaluate(e=>{
   const r=e.getBoundingClientRect();
   return r.right<=innerWidth && r.bottom<=innerHeight && r.x>=0 && r.y>=0 && /^rgb\(/.test(getComputedStyle(e).backgroundColor);
 }));
 assert(await p.locator('#clearDone').isChecked());
 for (const id of ['clearCancelled','clearSkipped']) {
   assert(await p.locator('#'+id).isDisabled());
   assert(!await p.locator('#'+id).isChecked());
 }
 assert.strictEqual(await confirm.textContent(),'清理 1 项');
 await p.locator('#clearDone').uncheck();
 assert(await confirm.isDisabled());
 await p.keyboard.press('Escape');
 assert(await overlay.isHidden());
 assert.strictEqual(await p.evaluate(()=>document.activeElement.id),'clearHistory');
 await openHistory();
 await p.locator('#cancelClear').click();
 assert(await overlay.isHidden());
 await openHistory();
 await p.mouse.click(4,4);
 assert(await overlay.isHidden());
 assert.deepStrictEqual(await p.evaluate(()=>clearCalls),[]);

 await p.evaluate(()=>{
   demoJobs.push({id:'C1',status:'cancelled'},{id:'C2',status:'cancelled'},{id:'S1',status:'skipped'},
     {id:'P1',status:'paused'},{id:'P2',status:'pending'});
   UI.render();
 });
 await openHistory();
 assert.strictEqual(await confirm.textContent(),'清理 4 项');
 assert.strictEqual(await p.locator('#clearCancelledCount').textContent(),'2 项');
 await confirm.focus();
 await p.keyboard.press('Tab');
 assert.strictEqual(await p.evaluate(()=>document.activeElement.id),'clearDone');
 await p.keyboard.press('Shift+Tab');
 assert.strictEqual(await p.evaluate(()=>document.activeElement.id),'confirmClear');
 await p.locator('#clearCancelled').uncheck();
 assert.strictEqual(await confirm.textContent(),'清理 2 项');
 await p.evaluate(()=>{
   demoJobs.find(j=>j.id==='A1').status='done';
   window.holdClear=true;
   UI.render();
   const button=document.getElementById('confirmClear');
   button.click(); button.click();
 });
 assert(await confirm.isDisabled());
 await p.keyboard.press('Escape');
 assert(await overlay.isVisible());
 assert.deepStrictEqual(await p.evaluate(()=>clearCalls),[['A3','S1']]);
 await p.evaluate(()=>{window.holdClear=false;finishClear()});
 await overlay.waitFor({state:'hidden'});
 assert.match(await p.locator('#historyStatus').textContent(),/已清理 2 条/);
 assert.deepStrictEqual(await p.evaluate(()=>demoJobs.map(j=>j.id)),['A1','A2','A5','A4','C1','C2','P1','P2']);
 await openHistory();
 assert.strictEqual(await confirm.textContent(),'清理 3 项');
 await confirm.click();
 assert.deepStrictEqual(await p.evaluate(()=>demoJobs.map(j=>j.status)),['queued','running','error','paused','pending']);
 assert(await p.locator('#clearHistory').isDisabled());
 assert.strictEqual(await p.evaluate(()=>cfg.paused),true);
 await p.evaluate(()=>{window.demoJobs=[{id:'D1',status:'done'}];UI.render()});
 await openHistory();
 await confirm.click();
 assert(await p.locator('#empty').isVisible());
 assert(await p.locator('#clearHistory').isDisabled());
 // Existing skipped rows are opt-in. Future matches after opening are not included.
 const recheck=p.locator('#recheckMetadata'), allow=p.locator('#confirmMetadata');
 const metadata=p.getByRole('dialog',{name:'重新检查元数据'});
 assert(await recheck.isHidden());
 await p.evaluate(()=>{
   window.demoJobs=[
     {id:'M1',title:'Unrecognized PDF',attachmentID:1,status:'metadata',message:'等待 Zotero 补全父条目和标题，识别后自动翻译'},
     {id:'S1',title:'Chinese PDF',attachmentID:2,status:'skipped'},
     {id:'S2',title:'Timeout 1',attachmentID:3,status:'skipped',canRecheckMetadata:true},
     {id:'S3',title:'Timeout 2',attachmentID:4,status:'skipped',canRecheckMetadata:true},
     {id:'E1',title:'Failed translation',attachmentID:5,status:'error'},
     {id:'D1',title:'Existing translation',status:'done',outputID:6}
   ];
   cfg.paused=false;
   UI.render();
   UI.notify(demoJobs.filter(j=>j.id==='M1'||j.id==='D1'));
 });
 assert.strictEqual(await p.evaluate(()=>msg.data[3]),'Existing translation · 点击打开译文');
 assert.match(await p.locator('#count').textContent(),/1 待识别 · 1 失败/);
 assert.strictEqual(await p.locator('.job.metadata .state').textContent(),'待识别');
 assert.match(await p.locator('.job.metadata .info').textContent(),/自动翻译已关闭/);
 assert.deepStrictEqual(await p.locator('.job.metadata button').allTextContents(),['取消','定位']);
 await p.locator('.job.metadata').getByText('取消',{exact:true}).click();
 assert.strictEqual(await p.evaluate(()=>cancelled),'M1');
 assert(await recheck.isDisabled());
 assert.match(await recheck.getAttribute('title'),/开启并保存自动翻译/);
 await p.evaluate(()=>{cfg.auto=true;UI.render()});
 assert.match(await p.locator('.job.metadata .info').textContent(),/识别后自动翻译/);
 assert.strictEqual(await recheck.textContent(),'补译漏项（2）');
 assert(await p.evaluate(()=>document.body.scrollWidth<=innerWidth));
 await recheck.click();
 assert(await metadata.isVisible());
 assert(await p.locator('#historyDialog').isHidden());
 assert.match(await p.locator('#metadataHint').textContent(),/跳过的 2 项/);
 assert.match(await p.locator('#metadataBilling').textContent(),/消耗模型额度/);
 assert.strictEqual(await p.evaluate(()=>document.activeElement.id),'cancelMetadata');
 await p.keyboard.press('Shift+Tab');
 assert.strictEqual(await p.evaluate(()=>document.activeElement.id),'confirmMetadata');
 await p.keyboard.press('Tab');
 assert.strictEqual(await p.evaluate(()=>document.activeElement.id),'cancelMetadata');
 await p.keyboard.press('Escape');
 assert(await metadata.isHidden());
 assert.strictEqual(await p.evaluate(()=>document.activeElement.id),'recheckMetadata');
 await recheck.click();
 await p.locator('#cancelMetadata').click();
 assert.deepStrictEqual(await p.evaluate(()=>metadataCalls),[]);
 await recheck.click();
 await p.evaluate(()=>{
   demoJobs.push({id:'S4',title:'Timeout 3',status:'skipped',canRecheckMetadata:true});
   window.holdMetadata=true;
   UI.render();
   const button=document.getElementById('confirmMetadata');
   button.click(); button.click();
 });
 assert(await allow.isDisabled());
 await p.keyboard.press('Escape');
 assert(await metadata.isVisible());
 assert.deepStrictEqual(await p.evaluate(()=>metadataCalls),[['S2','S3']]);
 await p.evaluate(()=>{window.holdMetadata=false;finishMetadata()});
 await overlay.waitFor({state:'hidden'});
 assert.match(await p.locator('#historyStatus').textContent(),/已提交 2 项/);
 assert.strictEqual(await recheck.textContent(),'补译漏项（1）');
 assert.match(await p.locator('#count').textContent(),/3 待识别/);
 await recheck.click();
 await allow.click();
 assert(await recheck.isHidden());
 assert.strictEqual(await p.evaluate(()=>document.activeElement.id),'pause');
 await openHistory();
 assert.strictEqual(await confirm.textContent(),'清理 2 项');
 await confirm.click();
 assert.strictEqual(await p.locator('.job.metadata').count(),4);
 assert.strictEqual(await p.locator('.job.error').count(),1);
 assert(await p.locator('#clearHistory').isDisabled());
 console.log('All local UI checks passed');
 }finally {await b.close();}
})()
