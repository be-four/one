/** Academic workspace pages. All data comes from authenticated, scoped endpoints. */
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, c => ({
  "&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"
})[c]);
const roleIs = (ctx, ...roles) => roles.includes(ctx.user.role);
const byId = (rows) => Object.fromEntries(rows.map(r => [r.id, r]));
const today = () => {
  // School record dates are interpreted in India Standard Time.
  const values = Object.fromEntries(new Intl.DateTimeFormat("en-IN", {
    timeZone:"Asia/Kolkata",year:"numeric",month:"2-digit",day:"2-digit"
  }).formatToParts(new Date()).map(({type,value}) => [type,value]));
  return [values.year,values.month,values.day].join("-");
};
const opt = (value, label, selected = false) =>
  `<option value="${esc(value)}"${selected ? " selected" : ""}>${esc(label)}</option>`;
const classOpts = (rows, selected = "") => rows.map(c => opt(c.id,
  `${c.name} · ${c.academic_year}`, c.id === selected)).join("");
const header = (title, subtitle, action = "") =>
  `<section class="page-heading"><div><p class="eyebrow">Academics</p><h1>${esc(title)}</h1><p class="muted">${esc(subtitle)}</p></div>${action}</section>`;
const field = (label, input) => `<label class="field"><span>${esc(label)}</span>${input}</label>`;
const input = (name, placeholder = "", type = "text", value = "", additional = "") =>
  `<input name="${esc(name)}" type="${esc(type)}" placeholder="${esc(placeholder)}" value="${esc(value)}" ${additional}>`;
const card = (title, body, description = "") =>
  `<section class="card stack"><div><h2>${esc(title)}</h2>${description ? `<p class="muted">${esc(description)}</p>` : ""}</div>${body}</section>`;
const empty = (message) => `<p class="muted empty-state">${esc(message)}</p>`;
const btn = (label, modifier = "") => `<button class="btn ${modifier}" type="submit">${esc(label)}</button>`;
const table = (headers, rows) => rows.length ? `<div class="table-wrap"><table><thead><tr>${headers.map(h=>`<th scope="col">${esc(h)}</th>`).join("")}</tr></thead><tbody>${rows.join("")}</tbody></table></div>` : empty("Nothing recorded yet.");
const fd = form => Object.fromEntries(new FormData(form).entries());
const notify = (ctx, message, error = false) => ctx.toast(message, error);
const run = async (ctx, fn) => {
  try { await fn(); } catch (err) { notify(ctx, err?.message || "Unable to complete this request.", true); }
};
function bindForm(ctx, selector, callback) {
  const form = ctx.root.querySelector(selector);
  if (!form) return;
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const submit = form.querySelector('[type="submit"]');
    if (submit) submit.disabled = true;
    try { await callback(fd(form), form); }
    catch (err) { notify(ctx, err?.message || "Unable to save. Please review the details.", true); }
    finally { if (submit) submit.disabled = false; }
  });
}
const classFilter = (classes, selected, all = true) =>
  `<label class="field"><span>Class & section</span><select name="class_id">${all ? opt("", "All accessible classes", !selected) : ""}${classOpts(classes, selected)}</select></label>`;
const dataDate = (value) => {
  if (!value) return "—";
  const d = new Date(value.length === 10 ? value + "T00:00:00" : value);
  return Number.isNaN(d.valueOf()) ? value : d.toLocaleDateString("en-IN", {day:"numeric", month:"short", year:"numeric"});
};

