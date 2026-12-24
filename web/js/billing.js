import {api,esc,animateIn} from './auth.js';

// This continuation token is opaque, scoped to a single registration and
// intentionally retained only in the current tab's session storage.
const storageKey='one-registration-payment-v1';
let currentRegistration=null;
function readSession(){
 try{
  const v=JSON.parse(sessionStorage.getItem(storageKey)||'null');
  return v&&typeof v.registration_id==='string'&&v.registration_id&&typeof v.token==='string'&&v.token?v:null;
 }catch{return null}
}
function remember(value){currentRegistration=value;try{sessionStorage.setItem(storageKey,JSON.stringify(value));return true}catch{return false}}
function forget(){currentRegistration=null;try{sessionStorage.removeItem(storageKey)}catch{}}
const inr=paise=>paise!==null&&paise!==undefined&&Number.isFinite(Number(paise))?new Intl.NumberFormat('en-IN',{style:'currency',currency:'INR',minimumFractionDigits:Number(paise)%100?2:0,maximumFractionDigits:2}).format(Number(paise)/100):'—';
function limitLabel(key){if(key==='logical_storage_bytes')return 'Logical record storage';return String(key).replace(/^(max_|limit_)/,'').replace(/_/g,' ').replace(/^./,c=>c.toUpperCase())}
function displayLimit(value,key){if(key==='logical_storage_bytes'&&typeof value==='number')return new Intl.NumberFormat('en-IN',{maximumFractionDigits:1}).format(value/1024/1024)+' MiB';return typeof value==='boolean'?(value?'Included':'Not included'):typeof value==='number'?new Intl.NumberFormat('en-IN').format(value):value===null?'Not specified':String(value)}
function limitsHtml(limits){
 if(!limits||typeof limits!=='object'||Array.isArray(limits))return '';
 return Object.entries(limits).filter(([,v])=>v===null||['number','string','boolean'].includes(typeof v)).map(([key,value])=>'<li><span>'+esc(limitLabel(key))+'</span><strong>'+esc(displayLimit(value,key))+'</strong></li>').join('');
}
function approvedLink(value){
 try{
  const url=new URL(value);
  const allowed=new Set(['rzp.io','razorpay.com','pay.razorpay.com']);
  return url.protocol==='https:'&&!url.username&&!url.password&&!url.port&&!url.hash&&url.pathname!=='/'&&allowed.has(url.hostname.toLowerCase())?url.href:null;
 }catch{return null}
}
const planTitle=value=>String(value||'School package').replace(/^./,c=>c.toUpperCase());
const paymentRequest=(path,registration)=>api(path,{method:'POST',body:{registration_id:registration.registration_id,token:registration.token}});

