/* Gate-by-gate state inspection and reproducible circuit comparisons.
   State snapshots come from the same ideal simulator as the circuit builder. */
const exploreCache=new Map();
function exploreConfig(gates=ordered(),n=SIM.n,step=null){
 const config={circuit:{n,gates},shots:1,noise:0,readout:0,seed:SIM.seed};
 if(step!==null)config.step=step;
 return config;
}
async function exploreSnapshot(config){
 const key=JSON.stringify(config);
 if(!exploreCache.has(key)){
  const promise=api('/api/simulate','POST',config).catch(e=>{exploreCache.delete(key);throw e});
  if(exploreCache.size>=160)exploreCache.delete(exploreCache.keys().next().value);
  exploreCache.set(key,promise);
 }
 return exploreCache.get(key);
}
function exploreWire(gates,n,step){
 const w=Math.max(340,70+gates.length*48),h=42*n+28,x=i=>62+i*48,y=q=>28+q*42;
 const lines=Array.from({length:n},(_,q)=>`<text x="10" y="${y(q)+4}" fill="var(--mut)" font-size="12">q${q}</text><path d="M42 ${y(q)}H${w-12}" stroke="var(--gateb)" stroke-width="2"/>`).join('');
 const blocks=gates.map((g,i)=>{
  const active=i===step-1,done=i<step,col=G3[g.g]||'#478a99',ys=g.q.map(y),xx=x(i);
  return `<g opacity="${done?1:.32}">${ys.length>1?`<path d="M${xx} ${Math.min(...ys)}V${Math.max(...ys)}" stroke="${col}" stroke-width="3"/>`:''}${ys.map((yy,j)=>`<rect x="${xx-16}" y="${yy-15}" width="32" height="30" rx="6" fill="${col}" stroke="${active?'var(--tx)':'none'}" stroke-width="2"/><text x="${xx}" y="${yy+4}" text-anchor="middle" fill="white" font-size="11" font-weight="700">${esc(g.g.toUpperCase())}</text>`).join('')}</g>`;
 }).join('');
 const cursor=step?`<path d="M${x(step-1)} 5V${h-4}" stroke="var(--teal)" stroke-width="2" stroke-dasharray="4 4" opacity=".65"/>`:'';
 return `<svg class="explore-wires" viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" role="img" aria-label="Circuit gates, ${step} applied">${lines}${blocks}${cursor}</svg>`;
}
// An orbitable orthographic view of the circuit. The time cursor represents
// gate application order, not a physical qubit travelling through space.
function exploreScene3D(gates,n,step,yaw){
 const W=720,H=260,extent=Math.max(2,gates.length)*1.5;
 const raw=(x,y,z)=>{
  const u=x*Math.cos(yaw)+z*Math.sin(yaw),d=-x*Math.sin(yaw)+z*Math.cos(yaw);
  return [u,y*.87-d*.48,d];
 };
 const points=[];
 for(const x of [-.8,extent+.5])for(const y of [-.5,n-.5])for(const z of [-.45,.45])points.push(raw(x,y,z));
 const minX=Math.min(...points.map(p=>p[0])),maxX=Math.max(...points.map(p=>p[0]));
 const minY=Math.min(...points.map(p=>p[1])),maxY=Math.max(...points.map(p=>p[1]));
 const scale=Math.min((W-86)/Math.max(1,maxX-minX),(H-52)/Math.max(1,maxY-minY));
 const project=(x,y,z)=>{const [u,v,d]=raw(x,y,z);return [W/2+(u-(minX+maxX)/2)*scale,H/2-(v-(minY+maxY)/2)*scale,d]};
 const xy=p=>p.slice(0,2).map(v=>v.toFixed(1)).join(',');
 const line=(a,b,color,width,extra='')=>`<line x1="${a[0]}" y1="${a[1]}" x2="${b[0]}" y2="${b[1]}" stroke="${color}" stroke-width="${width}" ${extra}/>`;
 let svg='';
 for(let q=0;q<n;q++){
  const a=project(-.7,q,0),b=project(extent,q,0);
  svg+=line(a,b,'var(--gateb)',2.5);
  svg+=`<text x="${a[0]-8}" y="${a[1]+4}" text-anchor="end" fill="var(--mut)" font-size="12">q${q}</text>`;
 }
 const objects=[];
 gates.forEach((g,i)=>{
  const x=(i+.5)*1.5,col=G3[g.g]||'#478a99';
  if(g.q.length>1){
   const a=project(x,Math.min(...g.q),0),b=project(x,Math.max(...g.q),0);
   objects.push({d:(a[2]+b[2])/2,html:line(a,b,col,3)});
  }
  for(const q of g.q){
   const p=(dx,dy,dz)=>project(x+dx,q+dy,dz);
   const f=(arr,shade)=>`<polygon points="${arr.map(v=>xy(p(...v))).join(' ')}" fill="${col}" fill-opacity="${shade}" stroke="var(--panel)" stroke-width=".8"/>`;
   const center=p(0,0,0);
   const faces=f([[-.32,-.23,-.22],[.32,-.23,-.22],[.32,-.23,.22],[-.32,-.23,.22]],.7)
    +f([[.32,-.23,-.22],[.32,.23,-.22],[.32,.23,.22],[.32,-.23,.22]],.8)
    +f([[-.32,-.23,.22],[.32,-.23,.22],[.32,.23,.22],[-.32,.23,.22]],1);
   objects.push({d:center[2],html:`<g opacity="${i<step?1:.38}">${faces}<text x="${center[0]}" y="${center[1]-Math.max(5,scale*.09)}" text-anchor="middle" fill="var(--tx)" font-size="11" font-weight="700">${esc(g.g.toUpperCase())}</text></g>`});
  }
 });
 svg+=objects.sort((a,b)=>a.d-b.d).map(o=>o.html).join('');
 if(step){
  const gate=gates[step-1],to=(step-.5)*1.5,from=step>1?to-1.5:-.7;
  for(const q of gate.q){
   const a=project(from,q,.3),b=project(to,q,.3);
   svg+=`<circle cx="${b[0]}" cy="${b[1]}" r="5" fill="var(--teal)" stroke="var(--panel)" stroke-width="1.5"><animate attributeName="cx" from="${a[0]}" to="${b[0]}" dur=".45s" fill="freeze"/><animate attributeName="cy" from="${a[1]}" to="${b[1]}" dur=".45s" fill="freeze"/></circle>`;
  }
 }
 return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Orbitable circuit gate order, step ${step}">${svg}</svg>`;
}
function exploreBloch(v,q){
 // Orthographic projection of the Bloch sphere; the vector may be shorter
 // than the radius when this qubit is entangled with the rest of the register.
 const [x,y,z]=v,px=60+33*(x-.48*y),py=59-33*(z+.27*y);
 return `<div class="explore-bloch"><svg viewBox="0 0 120 110" role="img" aria-label="Qubit ${q} Bloch vector">
 <circle cx="60" cy="59" r="36" fill="var(--soft)" stroke="var(--gateb)"/>
 <ellipse cx="60" cy="59" rx="36" ry="11" fill="none" stroke="var(--gateb)"/>
 <ellipse cx="60" cy="59" rx="13" ry="36" fill="none" stroke="var(--gateb)"/>
 <path d="M60 18V100M18 59H102" stroke="var(--mut)" stroke-width="1" opacity=".5"/>
 <path d="M60 59L${px} ${py}" stroke="var(--teal)" stroke-width="3" stroke-linecap="round"/>
 <circle cx="${px}" cy="${py}" r="4" fill="var(--teal)"/><text x="60" y="15" text-anchor="middle" fill="var(--mut)" font-size="10">|0⟩</text><text x="60" y="109" text-anchor="middle" fill="var(--mut)" font-size="10">|1⟩</text></svg>
 <b>q${q}</b><small>|r| = ${Math.hypot(...v).toFixed(2)}</small></div>`;
}
function mountCircuitPlayback(host){
 const gates=ordered(),n=SIM.n;let step=0,playing=false,timer=null,request=0;
 host.innerHTML=`<div class="card"><h4>Gate-by-gate playback</h4><p style="color:var(--mut)">Inspect the ideal state after each gate. Wires show register dependencies, not physical particle trajectories.</p>
 <div class="explore-controls"><button class="btn" data-act="reset">Reset</button><button class="btn" data-act="back">← Back</button><button class="btn pri" data-act="play">Play</button><button class="btn" data-act="next">Next →</button><span data-step></span></div>
 <input class="explore-range" type="range" min="0" max="${gates.length}" value="0" aria-label="Applied gates">
 <div class="explore-scene" data-scene tabindex="0" aria-label="Circuit 3D view. Drag or use left and right arrow keys to rotate."></div><small style="color:var(--mut)">Drag to orbit · arrow keys rotate · markers show gate application order</small><div class="explore-wire-wrap" data-wires></div><div data-state aria-live="polite"></div></div>`;
 const root=host.firstElementChild,range=root.querySelector('input'),state=root.querySelector('[data-state]');
 const scene=root.querySelector('[data-scene]');let yaw=.38,drag=null;
 const drawScene=()=>{scene.innerHTML=exploreScene3D(gates,n,step,yaw)};
 scene.onpointerdown=e=>{drag={x:e.clientX,yaw};scene.setPointerCapture(e.pointerId)};
 scene.onpointermove=e=>{if(!drag)return;yaw=Math.max(-1.1,Math.min(1.1,drag.yaw+(e.clientX-drag.x)*.009));drawScene()};
 scene.onpointerup=scene.onpointercancel=()=>{drag=null};
 scene.onkeydown=e=>{if(e.key==='ArrowLeft'||e.key==='ArrowRight'){e.preventDefault();yaw=Math.max(-1.1,Math.min(1.1,yaw+(e.key==='ArrowRight'?.12:-.12)));drawScene()}};

 const stop=()=>{playing=false;clearTimeout(timer);root.querySelector('[data-act=play]').textContent='Play'};
 const draw=async()=>{
  const ticket=++request;
  drawScene();range.value=step;root.querySelector('[data-step]').textContent=`Step ${step} / ${gates.length}`;
  root.querySelector('[data-wires]').innerHTML=exploreWire(gates,n,step);
  root.querySelector('[data-act=back]').disabled=step===0;
  root.querySelector('[data-act=next]').disabled=step===gates.length;
  const gate=step?gates[step-1]:null;
  try{
   const r=await exploreSnapshot(exploreConfig(gates,n,step));
   if(ticket!==request||!root.isConnected)return;
   const probabilities=Object.entries(r.probs).sort((a,b)=>b[1]-a[1]).slice(0,8);
   state.innerHTML=`<h5>${gate?esc(gate.g.toUpperCase())+' on '+gate.q.map(q=>'q'+q).join(', '):'Initial state |0…0⟩'}</h5>
   <div class="explore-blochs">${r.bloch.map(exploreBloch).join('')}</div>
   <small style="color:var(--mut)">Bloch vectors describe individual qubits. Short vectors can indicate entanglement. Joint probabilities below retain correlations.</small>
   <div class="explore-probs">${probabilities.map(([bits,p])=>`<div><code>|${esc(bits)}⟩</code><span><i style="width:${p*100}%"></i></span><b>${(p*100).toFixed(1)}%</b></div>`).join('')}</div>`;
   if(playing){if(step>=gates.length)stop();else timer=setTimeout(()=>{if(!root.isConnected){stop();return}step++;draw()},650)}
  }catch(e){if(ticket===request){stop();state.textContent='Could not load state: '+e.message}}
 };
 root.querySelector('.explore-controls').onclick=e=>{
  const act=e.target.closest('button')?.dataset.act;if(!act)return;
  if(act==='play'){if(playing){stop();return}if(step===gates.length)step=0;playing=true;root.querySelector('[data-act=play]').textContent='Pause';draw();return}
  stop();step=act==='reset'?0:act==='back'?Math.max(0,step-1):Math.min(gates.length,step+1);draw();
 };
 range.oninput=()=>{stop();step=+range.value;draw()};
 draw();
}
function exploreDistance(a,b){
 const keys=new Set([...Object.keys(a.probs),...Object.keys(b.probs)]);
 return [...keys].reduce((s,k)=>s+Math.abs((a.probs[k]||0)-(b.probs[k]||0)),0)/2;
}
function exploreFidelity(a,b){
 let re=0,im=0;
 for(const [k,[ar,ai]] of Object.entries(a.amplitudes)){const [br,bi]=b.amplitudes[k]||[0,0];re+=ar*br+ai*bi;im+=ar*bi-ai*br}
 return Math.min(1,re*re+im*im);
}
function mountCircuitCompare(host){
 const gates=ordered(),n=SIM.n;
 host.innerHTML=`<div class="card"><h4>Compare circuits</h4><p style="color:var(--mut)">Compare ideal outputs from the same all-zero input. Matching measurement distributions alone does not prove circuit equivalence.</p>
 <label>Reference<select data-ref><option value="preset">Another circuit</option><option value="uniform">Classical uniform sampler</option></select></label>
 <div data-editor><label>Reference preset <select data-preset>${Object.keys(PRESETS).map(p=>`<option>${esc(p)}</option>`).join('')}</select></label>
 <label>Reference circuit JSON <textarea data-json rows="5" spellcheck="false"></textarea></label></div>
 <label>Target bitstring (optional) <input data-target maxlength="8" placeholder="e.g. 11"></label>
 <button class="btn pri" data-compare>Run comparison</button><div data-out aria-live="polite"></div>
 <details class="explore-search-model"><summary>Classical vs. Grover search query model</summary>
 <p style="color:var(--mut)">Analytic model for one marked item among 2^n items. This assumes ideal Grover iterations and does not infer oracle calls from your circuit.</p>
 <label>Oracle calls <input data-queries type="number" min="0" max="10000" value="1"></label>
 <button class="btn" data-search-model>Calculate query costs</button><div data-search-out aria-live="polite"></div></details></div>`;
 const root=host.firstElementChild,ref=root.querySelector('[data-ref]'),editor=root.querySelector('[data-editor]'),json=root.querySelector('[data-json]'),preset=root.querySelector('[data-preset]'),out=root.querySelector('[data-out]');
 const load=()=>{json.value=JSON.stringify({n:PRESETS[preset.value].n,gates:PRESETS[preset.value].gates},null,2)};
 preset.onchange=load;load();ref.onchange=()=>editor.hidden=ref.value==='uniform';
 root.querySelector('[data-search-model]').onclick=()=>{
  const k=Number(root.querySelector('[data-queries]').value),result=root.querySelector('[data-search-out]');
  if(!Number.isInteger(k)||k<0||k>10000){result.textContent='Enter an integer from 0 to 10000.';return}
  const N=2**n,theta=Math.asin(1/Math.sqrt(N)),quantum=Math.sin((2*k+1)*theta)**2;
  result.innerHTML=`<div class="explore-table"><table><tbody><tr><th>Search space</th><td>${N}</td></tr>
  <tr><th>Classical expected queries</th><td>${((N+1)/2).toFixed(1)}</td></tr>
  <tr><th>Classical success after ${k} distinct queries</th><td>${(100*Math.min(k,N)/N).toFixed(2)}%</td></tr>
  <tr><th>Ideal Grover success after ${k} iterations</th><td>${(100*quantum).toFixed(2)}%</td></tr></tbody></table></div>
  <small style="color:var(--mut)">Query complexity only. State preparation, oracle construction, gate costs and noise are excluded.</small>`;
 };
 root.querySelector('[data-compare]').onclick=async e=>{
  const button=e.currentTarget;button.disabled=true;out.textContent='Computing ideal outputs…';
  try{
   const target=root.querySelector('[data-target]').value.trim();
   if(target&&(!/^[01]+$/.test(target)||target.length!==n))throw Error('Target must contain exactly '+n+' bits.');
   const a=await exploreSnapshot(exploreConfig(gates,n)),uniform=ref.value==='uniform';
   let b=null,dist=0,fidelity=null,refStats=null;
   if(uniform){for(let i=0;i<2**n;i++){const k=i.toString(2).padStart(n,'0');dist+=Math.abs((a.probs[k]||0)-1/2**n)/2}}
   else{
    const c=JSON.parse(json.value);if(!c||!Number.isInteger(c.n)||c.n<1||c.n>8||!Array.isArray(c.gates))throw Error('Reference needs 1–8 qubits and a gates array.');
    b=await exploreSnapshot(exploreConfig(c.gates,c.n));if(c.n===n){dist=exploreDistance(a,b);fidelity=exploreFidelity(a,b)}else dist=null;refStats=b.stats;
   }
   if(!root.isConnected)return;
   const row=(name,l,r)=>`<tr><th>${name}</th><td>${l}</td><td>${r}</td></tr>`;
   out.innerHTML=`<div class="explore-table"><table><thead><tr><th>Metric</th><th>Current circuit</th><th>${uniform?'Uniform sampler':'Reference circuit'}</th></tr></thead><tbody>
   ${row('Gates',a.stats.gates,refStats?.gates??'—')}${row('Depth',a.stats.depth,refStats?.depth??'—')}${row('CNOT-equivalent cost',a.stats.cnot_count,refStats?.cnot_count??'—')}${row('SWAPs',a.stats.swaps,refStats?.swaps??'—')}
   ${target?row('P('+esc(target)+')',(100*(a.probs[target]||0)).toFixed(2)+'%',(uniform||dist!==null?(100*(uniform?1/2**n:b.probs[target]||0)).toFixed(2)+'%':'Different register size')):''}</tbody></table></div>
   ${dist===null?'<p>Distribution and state fidelity require equal register sizes.</p>':`<p><b>Total variation distance</b> ${dist.toFixed(4)} (0 means identical output distributions).</p>`}
   ${fidelity!==null?`<p><b>Output-state fidelity</b> ${fidelity.toFixed(4)} for the all-zero input.</p>`:''}
   <small style="color:var(--mut)">The uniform sampler is a classical random-bit baseline, not an algorithmic speedup claim. Gate counts are logical costs; hardware timing and noise are excluded.</small>`;
  }catch(err){out.textContent=err.message}finally{button.disabled=false}
 };
}
