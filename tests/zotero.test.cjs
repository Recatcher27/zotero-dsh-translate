// Zero network, no Zotero profile or PDFs required. Run with node --test tests/zotero.test.cjs.
const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm"), fs = require("node:fs"), path = require("node:path");
const source = fs.readFileSync(path.resolve(__dirname,"../zotero/zotero.js"),"utf8");
const {win32:p} = path;
function harness() {
  let driver, now = 1000000000, handler, api, sequence=100, storage;
  const items = new Map(), calls = [], notifications = [], errors = [], tasks = new Map();
  const prefs = new Map([["extensions.zotero.paperDsh.testHome","C:\\Test"],["extensions.zotero.paperDsh.testPort",19882]]);
  const server = {concurrency:2, legacy:false, failNext:null};
  const setSaved = value=>prefs.set("extensions.zotero.paperDsh.settings",JSON.stringify(value));
  const byID = async ids => Array.isArray(ids) ? ids.map(id=>items.get(id)) : items.get(ids);
  const pref = (k,v)=>prefs.get(k) ?? v;
  const body = Buffer.from("%PDF-1.4\nmock bytes\n%%EOF");
  let confirmations = 0, confirmLinked = false;
  const Services = {prefs:{getIntPref:pref,getStringPref:pref,setStringPref:(k,v)=>prefs.set(k,v)},
    prompt:{confirm:()=>{confirmations++;return confirmLinked;}}};
  const sample = "The yield strength of the alloy increased upon heat treatment.";
  function attachment(parent, name, filename="1-S2.pdf") {
    let id = ++sequence;
    let a = {id,key:"ATT"+id,parentID:parent?.id||false, libraryID:1,deleted:false,synced:false,
      getField:()=>name, setField:(_,v)=>{name=v;}, sample,
      isRegularItem:()=>false,isPDFAttachment:()=>true,isEditable:()=>true,
      isStoredFileAttachment(){ return !this.link; },isLinkedFileAttachment(){ return !!this.link; },
      saveTx:async()=>{}, get attachmentFilename(){return filename;},
      getFilePathAsync:async()=>p.join("C:\\Library",String(id),filename),
      get attachmentPath(){ return p.join("C:\\Library",String(id),filename); },
      async renameAttachmentFile(dest,{overwrite,unique}) {
        assert.equal(overwrite,false); assert.equal(unique,false);
        if(this.collision) return -1;
        filename=dest; return true;
      }};
    items.set(id,a);
    return a;
  }
  function paper(title="Effect of annealing",zh="退火的影响") {
    const id = ++sequence;
    const parent = {id,key:"REF"+id,libraryID:1,getField:n=>({title,extra:"titleTranslation: "+zh,language:"en"}[n]||""),
      isRegularItem:()=>true,isPDFAttachment:()=>false,isEditable:()=>true,
      getBestAttachment:async()=>a,getAttachments:()=>[...items.values()].filter(x=>x.parentID===id).map(x=>x.id)};
    items.set(id,parent);
    const a = attachment(parent,"Full text");
    return [parent,a];
  }
  const Zotero = {
    getMainWindow:()=>null,Profile:{dir:"C:\\profile"},Libraries:{userLibraryID:1},
    Notifier:{ registerObserver:x=>{ handler=x.notify;return "id";},unregisterObserver:()=>{handler=null;} },
    logError:e=>errors.push(e),
    PDFWorker:{ getFullText:async id=>({text:items.get(id).sample}) },
    File:{getValidFileName:s=>s}, Items:{getAsync:byID},
    Attachments:{importFromFile:async opts=>{
      const a = attachment(items.get(opts.parentItemID),opts.title,opts.fileBaseName+".pdf");
      handler("add","item",[a.id],{[a.id]:opts.saveOptions.notifierData});
      return a;
    }},
    HTTP:{request:async(method,url,options)=>{
      const route = new URL(url).pathname;
      const data = options.body ? JSON.parse(options.body) : {};
      calls.push([method,route,data]); assert.equal(options.headers.Authorization,"Bearer dummy");
      const ok=value=>({status:200,responseText:JSON.stringify(value)});
      if (route === server.failNext) {server.failNext=null;throw new Error("offline");}
      if(route==="/models")return ok({models:[{provider:"test",model:"abc"}]});
      if(route==="/concurrency"){
        if(server.legacy)return {status:404,responseText:"{}"};
        server.concurrency=data.concurrency;
        return ok({concurrency:server.concurrency});
      }
      if(route==="/jobs"){
        assert.ok(Number.isInteger(data.concurrency) && data.concurrency>=1 && data.concurrency<=5);
        server.concurrency=data.concurrency;
        tasks.set(data.id,{...data,status:"running",progress:52});
        return ok(tasks.get(data.id));
      }
      const [, ,id,verb] = route.split("/");
      const job=tasks.get(id); if(!job)return {status:404,responseText:"{}"};
      if(verb==="pause" && ["running","queued"].includes(job.status)) job.status="paused";
      if(verb==="resume"||verb==="retry") job.status="running";
      if(verb==="cancel") job.status="cancelled";
      if(verb==="cleanup")job.cleaned=true;
      return ok(server.legacy ? job : {...job,serverConcurrency:server.concurrency});
    }}
  };
  function build() {
    const globals = { Zotero, Services, crypto, TextDecoder, Date:{now:()=>now},
      PaperUI:{render(){},notify:batch=>notifications.push(batch)},
      setTimeout:fn=>{driver=fn;return 1;},clearTimeout:()=>{driver=undefined;},
      PathUtils:{parent:p.dirname,filename:p.basename,join:p.join},
      IOUtils:{readUTF8:async path=>path.endsWith("token.txt")?"dummy":storage,
      writeUTF8:async(_,s)=>{
        if (server.rejectWrite) {server.rejectWrite=false;throw new Error("disk full");}
        storage=s;
      },exists:async()=>!!storage,
      stat:async()=>({size:body.length,lastModified:9}),read:async()=>body}
    };
    api = vm.runInNewContext(source+"\nPaperDSH;",globals);
    return api.start();
  }
  const tick = async(n=1)=>{
    for(let k=0;k<n;k++){
      now+=5000;await new Promise(resolve=>setImmediate(resolve));
      if(driver){const fn=driver;driver=undefined; fn();}
      await new Promise(resolve=>setImmediate(resolve));
      assert.deepEqual(errors,[]);
    }
  };
  const add=(...items)=>handler("add","item",items.map(a=>a.id));
  const modify=(...items)=>handler("modify","item",items.map(a=>a.id));
  const auto=()=>api.setPrefs({auto:true,provider:"localDSH",model:"sample",effort:"highest"});
  function done(j){Object.assign(j,{status:"done",output:p.join("C:\\Test\\jobs",j.id,"result.pdf"),zhTitle:"备用标题"});}
  return {build,items, calls,notifications, tasks,paper,attachment,done,tick,add,modify,auto,server,setSaved,get api(){return api;},
    get stored(){return JSON.parse(storage || "[]");}, seed(rows){storage=JSON.stringify(rows);},
    get confirmations(){return confirmations;},allowLink(){confirmLinked=true;}};
}
test("auto opt in, primary PDF, Chinese skip, batch notify and duplicate prevention",async()=>{
  const h=harness();await h.build();
  const [parent,a]=h.paper();
  h.add(a);await h.tick(2);assert.equal(h.api.jobs().length,0);
  assert.throws(()=>h.api.setPrefs({auto:true}));
  h.auto();
  const [,b]=h.paper("日本語文献"), [,c]=h.paper("Studies"); c.sample="这是一篇中文文献，不应被翻译。";
  const [p2,d]=h.paper("The role of Mo: an alloy","钼的作用");
  h.add(a,b,c,d,a);await h.tick(10);
  assert.equal(h.tasks.size,2);
  assert.ok([...h.tasks.values()].every(j=>j.status==="running" && j.concurrency===2));
  h.done([...h.tasks.values()][0]);await h.tick(4);
  assert.equal(h.tasks.size,2);
  assert.equal(h.notifications.length,0);
  h.done([...h.tasks.values()][1]);await h.tick(5);
  assert.equal(h.api.jobs().length,4);
  assert.equal(h.notifications.length,1);
  assert.equal(h.notifications[0].filter(j=>j.status==="done").length,2);
  assert.equal(h.notifications[0].filter(j=>j.status==="skipped").length,2);
  assert.equal(a.attachmentFilename,"Effect of annealing.pdf");
  assert.equal(d.attachmentFilename,"The role of Mo an alloy.pdf");
  assert.equal(p2.getField("title"),"The role of Mo: an alloy");
  const output=h.items.get(parent.getAttachments()[1]);
  assert.equal(output.attachmentFilename,"退火的影响.pdf");
  assert.equal(output.getField("title"),"退火的影响");
  assert.equal(await h.api.enqueue([output]),0);
  await h.api.enqueue([a]);await h.tick(3);
  assert.equal(h.tasks.size,2);assert.equal(h.api.jobs()[0].status,"skipped");
});
test("temporary model, durable resumption after restart, pause/resume, import retry after filename collision",async()=>{
  const h=harness();await h.build();
  const [parent,a]=h.paper("Study of metals","");
  await h.api.enqueue([parent],{provider:"any",model:"xyz",effort:"max"});
  await h.tick(3);
  let j=[...h.tasks.values()][0];
  assert.equal(j.model,"xyz");assert.equal(j.effort,"max");assert.equal(h.api.getPrefs().model,"");
  await h.api.pause();await h.tick(2);assert.equal(j.status,"paused");
  await h.api.stop();await h.build();
  await h.api.resume();await h.tick(2); assert.equal(j.status,"running");
  a.collision=true;
  h.done(j);await h.tick(2);assert.equal(h.api.jobs()[0].status,"error");
  assert.equal(a.attachmentFilename,"1-S2.pdf");assert.equal(parent.getAttachments().length,1);
  a.collision=false;
  await h.api.retry(j.id);await h.tick(3);
  assert.equal(h.api.jobs()[0].status,"done");
  assert.equal(h.api.jobs()[0].zhTitle,"备用标题");
  assert.equal(parent.getAttachments().length,2);
  assert.equal(h.calls.filter(([,r])=>r==="/jobs").length,1);
  assert.equal(j.cleaned,true);
});
test("reject output outside job directory, cancel, and ignore sync events",async()=>{
  const h=harness();await h.build();h.auto();
  const [parent,a]=h.paper();
  a.synced=true;h.add(a);await h.tick(2);assert.equal(h.api.jobs().length,0);
  await h.api.enqueue([a]);await h.tick(3);
  const j=[...h.tasks.values()][0];h.done(j);j.output="C:\\evil.pdf";
  await h.tick(2);assert.equal(h.api.jobs()[0].status,"error");
  assert.equal(parent.getAttachments().length,1);assert.equal(a.attachmentFilename,"1-S2.pdf");
  await h.api.cancel(j.id); await h.tick(3);
  assert.equal(j.cleaned,true);
  const [,b]=h.paper("Cancelled document");h.add(b);await h.tick(3);
  const k=[...h.tasks.values()][1];await h.api.cancel(k.id);await h.tick(2);
  assert.equal(k.status,"cancelled");assert.equal(h.api.jobs()[0].status,"cancelled");
});
test("external links require explicit manual confirmation; orphan and changed parents cannot be archived",async()=>{
  const h=harness();await h.build();h.auto();
  const [parent,a]=h.paper();a.link=true;h.add(a);await h.tick(2);
  assert.equal(h.confirmations,0);assert.equal(h.api.jobs().length,0);
  assert.equal(await h.api.enqueue([a]),0);assert.equal(h.confirmations,1);
  h.allowLink();assert.equal(await h.api.enqueue([a]),1);await h.tick(3);
  const [j]=h.tasks.values();h.done(j);await h.tick(3);
  assert.equal(a.attachmentFilename,"Effect of annealing.pdf");
  assert.equal(h.api.jobs()[0].status,"done");
  const [,b]=h.paper();b.parentID=null;h.add(b);await h.tick(27);
  assert.equal(h.api.jobs()[0].status,"metadata");assert.equal(h.tasks.size,1);
  const [other,c]=h.paper();h.add(c);await h.tick(4);
  const task=[...h.tasks.values()][1];c.parentID=parent.id;h.done(task);await h.tick(2);
  assert.equal(h.api.jobs()[0].status,"error");assert.equal(other.getAttachments().length,0);
});

