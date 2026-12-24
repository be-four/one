// A class-only, moderated conversation. The server supplies membership and
// moderator capabilities; the browser never grants access based on labels.
async function chat(ctx){
 const {root,api,esc,toast,icon,roleLabel}=ctx;
 const rooms=await api('/api/chat/rooms');
 if(!Array.isArray(rooms))throw new Error('Classroom information unavailable.');
 if(!rooms.length){
  root.innerHTML='<section class="card empty-state"><span class="empty-icon">'+icon('chat')+'</span><h3>No class conversations yet</h3><p>Your school has not assigned a classroom chat room to this account.</p></section>';return;
 }
 root.innerHTML='<section class="chat-layout card"><aside class="chat-rooms"><div class="chat-room-heading"><span class="eyebrow">Class community</span><h2>Your rooms</h2><p class="small muted">Only classrooms assigned to your account.</p></div><div class="chat-room-list"></div></aside><section class="chat-main"><div class="chat-header"><div><h2 data-room-name>Class chat</h2><p class="small muted" data-room-status>Loading room…</p></div><div class="row"><button type="button" class="btn small" data-refresh aria-label="Refresh messages">↻ Refresh</button><button type="button" class="btn small" data-lock hidden>Lock room</button></div></div><div class="chat-notice"><span>'+icon('audit')+'</span><p><strong>Keep it kind and school-related.</strong> Teachers moderate this space. Do not share personal contact details, private information, or outside links.</p></div><div class="chat-history" tabindex="0" aria-label="Class conversation history"><div class="chat-load"><button type="button" class="btn small ghost" data-older hidden>Load older messages</button></div><div class="chat-messages" role="log" aria-label="Messages" aria-live="polite"></div></div><div class="chat-status small muted" role="status" aria-live="polite"></div><form class="chat-compose" method="post"><label for="chat-message" class="sr-only">Your class message</label><textarea id="chat-message" name="text" maxlength="600" rows="2" placeholder="Write a class message…" required></textarea><div class="chat-compose-actions"><span class="small muted" data-count>0/600</span><button class="btn primary" type="submit">'+icon('chat')+' Send</button></div></form><p class="chat-closed notice" hidden>Posting is unavailable. You can still read class messages.</p></section></section>';
 const q=s=>root.querySelector(s), roomList=q('.chat-room-list'), log=q('.chat-messages'), history=q('.chat-history'), status=q('.chat-status'), form=q('.chat-compose'), field=q('#chat-message'), send=form.querySelector('button');
 let room=null, generation=0, messages=new Map(), cursor=null, canPost=false, moderator=false, locked=false, busy=false, stopped=false, timer=null;
 let loaded=false;
 function roomPath(){return '/api/chat/rooms/'+encodeURIComponent(room.class_id||room.id)}
 function setStatus(value){status.textContent=value||''}
 function drawRoomList(){
  roomList.innerHTML=rooms.map(r=>'<button type="button" class="chat-room-button '+(room&&r.id===room.id?'active':'')+'" data-room="'+esc(r.id)+'" '+(room&&r.id===room.id?'aria-current="true"':'')+'><span class="chat-room-icon">'+icon('classes')+'</span><span><strong>'+esc(r.name||'Classroom')+'</strong><small>'+(r.locked?'Locked':r.can_moderate?'Teacher moderation':'Class conversation')+'</small></span><span aria-hidden="true">›</span></button>').join('');
 }
 function applyState(data){
  locked=Boolean(data.locked);moderator=Boolean(data.can_moderate);canPost=Boolean(data.can_post);
  if(room){room.locked=locked;room.can_moderate=moderator}
  q('[data-room-status]').textContent=locked?'Locked · Read-only conversation':moderator?'Teacher moderation enabled':'Assigned classroom · Moderated';
  q('[data-lock]').hidden=!moderator;q('[data-lock]').textContent=locked?'Unlock room':'Lock room';
  form.hidden=!canPost;field.disabled=!canPost;send.disabled=!canPost;
  const closed=q('.chat-closed');closed.hidden=canPost;closed.textContent=locked?'The classroom is locked. A teacher can reopen it.':'Posting is unavailable for this account.';
  drawRoomList();
 }
 const time=value=>{const d=new Date(value);if(!Number.isFinite(d.valueOf()))return '';return new Intl.DateTimeFormat('en-IN',{timeZone:'Asia/Kolkata',hour:'numeric',minute:'2-digit'}).format(d)};
 const day=value=>{const d=new Date(value);return Number.isFinite(d.valueOf())?new Intl.DateTimeFormat('en-IN',{timeZone:'Asia/Kolkata',day:'numeric',month:'short',year:'numeric'}).format(d):''};
 function drawMessages({older=false,first=false}={}){
  const distance=history.scrollHeight-history.scrollTop-history.clientHeight,oldHeight=history.scrollHeight, previousTop=history.scrollTop;
  const list=Array.from(messages.values()).sort((a,b)=>String(a.created_at).localeCompare(String(b.created_at))||String(a.id).localeCompare(String(b.id)));
  let priorDay='';
  log.innerHTML=list.length?list.map(m=>{
   const newDay=day(m.created_at);const separator=newDay!==priorDay?'<div class="chat-day"><span>'+esc(newDay||'Class messages')+'</span></div>':'';priorDay=newDay;
   const staff=['class_teacher','subject_teacher','principal'].includes(m.author_role);
   return separator+'<article class="chat-message '+(m.is_mine?'mine':'')+' '+(m.hidden?'removed':'')+'"><div class="chat-avatar" aria-hidden="true">'+esc(String(m.author_name||'?').slice(0,1).toUpperCase())+'</div><div class="chat-message-body"><div class="chat-message-meta"><strong>'+esc(m.author_name||'School member')+'</strong>'+(staff?'<span class="chat-staff-label">'+esc(roleLabel(m.author_role))+'</span>':'')+'<time>'+esc(time(m.created_at))+'</time></div><p class="chat-bubble">'+(m.hidden?'Message removed by a moderator.':esc(m.text||''))+'</p>'+(m.can_moderate&&!m.hidden?'<button class="btn ghost small chat-hide" type="button" data-hide="'+esc(m.id)+'">Moderate · Remove</button>':'')+'</div></article>';
  }).join(''):'<div class="chat-empty"><span class="empty-icon">'+icon('chat')+'</span><h3>Start the conversation</h3><p class="muted small">No messages in this classroom yet.</p></div>';
  q('[data-older]').hidden=!cursor;
  if(older)history.scrollTop=previousTop+(history.scrollHeight-oldHeight);
  else if(first||distance<100)history.scrollTop=history.scrollHeight;
 }
 function merge(data){for(const m of data.messages||[]){if(m&&m.id)messages.set(m.id,m)}}
 async function refresh({older=false,first=false,quiet=false}={}){
  if(!room||busy||stopped||!root.isConnected)return; if(older&&!cursor)return;
  const version=generation; busy=true;
  if(!quiet)setStatus(older?'Loading earlier messages…':'Refreshing…');
  q('[data-refresh]').disabled=true;q('[data-older]').disabled=true;
  try{
   const data=await api(roomPath()+'/messages?limit=30'+(older?'&before='+encodeURIComponent(cursor):''));
   if(version!==generation||!root.isConnected)return;
   merge(data);if(older||first||!loaded)cursor=data.next_cursor||null;applyState(data);
   drawMessages({older,first:!loaded||first});loaded=true;setStatus('Updated '+time(new Date().toISOString())+' · Auto-refresh while open');
  }catch(e){if(version===generation&&root.isConnected){if([401,403,404].includes(e.status)){messages.clear();cursor=null;canPost=false;moderator=false;field.value='';form.hidden=true;q('[data-lock]').hidden=true;q('[data-older]').hidden=true;q('.chat-closed').hidden=true;log.innerHTML='<div class="chat-empty"><h3>Room access unavailable</h3><p class="small muted">Your classroom assignment may have changed. Return to your class chat list.</p></div>';setStatus('Classroom access unavailable.');}else{setStatus('Could not refresh. Use Refresh to retry.');}if(!quiet)toast(e.message,true);}}
  finally{if(version===generation){busy=false;q('[data-refresh]').disabled=false;q('[data-older]').disabled=false;}}
 }
 async function select(r){
  if(!r)return;generation++;room=r;loaded=false;messages=new Map();cursor=null;busy=false;canPost=false;moderator=false;field.value='';q('[data-count]').textContent='0/600';
  q('[data-room-name]').textContent=String(r.name||'Classroom');q('[data-room-status]').textContent='Loading room…';form.hidden=true;q('.chat-closed').hidden=true;q('[data-lock]').hidden=true;q('[data-older]').hidden=true;
  log.innerHTML='<div class="loader"><span class="spinner"></span>Loading classroom messages…</div>';drawRoomList();await refresh({first:true});
 }
 roomList.addEventListener('click',e=>{const b=e.target.closest('[data-room]');if(b){const next=rooms.find(r=>String(r.id)===b.dataset.room);if(next&&next.id!==room?.id)select(next)}});
 q('[data-refresh]').onclick=()=>refresh();q('[data-older]').onclick=()=>refresh({older:true});
 field.addEventListener('input',()=>{q('[data-count]').textContent=field.value.length+'/600'});
 form.addEventListener('submit',async e=>{
  e.preventDefault();const text=field.value.trim();if(!canPost||busy||!text)return;
  if(text.length>600){toast('Messages can contain up to 600 characters.',true);return}
  const version=generation;busy=true;send.disabled=true;setStatus('Sending message…');
  try{
   const message=await api(roomPath()+'/messages',{method:'POST',body:{text}});
   if(version!==generation||!root.isConnected)return;
   if(message?.id)messages.set(message.id,message);
   field.value='';q('[data-count]').textContent='0/600';drawMessages();history.scrollTop=history.scrollHeight;setStatus('Message sent');
  }catch(e){if(version===generation){setStatus('Message not sent.');toast(e.message,true)}}
  finally{if(version===generation){busy=false;send.disabled=!canPost;}}
 });
 q('[data-lock]').onclick=async()=>{
  if(!moderator||busy)return;const version=generation;const next=!locked;
  if(!confirm(next?'Lock posting in this classroom? Everyone can still read messages.':'Allow classroom posting again?'))return;
  busy=true;q('[data-lock]').disabled=true;
  try{await api(roomPath(),{method:'PATCH',body:{locked:next}});if(version===generation){toast(next?'Classroom locked':'Classroom reopened');busy=false;await refresh();}}
  catch(e){if(version===generation)toast(e.message,true)}
  finally{if(version===generation){busy=false;q('[data-lock]').disabled=false;}}
 };
 log.addEventListener('click',e=>{
  const b=e.target.closest('[data-hide]');if(!b||!moderator||busy)return;
  const item=messages.get(b.dataset.hide);if(!item?.can_moderate||item.hidden)return;
  const version=generation, target=roomPath(), id=item.id;
  const d=document.createElement('dialog');d.innerHTML='<div class="modal-header"><h2>Remove classroom message</h2><button type="button" class="icon-btn" data-close aria-label="Close">×</button></div><form method="post" class="stack"><p class="muted">The message will be hidden for the class. Your reason is retained privately for moderation.</p><label class="field">Moderation reason<textarea name="reason" required maxlength="300" rows="3" placeholder="Reason for removing this message"></textarea></label><button type="submit" class="btn danger">Remove message</button></form>';
  document.body.append(d);d.addEventListener('close',()=>d.remove(),{once:true});d.querySelector('[data-close]').onclick=()=>d.close();d.querySelector('form').onsubmit=async event=>{
   event.preventDefault();if(version!==generation||!root.isConnected){d.close();return}
   const submit=d.querySelector('[type=submit]');submit.disabled=true;
   try{const result=await api(target+'/messages/'+encodeURIComponent(id)+'/hide',{method:'POST',body:{reason:d.querySelector('textarea').value.trim()}});if(version===generation&&root.isConnected){if(result?.id)messages.set(result.id,result);else messages.set(id,{...item,hidden:true,text:null});drawMessages();toast('Message removed');}d.close();}
   catch(err){toast(err.message,true);submit.disabled=false;}
  };d.showModal();
 });
 // Poll only the open and visible room, and stop on navigation. Older pages
 // stay in memory solely for this mounted view; no localStorage or chat cache.
 function stop(){if(stopped)return;stopped=true;clearInterval(timer);document.removeEventListener('visibilitychange',onVisibility);observer.disconnect();}
 function onVisibility(){if(!root.isConnected){stop();return}if(!document.hidden)refresh({quiet:true});}
 const observer=new MutationObserver(()=>{if(!root.isConnected)stop()});
 observer.observe(root.parentNode,{childList:true});
 document.addEventListener('visibilitychange',onVisibility);
 timer=setInterval(()=>{if(!root.isConnected){stop();return}if(!document.hidden)refresh({quiet:true})},20000);
 await select(rooms[0]);
}
export const views={chat};
