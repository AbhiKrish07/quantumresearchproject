// Execute production functions, not a duplicate polling implementation.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const src=fs.readFileSync(require('node:path').join(__dirname,'../ui/app.js'),'utf8');
function harness(){
 const timers=new Map(),requests=[],responses=[];let next=0,renders=0;
 const storage=new Map();
 const localStorage={setItem:(k,v)=>storage.set(k,v),getItem:k=>storage.get(k)||null,removeItem:k=>storage.delete(k)};
 const c=vm.createContext({console,Date,Math,encodeURIComponent,localStorage,
  fetch:async(url,options)=>{requests.push({url,options});const value=responses.shift();if(value instanceof Error)throw value;return await value},
  setTimeout:(fn,delay)=>{timers.set(++next,{fn,delay});return next},clearTimeout:id=>timers.delete(id),
  $:()=>({textContent:''}),setBusy(){},renderThread(){renders++},renderPanel(){},saveConv(){},sideList(){},refreshMe(){},renderFiles(){},show(){},toast(){},
 });
 vm.runInContext(`let turns=[],busy=false,lastReq=null,cur=null,view='work',cid='a',tab=null,es=null,convo=[],docs=[];`,c);
 vm.runInContext(src.match(/^async function api\(.*$/m)[0],c);
 vm.runInContext(src.slice(src.indexOf('const TITLES='),src.indexOf('function startChat(')),c);
 vm.runInContext(src.slice(src.indexOf('// A session owns'),src.indexOf('async function retry(')),c);
 for(const name of ['newChat','openConv'])vm.runInContext(src.match(new RegExp('^(?:async )?function '+name+'\\(.*$','m'))[0],c);
 const run=code=>vm.runInContext(code,c);
 const reply=(body,status=200)=>responses.push({ok:status<400,status,json:async()=>body});
 async function tick(){assert.equal(timers.size,1);const [id,t]=timers.entries().next().value;timers.delete(id);await t.fn();return t.delay}
 return {run,reply,tick,timers,requests,responses,get renders(){return renders}};
}
function deferred(){let resolve;const promise=new Promise(r=>resolve=r);return {promise,resolve:body=>resolve({ok:true,status:200,json:async()=>body})}}
async function started(h){h.reply({job_id:'j'});h.reply({status:'running',events:[{step:'token',text:'A'}],next_cursor:1});await h.run("startJob('q','q')")}
(async()=>{
 {
 const h=harness();await started(h);assert.match(h.requests[1].url,/after=0$/);assert.equal(h.run('turns[0].live'),'A');
 h.reply({status:'running',events:[{step:'token',text:'B'}],next_cursor:2});assert.equal(await h.tick(),2500);
 h.reply({status:'completed',events:[],next_cursor:2,result:{step:'final',answer:'AB'}});await h.tick();
 assert.match(h.requests[2].url,/after=1$/);assert.match(h.requests[3].url,/after=2$/);assert.equal(h.run('turns[0].live'),'AB');assert.equal(h.run('busy'),false);assert.equal(h.timers.size,0);
 }
 {
 const h=harness();await started(h);
 for(let i=0;i<6;i++){if(i===1)h.responses.push(new TypeError('network'));else h.reply({error:'limited'},429);await h.tick();if(i<5)assert.equal([...h.timers.values()][0].delay,Math.min(30000,5000*2**i))}
 assert.equal(h.run('jobSession.paused'),true);assert.equal(h.run('!!turns[0].done'),false);assert.equal(h.timers.size,0);
 h.run('resumeJob()');h.reply({status:'running',events:[],next_cursor:1});await h.tick();assert.equal(h.run('jobSession.failures'),0);assert.equal(h.run('turns[0].progressError'),'');
 h.reply({error:'forbidden'},403);await h.tick();assert.equal(h.timers.size,0);
 }
 {
 const h=harness();await started(h);const pending=deferred();h.responses.push(pending.promise);const poll=h.tick();h.run('newChat()');await started(h);const before=h.renders;
 pending.resolve({status:'failed',events:[],next_cursor:1,error:'old'});await poll;assert.equal(h.renders,before);assert.equal(h.run('busy'),true);assert.equal(h.run('turns[0].err'),undefined);
 }
 {
 const h=harness();await started(h);const pollReply=deferred();h.responses.push(pollReply.promise);const poll=h.tick();const cancelReply=deferred();h.responses.push(cancelReply.promise);const stop=h.run('stopRun()');
 assert.equal(h.run('busy'),true);assert.equal(h.run('!!turns[0].stopped'),false);pollReply.resolve({status:'completed',events:[],next_cursor:1});await poll;assert.equal(h.run('busy'),true);
 cancelReply.resolve({status:'cancelled'});await stop;assert.equal(h.run('turns[0].stopped'),true);assert.equal(h.run('busy'),false);assert.equal(h.timers.size,0);
 }
 {
 const h=harness();await started(h);h.reply({error:'cannot cancel'},500);await h.run('stopRun()');assert.match(h.run('turns[0].cancelError'),/cannot cancel/);assert.equal(h.run('busy'),true);assert.equal(h.run('!!turns[0].stopped'),false);assert.equal(h.timers.size,1);
 h.reply({status:'completed',result:{step:'final',answer:'won race'}});await h.run('stopRun()');assert.equal(h.run('turns[0].jobStatus'),'completed');assert.equal(h.run('!!turns[0].stopped'),false);
 }
 {
 const h=harness();const creation=deferred();h.responses.push(creation.promise);const start=h.run("startJob('q','q')");await h.run('stopRun()');assert.equal(h.run('busy'),true);h.reply({status:'cancelled'});creation.resolve({job_id:'j'});await start;assert.match(h.requests[1].url,/\/cancel$/);assert.equal(h.run('turns[0].stopped'),true);
 }
 {
 const h=harness();await started(h);const opening=deferred();h.responses.push(opening.promise);const open=h.run("openConv('old')");assert.equal(h.timers.size,0);h.run('newChat()');await started(h);opening.resolve({data:{turns:[]}});await open;assert.equal(h.run('turns.length'),1);assert.equal(h.run('busy'),true);
 }
 {
 const h=harness();await started(h);h.reply({status:'running',events:[{step:'token',text:'duplicate'}],next_cursor:0});await h.tick();assert.equal(h.run('turns[0].live'),'A');assert.equal(h.run('turns[0].eventCount'),1);assert.equal(h.run('jobSession.paused'),true);
 }
 {
 const h=harness();await started(h);const cancel=deferred();h.responses.push(cancel.promise);const stop=h.run('stopRun()');h.run('newChat()');await started(h);const before=h.renders;cancel.resolve({status:'cancelled'});await stop;assert.equal(h.renders,before);assert.equal(h.run('busy'),true);assert.equal(h.run('!!turns[0].stopped'),false);
 }
 {
 const h=harness();const creation=deferred();h.responses.push(creation.promise);const start=h.run("startJob('old','old')");h.run('newChat()');await started(h);const count=h.requests.length;creation.resolve({job_id:'old'});await start;assert.equal(h.requests.length,count);assert.equal(h.run('lastReq.jobId'),'j');
 h.reply({status:'failed',events:[],next_cursor:1,error:'worker failed'});await h.tick();assert.equal(h.run('turns[0].err'),'worker failed');assert.equal(h.run('busy'),false);
 }
 console.log('Phase 8 UI polling regression tests passed');
})().catch(e=>{console.error(e);process.exitCode=1});