test("migrate old settings, bound concurrency, sync on reconnect, tolerate legacy service",async()=>{
  const h=harness();
  h.setSaved({auto:true,provider:"localDSH",model:"sample",effort:"max",notify:false,paused:false});
  await h.build();
  assert.equal(h.api.getPrefs().concurrency,2);
  assert.equal(h.api.getPrefs().auto,true);
  assert.equal(h.api.getPrefs().effort,"max");
  assert.equal(h.api.getPrefs().notify,false);
  h.api.setPrefs({concurrency:60});assert.equal(h.api.getPrefs().concurrency,5);
  h.api.setPrefs({concurrency:0});assert.equal(h.api.getPrefs().concurrency,1);
  h.api.setPrefs({concurrency:1.9});assert.equal(h.api.getPrefs().concurrency,2);
  h.api.setPrefs({concurrency:3});await h.tick(3);
  assert.equal(h.calls.length,0,"settings alone must not wake the local service");
  const [,a]=h.paper();h.add(a);await h.tick(3);
  const [j]=h.tasks.values();
  assert.equal(j.concurrency,3);
  assert.equal(j.model,"sample");assert.equal(j.effort,"max");
  h.server.failNext="/jobs/"+j.id;
  await h.tick();
  assert.equal(h.api.jobs()[0].status,"queued");
  await h.tick();
  assert.equal(h.api.jobs()[0].status,"running");
  assert.equal(h.calls.filter(([,r])=>r==="/concurrency").length,1);
  h.server.concurrency=2;
  await h.tick();
  assert.equal(h.server.concurrency,3,"notice a service restart between polls");
  h.server.legacy=true;
  h.api.setPrefs({concurrency:5});await h.tick(3);
  assert.equal(h.api.jobs()[0].status,"running");
  assert.equal(h.calls.filter(([,r])=>r==="/concurrency").length,3);
  h.done(j);await h.tick(3);
  assert.equal(h.api.jobs()[0].status,"done");
  assert.equal(h.notifications.length,0);
  await h.api.stop();await h.build();
  assert.equal(h.api.getPrefs().concurrency,5);
});