async function classesPage(ctx) {
  const principal = roleIs(ctx, "principal");
  const [classes, subjects] = await Promise.all([ctx.api("/api/classes"), ctx.api("/api/subjects")]);
  const map = byId(classes);
  const year = new Date().getFullYear();
  ctx.root.innerHTML = header("Classes & subjects", "Maintain sections, class groups and the subjects taught this academic year.") +
    `<div class="grid grid-2">` +
    card("Class directory", table(["Class","Grade","Section","Academic year"], classes.map(c=>
      `<tr><td><strong>${esc(c.name)}</strong></td><td>${esc(c.grade)}</td><td>${esc(c.section)}</td><td>${esc(c.academic_year)}</td></tr>`))) +
    (principal ? card("Create class", `<form id="new-class" class="stack">
      ${field("Display name", input("name","Class 8 · A","text","","required maxlength='120'"))}
      <div class="grid grid-2">${field("Grade", `<select name="grade" required>${["Nursery","LKG","UKG",...Array.from({length:12},(_,i)=>String(i+1))].map(v=>opt(v,v)).join("")}</select>`)}
      ${field("Section",input("section","A","text","","required maxlength='25'"))}</div>
      ${field("Academic year",input("academic_year","2026-2027","text",`${year}-${year+1}`,"required pattern='20[0-9]{2}-20[0-9]{2}'"))}
      ${btn("Create class")}</form>`,"The grade, section and academic year together uniquely identify a class.") : "") +
    `</div><div class="grid grid-2">` +
    card("Subject directory", table(["Subject","Code","Class"], subjects.map(s=>
      `<tr><td><strong>${esc(s.name)}</strong></td><td>${esc(s.code)}</td><td>${esc(map[s.class_id]?.name || s.class_id)}</td></tr>`))) +
    (principal ? card("Create subject", classes.length ? `<form id="new-subject" class="stack">
      ${classFilter(classes,"",false)}
      ${field("Subject name",input("name","English","text","","required maxlength='120'"))}
      ${field("Subject code",input("code","ENG","text","","required maxlength='30' pattern='[A-Za-z0-9_-]+'"))}
      ${btn("Create subject")}</form>` : empty("Create a class first.")) : "") +
    `</div>`;
  bindForm(ctx,"#new-class", async data=>{
    await ctx.api("/api/classes",{method:"POST", body:data});
    notify(ctx,"Class added."); await classesPage(ctx);
  });
  bindForm(ctx,"#new-subject", async data=>{
    await ctx.api("/api/subjects",{method:"POST", body:data});
    notify(ctx,"Subject added."); await classesPage(ctx);
  });
}

