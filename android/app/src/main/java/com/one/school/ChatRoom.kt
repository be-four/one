package com.one.school

import android.app.AlertDialog
import android.net.Uri
import android.os.Handler
import android.os.Looper
import android.text.InputFilter
import android.text.InputType
import android.view.View
import android.view.Gravity
import android.view.ViewGroup
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import org.json.JSONArray
import org.json.JSONObject
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter

/** Authenticated, class-scoped native conversation. No private messaging. */
object ChatRoom {
    private var session: Conversation? = null
    private var listOwner: MainActivity? = null
    private var listGeneration = 0

    fun allowed(role: String): Boolean = role in setOf("principal", "class_teacher", "subject_teacher", "student")
    fun close(activity: MainActivity) {
        if (session?.activity === activity) { session?.stop(); session = null }
        if (listOwner === activity) { listGeneration++; listOwner = null }
    }
    fun pause(activity: MainActivity) { if (session?.activity === activity) session?.pause() }
    fun resume(activity: MainActivity) { if (session?.activity === activity) session?.resume() }

    fun showList(activity: MainActivity) {
        if (!allowed(activity.user?.optString("role").orEmpty())) { activity.showHome(); return }
        val root = activity.screen("Class conversations", "A shared learning space for each class. No private messages.")
        listOwner = activity
        val generation = ++listGeneration
        val panel = Ui.vertical(activity); root.addView(panel)
        panel.addView(Ui.text(activity, "Loading your classes…", 14, Ui.MUTED))
        Api.call("GET", "/api/chat/rooms") { res ->
            if (generation != listGeneration || listOwner !== activity || activity.isFinishing || !root.isAttachedToWindow) return@call
            panel.removeAllViews()
            if (res.status == 401) { activity.logout(); return@call }
            val rooms = res.data as? JSONArray
            if (res.status !in 200..299 || rooms == null) {
                panel.addView(Ui.text(activity,res.error ?: "Couldn't load class conversations.",14,Ui.DANGER))
                panel.addView(Ui.space(activity));panel.addView(Ui.button(activity,"Retry"){ activity.showChatRooms() })
                return@call
            }
            if (rooms.length()==0) panel.addView(Ui.text(activity,"No class conversations are assigned to this account.",14,Ui.MUTED))
            for (i in 0 until rooms.length()) {
                val room=rooms.optJSONObject(i) ?: continue
                val id=room.optString("class_id",room.optString("id"))
                if(id.isBlank()) continue
                val name=room.optString("name","Class conversation")
                val locked=room.optBoolean("locked")
                val row=Ui.card(activity).apply {
                    background=Ui.ripple(activity,Ui.SURFACE,14f,Ui.LINE)
                    isClickable=true;isFocusable=true
                    val item = Ui.row(activity)
                    val icon=ModuleGlyph(activity,"Class chat").apply {
                        layoutParams=LinearLayout.LayoutParams(Ui.dp(activity,48),Ui.dp(activity,48)).apply{marginEnd=Ui.dp(activity,14)}
                    }
                    item.addView(icon)
                    val labels=Ui.vertical(activity).apply {
                        layoutParams=LinearLayout.LayoutParams(0,ViewGroup.LayoutParams.WRAP_CONTENT,1f)
                        addView(Ui.text(activity,name,17,Ui.INK,true))
                        addView(Ui.space(activity,5))
                        addView(Ui.text(activity,if(locked)"Read only" else "Class discussion",13,Ui.MUTED))
                    }
                    item.addView(labels)
                    item.addView(Ui.text(activity,"›",24,Ui.MUTED).apply{layoutParams=LinearLayout.LayoutParams(Ui.dp(activity,22),ViewGroup.LayoutParams.WRAP_CONTENT)})
                    addView(item)
                    contentDescription="$name, ${if(locked) "read only" else "class conversation"}"
                    setOnClickListener { activity.showChatRoom(id,name) }
                }
                panel.addView(row);panel.addView(Ui.space(activity,12))
            }
        }
    }

    fun open(activity: MainActivity, classId: String, name: String) {
        if (!allowed(activity.user?.optString("role").orEmpty()) || classId.isBlank()) { activity.showHome(); return }
        val root=activity.screen(name,"Class conversation · Be respectful. Speak to your teacher about anything concerning.")
        val conversation=Conversation(activity,classId,root)
        session=conversation
        conversation.start()
    }

    private fun timestamp(raw: String): String = try {
        Instant.parse(raw).atZone(ZoneId.of("Asia/Kolkata"))
            .format(DateTimeFormatter.ofPattern("dd MMM, HH:mm"))
    } catch (_: Exception) { raw.take(32) }