test("capacity, server backoff, out-of-order archives, resize without starving running jobs",async()=>{
  const h=harness();await h.build();h.auto();
  const docs=Array.from({length:8},(_,i)=>h.paper("Alloy "+i,"合金"+i));
  h.add(...docs.map(d=>d[1]));await h.tick(10);
  assert.equal(h.tasks.size,2);
  const [a,b]=h.tasks.values();
  a.status="queued";a.stage="模型限流，稍后继续";
  await h.tick(3);
  assert.equal(h.tasks.size,2,"a backend waiting job still owns a slot");
  h.done(b);await h.tick();
  const c=[...h.tasks.values()][2];assert.equal(c.title,"Alloy 2");
  assert.equal(docs[0][0].getAttachments().length,1);
  assert.equal(docs[1][0].getAttachments().length,2);
  h.api.setPrefs({concurrency:1});a.status="running";a.progress=80;c.progress=76;await h.tick();
  assert.equal(h.server.concurrency,1);
  assert.equal(h.api.jobs().find(j=>j.id===a.id).progress,80);
  assert.equal(h.api.jobs().find(j=>j.id===c.id).progress,76);
  h.done(c);await h.tick(2);assert.equal(h.tasks.size,3);
  h.done(a);await h.tick();assert.equal(h.tasks.size,4);
  h.api.setPrefs({concurrency:5});await h.tick(2);
  assert.equal(h.tasks.size,8);
  assert.equal([...h.tasks.values()].filter(j=>j.status==="running").length,5);
  assert.equal(h.notifications.length,0);
  for(const j of [...h.tasks.values()].slice(3)) h.done(j);
  await h.tick(5);
  assert.equal(h.notifications.length,1);
  assert.equal(h.notifications[0].length,8);
  assert.ok([...h.tasks.values()].every(j=>j.cleaned));
  for(const [i,[parent,a]] of docs.entries()){
    assert.equal(parent.getAttachments().length,2);
    assert.equal(a.attachmentFilename,"Alloy "+i+".pdf");
    assert.equal(h.items.get(parent.getAttachments()[1]).attachmentFilename,"合金"+i+".pdf");
  }
});