async function studentsPage(ctx) {
  const editable = roleIs(ctx, "principal", "class_teacher");
  const [classes, rows] = await Promise.all([ctx.api("/api/classes"),
    ctx.api(editable ? "/api/students?include_inactive=true" : "/api/students")]);
  const map = byId(classes);
  const studentMap = byId(rows);
  const privateFields = editable || roleIs(ctx,"parent","student");
  const formHtml = (student = null) => `<form id="student-form" class="stack">
      ${field("Full name",input("name","Student name","text",student?.name,"required maxlength='100'"))}
      ${field("Admission number",input("admission_no","ADM-001","text",student?.admission_no,student ? "disabled" : "required maxlength='60'"))}
      <div class="grid grid-2">${field("Class & section", `<select name="class_id" required ${student && ctx.user.role !== "principal" ? "disabled" : ""}>${classOpts(classes,student?.class_id)}</select>`)}
      ${field("Roll number",input("roll_no","01","text",student?.roll_no,"required maxlength='25'"))}</div>
      ${field("Guardian name (optional)",input("guardian_name","Name, if necessary","text",student?.guardian_name,"maxlength='100'"))}
      ${field("Consent status", `<select name="consent">${["not_recorded","recorded","withdrawn"].map(k=>opt(k,({not_recorded:"Not recorded",recorded:"Recorded",withdrawn:"Withdrawn"})[k],k===(student?.consent || "not_recorded"))).join("")}</select>`)}
      ${student ? field("Enrollment status", `<select name="active">${opt("true","Active",student.active!==false)}${opt("false","Inactive",student.active===false)}</select>`) : ""}
      <div class="actions">${btn(student ? "Save changes" : "Add student")}${student ? '<button class="btn btn-ghost" type="button" id="cancel-edit">Cancel</button>' : ""}</div></form>`;
  ctx.root.innerHTML = header("Student directory", editable ?
    "Manage admissions and class rosters. Inactive students remain on record." :
    "View student records available to your account.", editable ? '<a class="btn btn-ghost" id="roster-export" href="/api/students/export.csv">Export CSV</a>' : "") +
    `<section class="card stack">
      <div class="grid grid-2">
        ${field("Search students",input("student_search","Search by name, admission or roll number","search"))}
        ${classFilter(classes,"",true)}
      </div><div class="muted" id="roster-count" aria-live="polite"></div>
      <div id="roster-list"></div></section>` +
    (editable ? card("Admission & student record", classes.length ? `<div id="student-edit">${formHtml()}</div>` :
      empty("No class available. Ask the principal to create or allocate a class."), "Only collect the details necessary for school administration.") : "");
  const renderRows = () => {
    const needle = ctx.root.querySelector("[name=student_search]").value.toLowerCase().trim();
    const classId = ctx.root.querySelector("section [name=class_id]").value;
    const filtered = rows.filter(s=>(!classId || s.class_id===classId) &&
      (!needle || [s.name,s.admission_no,s.roll_no].some(x=>String(x).toLowerCase().includes(needle))));
    ctx.root.querySelector("#roster-count").textContent = `${filtered.length} student${filtered.length===1?"":"s"}`;
    const exportLink = ctx.root.querySelector("#roster-export");
    if (exportLink) exportLink.href = "/api/students/export.csv" + (classId ? "?class_id="+encodeURIComponent(classId) : "");
    ctx.root.querySelector("#roster-list").innerHTML = table(
      ["Student","Admission","Class","Roll",...(privateFields?["Consent"]:[]),"Status",...(editable?["Actions"]:[])],
      filtered.map(s=>`<tr><td><strong>${esc(s.name)}</strong></td><td>${esc(s.admission_no)}</td><td>${esc(map[s.class_id]?.name || s.class_id)}</td><td>${esc(s.roll_no)}</td>${privateFields?`<td>${esc(String(s.consent || "not_recorded").replaceAll("_"," "))}</td>`:""}
      <td><span class="badge">${s.active===false?"Inactive":"Active"}</span></td>${editable?`<td><button class="btn btn-ghost" type="button" data-edit="${esc(s.id)}">Edit</button></td>`:""}</tr>`)
    );
    ctx.root.querySelectorAll("[data-edit]").forEach(button => button.addEventListener("click",()=>{
      edit(studentMap[button.dataset.edit]);
      ctx.root.querySelector("#student-edit").scrollIntoView({behavior:"smooth",block:"center"});
    }));
  };
  const edit = (student = null) => {
    const target = ctx.root.querySelector("#student-edit");
    if (!target) return;
    target.innerHTML = formHtml(student);
    target.querySelector("#cancel-edit")?.addEventListener("click",()=>edit());
    bindForm(ctx,"#student-form",async data=>{
      if (!data.guardian_name) data.guardian_name = null;
      if(student){
        delete data.admission_no;
        if ("active" in data) data.active = data.active === "true";
        data.version = student.version;
        await ctx.api("/api/students/"+encodeURIComponent(student.id),{method:"PATCH",body:data});
      } else {
        await ctx.api("/api/students",{method:"POST",body:data});
      }
      notify(ctx, student ? "Student updated." : "Student added."); await studentsPage(ctx);
    });
  };
  ctx.root.querySelector("[name=student_search]").addEventListener("input",renderRows);
  ctx.root.querySelector("section [name=class_id]").addEventListener("change",renderRows);
  renderRows(); if (editable) edit();
}

