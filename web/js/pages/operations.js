// ONE school finance and library workspaces. All values from the API are escaped
// before insertion. Backend remains the authority for role checks and ledger state.
const FEE_ROLES = new Set(['principal', 'fees_officer']);
const LIBRARY_ROLES = new Set(['principal', 'librarian']);
const currency = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', minimumFractionDigits: 2 });
const rupees = (paise) => currency.format(Number(paise || 0) / 100);
const dateInput = (offset = 0) => {
  const now = new Date(Date.now() + offset * 86400000);
  const parts = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Kolkata', year: 'numeric', month: '2-digit', day: '2-digit' }).formatToParts(now);
  const p = Object.fromEntries(parts.map(x => [x.type, x.value]));
  return `${p.year}-${p.month}-${p.day}`;
};
const paiseInput = (raw) => {
  const value = String(raw).trim();
  if (!/^\d{1,7}(?:\.\d{1,2})?$/.test(value)) throw new Error('Enter a positive rupee amount with no more than 2 decimal places.');
  const [whole, decimal = ''] = value.split('.');
  const paise = Number(whole) * 100 + Number(decimal.padEnd(2, '0'));
  if (paise <= 0 || paise > 100000000) throw new Error('Amount must be between ₹0.01 and ₹10,00,000.');
  return paise;
};
const requestID = () => (globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random().toString(36).slice(2)}`);
const methodLabel = x => ({ cash:'Cash', upi:'UPI', bank_transfer:'Bank transfer', cheque:'Cheque', other:'Other' }[x] || x || '—');
const safePath = x => encodeURIComponent(String(x));
const errMessage = error => typeof error?.message === 'string' ? error.message : 'Request failed. Please try again.';
const status = (text, esc) => `<span class="badge ${text === 'paid' || text === 'available' || text === 'returned' || text === 'recorded' ? 'success' : text === 'overdue' || text === 'void' ? 'danger' : 'neutral'}">${esc(String(text || '—').replaceAll('_',' '))}</span>`;
const empty = message => `<p class="muted" role="status">${message}</p>`;
const card = (label, value, esc, small='') => `<div class="card"><small class="muted">${esc(label)}</small><h2>${esc(value)}</h2>${small ? `<small class="muted">${esc(small)}</small>` : ''}</div>`;
const options = (items, label, esc, value='', initial='Select an option') => `<option value="">${esc(initial)}</option>${items.map(x=>`<option value="${esc(x.id)}" ${String(x.id) === String(value) ? 'selected' : ''}>${esc(label(x))}</option>`).join('')}`;
const selectField = (label, name, choices) => `<label class="field"><span>${label}</span><select name="${name}" required>${choices}</select></label>`;
const textField = (label, name, type='text', extra='') => `<label class="field"><span>${label}</span><input name="${name}" type="${type}" ${extra}></label>`;
const controls = (field, label, values, selected, esc) => `<label class="field"><span>${esc(label)}</span><select data-filter="${field}"><option value="">All</option>${values.map(v=>`<option value="${esc(v.id)}" ${v.id===selected?'selected':''}>${esc(v.name)}</option>`).join('')}</select></label>`;
const loading = root => {root.innerHTML='<section class="card"><h2>Loading workspace…</h2><p class="muted">Fetching the current school records.</p></section>';};
const failure = (root, esc, error) => {root.innerHTML=`<section class="card" role="alert"><h2>Could not load the workspace</h2><p>${esc(errMessage(error))}</p><p class="muted">Refresh the page to try again.</p></section>`;};
function receiptLink(due, payment) {
  return `/api/fees/receipts/${safePath(due.id)}/${safePath(payment.id)}`;
}
function data(form) { return Object.fromEntries(new FormData(form).entries()); }
async function withForm(form, ctx, action) {
  if (form.dataset.pending === '1') return;
  form.dataset.pending='1';
  const buttons=[...form.querySelectorAll('button')];
  buttons.forEach(x=>x.disabled=true);
  try { await action(data(form)); }
  catch(e){ctx.toast(errMessage(e),true);}
  finally {form.dataset.pending='0';buttons.forEach(x=>x.disabled=false);}
}

async function fees(ctx) {
  const {root, user, api, esc, toast} = ctx;
  const staff = FEE_ROLES.has(user.role), principal = user.role === 'principal';
  let plans=[], dues=[], report=null, classes=[], pupils=[], selected='', search='', filterClass='', filterStatus='', limit=35;
  const classLabel = id => classes.find(c=>c.id===id)?.name || plans.find(p=>p.class_id===id)?.class_name || 'Class';
  const pupilLabel = s => `${s.name || 'Student'} · ${s.admission_no || '—'}`;
  const load = async () => {
    const base = [api('/api/fees/dues'), api('/api/fees/students')];
    if(staff) base.push(api('/api/fees/plans'),api('/api/fees/report'),api('/api/classes'));
    const result = await Promise.all(base);
    [dues,pupils]=result;
    if(staff) [plans,report,classes]=result.slice(2);
    if(selected && !dues.some(x=>x.id===selected)) selected='';
  };
  const tally = () => report?.totals || dues.reduce((a,d)=>({assigned_paise:a.assigned_paise+d.amount_paise,paid_paise:a.paid_paise+d.paid_paise,outstanding_paise:a.outstanding_paise+d.outstanding_paise,overdue_paise:a.overdue_paise+(d.status==='overdue'?d.outstanding_paise:0)}),{assigned_paise:0,paid_paise:0,outstanding_paise:0,overdue_paise:0});
  function feeDetail(d) {
    if(!d) return '';
    const list = d.payments || [];
    return `<section class="card stack" id="fee-details"><div><small class="muted">Fee details</small><h2>${esc(d.title)}</h2><p>${esc(d.student?.name || 'Student')} · ${esc(d.student?.admission_no || '—')} · Due ${esc(d.due_date)}</p></div>
      <div class="grid">${card('Assigned',rupees(d.amount_paise),esc)}${card('Received',rupees(d.paid_paise),esc)}${card('Outstanding',rupees(d.outstanding_paise),esc)}</div>
      ${staff && d.outstanding_paise>0 ? `<form data-form="payment" data-due="${esc(d.id)}" class="stack"><h3>Record offline payment</h3><p class="muted">Record payments already received by the school. ONE does not initiate bank or UPI payments.</p><div class="grid">${textField('Amount (₹)','amount','text',`required inputmode="decimal" placeholder="0.00" value="${(d.outstanding_paise/100).toFixed(2)}"`)}${selectField('Payment method','method','<option value="cash">Cash</option><option value="upi">UPI</option><option value="bank_transfer">Bank transfer</option><option value="cheque">Cheque</option><option value="other">Other</option>')}${textField('Payment date','paid_on','date',`required max="${dateInput()}" value="${dateInput()}"`)}${textField('Reference (optional)','reference','text','maxlength="120" placeholder="Receipt or bank reference"')}</div>${textField('Note (optional)','note','text','maxlength="500"')}<input type="hidden" name="request_id" value="${esc(requestID())}"><button class="btn primary" type="submit">Record payment</button></form>`:''}
      <h3>Payment history</h3>
      ${!list.length?empty('No payments recorded yet.'):`<div class="table-wrap"><table><thead><tr><th>Receipt / date</th><th>Amount</th><th>Method</th><th>Status</th><th>Action</th></tr></thead><tbody>${list.map(p=>`<tr><td><strong>${esc(p.receipt_number)}</strong><br><small>${esc(p.paid_on)}</small></td><td>${esc(rupees(p.amount_paise))}</td><td>${esc(methodLabel(p.method))}</td><td>${status(p.status,esc)}${p.void_reason?`<br><small>${esc(p.void_reason)}</small>`:''}</td><td><a class="btn" target="_blank" rel="noopener" href="${receiptLink(d,p)}">Receipt ↗</a>${principal && p.status==='recorded'?`<button class="btn" type="button" data-void="${esc(p.id)}" data-due="${esc(d.id)}">Void</button>`:''}</td></tr>`).join('')}</tbody></table></div>`}
      <p class="muted"><small>Corrections preserve the original receipt and require a principal-authorized void reason. The outstanding balance is recalculated automatically.</small></p></section>`;
  }
  function draw() {
    const t=tally();
    const matching=dues.filter(d=>(!filterClass || d.class_id===filterClass) && (!filterStatus || d.status===filterStatus) && (!search || [d.title,d.student?.name,d.student?.admission_no].some(s=>String(s||'').toLowerCase().includes(search.toLowerCase()))));
    const planCards=staff ? `<section class="card stack"><div><small class="muted">Class-wise configuration</small><h2>Fee plans</h2><p class="muted">Create an individual fee charge, then assign it to every active student in that class. Repeating assignment skips existing dues.</p></div><form data-form="plan" class="stack"><div class="grid">${textField('Fee title','title','text','maxlength="160" required placeholder="Term I tuition"')}${selectField('Class','class_id',options(classes,c=>`${c.name || `${c.grade} ${c.section || ''}`} · ${c.academic_year || ''}`,esc))}${textField('Amount per student (₹)','amount','text','required inputmode="decimal" placeholder="1,250.00 (without comma)"')}${textField('Due date','due_date','date',`required value="${dateInput(14)}"`)}</div>${textField('Description (optional)','description','text','maxlength="500"')}<button class="btn primary" type="submit">Create fee plan</button></form>
      ${plans.length?`<div class="table-wrap"><table><thead><tr><th>Plan</th><th>Class</th><th>Due date</th><th>Charge</th><th>Action</th></tr></thead><tbody>${plans.map(p=>`<tr><td><strong>${esc(p.title)}</strong>${p.description?`<br><small>${esc(p.description)}</small>`:''}</td><td>${esc(p.class_name||classLabel(p.class_id))}</td><td>${esc(p.due_date)}</td><td>${esc(rupees(p.amount_paise))}</td><td><button class="btn" type="button" data-assign="${esc(p.id)}">Assign to class</button></td></tr>`).join('')}</tbody></table></div>`:empty('No fee plans. Create one to begin.')}</section>`:'';
    const classReport=staff && report?.classes?.length ? `<section class="card stack"><h2>Class collection report</h2><div class="table-wrap"><table><thead><tr><th>Class</th><th>Dues</th><th>Assigned</th><th>Received</th><th>Outstanding</th><th>Overdue</th></tr></thead><tbody>${report.classes.map(c=>`<tr><td>${esc(classLabel(c.class_id))}</td><td>${esc(c.due_count)}</td><td>${esc(rupees(c.assigned_paise))}</td><td>${esc(rupees(c.paid_paise))}</td><td>${esc(rupees(c.outstanding_paise))}</td><td>${esc(rupees(c.overdue_paise))}</td></tr>`).join('')}</tbody></table></div><p class="muted">${esc(report.totals.payment_count)} active receipts · ${esc(report.totals.void_count)} voided · as of ${esc(report.as_of)}</p></section>`:'';
    root.innerHTML=`<div class="stack"><header><small class="muted">${staff?'Finance office':'Family account'}</small><h1>${staff?'Fees & collections':'My school fees'}</h1><p class="muted">${staff?'Manage school fee plans and offline receipts with a traceable record.':'View your own school dues and recorded payment receipts.'}</p></header>
      <div class="grid">${card('Total assigned',rupees(t.assigned_paise),esc)}${card('Received',rupees(t.paid_paise),esc)}${card('Outstanding',rupees(t.outstanding_paise),esc)}${card('Overdue',rupees(t.overdue_paise),esc)}</div>
      ${planCards}
      <section class="card stack"><h2>${staff?'Student fee ledger':'Fee dues'}</h2><div class="grid"><label class="field"><span>Search</span><input data-search value="${esc(search)}" placeholder="Name, admission no. or fee"></label>${staff?controls('class','Class',classes.map(c=>({id:c.id,name:c.name||`${c.grade} ${c.section||''}`})),filterClass,esc):''}${controls('status','Payment status',[{id:'unpaid',name:'Unpaid'},{id:'partial',name:'Partial'},{id:'overdue',name:'Overdue'},{id:'paid',name:'Paid'}],filterStatus,esc)}</div>
      ${matching.length?`<div class="table-wrap"><table><thead><tr><th>Student / fee</th><th>Due date</th><th>Outstanding</th><th>Status</th><th>Action</th></tr></thead><tbody>${matching.slice(0,limit).map(d=>`<tr><td><strong>${esc(d.student?.name||'Student')}</strong><br><small>${esc(d.title)}</small></td><td>${esc(d.due_date)}</td><td>${esc(rupees(d.outstanding_paise))}</td><td>${status(d.status,esc)}</td><td><button class="btn" type="button" data-show="${esc(d.id)}">${selected===d.id?'Selected':'View'}</button></td></tr>`).join('')}</tbody></table></div><small class="muted">Showing ${Math.min(limit,matching.length)} of ${matching.length} dues.</small>${matching.length>limit?'<button class="btn" data-more type="button">Show more</button>':''}`:empty('No matching student dues.')}</section>
      ${feeDetail(dues.find(d=>d.id===selected))}${classReport}</div>`;
    root.querySelectorAll('form[data-form]').forEach(form=>form.addEventListener('submit',e=>{e.preventDefault();withForm(form,ctx,async values=>{
      if(form.dataset.form==='plan') {
        await api('/api/fees/plans',{method:'POST',body:{title:values.title,class_id:values.class_id,amount_paise:paiseInput(values.amount),due_date:values.due_date,description:values.description||''}});
        toast('Fee plan created. Assign it to the class.');
      } else {
        const result=await api(`/api/fees/dues/${safePath(form.dataset.due)}/payments`,{method:'POST',body:{amount_paise:paiseInput(values.amount),method:values.method,paid_on:values.paid_on,reference:values.reference||'',note:values.note||'',request_id:values.request_id}});
        toast(`Payment recorded · ${result.payment.receipt_number.slice(-12)}`);
      }
      await load(); draw();
    });}));
    root.querySelectorAll('[data-assign]').forEach(button=>button.addEventListener('click',async ()=>{
      const p=plans.find(x=>x.id===button.dataset.assign);
      if(!p || !confirm(`Assign ${p.title} (${rupees(p.amount_paise)}) to all active students in ${p.class_name||classLabel(p.class_id)}?`))return;
      button.disabled=true;try{const r=await api(`/api/fees/plans/${safePath(p.id)}/assign`,{method:'POST',body:{}});toast(`${r.created} dues created; ${r.existing} already assigned.`);await load();draw();}catch(e){toast(errMessage(e),true);}finally{button.disabled=false;}
    }));
    root.querySelectorAll('[data-show]').forEach(b=>b.addEventListener('click',()=>{selected=b.dataset.show;draw();root.querySelector('#fee-details')?.scrollIntoView({behavior:'smooth',block:'start'});}));
    root.querySelectorAll('[data-void]').forEach(b=>b.addEventListener('click',async ()=>{
      const reason=prompt('Why is this receipt being voided? Enter at least 5 characters.');
      if(reason===null)return;if(reason.trim().length<5){toast('A detailed void reason is required.',true);return;}
      b.disabled=true;try{await api(`/api/fees/dues/${safePath(b.dataset.due)}/payments/${safePath(b.dataset.void)}/void`,{method:'POST',body:{reason:reason.trim()}});toast('Receipt voided. Original record retained.');await load();draw();}catch(e){toast(errMessage(e),true);}finally{b.disabled=false;}
    }));
    root.querySelector('[data-search]')?.addEventListener('change',e=>{search=e.target.value;limit=35;draw();});
    root.querySelectorAll('[data-filter]').forEach(select=>select.addEventListener('change',e=>{if(select.dataset.filter==='class')filterClass=e.target.value;else filterStatus=e.target.value;limit=35;draw();}));
    root.querySelector('[data-more]')?.addEventListener('click',()=>{limit+=35;draw();});
  }
  loading(root);try{await load();draw();}catch(error){failure(root,esc,error);}
}

async function library(ctx) {
  const {root,user,api,esc,toast} = ctx;
  const staff=LIBRARY_ROLES.has(user.role);
  let catalog=[],loanRows=[],report=null,pupils=[],selected='',search='',filterStatus='',loanFilter='',limit=35,loanLimit=35;
  const pupilLabel = s => `${s.name || 'Student'} · ${s.admission_no || '—'}`;
  async function load(){
    const req=[api('/api/library/catalog'),api('/api/library/loans')];
    if(staff)req.push(api('/api/library/report'),api('/api/library/students'));
    const r=await Promise.all(req);[catalog,loanRows]=r;
    if(staff)[report,pupils]=r.slice(2);
    if(selected&&!catalog.some(b=>b.id===selected))selected='';
  }
  function details(book){
    if(!book)return '';
    const loan=book.current_loan;
    const borrower=pupils.find(s=>s.id===loan?.student_id);
    return `<section class="card stack" id="book-details"><small class="muted">Accession ${esc(book.accession_no)}</small><h2>${esc(book.title)}</h2><p>${esc(book.author||'Unknown author')} · ${esc(book.category||'General')} · ${status(book.status,esc)}</p>
      <form class="stack" data-form="edit" data-book="${esc(book.id)}"><h3>Edit catalog</h3><div class="grid">${textField('Title','title','text',`required maxlength="160" value="${esc(book.title)}"`)}${textField('Author','author','text',`maxlength="160" value="${esc(book.author||'')}"`)}${textField('ISBN','isbn','text',`maxlength="32" value="${esc(book.isbn||'')}"`)}${textField('Category','category','text',`maxlength="80" value="${esc(book.category||'')}"`)}${textField('Shelf','shelf','text',`maxlength="80" value="${esc(book.shelf||'')}"`)}<label class="field"><span>Catalog status</span><select name="active"><option value="true" ${book.active?'selected':''}>Active</option><option value="false" ${!book.active?'selected':''} ${loan?'disabled':''}>Retired</option></select></label></div><button class="btn" type="submit">Save catalog changes</button></form>
      ${book.available?`<form class="stack" data-form="issue" data-book="${esc(book.id)}"><h3>Issue this copy</h3><div class="grid">${selectField('Borrower','student_id',options(pupils,pupilLabel,esc))}${textField('Due date','due_date','date',`required min="${dateInput()}" max="${dateInput(365)}" value="${dateInput(14)}"`)}</div><input type="hidden" name="request_id" value="${esc(requestID())}"><button class="btn primary" type="submit">Issue book</button></form>`:loan?`<section class="card"><h3>Active loan</h3><p>${esc(borrower? pupilLabel(borrower): 'Student')} · Due ${esc(loan.due_date)}</p><button class="btn primary" type="button" data-return="${esc(loan.id)}" data-book="${esc(book.id)}">Record return</button></section>`:empty('This accession is retired and cannot be issued.')}
      </section>`;
  }
  function draw(){
    const summary=report?.totals;
    const visibleBooks=catalog.filter(b=>(!filterStatus||b.status===filterStatus)&&(!search||[b.title,b.author,b.accession_no,b.isbn,b.category].some(s=>String(s||'').toLowerCase().includes(search.toLowerCase()))));
    const visibleLoans=loanRows.filter(l=>!loanFilter||l.status===loanFilter);
    root.innerHTML=`<div class="stack"><header><small class="muted">${staff?'Library office':'Library services'}</small><h1>${staff?'Library & circulation':'School library'}</h1><p class="muted">${staff?'Track physical copies, accession numbers, circulation and overdue books.':'Browse the school library catalog and see your own borrowed books.'}</p></header>
      <div class="grid">${staff?`${card('Catalog copies',String(summary?.copies||0),esc)}${card('Available',String(summary?.available||0),esc)}${card('Issued',String(summary?.issued||0),esc)}${card('Overdue',String(summary?.overdue||0),esc)}`:`${card('Available titles',String(catalog.filter(b=>b.available).length),esc,'Physical copies')}${card('Current loans',String(loanRows.filter(l=>l.status!=='returned').length),esc)}${card('Overdue',String(loanRows.filter(l=>l.status==='overdue').length),esc)}`}</div>
      ${staff?`<section class="card stack"><h2>Register an accession</h2><p class="muted">Enter one unique accession number for each physical copy.</p><form class="stack" data-form="new-book"><div class="grid">${textField('Accession number','accession_no','text','required maxlength="80" placeholder="LIB-0001"')}${textField('Book title','title','text','required maxlength="160"')}${textField('Author','author','text','maxlength="160"')}${textField('ISBN (optional)','isbn','text','maxlength="32"')}${textField('Category','category','text','maxlength="80"')}${textField('Shelf','shelf','text','maxlength="80"')}</div><button class="btn primary" type="submit">Add physical copy</button></form></section>`:''}
      <section class="card stack"><h2>Catalog</h2><div class="grid"><label class="field"><span>Search catalog</span><input data-search value="${esc(search)}" placeholder="Title, author, accession or ISBN"></label>${controls('catalog','Availability',[{id:'available',name:'Available'},{id:'issued',name:'Issued'},...(staff?[{id:'retired',name:'Retired'}]:[])],filterStatus,esc)}</div>
      ${visibleBooks.length?`<div class="table-wrap"><table><thead><tr><th>Accession</th><th>Book / author</th><th>Shelf</th><th>Status</th>${staff?'<th>Action</th>':''}</tr></thead><tbody>${visibleBooks.slice(0,limit).map(b=>`<tr><td>${esc(b.accession_no)}</td><td><strong>${esc(b.title)}</strong><br><small>${esc(b.author||'—')}</small></td><td>${esc(b.shelf||'—')}</td><td>${status(b.status,esc)}</td>${staff?`<td><button class="btn" type="button" data-show="${esc(b.id)}">${selected===b.id?'Selected':'Manage'}</button></td>`:''}</tr>`).join('')}</tbody></table></div><small class="muted">Showing ${Math.min(limit,visibleBooks.length)} of ${visibleBooks.length} copies.</small>${visibleBooks.length>limit?'<button class="btn" data-more-books type="button">Show more copies</button>':''}`:empty('No matching books.')}</section>
      ${staff?details(catalog.find(b=>b.id===selected)):''}
      <section class="card stack"><h2>${staff?'Circulation register':'My loan history'}</h2>${controls('loans','Loan status',[{id:'active',name:'Active'},{id:'overdue',name:'Overdue'},{id:'returned',name:'Returned'}],loanFilter,esc)}
      ${visibleLoans.length?`<div class="table-wrap"><table><thead><tr><th>Book / accession</th><th>Borrower</th><th>Issued</th><th>Due</th><th>Status</th>${staff?'<th>Action</th>':''}</tr></thead><tbody>${visibleLoans.slice(0,loanLimit).map(l=>`<tr><td><strong>${esc(l.book_title)}</strong><br><small>${esc(l.accession_no)}</small></td><td>${esc(l.student?.name||'Student')}</td><td>${esc(l.issued_on)}</td><td>${esc(l.due_date)}</td><td>${status(l.status,esc)}${l.returned_on?`<br><small>${esc(l.returned_on)}</small>`:''}</td>${staff?`<td>${l.status!=='returned'?`<button class="btn" type="button" data-return="${esc(l.id)}" data-book="${esc(l.book_id)}">Return</button>`:'—'}</td>`:''}</tr>`).join('')}</tbody></table></div><small>${Math.min(loanLimit,visibleLoans.length)} of ${visibleLoans.length} loans.</small>${visibleLoans.length>loanLimit?'<button class="btn" data-more-loans type="button">Show more loans</button>':''}`:empty('No matching loan records.')}</section></div>`;
    root.querySelectorAll('form[data-form]').forEach(form=>form.addEventListener('submit',e=>{e.preventDefault();withForm(form,ctx,async values=>{
      if(form.dataset.form==='new-book'){
        const b=await api('/api/library/books',{method:'POST',body:values});selected=b.id;toast('Physical copy registered.');
      }else if(form.dataset.form==='edit'){
        await api(`/api/library/books/${safePath(form.dataset.book)}`,{method:'PATCH',body:{...values,active:values.active==='true'}});toast('Catalog updated.');
      }else{
        await api(`/api/library/books/${safePath(form.dataset.book)}/issue`,{method:'POST',body:values});toast('Book issued.');
      }
      await load();draw();
    });}));
    root.querySelectorAll('[data-show]').forEach(b=>b.addEventListener('click',()=>{selected=b.dataset.show;draw();root.querySelector('#book-details')?.scrollIntoView({behavior:'smooth',block:'start'});}));
    root.querySelectorAll('[data-return]').forEach(b=>b.addEventListener('click',async ()=>{if(!confirm('Mark this physical copy as returned?'))return;b.disabled=true;try{await api(`/api/library/books/${safePath(b.dataset.book)}/return`,{method:'POST',body:{loan_id:b.dataset.return}});toast('Book returned and inventory updated.');await load();draw();}catch(e){toast(errMessage(e),true);}finally{b.disabled=false;}}));
    root.querySelector('[data-search]')?.addEventListener('change',e=>{search=e.target.value;limit=35;draw();});
    root.querySelectorAll('[data-filter]').forEach(s=>s.addEventListener('change',e=>{if(s.dataset.filter==='catalog'){filterStatus=e.target.value;limit=35;}else{loanFilter=e.target.value;loanLimit=35;}draw();}));
    root.querySelector('[data-more-books]')?.addEventListener('click',()=>{limit+=35;draw();});
    root.querySelector('[data-more-loans]')?.addEventListener('click',()=>{loanLimit+=35;draw();});
  }
  loading(root);try{await load();draw();}catch(error){failure(root,esc,error);}
}

export const views = { fees, library };