test("individual pause persists through full pause, restart and resume without stealing another job's slot",async()=>{
  const h=harness();await h.build();h.auto();
  const docs=Array.from({length:4},(_,i)=>h.paper("Spectrum "+i,"图谱"+i));
  await h.api.enqueue(docs.map(d=>d[1]));
  const pending=h.api.jobs().find(j=>j.key===docs[3][1].key);
  await h.api.pause(pending.id);await h.tick(6);
  const [a,b]=h.tasks.values();
  assert.equal(h.tasks.size,2);
  await h.api.pause(a.id);await h.tick();
  assert.equal(a.status,"paused");assert.equal(b.status,"running");
  const c=[...h.tasks.values()][2];assert.equal(c.status,"running");
  await h.api.pause();await h.api.stop();
  const before=h.calls.length;
  await h.build();await h.tick(3);
  assert.deepEqual(h.calls.slice(before).map(([m,r])=>[m,r]),[
    ["POST","/jobs/"+b.id+"/pause"],["POST","/jobs/"+c.id+"/pause"]
  ],"skips GET during paused recovery");
  assert.equal(b.status,"paused");assert.equal(c.status,"paused");
  await h.api.resume();await h.tick(3);
  assert.equal(a.status,"paused");assert.equal(b.status,"running");assert.equal(c.status,"running");
  assert.equal(h.api.jobs().find(j=>j.id===pending.id).pausedByUser,true);
  await h.api.resume(a.id);await h.tick(2);
  assert.equal(a.status,"paused","both slots still occupied");
  h.done(c);await h.tick();assert.equal(a.status,"running");
  await h.api.cancel(a.id);await h.api.resume(pending.id);await h.tick(3);
  assert.equal(a.status,"cancelled");assert.equal(b.status,"running");
  assert.equal(h.tasks.get(pending.id).status,"running");
  assert.equal(h.tasks.get(pending.id).title,"Spectrum 3");
  assert.equal(h.calls.filter(([,r])=>r==="/jobs").length,4);
});