async function attendancePage(ctx) {
  const classes = await ctx.api("/api/classes");
  const canEdit = roleIs(ctx,"principal","class_teacher");
  ctx.root.innerHTML = header("Daily attendance", canEdit ?
    "Mark attendance for a class and date. Saved records retain an audit history." :
    "View the daily attendance records available to your account.");
  if (!classes.length) { ctx.root.innerHTML += card("Attendance",empty("No accessible classes.")); return; }
  ctx.root.innerHTML += card("Select a date and class", `<form id="att-filter" class="grid grid-2">
    ${classFilter(classes,classes[0].id,false)}${field("Date",input("date","","date",today(),"required"))}
    ${btn("Load attendance","btn-ghost")}</form>`) +
    `<section id="attendance-records" class="card stack" aria-live="polite"></section>`;
  const records = ctx.root.querySelector("#attendance-records");
  const load = async data => {
    records.innerHTML = empty("Loading attendance…");
    const [students, sheet] = await Promise.all([
      ctx.api("/api/students?class_id="+encodeURIComponent(data.class_id)),
      ctx.api("/api/attendance?class_id="+encodeURIComponent(data.class_id)+"&date="+encodeURIComponent(data.date))
    ]);
    const marked = Object.fromEntries((sheet.records||[]).map(r=>[r.student_id,r.status]));
    const summary = ["present","absent","late","excused"].map(s=>`<span class="badge">${esc(s[0].toUpperCase()+s.slice(1))}: ${Object.values(marked).filter(v=>v===s).length}</span>`).join(" ");
    if(!students.length){records.innerHTML=empty("No active students in this class.");return;}
    records.innerHTML = `<div><h2>${esc(dataDate(data.date))}</h2><p class="muted">${students.length} active pupils · ${Object.keys(marked).length} recorded</p><div class="actions">${summary}</div></div>` +
      (canEdit ? `<form id="attendance-sheet" class="stack"><div class="actions">
        <button id="mark-all" type="button" class="btn btn-ghost">Mark all present</button></div>` : "") +
      table(["Roll","Student","Status"],students.map(s=>`<tr><td>${esc(s.roll_no)}</td><td><strong>${esc(s.name)}</strong></td><td>${canEdit?
        `<select aria-label="Attendance for ${esc(s.name)}" name="status-${esc(s.id)}">${opt("","Not marked",!marked[s.id])}${["present","absent","late","excused"].map(k=>opt(k,k[0].toUpperCase()+k.slice(1),marked[s.id]===k)).join("")}</select>`:
        esc(marked[s.id] || "Not recorded")}</td></tr>`)) +
      (canEdit ? btn("Save attendance")+"</form>" : "");
    if(canEdit){
      records.querySelector("#mark-all").addEventListener("click",()=>records.querySelectorAll("select").forEach(s=>s.value="present"));
      bindForm(ctx,"#attendance-sheet",async values=>{
        const entries=students.filter(s=>values["status-"+s.id]).map(s=>({student_id:s.id,status:values["status-"+s.id]}));
        if(!entries.length){notify(ctx,"Select at least one attendance status.",true);return;}
        const body={class_id:data.class_id,date:data.date,records:entries,version:sheet.version??null};
        await ctx.api("/api/attendance",{method:"PUT",body});
        notify(ctx,"Attendance saved.");await load(data);
      });
    }
  };
  bindForm(ctx,"#att-filter",load);
  await run(ctx,()=>load({class_id:classes[0].id,date:today()}));
}

