// Student overview: every value is derived from the current account's scoped API.
async function dashboard(ctx){
 const {root,api,esc,user,school,icon,navigate,formatDate}=ctx;
 const available=new Set(ctx.navItems.map(item=>item.id));
 const date=new Date(), day=new Intl.DateTimeFormat('en-IN',{timeZone:'Asia/Kolkata',weekday:'long'}).format(date);
 const todayParts=Object.fromEntries(new Intl.DateTimeFormat('en-IN',{timeZone:'Asia/Kolkata',year:'numeric',month:'2-digit',day:'2-digit'}).formatToParts(date).map(x=>[x.type,x.value]));
 const today=[todayParts.year,todayParts.month,todayParts.day].join('-');
 const dayLabel=new Intl.DateTimeFormat('en-IN',{timeZone:'Asia/Kolkata',weekday:'long',day:'numeric',month:'long'}).format(date);
 const shortName=(user.name||'student').split(/\s+/)[0];
 const skeleton='<div class="student-loading"><span class="skeleton"></span><span class="skeleton"></span><span class="skeleton"></span></div>';
 const section=(id,title,sub,view,button='View all')=>'<section class="card student-panel stack"><div class="section-head"><div><h2>'+title+'</h2><p class="small muted">'+sub+'</p></div><button class="btn small ghost" type="button" data-go="'+view+'">'+button+' ›</button></div><div data-section="'+id+'" class="stack">'+skeleton+'</div></section>';
 const action=(id,title,description)=>'<button class="quick-action" type="button" data-go="'+id+'"><span class="stat-icon">'+icon(id)+'</span><span><strong>'+title+'</strong><small>'+description+'</small></span><span class="arrow" aria-hidden="true">›</span></button>';
 root.innerHTML='<section class="student-banner"><div class="student-banner-copy"><span class="eyebrow">'+esc(dayLabel)+'</span><h2>Hi, '+esc(shortName)+'.<br>Let’s make today count.</h2><p>'+esc(school?.name||'Your school')+' <span data-class-label></span></p><button class="btn student-primary" type="button" data-go="timetable">'+icon('timetable')+' My timetable</button></div><div class="student-art" aria-hidden="true"><svg viewBox="0 0 270 230" fill="none"><circle cx="147" cy="125" r="100" stroke="#80A3EF" stroke-opacity=".4" stroke-dasharray="4 9"/><circle cx="147" cy="125" r="77" fill="#365AB6"/><g transform="rotate(-10 126 113)"><rect x="64" y="47" width="124" height="152" rx="17" fill="#E7EEFF"/><rect x="74" y="57" width="104" height="132" rx="10" fill="#F7FAFF"/><path d="M89 82h58M89 102h75M89 120h58M89 138h70" stroke="#9CB7F0" stroke-width="6" stroke-linecap="round"/><circle cx="151" cy="162" r="15" fill="#BFEBDD"/><path d="m143 162 6 6 10-13" stroke="#168369" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/></g><g class="float-a"><rect x="166" y="25" width="84" height="50" rx="12" fill="#D2E3FF"/><path d="M180 41h52M180 55h32" stroke="#547BC9" stroke-width="5" stroke-linecap="round"/></g><g class="float-b"><circle cx="58" cy="189" r="25" fill="#BEEEDC"/><path d="M46 191l8 7 15-18" stroke="#188A70" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"/></g><circle cx="238" cy="142" r="5" fill="#A7BFFD"/><circle cx="25" cy="99" r="4" fill="#C0D2FF"/></svg></div></section>'+
 '<div class="student-metrics">'+[['lessons','Today’s lessons','timetable'],['work','Upcoming tasks','assignments'],['results','Published results','results']].map(([key,name,view])=>'<button type="button" class="stat-card" data-go="'+view+'"><span class="stat-icon">'+icon(view)+'</span><strong class="stat-value" data-count="'+key+'">—</strong><span class="stat-label">'+name+'</span></button>').join('')+'</div>'+
 '<div class="student-grid">'+section('lessons','Today’s schedule','School time · IST','timetable')+section('work','Upcoming assignments','Plan your next submission','assignments')+'</div>'+
 '<section class="card student-chat-entry"><span class="student-chat-mark">'+icon('chat')+'</span><div class="stack-sm"><span class="eyebrow">Class community</span><h2>Keep the conversation going.</h2><p class="small muted">Talk with classmates in your assigned, teacher-moderated school room. Keep it respectful and school-related.</p></div><button class="btn primary" type="button" data-go="chat">Open class chat '+icon('chat')+'</button></section>'+
 '<div class="student-grid">'+section('news','School announcements','Updates for your account','announcements')+section('results','Your recent results','Published by your school','results')+'</div>'+
 '<section class="card stack"><div><h2>More for your school day</h2><p class="small muted">All the tools assigned to your student account.</p></div><div class="quick-grid">'+action('exams','Examinations','See available tests')+action('attendance','Attendance','Review your attendance')+action('meetings','Online sessions','Join scheduled lessons')+action('library','Library','Browse your school library')+action('fees','Fees','Review your own fee record')+action('calendar','Calendar','Important school dates')+action('students','My student record','View your own details')+'</div></section>';
 if(!available.has('chat'))root.querySelector('.student-chat-entry')?.remove();
 if(!available.has('results')){root.querySelector('[data-section="results"]')?.closest('section')?.remove();root.querySelector('[data-count="results"]')?.closest('button')?.remove();}
 for(const b of root.querySelectorAll('[data-go]'))if(!available.has(b.dataset.go))b.remove();
 root.addEventListener('click',e=>{const b=e.target.closest('[data-go]');if(b)navigate(b.dataset.go)});
 const load=async path=>{try{const result=await api(path);return Array.isArray(result)?result:null}catch{return null}};
 const [classes,subjects,timetable,assignments,news,results]=await Promise.all(['/api/classes','/api/subjects','/api/timetable','/api/assignments','/api/announcements','/api/results?limit=50'].map(path=>path.startsWith('/api/results')&&!available.has('results')?Promise.resolve(null):load(path)));
 if(!root.isConnected)return;
 const names=new Map((subjects||[]).map(x=>[x.id,x.name]));
 const label=root.querySelector('[data-class-label]');if(classes?.length)label.textContent='· '+classes.map(x=>x.name||x.grade||'Class').join(', ');
 const lessons=timetable?.filter(x=>x.day===day)||null;
 const work=assignments?.filter(x=>String(x.due_date||'')>=today).sort((a,b)=>String(a.due_date).localeCompare(String(b.due_date)))||null;
 const message=(title,detail)=>'<div class="student-empty"><strong>'+title+'</strong><p class="small muted">'+detail+'</p></div>';
 const row=(glyph,title,detail,end)=>'<div class="student-list-row"><span class="student-list-icon">'+icon(glyph)+'</span><span><strong>'+esc(title)+'</strong><small>'+esc(detail)+'</small></span>'+(end?'<span class="student-row-end">'+esc(end)+'</span>':'')+'</div>';
 const display=(key,value,markup,zeroTitle,zeroDetail)=>{
  const section=root.querySelector('[data-section="'+key+'"]'), count=root.querySelector('[data-count="'+key+'"]');
  if(!section)return;
  if(count)count.textContent=value===null?'—':String(value.length)+(key==='results'&&value.length===50?'+':'');
  section.innerHTML=value===null?message('Could not load this section','Open the module to try again.'):value.length?markup:message(zeroTitle,zeroDetail);
 };
 display('lessons',lessons,(lessons||[]).slice(0,5).map(x=>row('timetable',names.get(x.subject_id)||'Scheduled lesson',x.room||'Classroom',String(x.start_time||'').slice(0,5)+'–'+String(x.end_time||'').slice(0,5))).join(''),'No scheduled lessons today','See your weekly timetable for other days.');
 display('work',work,(work||[]).slice(0,4).map(x=>row('assignments',x.title,names.get(x.subject_id)||'Classwork','Due '+formatDate(x.due_date))).join(''),'No upcoming tasks','New assignments from your teacher will appear here.');
 display('news',news,(news||[]).slice(0,3).map(x=>row('announcements',x.title,formatDate(x.published_at||x.created_at),x.pinned?'Pinned':'')).join(''),'You’re all caught up','New school announcements will appear here.');
 display('results',results,(results||[]).slice(0,3).map(x=>row('results',x.exam_title||'Assessment',x.subject_name||formatDate(x.published_at),x.obtained!=null?String(x.obtained)+' / '+String(x.max_marks):x.status||'Published')).join(''),'No published results yet','Results appear only after the school publishes them.');
}
export const views={dashboard};