export async function initRegistration(){
 const form=document.getElementById('register-form'),list=document.getElementById('plan-list'),status=document.getElementById('plan-status'),summary=document.getElementById('selected-plan-summary'),selectedInput=document.getElementById('selected-plan'),submit=form.querySelector('[type=submit]'),error=document.getElementById('auth-error');
 let plans=[],selected=null,available=false,mode='off',submitting=false;
 const previous=readSession();if(previous)document.getElementById('resume-payment').hidden=false;
 function showError(msg){error.hidden=!msg;error.textContent=msg||'';}
 function updateSelection(){
  list.querySelectorAll('[data-plan]').forEach(el=>el.classList.toggle('selected',el.dataset.plan===selected?.id));
  list.querySelectorAll('[name=school-package]').forEach(r=>r.checked=r.value===selected?.id);
  selectedInput.value=selected?.id||'';
  summary.innerHTML=selected?'<span><small>Selected school package</small><strong>'+esc(selected.name||planTitle(selected.id))+'</strong></span><span class="plan-summary-price">'+esc(inr(selected.amount_paise))+' <small>one-time</small></span>':'Select a school package above to continue.';
  submit.disabled=!available||!selected||submitting;
 }
 try{
  const config=await api('/api/billing/plans');plans=Array.isArray(config?.plans)?config.plans:[];
  mode=config?.mode||'off';available=Boolean(config?.available)&&['live','test'].includes(mode);
  if(available&&mode==='test'){status.className='notice warning';status.textContent='Test payment mode · This is a sandbox checkout. No real payment is collected.';}
  else if(available){status.className='notice billing-ready';status.textContent='Secure payment · One-time school package · Hosted checkout';}
  else{status.className='notice warning';status.textContent='School checkout is currently unavailable. Plan information is available below, but registration and payment cannot be completed until checkout is enabled.';}
  list.innerHTML=plans.map((p,i)=>'<label class="plan-card" data-plan="'+esc(p.id)+'"><div class="plan-top"><span class="plan-index">0'+(i+1)+'</span><input type="radio" name="school-package" value="'+esc(p.id)+'" '+(!available?'disabled':'')+' aria-label="'+esc(p.name||planTitle(p.id))+' package"></div><h3>'+esc(p.name||planTitle(p.id))+'</h3><div class="plan-price">'+esc(inr(p.amount_paise))+'<span>one-time / school</span></div><ul class="plan-limits">'+limitsHtml(p.limits)+'</ul><span class="plan-choose">'+(available?'Select package':'Unavailable')+'</span></label>').join('');
  if(!plans.length){status.className='notice warning';status.textContent='No school packages are available. Please check back later.';}
  list.addEventListener('change',e=>{if(e.target.name==='school-package'){selected=plans.find(p=>p.id===e.target.value)||null;updateSelection()}});
  animateIn(list.querySelectorAll('.plan-card'));
 }catch(e){status.className='notice error';status.textContent='Unable to retrieve school packages. Please reload or return later.';}
 updateSelection();
 form.addEventListener('submit',async e=>{
  e.preventDefault();if(submitting||!available||!selected)return;
  if(readSession()&&!confirm('An application already exists in this tab. Start a different school application? This will replace the local continuation reference, not cancel the earlier application.'))return;
  submitting=true;showError(null);submit.textContent='Creating application…';updateSelection();
  try{
   const body=Object.fromEntries(new FormData(form));body.plan=selected.id;
   if(!body.udise_code)delete body.udise_code;if(!body.phone)delete body.phone;
   const result=await api('/api/registrations',{method:'POST',body});
   const registration={registration_id:result?.id,token:result?.payment_token};
   if(typeof registration.registration_id!=='string'||!registration.registration_id||typeof registration.token!=='string'||!registration.token){
    // Do not show a successful payment or offer another charge.
    form.hidden=true;const out=document.getElementById('registration-success');out.hidden=false;
    out.innerHTML='<div class="notice warning">Your application was received but a payment continuation could not be started. Contact the school administrator using application reference '+esc(result?.id||'unavailable')+'. No payment was verified.</div>';return;
   }
   form.reset();form.hidden=true;
   if(remember(registration)){location.assign('/payment.html');return}
   // If browser storage is disabled, keep the continuation in memory on
   // this page instead of leaking the payment token in a URL or reload.
   const target=document.getElementById('registration-success');target.hidden=false;
   await mountPayment(target,registration,true);
  }catch(e){showError(e.message||'Unable to submit school registration.');}
  finally{submitting=false;submit.textContent='Continue to secure payment →';updateSelection();}
 });
}

export async function initPayment(){
 const root=document.getElementById('payment-root');
 const registration=readSession();
 if(!registration){
  root.innerHTML='<section class="card stack"><span class="eyebrow">Application continuation</span><h1>No active payment session</h1><p class="muted">Resume your school application in the browser tab where you submitted it. If that tab was closed or the reference is unavailable, ask the school administrator before making another payment.</p><a href="/register.html" class="btn">Return to school registration</a></section>';return;
 }
 await mountPayment(root,registration,false);
}