async function timetablePage(ctx) {
  const classes = await ctx.api("/api/classes");
  const subjects = await ctx.api("/api/subjects");
  const rows = await ctx.api("/api/timetable");
  const classMap=byId(classes), subjMap=byId(subjects), principal=roleIs(ctx,"principal");
  const days=["Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday"];
  const subjectSelect=(classId)=>subjects.filter(s=>s.class_id===classId).map(s=>opt(s.id,s.name)).join("");
  ctx.root.innerHTML = header("Weekly timetable","View lessons across classes and teaching days.") +
    card("Schedule",`<div class="grid grid-2">${classFilter(classes,"",true)}${field("Day",`<select name="day">${opt("","All days",true)}${days.map(day=>opt(day,day)).join("")}</select>`)}</div><div id="schedule-list"></div>`) +
    (principal ? card("Add a lesson", classes.length && subjects.length ? `<form id="lesson-form" class="stack">
      <div class="grid grid-2">${classFilter(classes,classes[0].id,false)}${field("Subject",`<select name="subject_id" required>${subjectSelect(classes[0].id)}</select>`)}</div>
      ${field("Day",`<select name="day">${days.map(day=>opt(day,day)).join("")}</select>`)}
      <div class="grid grid-2">${field("Start time",input("start_time","","time","09:00","required"))}${field("End time",input("end_time","","time","09:45","required"))}</div>
      ${field("Room (optional)",input("room","Room 8-A","text","","maxlength='40'"))}
      ${btn("Add lesson")}</form>` : empty("Create classes and subjects first."),"Use the school's local time. Overlapping periods are rejected.") : "");
  const schedule=ctx.root.querySelector("#schedule-list");
  const filters=ctx.root.querySelectorAll("section.card")[0];
  const render=()=>{
    const classId=filters.querySelector("[name=class_id]").value, day=filters.querySelector("[name=day]").value;
    const filtered=rows.filter(r=>(!classId||r.class_id===classId)&&(!day||r.day===day));
    schedule.innerHTML=table(["Day","Time","Class","Subject","Room",...(principal?["Actions"]:[])],filtered.map(r=>
      `<tr><td><strong>${esc(r.day)}</strong></td><td>${esc(r.start_time)} – ${esc(r.end_time)}</td><td>${esc(classMap[r.class_id]?.name || r.class_id)}</td><td>${esc(subjMap[r.subject_id]?.name || "Assigned subject")}</td><td>${esc(r.room||"—")}</td>${principal?`<td><button class="btn btn-ghost" type="button" data-remove="${esc(r.id)}">Remove</button></td>`:""}</tr>`));
    schedule.querySelectorAll("[data-remove]").forEach(b=>b.addEventListener("click",()=>run(ctx,async()=>{
      if(!confirm("Remove this lesson from the timetable?")) return;
      await ctx.api("/api/timetable/"+encodeURIComponent(b.dataset.remove),{method:"DELETE"});
      notify(ctx,"Lesson removed.");await timetablePage(ctx);
    })));
  };
  filters.querySelectorAll("select").forEach(s=>s.addEventListener("change",render));render();
  const form=ctx.root.querySelector("#lesson-form");
  if(form) form.querySelector("[name=class_id]").addEventListener("change",e=>{
    form.querySelector("[name=subject_id]").innerHTML=subjectSelect(e.target.value);
  });
  bindForm(ctx,"#lesson-form",async data=>{
    await ctx.api("/api/timetable",{method:"POST",body:data});notify(ctx,"Lesson scheduled.");await timetablePage(ctx);
  });
}