    private class Conversation(val activity:MainActivity, classId:String,val root:LinearLayout) {
        private val handler=Handler(Looper.getMainLooper())
        private val base="/api/chat/rooms/"+Uri.encode(classId)
        private val status=Ui.text(activity,"Connecting to your class…",13,Ui.MUTED).apply {
            accessibilityLiveRegion=View.ACCESSIBILITY_LIVE_REGION_POLITE
        }
        private val nav=Ui.row(activity)
        private val scroll=ScrollView(activity)
        private val messages=Ui.vertical(activity)
        private val input=Ui.input(activity,"Write to your class").apply {
            setSingleLine(false);maxLines=3;minLines=2
            inputType=InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_MULTI_LINE or InputType.TYPE_TEXT_FLAG_CAP_SENTENCES
            filters=arrayOf(InputFilter.LengthFilter(600))
        }
        private lateinit var send:Button
        private lateinit var older:Button
        private lateinit var latest:Button
        private lateinit var lock:Button
        private var active=true
        private var visible=true
        private var inFlight=false
        private var writePending=false
        private var generation=0
        private var before:String?=null
        private var nextCursor:String?=null
        private var lastFingerprint=""
        private var firstPage=true
        private var isLocked=false
        private var canPost=false
        private var canModerate=false
        private val poll=Runnable{load()}
        private fun valid() = active && visible && !activity.isFinishing && activity.user!=null && root.isAttachedToWindow
        private fun allowedCallback(token:Int)=valid() && generation==token

