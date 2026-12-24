/**
 * School communications workspace: role-aware notices, scheduling, RSVP and
 * calendar. Links open an external provider; ONE does not capture video.
 * All server data in HTML is escaped and mutation authorization is server-side.
 */
const e = value => String(value ?? "").replace(/[&<>"']/g, c => ({
  "&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"
})[c]);
const teachers = new Set(["principal","class_teacher","subject_teacher"]);
const roleLabels = {
  principal:"Principal",class_teacher:"Class teachers",subject_teacher:"Subject teachers",
  librarian:"Library department",fees_officer:"Fees department",student:"Students",parent:"Parents"
};
const kinds = {announcement:"Announcement",news:"School news",reminder:"Reminder"};
const meetingTypes = {online_class:"Online class",parent_appointment:"Private parent appointment"};
const titleCase = s => String(s || "").replaceAll("_"," ").replace(/^./, c=>c.toUpperCase());
const own = (ctx, ...roles) => roles.includes(ctx.user.role);
const title = (heading, subtitle, action = "") => `<section class="page-heading"><div class="stack-sm"><p class="eyebrow">Community</p><h1>${e(heading)}</h1><p class="muted">${e(subtitle)}</p></div>${action}</section>`;
const field = (label, content, cls="") => `<label class="field ${cls}"><span>${e(label)}</span>${content}</label>`;
const opt = (v,label,selected) => `<option value="${e(v)}"${selected?" selected":""}>${e(label)}</option>`;
const card = (heading, body, description = "") => `<section class="card stack"><div><h2>${e(heading)}</h2>${description?`<p class="muted">${e(description)}</p>`:""}</div>${body}</section>`;
const empty = text => `<div class="empty-state"><h3>Nothing to display</h3><p>${e(text)}</p></div>`;
const lines = str => e(str).replace(/\r?\n/g,"<br>");
const badge = (status,label) => `<span class="badge ${status==="published"||status==="scheduled"?"success":status==="cancelled"||status==="archived"?"danger":status==="draft"?"warning":"blue"}">${e(label||titleCase(status))}</span>`;
const todayIST = () => isoDay(new Date());
const dateParts = stamp => {
  const d = new Date(stamp);
  if (Number.isNaN(d.valueOf())) return {};
  return Object.fromEntries(new Intl.DateTimeFormat("en-IN",{
    timeZone:"Asia/Kolkata",year:"numeric",month:"2-digit",day:"2-digit",hour:"2-digit",
    minute:"2-digit",hourCycle:"h23"
  }).formatToParts(d).filter(p=>p.type!=="literal").map(p=>[p.type,p.value]));
};
const isoDay = stamp => {
  const p=dateParts(stamp); return p.year?`${p.year}-${p.month}-${p.day}`:"";
};
const hhmm = stamp => {const p=dateParts(stamp);return p.hour?`${p.hour}:${p.minute}`:"";};
const dayLabel = value => {
  const d = new Date(String(value).length===10 ? value+"T12:00:00+05:30" : value);
  return Number.isNaN(d.valueOf()) ? String(value||"—") : d.toLocaleDateString("en-IN",{timeZone:"Asia/Kolkata",weekday:"short",day:"numeric",month:"short",year:"numeric"});
};
const timeLabel = value => {
  const d=new Date(value);
  return Number.isNaN(d.valueOf())?"—":d.toLocaleTimeString("en-IN",{timeZone:"Asia/Kolkata",hour:"numeric",minute:"2-digit"});
};
const classOptions = (rows, selected) => opt("","Choose class",!selected)+rows.map(r=>opt(r.id,`${r.name} · ${r.academic_year||""}`,selected===r.id)).join("");
const byId = rows=>new Map(rows.map(x=>[x.id,x]));
const formData = form=>Object.fromEntries(new FormData(form).entries());
const mutation = (ctx,path,method,body)=>ctx.api("/api"+path,{method,body});
const errText = err=>err?.message||"Unable to complete this action. Please try again.";
function bindForm(ctx, form, handle) {
  if(!form) return;
  form.addEventListener("submit",async ev=>{
    ev.preventDefault();
    const submit=form.querySelector('[type="submit"]');
    if(submit) submit.disabled=true;
    try{await handle(formData(form));}
    catch(err){ctx.toast(errText(err),true);}
    finally{if(submit)submit.disabled=false;}
  });
}
function bindAction(ctx,button,handle){
  button?.addEventListener("click",async()=>{
    button.disabled=true;
    try{await handle();}catch(err){ctx.toast(errText(err),true);}
    finally{button.disabled=false;}
  });
}
function dialog(ctx,heading,markup){
  const dlg=document.createElement("dialog");
  dlg.className="stack";
  dlg.innerHTML=`<div class="modal-header"><h2>${e(heading)}</h2><button class="btn ghost" type="button" data-close aria-label="Close dialog">Close</button></div>${markup}`;
  ctx.root.appendChild(dlg);
  dlg.querySelector("[data-close]").addEventListener("click",()=>dlg.close());
  dlg.addEventListener("close",()=>dlg.remove(),{once:true});
  dlg.showModal();
  return dlg;
}
function safeLink(value){
  try{
    const u=new URL(value);
    if(u.protocol!=="https:"||u.username||u.password||(u.port&&u.port!=="443")||!u.hostname.includes("."))return null;
    return u;
  }catch{return null;}
}
const choice = (sel,value,label)=>opt(value,label,sel===value);
function announcementForm(ctx, classes, doc){
  const principal=own(ctx,"principal");
  let audience=doc?.audience||(principal?"school":"class");
  return `<form id="announcement-form" class="stack">
    ${field("Title",`<input name="title" maxlength="140" required placeholder="e.g. Annual day arrangements" value="${e(doc?.title)}">`)}
    <div class="form-grid">${field("Post type",`<select name="kind">${Object.entries(kinds).map(([k,v])=>choice(doc?.kind||"announcement",k,v)).join("")}</select>`)}
      ${field("Audience",`<select name="audience">${principal?choice(audience,"school","Whole school"):""}${choice(audience,"class","Specific class")}${principal?choice(audience,"role","Specific role"):""}</select>`)}</div>
    <div id="audience-class" ${audience!=="class"?"hidden":""}>${field("Class",`<select name="class_id">${classOptions(classes,doc?.class_id)}</select>`)}</div>
    <div id="audience-role" ${audience!=="role"?"hidden":""}>${field("School role",`<select name="audience_role">${opt("","Choose role",!doc?.audience_role)}${Object.entries(roleLabels).map(([k,v])=>choice(doc?.audience_role,k,v)).join("")}</select>`)}</div>
    ${field("Message",`<textarea name="content" required maxlength="4000" rows="6" placeholder="Provide the key information, dates and action required. Never include private student details in a notice.">${e(doc?.content)}</textarea>`)}
    ${principal?`<label><input type="checkbox" name="pinned" ${doc?.pinned?"checked":""}> Pin to top after publication</label>`:""}
    <p class="small muted">Drafts stay private until explicitly published to the chosen audience.</p>
    <div class="actions"><button class="btn primary" type="submit">${doc?"Save draft changes":"Save as draft"}</button></div>
  </form>`;
}
function bindAnnouncementForm(ctx,dlg,classes,doc){
  const form=dlg.querySelector("#announcement-form");
  const audience=form.elements.audience;
  const sync=()=>{
    dlg.querySelector("#audience-class").hidden=audience.value!=="class";
    dlg.querySelector("#audience-role").hidden=audience.value!=="role";
    form.elements.class_id.required=audience.value==="class";
    form.elements.audience_role.required=audience.value==="role";
  };
  audience.addEventListener("change",sync);sync();
  bindForm(ctx,form,async data=>{
    const body={title:data.title,kind:data.kind,content:data.content,audience:data.audience,
      class_id:data.audience==="class"?data.class_id:null,audience_role:data.audience==="role"?data.audience_role:null,
      pinned:data.pinned==="on"};
    if(doc)body.version=doc.version;
    await mutation(ctx,doc?"/announcements/"+encodeURIComponent(doc.id):"/announcements",doc?"PATCH":"POST",body);
    dlg.close();ctx.toast(doc?"Draft updated":"Announcement draft saved");await announcements(ctx);
  });
}
async function announcements(ctx){
  const manager=teachers.has(ctx.user.role);
  const [docs, classes]=await Promise.all([
    ctx.api("/api/announcements"), manager?ctx.api("/api/classes"):Promise.resolve([])
  ]);
  const lookup=byId(classes);
  const published=docs.filter(d=>d.status==="published").length;
  const drafts=docs.filter(d=>d.status==="draft").length;
  ctx.root.innerHTML=title("Announcements","School updates, important notices and community news. Only relevant published posts appear to families.",
    manager?'<button class="btn primary" id="new-announcement" type="button">+ New announcement</button>':"")+
    `<section class="card stack"><div class="toolbar"><div class="row">${badge("published",published+" published")}${manager?badge("draft",drafts+" drafts"):""}</div>
    ${field("Filter notices",`<select id="announcement-filter"><option value="all">All notices</option><option value="published">Published</option>${manager?'<option value="draft">Drafts</option><option value="archived">Archived</option>':""}</select>`)}</div>
    <div class="stack" id="announcement-feed"></div></section>`;
  const openEdit=doc=>{
    const dlg=dialog(ctx,doc?"Edit draft":"New announcement",announcementForm(ctx,classes,doc));
    bindAnnouncementForm(ctx,dlg,classes,doc);
  };
  ctx.root.querySelector("#new-announcement")?.addEventListener("click",()=>openEdit(null));
  const render=()=>{
    const filter=ctx.root.querySelector("#announcement-filter").value;
    const list=docs.filter(d=>filter==="all"||d.status===filter);
    ctx.root.querySelector("#announcement-feed").innerHTML=list.length?list.map(doc=>{
      const audience=doc.audience==="class"?(lookup.get(doc.class_id)?.name||"Class notice"):
        doc.audience==="role"?(roleLabels[doc.audience_role]||"School role"):"Whole school";
      return `<article class="card stack-sm"><div class="row">${badge(doc.status)}${doc.pinned?'<span class="badge blue">Pinned</span>':""}<span class="badge">${e(kinds[doc.kind]||titleCase(doc.kind))}</span></div>
       <h3>${e(doc.title)}</h3><p class="small muted">${e(audience)} · ${e(doc.author_name||"School administration")} · ${e(dayLabel(doc.published_at||doc.created_at))}</p>
       <p>${lines(doc.content)}</p>
       ${doc.can_manage?`<div class="actions">${doc.status==="draft"?`<button data-ann-action="edit" data-id="${e(doc.id)}" class="btn small">Edit</button><button data-ann-action="publish" data-id="${e(doc.id)}" class="btn primary small">Publish</button>`:""}${doc.status!=="archived"?`<button data-ann-action="archive" data-id="${e(doc.id)}" class="btn small">Archive</button>`:""}</div>`:""}
       </article>`;
    }).join(""):empty("Relevant school announcements will appear here when they are published.");
    const map=byId(list);
    ctx.root.querySelectorAll("[data-ann-action]").forEach(button=>{
      button.addEventListener("click",()=>{
        const doc=map.get(button.dataset.id); if(!doc)return;
        const action=button.dataset.annAction;
        if(action==="edit"){openEdit(doc);return;}
        const publish=action==="publish";
        const dlg=dialog(ctx,publish?"Publish this notice?":"Archive this notice?",
          `<p>${publish?"The approved audience will be able to read this message.":"The notice will no longer be visible to families or its audience."}</p><p><strong>${e(doc.title)}</strong></p>
          <div class="actions"><button type="button" id="confirm-ann" class="btn ${publish?"primary":"danger"}">${publish?"Publish notice":"Archive notice"}</button></div>`);
        bindAction(ctx,dlg.querySelector("#confirm-ann"),async()=>{
          await mutation(ctx,"/announcements/"+encodeURIComponent(doc.id)+"/"+action,"POST",{version:doc.version});
          dlg.close();ctx.toast(publish?"Notice published":"Notice archived");await announcements(ctx);
        });
      });
    });
  };
  ctx.root.querySelector("#announcement-filter").addEventListener("change",render);
  render();
}

