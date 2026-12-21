// Exercise the production stream lifecycle without a network or model.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const src=fs.readFileSync(require('node:path').join(__dirname,'../ui/app.js'),'utf8');
class Source {
 constructor(url){this.url=url;this.listeners={};Source.instances.push(this)}
 addEventListener(k,fn){this.listeners[k]=fn}
 close(){this.closed=true}
 message(data){this.onmessage({data:JSON.stringify(data)})}
 done(){this.listeners.done()}
}
Source.instances=[];
const c=vm.createContext({EventSource:Source,Date,Math,setTimeout:()=>1,requestAnimationFrame:()=>{},
 ensureProviderChoice:()=>true,detachJob(){},setBusy(){},show(){},renderThread(){},renderPanel(){},saveConv(){},sideList(){},refreshMe(){},
 $:()=>({textContent:''}),onEvent:(t,e)=>{if(e.step==='token')t.live+=e.text;if(e.step==='final'){t.final=e;t.answer=e.answer}}});
vm.runInContext("let busy=false,es=null,turns=[],cur=null,lastReq=null,view='work',cid='x',tab=null,convo=[];",c);
vm.runInContext(src.slice(src.indexOf('function startStream('),src.indexOf('// A session owns')),c);
const run=s=>vm.runInContext(s,c);
run("startStream('/test','question','')");let first=Source.instances.at(-1);
first.message({step:'token',text:'Partial'});first.onerror();
assert.equal(run('turns[0].live'),'Partial');assert.match(run('turns[0].err'),/connection closed/);
assert.equal(run('busy'),false);assert.equal(first.closed,true);
run("startStream('/test','next','')");let second=Source.instances.at(-1);
first.onerror();assert.equal(run('busy'),true);
second.message({step:'final',answer:'Complete'});second.done();assert.equal(run('busy'),false);
assert.equal(run('turns[1].err'),undefined);
run("startStream('/test','bad','')");let third=Source.instances.at(-1);
third.onmessage({data:'invalid'});assert.match(run('turns[2].err'),/unreadable/);
console.log('Stream lifecycle regression tests passed');
