/* ONE • examination studio and published report cards. */
const roles = new Set(["principal","class_teacher","subject_teacher"]);
const e = value => String(value ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const date = value => value ? new Date(value).toLocaleString([], {dateStyle:"medium",timeStyle:"short"}) : "—";
const moneyless = value => value === null || value === undefined ? "—" : Number(value).toLocaleString(undefined,{maximumFractionDigits:2});
const labels = {draft:"Draft", scheduled:"Scheduled", open:"Open now",upcoming:"Upcoming",ended:"Window ended",closed:"Grading",published:"Published",missing:"Not recorded",not_attempted:"Not attempted",pending_review:"Review required",graded:"Graded",absent:"Absent"};
const roleStaff = ctx => roles.has(ctx.user.role);
const button = (id,label, extra="") => `<button type="button" class="btn ${extra}" id="${id}">${e(label)}</button>`;
const chip = state => `<span class="badge one-exam-badge">${e(labels[state] || state)}</span>`;
const empty = text => `<div class="card one-exam-empty"><p>${e(text)}</p></div>`;
const request = (ctx,path,method="GET",body) => ctx.api(path,{method,...(body===undefined?{}:{body})});
const reportError = (ctx,err) => ctx.toast(err?.message || "Unable to complete the request.",true);
const on = (root,selector,event,handler) => root.querySelector(selector)?.addEventListener(event,handler);
const confirmAction = message => globalThis.confirm(message);
const showPage = (ctx,title,desc,actions,body) => {
  // Dynamic content is escaped before interpolation. Print rules affect only the explicit report card.
  ctx.root.innerHTML = `<style>
  .one-exam-toolbar{display:flex;align-items:center;justify-content:space-between;gap:.8rem;flex-wrap:wrap;margin-bottom:1rem}
  .one-exam-toolbar h2,.one-exam-toolbar p{margin:.15rem 0}.one-exam-toolbar p{opacity:.72}
  .one-exam-actions{display:flex;flex-wrap:wrap;gap:.4rem;align-items:center}
  .one-exam-empty{text-align:center;padding:2.2rem 1rem}.one-exam-badge{font-size:.78rem;white-space:nowrap;padding:.25rem .55rem;border-radius:20px;background:#e9effa;color:#214671;font-weight:600}
  .one-exam-card-list{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,280px),1fr));gap:1rem}
  .one-exam-card-list .card{min-width:0}.one-exam-card-list h3{margin:.6rem 0;overflow-wrap:anywhere}
  .one-exam-meta{font-size:.83rem;opacity:.75;line-height:1.55}.one-exam-question{border:1px solid #dfe5ed;border-radius:12px;padding:1rem;margin:.75rem 0;min-width:0}
  .one-exam-question textarea{width:100%;min-height:90px;resize:vertical;box-sizing:border-box}
  .one-exam-fields{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,200px),1fr));gap:.75rem}
  .one-exam-fields label,.one-exam-question label{display:flex;flex-direction:column;gap:.35rem;font-size:.85rem;font-weight:600}
  .one-exam-fields input,.one-exam-fields select,.one-exam-fields textarea,.one-exam-question input:not([type=radio]),.one-exam-question select,.one-exam-question textarea{box-sizing:border-box;width:100%;min-height:42px}
  .one-exam-question .one-option{display:flex;flex-direction:row;align-items:center;gap:.7rem;font-weight:400;min-height:44px;padding:.4rem .65rem;border:1px solid #e1e7ee;border-radius:8px;margin:.35rem 0;cursor:pointer;overflow-wrap:anywhere}
  .one-exam-grid{display:grid;grid-template-columns:1fr;gap:.75rem}.one-exam-note{background:#edf4ff;padding:.8rem;border-radius:9px;color:#294b78;font-size:.87rem}
  .one-exam-answer{white-space:pre-wrap;overflow-wrap:anywhere;padding:.6rem;border-radius:7px;background:#f2f5f9;color:#233247}
  .one-exam-timer{font-variant-numeric:tabular-nums;font-weight:700;color:#a34b15}
  .one-print-card{background:white;color:#192536;border:1px solid #ccd6df;border-radius:12px;padding:clamp(14px,3vw,30px);font-family:Roboto,Inter,sans-serif}
  .one-print-card table{width:100%;border-collapse:collapse}.one-print-card th,.one-print-card td{padding:.6rem;text-align:left;border-bottom:1px solid #e1e6ee}
  .one-print-card h2{font-size:1.6rem;margin-bottom:0}.one-print-summary{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:1rem;margin:1rem 0;background:#f3f6fb;border-radius:8px;padding:.8rem}
  .one-print-card .one-print-summary strong{display:block;font-size:1.2rem}
  @media print{body *{visibility:hidden!important}.one-print-card,.one-print-card *{visibility:visible!important}.one-print-card{position:absolute;inset:0;width:100%;box-sizing:border-box;border:0;padding:15mm}.one-print-card .table-wrap{overflow:visible!important}}
  </style><header class="one-exam-toolbar"><div><p>Academic operations</p><h2>${e(title)}</h2><p>${e(desc)}</p></div><div class="one-exam-actions">${actions||""}</div></header>${body}`;
};
const asyncClick = (ctx,el,fn) => {
  if(!el)return;
  el.addEventListener("click",async () => {
    if(el.disabled)return;
    el.disabled=true;
    try { await fn(); } catch(err){reportError(ctx,err);} finally { if(el.isConnected)el.disabled=false; }
  });
};
const action = (ctx,id,fn) => asyncClick(ctx,ctx.root.querySelector("#"+id),fn);

async function exams(ctx){
  const staff=roleStaff(ctx), student=ctx.user.role==="student";
  const all=await request(ctx,"/api/exams");
  showPage(ctx,"Examinations",staff?"Plan assessments, conduct online tests and prepare results.":"View your examination schedule and available tests.",
    staff?button("one-create","＋ Create examination","primary")+(ctx.user.role==="principal"?button("one-grading","Grading scale"):""):"",
    `<div class="one-exam-fields" style="margin-bottom:1rem"><label class="field">Search examinations<input id="one-exam-search" placeholder="Title, subject or class…" type="search"></label>
      <label class="field">Status<select id="one-exam-filter"><option value="">All statuses</option><option value="draft">Drafts</option><option value="scheduled">Scheduled</option><option value="closed">Grading</option><option value="published">Published</option></select></label></div>
    <div id="one-exam-list" class="one-exam-card-list"></div>`);
  const list=ctx.root.querySelector("#one-exam-list");
  const render=()=>{
    const query=ctx.root.querySelector("#one-exam-search").value.trim().toLowerCase(), filter=ctx.root.querySelector("#one-exam-filter").value;
    const selected=all.filter(ex=>(!filter||ex.status===filter)&&(!query||[ex.title,ex.class_name,ex.subject_name].some(v=>String(v||"").toLowerCase().includes(query))));
    list.innerHTML=selected.length?selected.map(ex=>`<article class="card"><div class="one-exam-toolbar">
      <div class="one-exam-meta">${e(ex.mode==="online"?"ONLINE TEST":"OFFLINE EXAM")}</div>${chip(ex.availability)}</div>
      <h3>${e(ex.title)}</h3><div class="one-exam-meta">${e(ex.class_name)} · ${e(ex.subject_name)}<br>${e(ex.max_marks)} marks · ${e(ex.academic_year)}${ex.start_at?"<br>"+e(date(ex.start_at)):""}</div>
      <div class="one-exam-actions" style="margin-top:.8rem">
      <button type="button" class="btn primary" data-exam="${e(ex.id)}">${e(staff?"Open examination":student&&ex.mode==="online"&&ex.availability==="open"?"Take test":"View details")}</button></div></article>`).join(""):empty("No examinations match your filters.");
    list.querySelectorAll("[data-exam]").forEach(el=>asyncClick(ctx,el,()=>detail(ctx,el.dataset.exam)));
  };
  render();on(ctx.root,"#one-exam-search","input",render);on(ctx.root,"#one-exam-filter","change",render);
  action(ctx,"one-create",()=>editForm(ctx));
  action(ctx,"one-grading",()=>gradingForm(ctx));
}

async function gradingForm(ctx){
  const config=await request(ctx,"/api/grading");
  showPage(ctx,"Grading scale","Configure your school's percentage bands. Changes apply to new examinations.",button("one-back","← Examinations"),
    `<form id="one-grade-form" class="card stack"><div class="one-exam-note">Enter highest thresholds first and end with 0%. This is a school-configured scale, not a claim of official board grading.</div>
    <div id="one-bands"></div><div class="one-exam-actions">${button("one-add-band","＋ Add grade")}<button type="submit" class="btn primary">Save grading scale</button></div></form>`);
  const bands=ctx.root.querySelector("#one-bands");
  const add=(item={minimum:0,label:""})=>{
    const div=document.createElement("div");div.className="one-exam-fields one-exam-question";
    div.innerHTML=`<label>Grade label<input class="band-label" value="${e(item.label)}" maxlength="40" required></label>
      <label>Minimum (%)<input class="band-min" type="number" step=".01" min="0" max="100" value="${e(item.minimum)}" required></label>
      <button type="button" class="btn band-remove">Remove</button>`;
    div.querySelector(".band-remove").addEventListener("click",()=>div.remove());bands.append(div);
  };
  config.bands.forEach(add);
  action(ctx,"one-back",()=>exams(ctx));action(ctx,"one-add-band",()=>add());
  on(ctx.root,"#one-grade-form","submit",async ev=>{
    ev.preventDefault();const submit=ev.target.querySelector("[type=submit]");submit.disabled=true;
    try{const values=[...bands.children].map(div=>({label:div.querySelector(".band-label").value.trim(),minimum:Number(div.querySelector(".band-min").value)})).sort((a,b)=>b.minimum-a.minimum);
      await request(ctx,"/api/grading","PUT",{bands:values});ctx.toast("School grading scale updated.");await exams(ctx);
    }catch(err){reportError(ctx,err);}finally{if(submit.isConnected)submit.disabled=false;}
  });
}

function localInput(v){
  if(!v)return "";
  const d=new Date(v);
  return new Date(d.getTime()-d.getTimezoneOffset()*60000).toISOString().slice(0,16);
}
async function editForm(ctx,existing){
  const cls=await request(ctx,"/api/classes");
  if(!cls.length){ctx.toast("Create a class before creating an examination.",true);return;}
  showPage(ctx,existing?"Edit draft":"Create examination","Prepare an offline marks register or an online test with multiple-choice and written questions.",button("one-back","← Examinations"),
  `<form id="one-exam-form" class="card stack"><div class="one-exam-fields">
      <label class="field">Title<input name="title" maxlength="160" required placeholder="Term I · Science" value="${e(existing?.title)}"></label>
      <label class="field">Class<select name="class_id" required><option value="">Select class</option>${cls.map(c=>`<option value="${e(c.id)}"${existing?.class_id===c.id?" selected":""}>${e(c.name||c.grade+" "+c.section)} · ${e(c.academic_year)}</option>`).join("")}</select></label>
      <label class="field">Subject<select name="subject_id" required><option value="">Select class first</option></select></label>
      <label class="field">Mode<select name="mode"><option value="offline"${existing?.mode!=="online"?" selected":""}>Offline • enter marks</option><option value="online"${existing?.mode==="online"?" selected":""}>Online • browser test</option></select></label>
      <label class="field">Maximum marks<input name="max_marks" type="number" min="1" max="1000" step="1" required value="${e(existing?.max_marks||100)}"></label>
      <label class="field">Start (local time)<input name="start_at" type="datetime-local" value="${e(localInput(existing?.start_at))}"></label>
      <label class="field">End (local time)<input name="end_at" type="datetime-local" value="${e(localInput(existing?.end_at))}"></label>
    </div><label class="field">Instructions<textarea name="instructions" rows="3" maxlength="2500" placeholder="Read each question carefully…">${e(existing?.instructions)}</textarea></label>
    <section id="one-question-section" hidden><div class="one-exam-toolbar"><div><h3>Question paper</h3><p>Questions and answer keys remain private until the examination opens. Correct answers are never sent to students.</p></div>${button("one-add-question","＋ Add question")}</div>
      <div id="one-q-list"></div><p id="one-points-total" class="one-exam-note"></p></section>
    <div class="one-exam-actions"><button type="submit" class="btn primary">Save examination draft</button></div></form>`);
  const form=ctx.root.querySelector("#one-exam-form"),qList=ctx.root.querySelector("#one-q-list");
  const classSelect=form.elements.class_id,subSelect=form.elements.subject_id;
  let subjectSeq=0;
  const fetchSubjects=async ()=>{
    const seq=++subjectSeq;
    if(!classSelect.value){subSelect.innerHTML='<option value="">Select class first</option>';return;}
    subSelect.innerHTML='<option value="">Loading subjects…</option>';subSelect.disabled=true;
    try{const subjects=await request(ctx,"/api/subjects?class_id="+encodeURIComponent(classSelect.value));
      if(seq!==subjectSeq)return;
      subSelect.innerHTML='<option value="">Select subject</option>'+subjects.map(s=>`<option value="${e(s.id)}"${s.id===existing?.subject_id?" selected":""}>${e(s.name)}</option>`).join("");
    }catch(err){reportError(ctx,err);if(seq===subjectSeq)subSelect.innerHTML='<option value="">Unable to load subjects</option>';}finally{if(seq===subjectSeq)subSelect.disabled=false;}
  };
  const points=()=>{
    const values=[...qList.querySelectorAll(".q-points")].map(p=>Number(p.value)||0);
    ctx.root.querySelector("#one-points-total").textContent=`Question total: ${values.reduce((a,b)=>a+b,0)} of ${form.elements.max_marks.value||0} marks`;
  };
  const addQuestion=(question={kind:"mcq",text:"",points:1,options:["","","",""],correct_index:0})=>{
    const div=document.createElement("div");div.className="one-exam-question";
    div.innerHTML=`<div class="one-exam-toolbar"><strong>Question</strong><button class="btn q-remove" type="button">Remove</button></div>
    <label>Question text<textarea class="q-text" maxlength="2000" rows="3" required>${e(question.text)}</textarea></label>
    <div class="one-exam-fields"><label>Type<select class="q-kind"><option value="mcq"${question.kind==="mcq"?" selected":""}>Multiple choice</option><option value="written"${question.kind==="written"?" selected":""}>Written</option></select></label>
      <label>Marks<input class="q-points" type="number" min="1" max="100" value="${e(question.points)}" required></label></div><div class="q-options"></div>`;
    const opts=div.querySelector(".q-options"),kind=div.querySelector(".q-kind");
    let savedOptions=question.options?.length?question.options:["","","",""],savedKey=question.correct_index??0;
    const renderOptions=()=>{
      if(kind.value!=="mcq"){opts.hidden=true;opts.innerHTML="";return;}
      opts.hidden=false;opts.innerHTML=`<p class="one-exam-meta">Choose the correct option. Blank option fields are ignored.</p>${Array.from({length:6},(_,i)=>`<div style="display:flex;align-items:center;gap:.55rem;margin:.4rem 0"><input type="radio" name="correct-${qList.children.length}-${Math.random().toString(36).slice(2)}" class="q-correct" aria-label="Correct option ${i+1}" ${i===savedKey?"checked":""}><input class="q-opt" placeholder="Option ${i+1}" maxlength="300" value="${e(savedOptions[i]||"")}"></div>`).join("")}`;
      // Use one unique radio group per question, preserving independent keys across questions.
      const group="correct-"+(globalThis.crypto?.randomUUID?.() || Date.now()+"-"+Math.random().toString(36).slice(2));
      opts.querySelectorAll(".q-correct").forEach((r,i)=>{r.name=group;r.checked=i===savedKey;r.addEventListener("change",()=>{savedKey=i;});});
    };
    kind.addEventListener("change",()=>{
      if(opts.querySelector(".q-opt")){savedOptions=[...opts.querySelectorAll(".q-opt")].map(v=>v.value);savedKey=[...opts.querySelectorAll(".q-correct")].findIndex(v=>v.checked);}
      renderOptions();
    });
    div.querySelector(".q-remove").addEventListener("click",()=>{div.remove();points();});
    div.querySelector(".q-points").addEventListener("input",points);
    qList.append(div);renderOptions();points();
  };
  const toggle=()=>{
    const online=form.elements.mode.value==="online";
    ctx.root.querySelector("#one-question-section").hidden=!online;
    form.elements.start_at.required=online;form.elements.end_at.required=online;
    for(const field of qList.querySelectorAll("input,textarea,select,button"))field.disabled=!online;
  };
  (existing?.questions||[]).forEach(addQuestion);toggle();
  form.elements.mode.addEventListener("change",toggle);form.elements.max_marks.addEventListener("input",points);
  classSelect.addEventListener("change",fetchSubjects);if(classSelect.value)await fetchSubjects();
  action(ctx,"one-add-question",()=>{addQuestion();toggle();});
  action(ctx,"one-back",()=>existing?detail(ctx,existing.id):exams(ctx));
  form.addEventListener("submit",async ev=>{
    ev.preventDefault();const submit=form.querySelector("[type=submit]");submit.disabled=true;
    try{const questions=[];
      if(form.elements.mode.value==="online")for(const div of qList.children){
        const kind=div.querySelector(".q-kind").value;
        let options=[],correct_index=null;
        if(kind==="mcq"){
          const raw=[...div.querySelectorAll(".q-opt")].map(v=>v.value.trim()), rawKey=[...div.querySelectorAll(".q-correct")].findIndex(v=>v.checked);
          if(rawKey<0||!raw[rawKey])throw new Error("Select a non-empty correct option for each multiple-choice question.");
          correct_index=raw.slice(0,rawKey+1).filter(Boolean).length-1;options=raw.filter(Boolean);
        }
        questions.push({kind,text:div.querySelector(".q-text").value.trim(),points:Number(div.querySelector(".q-points").value),options,correct_index});
      }
      const dt=name=>form.elements[name].value?new Date(form.elements[name].value).toISOString():null;
      const body={title:form.elements.title.value.trim(),class_id:classSelect.value,subject_id:subSelect.value,mode:form.elements.mode.value,
        max_marks:Number(form.elements.max_marks.value),start_at:dt("start_at"),end_at:dt("end_at"),instructions:form.elements.instructions.value,questions};
      const saved=await request(ctx,existing?"/api/exams/"+encodeURIComponent(existing.id):"/api/exams",existing?"PUT":"POST",body);
      ctx.toast("Examination draft saved.");await detail(ctx,saved.id);
    }catch(err){reportError(ctx,err);}finally{if(submit.isConnected)submit.disabled=false;}
  });
}

async function detail(ctx,id){
  const base="/api/exams/"+encodeURIComponent(id),ex=await request(ctx,base),staff=roleStaff(ctx),student=ctx.user.role==="student";
  const actions=button("one-back","← Examinations");
  let controls="";
  if(staff){
    if(ex.status==="draft") controls=button("one-edit","Edit draft")+button("one-schedule","Schedule examination","primary")+button("one-archive","Archive draft");
    if(ex.status==="scheduled") controls=button("one-close","Close examination","primary")+button("one-marks","Marks register");
    if(ex.status==="closed") controls=button("one-marks","Enter / review marks","primary")+button("one-preview","Preview results");
    if(ex.status==="published") controls=button("one-result-preview","View published results","primary");
  }else if(student&&ex.mode==="online"&&ex.availability==="open") controls=button("one-attempt","Start or resume test","primary");
  else if(ex.status==="published") controls=button("one-view-results","View published results","primary");
  showPage(ctx,ex.title,`${ex.class_name} · ${ex.subject_name} · ${ex.academic_year||""}`,actions,
    `<section class="card stack"><div class="one-exam-toolbar"><div><h3>${e(ex.mode==="online"?"Online test":"Offline examination")}</h3><p>${e(ex.max_marks)} maximum marks ${ex.question_count?" · "+e(ex.question_count)+" questions":""}</p></div>${chip(ex.availability)}</div>
      <div class="one-exam-meta">Starts: ${e(date(ex.start_at))}<br>Ends: ${e(date(ex.end_at))}${staff?"<br>Enrolled roster: "+e(ex.roster_count):""}</div>
      ${ex.instructions?`<div class="one-exam-answer">${e(ex.instructions)}</div>`:""}
      <div class="one-exam-actions">${controls}</div>
      ${staff&&ex.status==="draft"?'<p class="one-exam-note">Scheduling freezes the class roster and locks the question paper.</p>':""}</section>
      ${staff&&ex.questions?.length?`<section class="card"><h3>Question paper</h3>${ex.questions.map((q,i)=>`<div class="one-exam-question"><strong>${i+1}. ${e(q.text)}</strong><p class="one-exam-meta">${e(q.points)} marks · ${e(q.kind)}</p>${q.options.map((opt,index)=>`<p>${index===q.correct_index?"✓ ":""}${e(opt)}</p>`).join("")}</div>`).join("")}</section>`:""}`);
  action(ctx,"one-back",()=>exams(ctx));action(ctx,"one-edit",()=>editForm(ctx,ex));
  action(ctx,"one-schedule",async()=>{if(!confirmAction("Schedule this examination and freeze its class roster?"))return;await request(ctx,base+"/schedule","POST");ctx.toast("Examination scheduled.");await detail(ctx,id);});
  action(ctx,"one-close",async()=>{if(!confirmAction("Close this examination? Students will no longer be able to submit answers."))return;await request(ctx,base+"/close","POST");ctx.toast("Examination closed for grading.");await detail(ctx,id);});
  action(ctx,"one-archive",async()=>{if(!confirmAction("Archive this draft?"))return;await request(ctx,base,"DELETE");ctx.toast("Draft archived.");await exams(ctx);});
  action(ctx,"one-marks",()=>marks(ctx,id));action(ctx,"one-preview",()=>preview(ctx,id));action(ctx,"one-result-preview",()=>preview(ctx,id));
  action(ctx,"one-attempt",()=>attempt(ctx,id));action(ctx,"one-view-results",()=>results(ctx,id));
}

async function attempt(ctx,id){
  const base="/api/exams/"+encodeURIComponent(id);
  const ex=await request(ctx,base);
  let a=await request(ctx,base+"/attempt","POST");
  if(a.status==="submitted"){
    showPage(ctx,"Submission recorded","Your answers are securely stored. Your results become visible after the principal publishes them.",button("one-back","← Examinations"),empty("This attempt cannot be taken again."));
    action(ctx,"one-back",()=>detail(ctx,id));return;
  }
  const questions=a.questions;
  showPage(ctx,ex.title,"One attempt per student · Save your progress before submitting.",button("one-back","← Exit test"),
    `<form id="one-attempt-form" class="card stack"><div class="one-exam-toolbar">
      <div class="one-exam-meta">${e(ex.max_marks)} marks · ${e(questions.length)} questions</div><span id="one-time" class="one-exam-timer" aria-live="polite"></span></div>
      ${ex.instructions?`<div class="one-exam-note">${e(ex.instructions)}</div>`:""}
      ${questions.map((q,i)=>`<section class="one-exam-question"><div class="one-exam-toolbar"><strong>Question ${i+1}</strong><span class="one-exam-meta">${e(q.points)} marks</span></div>
      <p style="white-space:pre-wrap;overflow-wrap:anywhere">${e(q.text)}</p>
      ${q.kind==="mcq"?q.options.map((o,j)=>`<label class="one-option"><input type="radio" name="answer-${e(q.id)}" value="${j}"${a.answers[q.id]===String(j)?" checked":""}><span>${e(o)}</span></label>`).join(""):`<label>Your answer<textarea name="answer-${e(q.id)}" maxlength="4000" rows="6" placeholder="Write your response…">${e(a.answers[q.id]||"")}</textarea></label>`}</section>`).join("")}
      <p class="one-exam-meta" id="one-save-status">Draft saved.</p>
      <div class="one-exam-actions">${button("one-draft","Save draft")}<button type="submit" class="btn primary">Submit final answers</button></div></form>`);
  const form=ctx.root.querySelector("#one-attempt-form"), status=form.querySelector("#one-save-status");
  let pending=null, changed=false, done=false, expired=false, submitting=false;
  const collect=()=>{
    const out={};
    for(const q of questions){
      const name="answer-"+q.id;
      if(q.kind==="mcq"){const value=[...form.elements].find(el=>el.name===name&&el.checked)?.value;if(value!==undefined)out[q.id]=value;}
      else out[q.id]=form.elements.namedItem(name).value;
    }
    return out;
  };
  const save=async()=>{
    if(done||expired||submitting||!form.isConnected)return;
    if(pending)return pending;
    const captured=collect();
    pending=(async()=>{
      try{const updated=await request(ctx,base+"/attempt","PATCH",{answers:captured,expected_version:a.version});a=updated;
        changed=JSON.stringify(captured)!==JSON.stringify(collect());if(form.isConnected)status.textContent="Draft saved · "+new Date().toLocaleTimeString();
      }catch(err){if(form.isConnected){status.textContent="Draft not saved. Your answers remain on this screen.";reportError(ctx,err);}throw err;}
      finally{pending=null;}
    })();return pending;
  };
  const finish=()=>{done=true;clearInterval(ticker);clearInterval(autosave);};
  const ticker=setInterval(()=>{
    if(!form.isConnected){finish();return;}
    const remaining=Math.max(0,new Date(a.end_at).getTime()-Date.now());
    const sec=Math.floor(remaining/1000);
    form.querySelector("#one-time").textContent=remaining?"Time left "+String(Math.floor(sec/60)).padStart(2,"0")+":"+String(sec%60).padStart(2,"0"):"Time ended";
    if(!remaining&&!expired){expired=true;form.querySelectorAll("input,textarea,button").forEach(el=>el.disabled=true);status.textContent="The examination window has ended. Unsubmitted drafts are not graded.";}
  },500);
  const autosave=setInterval(()=>{if(!form.isConnected){finish();return;}if(changed&&!pending&&!expired&&!submitting)save().catch(()=>{});},10000);
  form.addEventListener("input",()=>{changed=true;status.textContent="Unsaved changes…";});
  asyncClick(ctx,form.querySelector("#one-draft"),save);
  action(ctx,"one-back",async()=>{if(submitting)return;if(changed&&!expired){if(!confirmAction("Save your draft before exiting this test?"))return;await save();if(changed&&!expired)await save();}finish();await detail(ctx,id);});
  form.addEventListener("submit",async ev=>{
    ev.preventDefault();if(done||expired||submitting)return;
    if(!confirmAction("Submit your final answers? This attempt cannot be changed afterwards."))return;
    submitting=true;
    const captured=collect();
    form.querySelectorAll("input,textarea,button").forEach(el=>el.disabled=true);
    try{
      if(pending)await pending;
      const payload={answers:captured,expected_version:a.version};
      const deadline=new Date(a.end_at).getTime();
      // Retry only the exam-lock contention response, never stale-version or invalid answers.
      // Exponential bounded jitter helps a whole class submitting near the same time.
      const delays=[150,300,600,1200,1600];
      for(let i=0;;i++){
        if(!form.isConnected)throw new Error("Submission cancelled. Reopen the test to check its status.");
        if(Date.now()>=deadline)throw new Error("The examination window has ended.");
        try{await request(ctx,base+"/attempt/submit","POST",payload);break;}
        catch(err){
          if(err?.status!==409||!String(err.message).includes("Another examination operation")||i>=delays.length)throw err;
          const delay=delays[i]+Math.floor(Math.random()*200);
          if(Date.now()+delay>=deadline)throw err;
          status.textContent="Many learners are submitting. Retrying securely…";
          await new Promise(resolve=>setTimeout(resolve,delay));
        }
      }
      finish();ctx.toast("Examination submitted successfully.");await detail(ctx,id);
    }catch(err){reportError(ctx,err);status.textContent="Submission not confirmed. Reopen the test to confirm its status, or try again before the window closes.";}
    finally{
      submitting=false;
      if(form.isConnected&&!expired&&!done)form.querySelectorAll("input,textarea,button").forEach(el=>el.disabled=false);
    }
  });
}

async function marks(ctx,id){
  const base="/api/exams/"+encodeURIComponent(id),ex=await request(ctx,base),rows=await request(ctx,base+"/marks");
  const editable=ex.status==="closed";
  showPage(ctx,"Marks register",`${ex.title} · ${e(ex.max_marks)} maximum marks`,button("one-back","← Examination")+(editable?button("one-preview","Preview results","primary"):""),
    `${!editable?'<div class="one-exam-note">Mark editing is available only after the examination closes. This register is read-only.</div>':""}
    <div class="one-exam-fields" style="margin:1rem 0"><label>Find student<input id="one-mark-search" type="search" placeholder="Name, roll or admission no."></label></div>
    <div id="one-mark-list" class="one-exam-grid"></div>`);
  const list=ctx.root.querySelector("#one-mark-list");
  const draw=()=>{
    const query=ctx.root.querySelector("#one-mark-search").value.trim().toLowerCase();
    list.innerHTML=rows.filter(r=>[r.name,r.roll_no,r.admission_no].some(v=>String(v||"").toLowerCase().includes(query))).map(row=>`<article class="card" data-row="${e(row.student_id)}"><div class="one-exam-toolbar"><div><h3>${e(row.name)}</h3><p class="one-exam-meta">Roll ${e(row.roll_no||"—")} · Admission ${e(row.admission_no||"—")}</p></div>${chip(row.status)}</div>
      ${ex.mode==="offline"&&editable?`<form class="one-offline-form one-exam-fields"><label>Marks obtained<input name="obtained" type="number" step=".01" min="0" max="${e(ex.max_marks)}" value="${e(row.obtained)}" ${row.status==="absent"?"disabled":"required"}></label>
        <label style="display:flex;align-items:center;flex-direction:row"><input name="absent" type="checkbox" style="width:auto;min-height:0" ${row.status==="absent"?"checked":""}> Absent</label>
        <label>Remarks (optional)<input name="remarks" maxlength="240" value="${e(row.remarks)}"></label>
        <button class="btn primary" type="submit">Save marks</button></form>`:
        `<p>${moneyless(row.obtained)} / ${e(ex.max_marks)} ${row.remarks?" · "+e(row.remarks):""}</p>${ex.mode==="online"&&editable&&["pending_review","graded"].includes(row.status)?'<button type="button" class="btn primary one-review">Review answers</button>':""}`}
      </article>`).join("")||empty("No students found.");
    list.querySelectorAll("[data-row]").forEach(card=>{
      const row=rows.find(r=>r.student_id===card.dataset.row),form=card.querySelector("form");
      if(form){
        form.elements.absent.addEventListener("change",()=>{form.elements.obtained.disabled=form.elements.absent.checked;form.elements.obtained.required=!form.elements.absent.checked;});
        form.addEventListener("submit",async ev=>{ev.preventDefault();const btn=form.querySelector("[type=submit]");btn.disabled=true;
          try{const absent=form.elements.absent.checked;
            const saved=await request(ctx,base+"/marks","POST",{student_id:row.student_id,obtained:absent?null:Number(form.elements.obtained.value),absent,remarks:form.elements.remarks.value,expected_version:row.version});
            Object.assign(row,saved,{status:absent?"absent":"graded"});ctx.toast("Marks saved.");draw();
          }catch(err){reportError(ctx,err);}finally{if(btn.isConnected)btn.disabled=false;}
        });
      }
      asyncClick(ctx,card.querySelector(".one-review"),()=>review(ctx,ex,row));
    });
  };draw();on(ctx.root,"#one-mark-search","input",draw);action(ctx,"one-back",()=>detail(ctx,id));action(ctx,"one-preview",()=>preview(ctx,id));
}

async function review(ctx,ex,row){
  const base="/api/exams/"+encodeURIComponent(ex.id);
  showPage(ctx,"Review answer script",`${row.name} · ${ex.title}`,button("one-back","← Marks register"),
    `<form id="one-review-form" class="card stack">${ex.questions.map((q,i)=>{
      const answer=row.answers?.[q.id],shown=q.kind==="mcq"?(answer!==undefined&&answer!==""?q.options[Number(answer)]:"Not answered"):(answer||"Not answered");
      return `<div class="one-exam-question"><div class="one-exam-toolbar"><strong>Question ${i+1}</strong><span class="one-exam-meta">${e(q.points)} marks</span></div><p>${e(q.text)}</p>
      <div class="one-exam-answer">${e(shown)}</div>
      ${q.kind==="mcq"?`<p class="one-exam-meta">Correct choice: ${e(q.options[q.correct_index])} · Auto score: ${e(row.question_scores[q.id]??0)} / ${e(q.points)}</p>`:
        `<label>Written-question marks<input name="grade-${e(q.id)}" type="number" min="0" max="${e(q.points)}" step=".01" value="${e(row.question_scores[q.id])}" required></label>`}</div>`;
    }).join("")}<label class="field">Remarks<input name="remarks" maxlength="240" value="${e(row.remarks)}"></label>
    <button type="submit" class="btn primary">Save reviewed marks</button></form>`);
  const form=ctx.root.querySelector("#one-review-form");
  form.addEventListener("submit",async ev=>{ev.preventDefault();let btn=form.querySelector("[type=submit]");btn.disabled=true;
    try{const scores={};for(const q of ex.questions){if(q.kind==="written")scores[q.id]=Number(form.elements.namedItem("grade-"+q.id).value);}
      await request(ctx,base+"/marks/"+encodeURIComponent(row.student_id),"PATCH",{scores,remarks:form.elements.remarks.value,expected_version:row.version});ctx.toast("Written answers graded.");await marks(ctx,ex.id);
    }catch(err){reportError(ctx,err);}finally{if(btn.isConnected)btn.disabled=false;}
  });
  action(ctx,"one-back",()=>marks(ctx,ex.id));
}

function resultsTable(rows){
  return `<div class="table-wrap"><table class="table"><thead><tr><th>Student</th><th>Marks</th><th>%</th><th>Grade</th><th>Status</th></tr></thead><tbody>${rows.map(r=>`<tr><td><strong>${e(r.name)}</strong><br><small>Roll ${e(r.roll_no||"—")}</small></td><td>${moneyless(r.obtained)} / ${e(r.max_marks)}</td><td>${moneyless(r.percentage)}</td><td>${e(r.grade||"—")}</td><td>${chip(r.status)}</td></tr>`).join("")}</tbody></table></div>`;
}
async function preview(ctx,id){
  const base="/api/exams/"+encodeURIComponent(id),data=await request(ctx,base+"/preview"),ex=data.exam;
  showPage(ctx,ex.status==="published"?"Published examination":"Result publication preview",`${ex.title} · ${ex.class_name}`,button("one-back","← Examination"),
    `<section class="card stack"><div class="one-exam-toolbar"><div><h3>${e(data.results.length)} student records</h3><p>${data.ready?ex.status==="published"?"Published snapshot is locked.":"All grades are complete. Ready for approval.":e(data.unresolved)+" records require marks or an absence status."}</p></div>
      ${ex.status!=="published"&&ctx.user.role==="principal"?`<button id="one-publish" class="btn primary" type="button" ${data.ready?"":"disabled"}>Publish results</button>`:""}</div>
      ${resultsTable(data.results)}</section>`);
  action(ctx,"one-back",()=>detail(ctx,id));
  action(ctx,"one-publish",async()=>{if(!confirmAction("Permanently publish these results? Students and linked parents can see their own marks, and the snapshot can no longer be edited."))return;await request(ctx,base+"/publish","POST");ctx.toast("Results published.");await preview(ctx,id);});
}

async function results(ctx,examId){
  const rows=await request(ctx,"/api/results?limit=2000"+(examId?"&exam_id="+encodeURIComponent(examId):""));
  const students=[...new Map(rows.map(r=>[r.student_id,{id:r.student_id,name:r.name,admission_no:r.admission_no,roll_no:r.roll_no}])).values()];
  const schoolName=ctx.school?.name||ctx.user.school_name||ctx.user.school?.name||"School examination record";
  showPage(ctx,"Published results","Review and print official school-record snapshots. Only published results are shown.",button("one-exams","Examinations"),
    rows.length?`<div class="card stack"><div class="one-exam-fields"><label class="field">Student<select id="one-report-student">${students.map(st=>`<option value="${e(st.id)}">${e(st.name)} · ${e(st.admission_no||st.roll_no||"")}</option>`).join("")}</select></label>
      <label class="field">Academic year<select id="one-report-year"><option value="">All years</option>${[...new Set(rows.map(r=>r.academic_year).filter(Boolean))].map(y=>`<option value="${e(y)}">${e(y)}</option>`).join("")}</select></label></div>
      <div class="one-exam-actions">${button("one-print","Print / save report card","primary")}</div></div><div id="one-report"></div>`:empty("No published results are available for this account."));
  action(ctx,"one-exams",()=>exams(ctx));if(!rows.length)return;
  const render=()=>{
    const id=ctx.root.querySelector("#one-report-student").value,year=ctx.root.querySelector("#one-report-year").value;
    const selected=rows.filter(r=>r.student_id===id&&(!year||r.academic_year===year)),st=students.find(v=>v.id===id);
    const graded=selected.filter(r=>r.status==="graded"),obtained=graded.reduce((a,r)=>a+r.obtained,0),max=graded.reduce((a,r)=>a+r.max_marks,0);
    ctx.root.querySelector("#one-report").innerHTML=`<article class="one-print-card"><div style="text-transform:uppercase;letter-spacing:.1em;color:#52718f;font-size:.8rem">ONE · Academic report</div><h2>${e(schoolName)}</h2>
      <p>School-generated result report${year?" · "+e(year):""}</p><hr><h3>${e(st.name)}</h3>
      <p>Admission: ${e(st.admission_no||"—")} · Roll: ${e(st.roll_no||"—")}</p>
      <div class="one-print-summary"><div><small>Graded assessments</small><strong>${graded.length}</strong></div><div><small>Recorded marks</small><strong>${moneyless(obtained)} / ${moneyless(max)}</strong></div><div><small>Weighted percentage</small><strong>${max?moneyless(obtained*100/max)+"%":"—"}</strong></div></div>
      <div class="table-wrap"><table><thead><tr><th>Exam / Subject</th><th>Marks</th><th>Grade</th><th>Status</th></tr></thead><tbody>${selected.map(r=>`<tr><td><strong>${e(r.exam_title)}</strong><br><small>${e(r.subject_name)} · ${e(r.class_name)}<br>${e(date(r.published_at))}</small></td><td>${moneyless(r.obtained)} / ${e(r.max_marks)} <small>${r.percentage===null?"":" · "+moneyless(r.percentage)+"%"}</small></td><td>${e(r.grade||"—")}</td><td>${e(labels[r.status]||r.status)}${r.remarks?"<br><small>"+e(r.remarks)+"</small>":""}</td></tr>`).join("")}</tbody></table></div>
      ${selected.length?"":"<p>No results for this year.</p>"}<p style="font-size:.78rem;margin-top:1.2rem;color:#566578">Generated from immutable published result records. Percentage summary excludes absent assessments. School-configured grade labels are not an official board certification.</p></article>`;
  };
  render();on(ctx.root,"#one-report-student","change",render);on(ctx.root,"#one-report-year","change",render);action(ctx,"one-print",()=>window.print());
}

export const views={exams,results};
