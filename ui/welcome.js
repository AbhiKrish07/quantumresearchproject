const $=s=>document.querySelector(s);
let mode='login', extra='', inviteRequired=false;
const question=(new URLSearchParams(location.search).get('question')||'').slice(0,4000);
function enter(){location.assign('/app'+(question?'?'+new URLSearchParams({question}):''))}
async function api(path,method='GET',body){const r=await fetch(path,{method,headers:body?{'Content-Type':'application/json'}:{},body:body?JSON.stringify(body):undefined});const j=await r.json();if(!r.ok)throw new Error(typeof j.error==='string'?j.error:'Request failed');return j}
function theme(t){document.documentElement.dataset.theme=t;$('#theme').textContent=t==='dark'?'☀':'☾';try{const p=JSON.parse(localStorage.getItem('qr_pref')||'{}');p.theme=t;localStorage.setItem('qr_pref',JSON.stringify(p))}catch{}}
try{theme(JSON.parse(localStorage.getItem('qr_pref')||'{}').theme||'light')}catch{theme('light')}
$('#theme').onclick=()=>theme(document.documentElement.dataset.theme==='dark'?'light':'dark');
function setMode(m){mode=m;$('#forgot').hidden=m!=='login';$('#invite-label').hidden=m!=='signup'||!inviteRequired;$('#invite').required=m==='signup'&&inviteRequired;$('#name-label').hidden=m!=='signup';$('#password').autocomplete=m==='signup'?'new-password':'current-password';$('#submit').textContent=m==='signup'?'Create account':'Sign in';$('#error').textContent='';document.querySelectorAll('[data-mode]').forEach(b=>b.classList.toggle('selected',b.dataset.mode===m))}
document.querySelectorAll('[data-mode]').forEach(b=>b.onclick=()=>setMode(b.dataset.mode));
function setup(){ $('#auth').hidden=true;$('#onboard').hidden=false;$('#title').textContent='Make it yours';$('#subtitle').textContent='One quick step before your first investigation.'}
async function check(){try{const me=await api('/api/me');inviteRequired=!!me.invite_required;setMode(mode);$('[data-mode="signup"]').disabled=false;if(me.user){if(me.public_beta&&!me.user.email_verified){verifyScreen(me.user.email);return}if(me.user.settings.onboarding_complete)enter();else setup()}}catch(e){$('#error').textContent='Could not check your session. Reload to try again.'}}
$('#auth-form').onsubmit=async e=>{e.preventDefault();const b=$('#submit');b.disabled=true;$('#error').textContent='';try{await api('/api/auth/'+mode,'POST',{email:$('#email').value,password:$('#password').value,name:$('#name').value,invite:$('#invite').value});const me=await api('/api/me');if(me.public_beta&&!me.user?.email_verified){verifyScreen(me.user.email);return}if(me.user?.settings?.onboarding_complete)enter();else setup()}catch(err){$('#error').textContent=err.message}finally{b.disabled=false}};
$('#setup-form').onsubmit=async e=>{e.preventDefault();const b=e.currentTarget.querySelector('button');b.disabled=true;try{const m=new FormData(e.currentTarget).get('mode');await api('/api/me','PATCH',{settings:{onboarding_complete:1,mode:m}});try{const p=JSON.parse(localStorage.getItem('qr_pref')||'{}');p.agentMode=m==='agent';localStorage.setItem('qr_pref',JSON.stringify(p))}catch{}enter()}catch(err){$('#setup-error').textContent=err.message;b.disabled=false}};
function extraScreen(kind){
 $('#extra-form').hidden=false;$('#extra-back').hidden=false;
 extra=kind;$('#auth').hidden=true;$('#onboard').hidden=true;$('#auth-extra').hidden=false;$('#forgot').hidden=true;
 const reset=kind==='reset',verify=kind==='verify',resend=kind==='resend';
 $('#extra-title').textContent=reset?'Reset password':verify?'Verify your email':resend?'Resend verification':'Forgot password';
 $('#extra-copy').textContent=reset?'Choose a new password.':verify?'Open the verification link sent to your email to continue.':'Enter your email to receive a link if the account exists.';
 $('#extra-email-label').hidden=reset;$('#extra-pw-label').hidden=!reset;$('#extra-submit').textContent=reset?'Set password':resend||verify?'Resend link':'Send reset link';
 $('#extra-error').textContent='';$('#extra-email').required=!reset;$('#extra-pw').required=reset;
}
function verifyScreen(email){extraScreen('resend');$('#extra-title').textContent='Verify your email';$('#extra-copy').textContent='Open the newest verification link in your inbox. You can request another link below.';$('#extra-email').value=email}
$('#forgot').onclick=()=>extraScreen('forgot');
$('#extra-back').onclick=()=>{location.assign('/welcome')};
$('#extra-form').onsubmit=async e=>{e.preventDefault();const b=$('#extra-submit');b.disabled=true;try{
 const token=new URLSearchParams(location.hash.slice(1)).get('reset');
 if(extra==='reset'&&token){await api('/api/auth/reset','POST',{token,password:$('#extra-pw').value});history.replaceState(null,'','/welcome');location.assign('/welcome');return}
 await api('/api/auth/'+(extra==='forgot'?'forgot':'resend'),'POST',{email:$('#extra-email').value});$('#extra-error').textContent='If the account exists, an email has been sent.'
 }catch(err){$('#extra-error').textContent=err.message}finally{b.disabled=false}};
async function boot(){
 const hash=new URLSearchParams(location.hash.slice(1)),verify=hash.get('verify');
 if(verify){
  $('#auth').hidden=true;$('#onboard').hidden=true;$('#auth-extra').hidden=false;
  $('#extra-title').textContent='Confirming your email';
  $('#extra-copy').textContent='Please wait while we verify your link.';
  $('#extra-form').hidden=true;$('#extra-back').hidden=true;
  try{
   await api('/api/auth/verify','POST',{token:verify});
   history.replaceState(null,'','/welcome');
   $('#auth-extra').hidden=true;$('#auth').hidden=false;
   $('#error').textContent='Email confirmed. Sign in to continue.';
   const me=await api('/api/me');
   if(me.user){if(me.user.settings.onboarding_complete)enter();else setup()}
  }catch(err){
   $('#extra-title').textContent='Could not confirm email';
   $('#extra-copy').textContent='This link may have expired or already been used. Sign in to check your account, then request a new link if needed.';
   $('#extra-back').hidden=false;
  }
  return;
 }
 if(hash.get('reset')){extraScreen('reset');return}
 await check();
}
boot();
window.addEventListener('hashchange',()=>{if(location.hash)boot()});