test("an earlier failed job waits its turn on retry; sibling cancellation and retry are independent",async()=>{
  const h=harness();await h.build();h.auto();
  const docs=Array.from({length:3},(_,i)=>h.paper("Material "+i,"材料"+i));
  h.add(...docs.map(d=>d[1]));await h.tick(6);
  const [a,b]=h.tasks.values();a.status="error";a.error="模型错误";
  await h.tick();
  const c=[...h.tasks.values()][2];assert.equal(c.status,"running");
  await h.api.retry(a.id);await h.tick(2);
  assert.equal(a.status,"error");assert.equal(b.status,"running");
  await h.api.cancel(b.id);await h.tick(2);
  assert.equal(b.status,"cancelled");assert.equal(b.cleaned,true);
  assert.equal(a.status,"running");assert.equal(c.status,"running");
  assert.equal(h.calls.filter(([,r])=>r==="/jobs/"+a.id+"/retry").length,1);
  assert.equal(h.calls.filter(([,r])=>r==="/jobs").length,3);
  h.done(a);h.done(c);await h.tick(5);
  assert.equal(h.notifications.length,1);
  assert.equal(h.notifications[0].filter(j=>j.status==="done").length,2);
});

test("manual PDFs under one parent reserve one translation without blocking unrelated papers",async()=>{
  const h=harness();await h.build();h.auto();
  const [parent,a]=h.paper("Related study","相关研究");
  const b=h.attachment(parent,"Supplement","extra.pdf");
  const [,c]=h.paper("Other paper","其他研究");
  assert.equal(await h.api.enqueue([a,b,c]),3);await h.tick(6);
  assert.deepEqual([...h.tasks.values()].map(j=>j.title),["Related study","Other paper"]);
  const [first,other]=h.tasks.values();
  await h.api.pause(first.id);h.done(other);await h.tick(3);
  assert.equal(h.tasks.size,2,"paused document still reserves its parent");
  await h.api.resume(first.id);await h.tick(2);h.done(first);await h.tick(5);
  assert.equal(h.tasks.size,2);
  assert.equal(h.api.jobs().find(j=>j.key===b.key).status,"skipped");
  assert.equal(parent.getAttachments().length,3);
  assert.equal(b.attachmentFilename,"extra.pdf");
  assert.equal(h.notifications.length,1);
});