async function assignmentsPage(ctx) {
  const [classes,subjects,assignments] = await Promise.all([
    ctx.api("/api/classes"),ctx.api("/api/subjects"),ctx.api("/api/assignments")
  ]);
  const classMap=byId(classes),subjectMap=byId(subjects),assignMap=byId(assignments);
  const writable=roleIs(ctx,"principal","class_teacher","subject_teacher");
  const subjectHtml=(classId,selected)=>subjects.filter(s=>s.class_id===classId).map(s=>opt(s.id,s.name,s.id===selected)).join("");
  const formHtml=(row=null)=>`<form class="stack" id="assignment-form">
    ${row?"":`<div class="grid grid-2">${classFilter(classes,classes[0]?.id,false)}${field("Subject",`<select name="subject_id" required>${subjectHtml(classes[0]?.id)}</select>`)}</div>`}
    ${field("Title",input("title","Reading exercise","text",row?.title,"required maxlength='120'"))}
    ${field("Instructions",`<textarea name="description" rows="4" maxlength="3000" required>${esc(row?.description)}</textarea>`)}
    ${field("Due date",input("due_date","","date",row?.due_date||today(),"required"))}
    <div class="actions">${btn(row?"Save changes":"Publish assignment")}${row?'<button type="button" class="btn btn-ghost" id="cancel-assignment">Cancel</button>':""}</div></form>`;
  ctx.root.innerHTML = header("Assignments","Share coursework with the appropriate class and subject.") +
    card("Upcoming & recent assignments",`<div>${classFilter(classes,"",true)}</div><div id="assignment-list" class="stack"></div>`) +
    (writable?card("Create coursework",classes.length&&subjects.length?`<div id="assignment-edit">${formHtml()}</div>`:empty("No accessible subjects. Ask your principal to configure your teaching assignment."),"Assignments are visible to pupils and linked guardians. This is separate from formal exams."): "");
  const target=ctx.root.querySelector("#assignment-list");
  const render=()=>{
    const classId=ctx.root.querySelector("section.card [name=class_id]").value;
    const filtered=assignments.filter(row=>!classId||row.class_id===classId);
    target.innerHTML=filtered.length?filtered.map(row=>`<article class="card stack">
      <div><p class="eyebrow">${esc(classMap[row.class_id]?.name || "Class")} · ${esc(subjectMap[row.subject_id]?.name||"Subject")}</p>
      <h3>${esc(row.title)}</h3><p class="muted">Due ${esc(dataDate(row.due_date))}</p></div>
      <p>${esc(row.description).replace(/\n/g,"<br>")}</p>
      ${writable&&(ctx.user.role==="principal"||row.teacher_id===ctx.user.id)?`<div class="actions"><button class="btn btn-ghost" type="button" data-edit-assignment="${esc(row.id)}">Edit</button><button class="btn btn-ghost" type="button" data-delete-assignment="${esc(row.id)}">Remove</button></div>`:""}</article>`).join(""):empty("No assignments found.");
    target.querySelectorAll("[data-edit-assignment]").forEach(b=>b.addEventListener("click",()=>{
      edit(assignMap[b.dataset.editAssignment]);ctx.root.querySelector("#assignment-edit").scrollIntoView({behavior:"smooth"});
    }));
    target.querySelectorAll("[data-delete-assignment]").forEach(b=>b.addEventListener("click",()=>run(ctx,async()=>{
      if(!confirm("Remove this assignment?")) return;
      await ctx.api("/api/assignments/"+encodeURIComponent(b.dataset.deleteAssignment),{method:"DELETE"});
      notify(ctx,"Assignment removed.");await assignmentsPage(ctx);
    })));
  };
  const edit=(row=null)=>{
    const targetEdit=ctx.root.querySelector("#assignment-edit"); if(!targetEdit)return;
    targetEdit.innerHTML=formHtml(row);
    const form=targetEdit.querySelector("form");
    form.querySelector("[name=class_id]")?.addEventListener("change",e=>{
      form.querySelector("[name=subject_id]").innerHTML=subjectHtml(e.target.value);
    });
    form.querySelector("#cancel-assignment")?.addEventListener("click",()=>edit());
    bindForm(ctx,"#assignment-form",async data=>{
      if(row){data.version=row.version;await ctx.api("/api/assignments/"+encodeURIComponent(row.id),{method:"PATCH",body:data});}
      else await ctx.api("/api/assignments",{method:"POST",body:data});
      notify(ctx,row?"Assignment updated.":"Assignment published.");await assignmentsPage(ctx);
    });
  };
  ctx.root.querySelector("section.card [name=class_id]").addEventListener("change",render);render();if(writable)edit();
}

export const views = {
  classes:classesPage, students:studentsPage, attendance:attendancePage,
  timetable:timetablePage, assignments:assignmentsPage,
};
