export const esc = value => String(value ?? '').replace(/[&<>"']/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
export const formatDate = value => {if(!value)return '—';const date=new Date(value);return Number.isNaN(date.valueOf())?String(value):new Intl.DateTimeFormat('en-IN',{day:'numeric',month:'short',year:'numeric'}).format(date)};
export async function api(path,options={}){
 if(typeof path!=='string'||!path.startsWith('/api/')||path.startsWith('//')) throw new Error('Invalid API URL');
 const method=(options.method||'GET').toUpperCase(), headers=new Headers(options.headers||{});
 headers.set('Accept','application/json');
 if(!['GET','HEAD'].includes(method)) headers.set('X-One-Action','1');
 let body=options.body;
 if(body!==undefined&&body!==null&&typeof body!=='string'&&!(body instanceof FormData)&&!(body instanceof Blob)){headers.set('Content-Type','application/json');body=JSON.stringify(body)}
 const response=await fetch(path,{...options,method,headers,body,credentials:'same-origin',cache:'no-store',redirect:'error'});
 const type=response.headers.get('content-type')||'';
 let data=null;
 if(response.status!==204) data=type.includes('json')?await response.json():await response.text();
 if(!response.ok){let detail=data?.detail??data?.message??'Request failed. Please try again.';if(Array.isArray(detail))detail=detail.map(x=>x.msg||'Invalid field').join('. ');if(typeof detail!=='string')detail='Request failed. Please try again.';const e=new Error(detail);e.status=response.status;throw e;}
 return data;
}
export function animateIn(elements, options={}){
 if(!window.gsap || matchMedia('(prefers-reduced-motion: reduce)').matches)return;
 const list=Array.from(elements).slice(0,12);
 if(list.length)window.gsap.fromTo(list,{opacity:0,y:10},{opacity:1,y:0,duration:.35,stagger:.045,ease:'power2.out',clearProps:'opacity,transform',...options});
}
function reportError(error){const box=document.getElementById('auth-error');if(box){box.hidden=false;box.textContent=error.message||'Unable to complete this request.';box.scrollIntoView({block:'nearest'});}}
const page=document.body?.dataset.publicPage;
if(page){
 window.addEventListener('load',()=>animateIn(document.querySelectorAll('.hero-copy > *, .hero-visual, .auth-panel, .auth-aside, .feature-card')),{once:true});
 const login=document.getElementById('login-form'), registration=document.getElementById('register-form'), toggle=document.getElementById('toggle-password');
 toggle?.addEventListener('click',()=>{const field=document.querySelector('#password');const show=field.type==='password';field.type=show?'text':'password';toggle.textContent=show?'Hide':'Show';toggle.setAttribute('aria-pressed',String(show));});
 async function submit(form,handler){
  const button=form.querySelector('[type=submit]');const old=button.textContent;
  button.disabled=true;button.textContent='Please wait…';document.getElementById('auth-error').hidden=true;
  try{await handler(Object.fromEntries(new FormData(form)))}catch(e){reportError(e)}finally{button.disabled=false;button.textContent=old;}
 }
 login?.addEventListener('submit',event=>{event.preventDefault();submit(login,async body=>{
  const user=await api('/api/auth/login',{method:'POST',body});
  login.reset();location.replace('/portal.html?role='+encodeURIComponent(user.role)+'#'+(user.must_change_password?'password':'dashboard'));
 });});
 registration?.addEventListener('submit',event=>{event.preventDefault();submit(registration,async body=>{
  if(!body.udise_code)delete body.udise_code;if(!body.phone)delete body.phone;
  const result=await api('/api/registrations',{method:'POST',body});
  const success=document.getElementById('registration-success');
  success.className='auth-success';success.hidden=false;
  success.innerHTML='<h2>Registration received</h2><p>Your application is pending administrator review. Your principal will receive access from the administrator after verification.</p><div class="credential-box"><span class="small">Application reference</span><code>'+esc(result.id)+'</code></div><a href="/login.html" class="btn">Return to sign in</a>';
  registration.reset();registration.hidden=true;
 });});
}