test("clear only the chosen history, preserving attachments and duplicate protection across a restart",async()=>{
  const h=harness();await h.build();h.auto();
  const [parent,a]=h.paper(), [,b]=h.paper("中文文献");
  h.add(a,b);await h.tick(4);
  const [first]=h.tasks.values();h.done(first);await h.tick(4);
  const output=h.items.get(parent.getAttachments()[1]);
  const count=h.calls.length, ids=parent.getAttachments();
  const skipped=h.api.jobs().find(j=>j.status==="skipped");
  assert.equal(await h.api.clearHistory([]),0);
  assert.equal(await h.api.clearHistory([first.id,first.id,"missing"]),1);
  assert.equal(await h.api.clearHistory([first.id]),0);
  assert.deepEqual(h.stored.map(j=>j.id),[skipped.id]);
  assert.deepEqual(parent.getAttachments(),ids);
  assert.equal(output.getField("title"),"退火的影响");
  assert.equal(a.attachmentFilename,"Effect of annealing.pdf");
  assert.equal(await h.api.clearHistory([skipped.id]),1);
  assert.deepEqual(h.stored,[]);
  assert.equal(h.calls.length,count);
  await h.api.stop();await h.build();
  assert.equal(h.api.jobs().length,0);
  output.setField("title","User title");
  await output.renameAttachmentFile("custom.pdf",{overwrite:false,unique:false});
  assert.equal(await h.api.enqueue([output]),0);
  assert.equal(await h.api.enqueue([a]),1);
  await h.tick(4);
  assert.equal(h.api.jobs()[0].status,"skipped");
  assert.equal(h.tasks.size,1);
  assert.deepEqual(parent.getAttachments(),ids);
});

test("pending cancellation survives immediate history clearing, restart and offline cleanup",async()=>{
  const h=harness();await h.build();h.auto();
  const [,a]=h.paper();h.add(a);await h.tick(4);
  const [task]=h.tasks.values();
  await h.api.cancel(task.id);
  assert.equal(await h.api.clearHistory([task.id]),1);
  assert.equal(h.api.jobs().length,0);
  assert.equal(h.stored[0].cancelPending,true);
  await h.api.stop();await h.build();
  assert.equal(h.api.jobs().length,0);
  await h.api.retry(task.id);
  h.server.failNext="/jobs/"+task.id+"/cancel";
  await h.tick();assert.equal(h.stored[0].cancelPending,true);
  await h.tick(4);
  assert.equal(task.status,"cancelled");assert.equal(task.cleaned,true);
  assert.deepEqual(h.stored,[]);
  assert.equal(h.calls.filter(([,url])=>url.endsWith("/retry")).length,0);
});

test("history clearing protects paused, running, pending and failed tasks and preserves batch completion",async()=>{
  const h=harness();await h.build();h.auto();
  h.api.setPrefs({concurrency:4});
  const docs=Array.from({length:5},(_,i)=>h.paper("Study "+i,"研究"+i)[1]);
  h.add(...docs.slice(0,4));await h.tick(4);
  const [a,b,c,d]=h.tasks.values();
  h.done(a);b.status="error";b.error="model failed";
  await h.api.pause(c.id);await h.tick();
  await h.api.enqueue([docs[4]]);
  const before=h.api.jobs();
  assert.deepEqual(Array.from(before,j=>j.status).sort(),["done","error","paused","pending","running"]);
  assert.equal(await h.api.clearHistory(before.map(j=>j.id)),1);
  assert.deepEqual(Array.from(h.api.jobs(),j=>j.status).sort(),["error","paused","pending","running"]);
  assert.equal(h.notifications.length,0);
  await h.api.cancel(d.id);await h.api.cancel(c.id);await h.api.cancel(before[0].id);
  await h.tick(5);
  assert.equal(h.notifications.length,1);
  assert.equal(h.notifications[0].find(j=>j.id===a.id).status,"done");
  assert.equal(h.stored.some(j=>j.id===a.id),false);
  assert.equal(await h.api.clearHistory(before.map(j=>j.id)),3);
  assert.deepEqual(h.stored.map(j=>j.status),["error"]);
});