async function mountPayment(root,registration,storageUnavailable){
 let data=null,lastUrl=null,config=null,busy=false,pollUntil=0,timer=null;
 root.innerHTML='<section class="payment-hero"><span class="payment-mark"><svg viewBox="0 0 64 64" fill="none" aria-hidden="true"><circle cx="32" cy="32" r="30" stroke="currentColor" stroke-opacity=".23" stroke-width="1.5" stroke-dasharray="3 5"/><path d="M32 12 12 21v11c0 13 9 22 20 27 11-5 20-14 20-27V21L32 12z" fill="currentColor" fill-opacity=".12" stroke="currentColor" stroke-width="2.5"/><path d="m22 33 7 7 14-16" stroke="currentColor" stroke-width="3.8" stroke-linecap="round" stroke-linejoin="round"/></svg></span><span class="eyebrow">ONE onboarding / Payment</span><h1>Secure school checkout</h1><p>Complete your one-time school package payment. ONE never asks for card, UPI PIN or banking credentials.</p></section><div class="payment-grid"><section class="card payment-card stack"><div class="section-head"><div><span class="eyebrow">Application status</span><h2 id="payment-heading">Checking status…</h2></div><span class="badge" id="payment-badge">Checking</span></div><p class="muted" id="payment-description">Retrieving the latest server-verified payment state.</p><div class="payment-summary"><div><span class="small muted">School package</span><strong id="payment-plan">—</strong></div><div><span class="small muted">One-time amount</span><strong class="payment-total" id="payment-amount">—</strong></div></div><div class="payment-reference"><span class="small muted">Application reference</span><strong id="payment-reference"></strong></div><div id="payment-note" class="notice" hidden></div><div id="payment-error" class="error" role="alert" hidden></div><button class="btn primary wide" id="payment-create" type="button" hidden>Create secure payment link →</button><a class="btn primary wide" id="payment-link" target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer" hidden>Open Razorpay checkout ↗</a><button class="btn" id="payment-refresh" type="button">Check payment status</button><div id="payment-finish" class="stack" hidden><a href="/login.html" class="btn primary wide">Return to school sign-in</a><button type="button" class="btn ghost" id="payment-clear">Clear this tab’s continuation</button></div></section><aside class="card payment-side stack"><h2>How it works</h2><ol class="payment-timeline"><li><span>01</span><div><strong>Application created</strong><p>Institution details submitted. Keep your reference.</p></div></li><li><span>02</span><div><strong>Hosted payment</strong><p>Complete payment only on the official Razorpay page.</p></div></li><li><span>03</span><div><strong>Verification</strong><p>ONE checks provider-confirmed payment on its server. Returning from checkout does not prove payment.</p></div></li><li><span>04</span><div><strong>School approval</strong><p>The administrator reviews your application and issues principal access after approval.</p></div></li></ol><div class="notice">School-wide package. Individual student, staff and parent sign-ins do not require separate payments.</div></aside></div>';
 const q=s=>root.querySelector(s),refresh=q('#payment-refresh'),create=q('#payment-create'),link=q('#payment-link'),error=q('#payment-error');
 q('#payment-reference').textContent=registration.registration_id;
 if(storageUnavailable){q('#payment-note').hidden=false;q('#payment-note').textContent='Browser session storage is unavailable. Keep this tab open to check payment status.';}
 function report(message){error.hidden=!message;error.textContent=message||'';}
 function draw(result){
  data=result;const raw=result?.payment_status||'pending', mode=result?.mode||'off';
  const paid=raw==='paid',pending=raw==='pending',stalled=['review','expired','cancelled'].includes(raw);
  q('#payment-plan').textContent=planTitle(result?.plan);
  q('#payment-amount').textContent=inr(result?.amount_paise);
  q('#payment-heading').textContent=paid?'Payment verified':raw==='review'?'Payment requires review':raw==='expired'?'Payment link expired':raw==='cancelled'?'Payment cancelled':'Awaiting verified payment';
  q('#payment-badge').textContent=paid?'Verified':raw==='review'?'Review':raw==='expired'?'Expired':raw==='cancelled'?'Cancelled':'Pending';
  q('#payment-badge').className='badge '+(paid?'success':stalled?'danger':'warning');
  q('#payment-description').textContent=paid?'The server has verified the provider payment. Your application is now eligible for administrator review. School access is issued only after approval.':stalled?'Do not make another payment. Contact the school administrator with the application reference to reconcile this status.':'Your payment has not been verified. Use the hosted checkout, then return here to check the server-confirmed status.';
  const note=q('#payment-note');
  note.hidden=false;
  if(paid){note.className='notice billing-ready';note.textContent=mode==='test'?'Test-mode verification only. No real payment is collected.':'Provider-verified payment. No further payment is needed.';}
  else if(mode==='off'||!config?.available||config.mode!==mode){note.className='notice warning';note.textContent='Checkout is currently unavailable. No payment can be completed while billing is disabled.';}
  else if(mode==='test'){note.className='notice warning';note.textContent='Test payment mode. No real charge will be collected.';}
  else if(stalled){note.className='notice warning';note.textContent='Do not attempt a second payment while this application is being reconciled.';}
  else{note.className='notice';note.textContent='Use only the official hosted page. A verified captured payment is required before a school application can be approved.';}
  if(storageUnavailable)note.textContent+=' Keep this tab open because continuation storage is unavailable.';
  const validated=approvedLink(result?.payment_url);
  lastUrl=validated;
  const canPay=pending&&['live','test'].includes(mode)&&Boolean(config?.available)&&config.mode===mode;
  link.hidden=!canPay||!lastUrl;create.hidden=!canPay||Boolean(lastUrl);
  if(canPay&&lastUrl)link.href=lastUrl;else link.removeAttribute('href');
  q('#payment-finish').hidden=!paid;
  if(paid||stalled){clearInterval(timer);timer=null;}
 }
 function setBusy(value){busy=value;refresh.disabled=value;create.disabled=value;}
 async function fetchStatus({quiet=false}={}){
  if(busy||!root.isConnected)return;
  setBusy(true);if(!quiet)report(null);
  try{if(!quiet||!config){try{config=await api('/api/billing/plans')}catch{config=null}}const result=await paymentRequest('/api/billing/status',registration);draw(result);if(!quiet)report(null);}
  catch(e){if(!quiet)report(e.message||'Could not check payment. Do not make a duplicate payment.');if(!data){q('#payment-heading').textContent='Status unavailable';q('#payment-description').textContent='Unable to retrieve the server-confirmed status. Try again before paying.';}}
  finally{setBusy(false);}
 }
 create.onclick=async()=>{
  if(busy||data?.payment_status!=='pending'||!config?.available||config.mode!==data?.mode)return;setBusy(true);report(null);
  create.textContent='Preparing hosted link…';
  try{
   const result=await paymentRequest('/api/billing/checkout',registration);
   if(result?.payment_url&&!approvedLink(result.payment_url))throw new Error('The payment provider link could not be validated. No payment page was opened.');
   draw(result);
   if(!lastUrl&&result?.payment_status==='pending')report('No payment link was returned. Check payment status before trying again.');
  }catch(e){report(e.message||'Could not prepare checkout. Confirm status before retrying.');}
  finally{setBusy(false);create.textContent='Create secure payment link →';}
 };
 function startPolling(){
  pollUntil=Date.now()+120000;
  if(timer)clearInterval(timer);
  timer=setInterval(()=>{if(!root.isConnected||Date.now()>pollUntil||data?.payment_status==='paid'){clearInterval(timer);timer=null;return;}if(!document.hidden)fetchStatus({quiet:true});},15000);
 }
 link.addEventListener('click',e=>{if(!approvedLink(link.href)||link.hidden){e.preventDefault();return}startPolling()});
 refresh.onclick=()=>fetchStatus();
 const returned=()=>{if(!document.hidden&&root.isConnected&&lastUrl&&data?.payment_status==='pending'){fetchStatus({quiet:true});}};
 window.addEventListener('focus',returned);document.addEventListener('visibilitychange',returned);
 window.addEventListener('pagehide',()=>{window.removeEventListener('focus',returned);document.removeEventListener('visibilitychange',returned);clearInterval(timer);},{once:true});
 q('#payment-clear').onclick=()=>{if(confirm('Clear the continuation from this browser tab? Keep the application reference for your school administrator.')){forget();location.assign('/login.html');}};
 await fetchStatus();
 animateIn(root.querySelectorAll('.payment-hero,.payment-card,.payment-side'));
}