        fun start() {
            root.addView(status);root.addView(Ui.space(activity,8))
            older=Ui.button(activity,"Earlier",false){nextCursor?.let{before=it;switchPage()}}
            latest=Ui.button(activity,"Latest",false){before=null; switchPage()}
            listOf(older,latest).forEach { button ->
                button.layoutParams=LinearLayout.LayoutParams(0,ViewGroup.LayoutParams.WRAP_CONTENT,1f).apply{marginEnd=Ui.dp(activity,5)}
                nav.addView(button)
            }
            root.addView(nav);root.addView(Ui.space(activity,8))
            lock=Ui.button(activity,"Lock conversation",false){ confirmLock() }
            lock.visibility=View.GONE;root.addView(lock)
            root.addView(Ui.space(activity,8))
            val height=(activity.resources.configuration.screenHeightDp*.40f).toInt().coerceIn(220,440)
            scroll.layoutParams=LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,Ui.dp(activity,height))
            scroll.isFillViewport=true
            scroll.background=Ui.round(Ui.SURFACE,16f,Ui.LINE,activity)
            messages.setPadding(Ui.dp(activity,12),Ui.dp(activity,12),Ui.dp(activity,12),Ui.dp(activity,12))
            scroll.addView(messages)
            root.addView(scroll)
            root.addView(Ui.space(activity,12))
            val composer=Ui.card(activity)
            composer.addView(input)
            composer.addView(Ui.space(activity,10))
            send=Ui.button(activity,"Send to class",true){sendMessage()}
            composer.addView(send)
            root.addView(composer)
            root.addView(Ui.space(activity,8))
            root.addView(Ui.text(activity,"Class members and authorized school staff can see your messages. Avoid sharing personal information or external links.",12,Ui.MUTED))
            updateControls()
            // The view attaches after setContentView and layout.
            root.post { if(active) load() }
        }
        fun pause() {
            visible=false;generation++;inFlight=false;writePending=false
            handler.removeCallbacks(poll)
        }
        fun resume() {
            if(!active)return
            visible=true
            input.isEnabled=false;send.isEnabled=false
            handler.removeCallbacks(poll)
            root.post { if(valid())load() }
        }
        fun stop() { active=false;visible=false;generation++;handler.removeCallbacks(poll);input.text.clear();messages.removeAllViews() }
        private fun switchPage() {
            generation++;inFlight=false;lastFingerprint="";firstPage=true
            handler.removeCallbacks(poll); load()
        }
        private fun schedule() {
            handler.removeCallbacks(poll)
            if(valid()) handler.postDelayed(poll,10_000L)
        }
        private fun load() {
            if(!valid()||inFlight){return}
            inFlight=true
            val token=generation
            val path=base+"/messages?limit=30"+(before?.let{"&before="+Uri.encode(it)} ?: "")
            Api.call("GET",path){res->
                if(!allowedCallback(token))return@call
                inFlight=false
                if(res.status==401){activity.logout();return@call}
                if(res.status==403||res.status==404){status.text="This conversation is no longer available.";canPost=false;canModerate=false;messages.removeAllViews();updateControls();return@call}
                val data=res.data as? JSONObject
                if(res.status !in 200..299||data==null){
                    status.text=res.error ?: "Connection interrupted. Retrying…"
                    canPost=false;canModerate=false;updateControls();schedule();return@call
                }
                isLocked=data.optBoolean("locked")
                canPost=data.optBoolean("can_post")
                canModerate=data.optBoolean("can_moderate")
                nextCursor=if(data.isNull("next_cursor"))null else data.optString("next_cursor").takeIf{it.isNotBlank()}
                status.text=if(isLocked) (if(canPost)"Student posting locked · staff may post" else "Conversation locked · read only") else if(before!=null)"Earlier messages" else "Class group · updates every 10 seconds"
                updateControls()
                val rows=data.optJSONArray("messages")?:JSONArray()
                val fingerprint=rows.toString()
                if(fingerprint != lastFingerprint){
                    val atBottom=!scroll.canScrollVertically(1)
                    val oldY=scroll.scrollY
                    render(rows)
                    lastFingerprint=fingerprint
                    if(firstPage || (before==null && atBottom)) scroll.post{scroll.fullScroll(View.FOCUS_DOWN)}
                    else scroll.post{scroll.scrollTo(0,oldY)}
                    firstPage=false
                }
                schedule()
            }
        }
        private fun updateControls() {
            older.isEnabled=nextCursor!=null&&!writePending
            latest.isEnabled=before!=null&&!writePending
            input.isEnabled=canPost&&!writePending
            send.isEnabled=canPost&&!writePending
            lock.visibility=if(canModerate)View.VISIBLE else View.GONE
            lock.isEnabled=!writePending
            lock.text=if(isLocked)"Unlock conversation" else "Lock conversation"
        }
        private fun render(rows:JSONArray) {
            messages.removeAllViews()
            if(rows.length()==0) {
                messages.addView(Ui.text(activity,"No messages on this page yet.",14,Ui.MUTED));return
            }
            for(i in 0 until rows.length()){
                val item=rows.optJSONObject(i)?:continue
                val isMine=item.optBoolean("is_mine")
                val hidden=item.optBoolean("hidden")
                val row=Ui.vertical(activity).apply{
                    background=Ui.round(if(isMine)Ui.SOFT else Ui.CANVAS,18f,Ui.LINE,activity)
                    val pad=Ui.dp(activity,14);setPadding(pad,pad,pad,pad)
                    layoutParams=LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,ViewGroup.LayoutParams.WRAP_CONTENT).apply{
                        if(isMine)marginStart=Ui.dp(activity,28) else marginEnd=Ui.dp(activity,28)
                        gravity=if(isMine)Gravity.END else Gravity.START
                    }
                }
                val author=if(isMine)"You" else item.optString("author_name","Class member")
                row.addView(Ui.text(activity,author,13,Ui.BRAND,true))
                val role=item.optString("author_role").replace('_',' ')
                row.addView(Ui.text(activity,role+" · "+timestamp(item.optString("created_at")),11,Ui.MUTED))
                row.addView(Ui.space(activity,5))
                row.addView(Ui.text(activity,if(hidden)"Message removed by school staff." else item.optString("text"),15,if(hidden)Ui.MUTED else Ui.INK))
                if(!hidden&&canModerate&&item.optBoolean("can_moderate")){
                    row.addView(Ui.space(activity,5))
                    row.addView(Ui.button(activity,"Hide message",false){ showHide(item.optString("id")) })
                }
                messages.addView(row);messages.addView(Ui.space(activity,10))
            }
        }
        private fun sendMessage() {
            val text=input.text.toString().trim()
            if(!canPost||writePending||!valid())return
            if(text.isBlank()){activity.toast("Write a message first.");return}
            if(text.length>600){activity.toast("Keep each message under 600 characters.");return}
            if(Regex("(?i)(https?://|www\\.)").containsMatchIn(text)){
                activity.toast("External links are not allowed in class conversations.");return
            }
            write("POST",base+"/messages",JSONObject().put("text",text)){
                input.text.clear();before=null;switchPage()
            }
        }
        private fun confirmLock(){
            if(!canModerate||writePending||!valid())return
            val desired=!isLocked
            AlertDialog.Builder(activity).setTitle(if(desired)"Lock this class conversation?" else "Unlock this class conversation?")
                .setMessage(if(desired)"Students will no longer be able to post in this group." else "Class members can post again.")
                .setNegativeButton("Cancel",null).setPositiveButton(if(desired)"Lock" else "Unlock"){_,_->
                    write("PATCH",base,JSONObject().put("locked",desired)){switchPage()}
                }.show()
        }
        private fun showHide(id:String) {
            if(id.isBlank()||!canModerate||writePending||!valid())return
            val reason=EditText(activity).apply{hint="Moderation reason";filters=arrayOf(InputFilter.LengthFilter(160))}
            val dialog=AlertDialog.Builder(activity).setTitle("Hide this message?").setMessage("The message will be replaced with a removal notice. Only authorized staff can see the moderation reason.")
                .setView(reason).setNegativeButton("Cancel",null).setPositiveButton("Hide",null).create()
            dialog.setOnShowListener{
                dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener{
                    val why=reason.text.toString().trim()
                    if(why.isBlank()){reason.error="Enter a moderation reason.";return@setOnClickListener}
                    dialog.dismiss()
                    write("POST",base+"/messages/"+Uri.encode(id)+"/hide",JSONObject().put("reason",why)){switchPage()}
                }
            }
            dialog.show()
        }
        private fun write(method:String,path:String,body:JSONObject,done:()->Unit){
            if(!valid()||writePending)return
            writePending=true;updateControls(); val token=generation
            Api.call(method,path,body){res->
                if(!allowedCallback(token))return@call
                writePending=false;updateControls()
                if(res.status==401){activity.logout();return@call}
                if(res.status in 200..299)done()
                else {activity.toast(res.error?:"Unable to update the conversation.");if(res.status==403||res.status==404||res.status==409)load()}
            }
        }
    }
}