test("a failed history write leaves records available for another attempt",async()=>{
  const h=harness();await h.build();h.auto();
  h.add(h.paper("中文文献")[1]);await h.tick(5);
  const [job]=h.api.jobs();assert.equal(job.status,"skipped");
  h.server.rejectWrite=true;
  await assert.rejects(h.api.clearHistory([job.id]),/未能保存/);
  assert.equal(h.api.jobs().length,1);assert.equal(h.stored.length,1);
  assert.equal(await h.api.clearHistory([job.id]),1);
  assert.deepEqual(h.stored,[]);
});

test("a long queue keeps errors and recognizes outputs after automatic trimming and manual clearing",async()=>{
  const h=harness(), [parent]=h.paper();
  const output=h.attachment(parent,"Other name","custom.pdf");
  h.seed([
    {id:"failed",status:"error",notified:true},
    {id:"done",status:"done",notified:true,outputKey:output.key},
    ...Array.from({length:240},(_,i)=>({id:"task_"+i,status:"cancelled",notified:i!==239}))
  ]);
  await h.build();h.auto();await h.tick(2);
  assert.equal(h.api.jobs().length,241);
  assert.equal(await h.api.clearHistory(h.api.jobs().map(j=>j.id)),240);
  await h.api.stop();await h.build();
  assert.deepEqual(h.stored.map(j=>j.id),["failed"]);
  assert.equal(await h.api.enqueue([output]),0);
});

test("late metadata tracks only local additions and never blocks completion of unrelated work",async()=>{
  const h=harness();await h.build();h.auto();
  const [parent,a]=h.paper(),[,other]=h.paper("Study of metals");
  const [,old]=h.paper("Earlier item"),[,synced]=h.paper("Arrived by sync");
  synced.synced=true;a.parentID=0;
  h.add(a,other,synced);h.modify(old);await h.tick(4);
  const pending=h.api.jobs().find(j=>j.key===a.key);
  assert.equal(pending.status,"metadata");
  assert.equal(await h.api.clearHistory([pending.id]),0);
  const [task]=h.tasks.values();h.done(task);await h.tick(4);
  assert.equal(h.notifications.length,1);
  assert.deepEqual(Array.from(h.notifications[0],j=>j.id),[task.id]);
  await h.tick(70); // more than both original timeouts
  await h.api.stop();await h.build();await h.tick(2);
  assert.equal(h.tasks.size,1);
  a.parentID=parent.id;
  const get=parent.getField;parent.getField=k=>k==="title" ? "" : get(k);
  h.modify(a);await h.tick(2);
  assert.equal(h.api.jobs().find(j=>j.id===pending.id).status,"metadata");
  parent.getField=get;
  h.modify(parent,old,synced);await h.tick(4);
  assert.equal(h.tasks.size,2);
  h.done(h.tasks.get(pending.id));await h.tick(4);
  h.modify(a,parent);await h.tick(14);
  assert.equal(h.tasks.size,2);
  assert.equal(h.api.jobs().length,2);
  assert.equal(parent.getAttachments().length,2);
  assert.equal(h.notifications.length,2);
});

test("automatic metadata fallback works after restart and silent updates, respects pause, cancel and opt-out",async()=>{
  const h=harness();await h.build();h.auto();
  const docs=Array.from({length:5},(_,i)=>h.paper("Paper "+i));
  for(const [,a] of docs)a.parentID=0;
  h.add(...docs.map(pair=>pair[1]));await h.tick(7);
  const match=i=>h.api.jobs().find(j=>j.key===docs[i][1].key);
  await h.api.cancel(match(0).id);
  await h.api.pause();
  for(const [parent,a] of docs.slice(0,4))a.parentID=parent.id;
  docs[2][1].sample="这不是需要翻译的英文论文。";
  docs[3][1].deleted=true;
  h.modify(docs[1][1]);await h.tick(15);
  assert.equal(h.tasks.size,0);
  h.api.setPrefs({auto:false});await h.api.resume();await h.tick(5);
  assert.equal(h.tasks.size,0);
  await h.api.stop();await h.build();await h.tick(5);
  assert.equal(h.tasks.size,0);
  h.auto();await h.tick(6);
  assert.equal(match(0).status,"cancelled");
  assert.equal(match(1).status,"running");
  assert.equal(match(2).status,"skipped");
  assert.equal(match(3).status,"skipped");
  assert.equal(h.tasks.size,1);
  docs[4][1].parentID=docs[4][0].id;
  await h.tick(16);
  assert.equal(match(4).status,"running");
  assert.equal(h.tasks.size,2);
});