function meetingForm(ctx,classes,doc){
  const isEdit=Boolean(doc);
  const day=doc?isoDay(doc.starts_at):todayIST();
  return `<form id="meeting-form" class="stack">
    ${field("Meeting title",`<input name="title" required maxlength="140" placeholder="English live revision or parent conference" value="${e(doc?.title)}">`)}
    ${isEdit?`<p class="notice">${e(meetingTypes[doc.meeting_type])} · ${e(doc.class_name||"Class")}. The existing audience is preserved.</p>`:`
    ${field("Meeting type",`<select name="meeting_type">${Object.entries(meetingTypes).map(([k,v])=>choice("online_class",k,v)).join("")}</select>`)}
    ${field("Class & section",`<select name="class_id" required>${classOptions(classes,"")}</select>`)}
    ${field("Subject",'<select name="subject_id" disabled><option value="">Choose class first</option></select>')}
    <div id="meeting-student" hidden>${field("Student (private appointment)",'<select name="student_id" disabled><option value="">Choose class first</option></select>')}<p class="small muted">Only the linked parent, host and principal can view a private appointment.</p></div>`}
    <div class="grid">${field("Date (IST)",`<input name="day" type="date" required value="${e(day)}" ${isEdit?"readonly":""} min="${e(todayIST())}">`)}
    ${field("Starts at (IST)",`<input name="start" type="time" required value="${e(doc?hhmm(doc.starts_at):"")}">`)}
    ${field("Ends at (IST)",`<input name="end" type="time" required value="${e(doc?hhmm(doc.ends_at):"")}">`)}</div>
    ${field("Video conference link (HTTPS)",`<input name="join_url" type="url" required maxlength="1500" placeholder="Paste your school-approved video meeting URL" value="${e(doc?.join_url)}">`)}
    ${field("Agenda or instructions",`<textarea name="agenda" rows="4" maxlength="1600" placeholder="Topics and preparation required. Avoid including unnecessary personal information.">${e(doc?.agenda)}</textarea>`)}
    <p class="notice">The link opens the external meeting provider. ONE schedules meetings and does not itself host, record or broadcast video.</p>
    <button type="submit" class="btn primary">${isEdit?"Save meeting changes":"Schedule meeting"}</button>
  </form>`;
}
function bindMeetingForm(ctx,dlg,classes,subjects,doc){
  const form=dlg.querySelector("#meeting-form");
  if(!doc){
    let generation=0;
    const sync=async()=>{
      const current=++generation;
      const classId=form.elements.class_id.value;
      const privateAppt=form.elements.meeting_type.value==="parent_appointment";
      const select=form.elements.subject_id, student=form.elements.student_id;
      const subjectRequired=own(ctx,"subject_teacher");
      dlg.querySelector("#meeting-student").hidden=!privateAppt;
      const relevant=subjects.filter(s=>s.class_id===classId && (!subjectRequired || 
        (ctx.user.assignments?.length?ctx.user.assignments.some(a=>a.class_id===classId&&a.subject_id===s.id):ctx.user.subject_ids?.includes(s.id))));
      select.innerHTML=opt("",subjectRequired?"Choose assigned subject":"General / no subject",true)+relevant.map(s=>opt(s.id,s.name,false)).join("");
      select.disabled=!classId;select.required=subjectRequired;
      student.required=privateAppt;student.disabled=true;
      student.innerHTML=opt("","Choose class first",true);
      if(privateAppt&&classId){
        try{
          const rows=await ctx.api("/api/students?class_id="+encodeURIComponent(classId));
          if(generation!==current)return;
          student.innerHTML=opt("","Choose active student",true)+rows.filter(s=>s.active!==false).map(s=>
            opt(s.id,`${s.name} · Roll ${s.roll_no||"—"}`,false)).join("");
          student.disabled=false;
        }catch(err){if(generation===current)ctx.toast(errText(err),true);}
      }
    };
    form.elements.class_id.addEventListener("change",sync);
    form.elements.meeting_type.addEventListener("change",sync);sync();
  }
  bindForm(ctx,form,async data=>{
    if(!data.day||!data.start||!data.end)throw new Error("Select the date and both times");
    const body={title:data.title,agenda:data.agenda||"",join_url:data.join_url,
      starts_at:`${data.day}T${data.start}:00+05:30`,ends_at:`${data.day}T${data.end}:00+05:30`};
    if(doc)body.version=doc.version;
    else Object.assign(body,{meeting_type:data.meeting_type,class_id:data.class_id,
      subject_id:data.subject_id||null,student_id:data.meeting_type==="parent_appointment"?data.student_id:null});
    await mutation(ctx,doc?"/meetings/"+encodeURIComponent(doc.id):"/meetings",doc?"PATCH":"POST",body);
    dlg.close();ctx.toast(doc?"Meeting updated":"Meeting scheduled");await meetings(ctx);
  });
}
function meetingCard(doc, students=new Map(), subjects=new Map()){
  const link=safeLink(doc.join_url);
  const status=doc.status;
  const label=status==="scheduled"&&new Date(doc.ends_at)<new Date()?"Ended":titleCase(status);
  const subject=subjects.get(doc.subject_id)?.name||doc.subject_name;
  // Only manager receives roster map. Parents see only the private title and
  // their own linked appointment, never an entire class list.
  const student=doc.meeting_type==="parent_appointment"&&(students.get(doc.student_id)?.name||doc.student_name);
  return `<article class="card stack-sm">
  <div class="row"><span class="badge ${doc.meeting_type==="parent_appointment"?"warning":"blue"}">${e(meetingTypes[doc.meeting_type])}</span>${badge(status,label)}</div>
  <h3>${e(doc.title)}</h3><p class="small muted">${e(doc.class_name||"Class")}${subject?" · "+e(subject):""}${student?" · "+e(student):""} · Host: ${e(doc.host_name||"School staff")}</p>
  <p><strong>${e(dayLabel(doc.starts_at))}</strong> · ${e(timeLabel(doc.starts_at))}–${e(timeLabel(doc.ends_at))} IST</p>
  ${doc.agenda?`<p>${lines(doc.agenda)}</p>`:""}
  ${doc.cancel_reason?`<p class="notice">Cancelled: ${e(doc.cancel_reason)}</p>`:""}
  ${doc.can_manage&&doc.attendance_note?`<div class="notice"><strong>Internal attendance note</strong><br>${lines(doc.attendance_note)}</div>`:""}
  ${link&&status==="scheduled"?`<div class="row"><a class="btn primary" href="${e(link.href)}" target="_blank" rel="noopener noreferrer">Open meeting ↗</a><span class="small muted">${e(link.hostname)}</span></div>`:""}
  ${doc.can_rsvp?`<div class="stack-sm"><p class="small muted">Will you attend? ${doc.my_response?"Your reply: "+e(titleCase(doc.my_response)):"No reply yet."}</p><div class="actions">${[["yes","Attending"],["maybe","Maybe"],["no","Not attending"]].map(([k,v])=>`<button type="button" class="btn small ${doc.my_response===k?"primary":""}" data-meeting-action="rsvp" data-response="${k}" data-id="${e(doc.id)}">${e(v)}</button>`).join("")}</div></div>`:""}
  ${doc.can_manage?`<div class="actions"><button class="btn small" type="button" data-meeting-action="details" data-id="${e(doc.id)}">Attendance & RSVP</button>${status==="scheduled"?`
    ${Date.parse(doc.starts_at)>Date.now()?'<button class="btn small" type="button" data-meeting-action="edit" data-id="'+e(doc.id)+'">Edit</button>':""}
    <button class="btn small" type="button" data-meeting-action="complete" data-id="${e(doc.id)}" ${Date.parse(doc.starts_at)>Date.now()?"disabled":""}>Complete</button>
    <button class="btn small danger" type="button" data-meeting-action="cancel" data-id="${e(doc.id)}">Cancel</button>`:""}</div>`:""}
  </article>`;
}
function bindMeetingActions(ctx,docs,classes=[],subjects=[],rerender=()=>meetings(ctx)){
  const map=byId(docs);
  ctx.root.querySelectorAll("[data-meeting-action]").forEach(button=>{
    bindAction(ctx,button,async()=>{
      const doc=map.get(button.dataset.id),action=button.dataset.meetingAction;
      if(!doc)return;
      const path="/meetings/"+encodeURIComponent(doc.id);
      if(action==="rsvp"){
        await mutation(ctx,path+"/rsvp","POST",{response:button.dataset.response});
        ctx.toast("Your attendance reply was saved");await rerender();return;
      }
      if(action==="edit"){
        const dlg=dialog(ctx,"Edit meeting",meetingForm(ctx,classes,doc));
        bindMeetingForm(ctx,dlg,classes,subjects,doc);return;
      }
      if(action==="details"){
        const d=await ctx.api("/api"+path);
        const r=d.rsvp_summary||{};
        dialog(ctx,"Attendance & RSVP",`<div class="grid"><div class="card"><p class="muted">Attending</p><h2>${e(r.yes||0)}</h2></div><div class="card"><p class="muted">Maybe</p><h2>${e(r.maybe||0)}</h2></div><div class="card"><p class="muted">Declined</p><h2>${e(r.no||0)}</h2></div></div><p class="muted small">RSVP is self-reported. These totals do not verify presence in an external video call.</p>${d.attendance_note?`<div class="notice">${lines(d.attendance_note)}</div>`:""}`);
        return;
      }
      const cancel=action==="cancel";
      const dlg=dialog(ctx,cancel?"Cancel this meeting?":"Complete this meeting?",
        `<p><strong>${e(doc.title)}</strong></p><form class="stack" id="meeting-change">
        ${cancel?field("Reason shared with invitees",'<textarea name="reason" required maxlength="200" placeholder="Brief reason for cancellation"></textarea>'):
          field("Internal attendance / follow-up note",'<textarea name="attendance_note" maxlength="1200" placeholder="Record essential follow-up only. This note is private to authorized school staff."></textarea>')}
        <button class="btn ${cancel?"danger":"primary"}" type="submit">${cancel?"Cancel meeting":"Mark completed"}</button></form>`);
      bindForm(ctx,dlg.querySelector("#meeting-change"),async data=>{
        await mutation(ctx,path+"/"+action,"POST",{...data,version:doc.version});
        dlg.close();ctx.toast(cancel?"Meeting cancelled":"Meeting completed");await rerender();
      });
    });
  });
}
async function meetings(ctx){
  const manager=teachers.has(ctx.user.role);
  const [docs,classes,subjects]=await Promise.all([
    ctx.api("/api/meetings"),manager?ctx.api("/api/classes"):Promise.resolve([]),
    manager?ctx.api("/api/subjects"):Promise.resolve([])
  ]);
  // Load the roster only when staff actively opens a private appointment form;
  // list presentation uses the appointment metadata, not a broad roster query.
  const next=docs.filter(d=>d.status==="scheduled"&&Date.parse(d.ends_at)>=Date.now());
  const past=docs.filter(d=>!next.includes(d)).slice().reverse();
  ctx.root.innerHTML=title("Meetings & online classes","Coordinate online teaching and private parent conferences. All times use Indian Standard Time.",
    manager?'<button class="btn primary" id="new-meeting" type="button">+ Schedule meeting</button>':"")+
    `<section class="card stack"><div class="toolbar"><div class="row"><span class="badge success">${next.length} scheduled</span><button id="calendar-link" class="btn small" type="button">Open calendar</button></div>${field("Filter meetings",`<select id="meeting-filter"><option value="upcoming">Upcoming</option><option value="past">Past or cancelled</option><option value="all">All meetings</option></select>`)}</div><div class="stack" id="meeting-list"></div></section>`;
  ctx.root.querySelector("#calendar-link").addEventListener("click",()=>ctx.navigate("calendar"));
  ctx.root.querySelector("#new-meeting")?.addEventListener("click",()=>{
    const dlg=dialog(ctx,"Schedule a meeting",classes.length?meetingForm(ctx,classes,null):empty("Create or assign a class before scheduling a meeting."));
    if(classes.length)bindMeetingForm(ctx,dlg,classes,subjects,null);
  });
  const render=()=>{
    const filter=ctx.root.querySelector("#meeting-filter").value;
    const rows=filter==="past"?past:filter==="all"?docs:next;
    ctx.root.querySelector("#meeting-list").innerHTML=rows.length?rows.map(d=>meetingCard(d,new Map(),byId(subjects))).join(""):empty("Your scheduled meetings and online classes will appear here.");
    bindMeetingActions(ctx,rows,classes,subjects);
  };
  ctx.root.querySelector("#meeting-filter").addEventListener("change",render);render();
}
async function calendar(ctx, month = todayIST().slice(0,7)){
  const {meetings:docs}=await ctx.api("/api/calendar?month="+encodeURIComponent(month));
  const date=new Date(month+"-01T12:00:00+05:30");
  const monthLabel=date.toLocaleDateString("en-IN",{timeZone:"Asia/Kolkata",month:"long",year:"numeric"});
  const heading=title("School calendar","Monthly agenda for your authorized classes and private appointments.",
    '<button class="btn" id="calendar-meetings" type="button">Manage meetings</button>');
  const groups=new Map();
  docs.forEach(d=>{
    const day=isoDay(d.starts_at);
    if(!groups.has(day))groups.set(day,[]);
    groups.get(day).push(d);
  });
  ctx.root.innerHTML=heading+`<section class="card stack">
    <div class="toolbar"><div class="row"><button type="button" class="btn small" id="prev-month" aria-label="Previous month">←</button><h2>${e(monthLabel)}</h2><button type="button" class="btn small" id="next-month" aria-label="Next month">→</button></div>
    <div class="row"><span class="badge blue">${docs.length} events</span><button class="btn small" id="current-month" type="button">This month</button></div></div>
    ${groups.size?[...groups.entries()].map(([day,rows])=>`<section class="stack"><h3>${e(dayLabel(day))}</h3>${rows.map(d=>meetingCard(d)).join("")}</section>`).join(""):empty("No authorized events in this month.")}
  </section>`;
  const shift=n=>{
    const [y,m]=month.split("-").map(Number), d=new Date(Date.UTC(y,m-1+n,1));
    return d.toISOString().slice(0,7);
  };
  bindAction(ctx,ctx.root.querySelector("#prev-month"),()=>calendar(ctx,shift(-1)));
  bindAction(ctx,ctx.root.querySelector("#next-month"),()=>calendar(ctx,shift(1)));
  bindAction(ctx,ctx.root.querySelector("#current-month"),()=>calendar(ctx,todayIST().slice(0,7)));
  ctx.root.querySelector("#calendar-meetings").addEventListener("click",()=>ctx.navigate("meetings"));
  // Calendar is a read-focused agenda: remove management buttons, while all
  // meeting links and RSVP remain available to invited users.
  ctx.root.querySelectorAll('[data-meeting-action]:not([data-meeting-action="rsvp"])').forEach(b=>b.remove());
  bindMeetingActions(ctx,docs,[],[],()=>calendar(ctx,month));
}
export const views={announcements,meetings,calendar};