test("legacy metadata repair is explicit and precise, uses original settings, and does not repeat cancelled or cleared jobs",async()=>{
  const h=harness();
  const docs=Array.from({length:8},(_,i)=>h.paper("Paper "+i));
  const legacy=docs.map(([,a],i)=>({
    id:"old"+i,key:a.key,attachmentID:a.id,parentID:0,manual:false,
    status:"skipped",message:"等待 Zotero 识别父条目及标题，暂不翻译",
    provider:"original",model:"original-model",effort:"high",posted:false,
    created:1,updated:123,progress:0,notified:true,next:2
  }));
  docs[1][1].parentID=0;
  legacy[2].manual=true;
  legacy[3].message="PDF 正文非英文";
  legacy[4].posted=true;
  legacy.push({...legacy[5],id:"cancelled",status:"cancelled"});
  h.seed(legacy);
  await h.build();
  await assert.rejects(h.api.recheckMetadata(["old0"]),/自动翻译/);
  h.auto();h.modify(docs[0][1]);await h.tick(20);
  assert.equal(h.tasks.size,0);
  assert.deepEqual(Array.from(h.api.jobs().filter(j=>j.canRecheckMetadata),j=>j.id).sort(),["old0","old1","old6","old7"]);
  await h.api.clearHistory(["old7"]);
  const ids=legacy.map(j=>j.id).filter(id=>id!=="old6");
  assert.equal(await h.api.recheckMetadata(ids),2);
  assert.equal(await h.api.recheckMetadata(ids),0);
  await h.tick(5);
  assert.equal(h.tasks.size,1);
  const restored=h.tasks.get("old0");
  assert.equal(restored.provider,"original");assert.equal(restored.model,"original-model");assert.equal(restored.effort,"high");
  assert.equal(h.api.jobs().find(j=>j.id==="old1").status,"metadata");
  assert.equal(h.api.jobs().find(j=>j.id==="old6").status,"skipped");
  docs[1][1].parentID=docs[1][0].id;
  await h.api.stop();await h.build();await h.tick(6);
  assert.equal(h.tasks.get("old1").status,"running");
  assert.equal(h.tasks.size,2);
});

test("an archived translation may follow a confirmed metadata merge, never an unverified move",async()=>{
  for(const kind of ["merged","legacy","differentTitle","differentDOI","liveParent","missingDOI","similarDOI","changedFile"]){
    const h=harness();await h.build();h.auto();
    const doi="10.1016/j.test.2024.205634";
    const [original,a]=h.paper();
    function assignDOI(p,value){
      const old=p.getField;p.getField=k=>k==="DOI"?value:old(k);
    }
    if(!["legacy","similarDOI"].includes(kind))assignDOI(original,doi);
    a.sample+=" https://doi.org/"+doi+(kind==="similarDOI"?"9":"");
    h.add(a);await h.tick(4);
    const [task]=h.tasks.values();assert.ok(task);
    const [merged,other]=h.paper(kind==="differentTitle"?"Different publication":undefined);
    h.items.delete(other.id);
    merged.getBestAttachment=async()=>a;
    assignDOI(merged,kind==="differentDOI"?doi+"9":kind==="missingDOI"?"":"https://doi.org/"+doi);
    if(kind==="legacy"||kind==="similarDOI")h.items.delete(original.id);
    else if(kind!=="liveParent")original.deleted=true;
    a.parentID=merged.id;
    if(kind==="changedFile"){
      await h.api.stop();const saved=h.stored;saved[0].mtime++;h.seed(saved);await h.build();
    }
    h.modify(a,merged);h.done(task);await h.tick(5);
    const [job]=h.api.jobs(), allowed=["merged","legacy"].includes(kind);
    assert.equal(job.status,allowed?"done":"error",kind);
    if (allowed) {
      assert.equal(job.parentID,merged.id);
      assert.equal(job.parentKey,merged.key);
      assert.equal(h.items.get(job.outputID).parentID,merged.id);
    } else assert.match(job.message,/归属已变更/);
    assert.equal(merged.getAttachments().length,allowed?2:1);
    assert.equal(h.calls.filter(([,route])=>route==="/jobs").length,1);
  }
});
