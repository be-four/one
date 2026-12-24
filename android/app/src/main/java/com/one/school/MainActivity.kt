package com.one.school

import android.app.Activity
import android.os.Bundle
import android.os.Build
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.graphics.Typeface
import android.provider.Settings
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import org.json.JSONObject

/**
 * Native role-based school workspace. Only backend-authenticated identities
 * determine available modules. No WebView, browser shell or embedded credentials.
 */
class MainActivity : Activity() {
    var user: JSONObject? = null
    var examBackGuard: (() -> Unit)? = null
    private var destination = "start"
    private var requestVersion = 0
    private val roleNames = mapOf(
        "platform_admin" to "Platform administrator", "principal" to "Principal",
        "class_teacher" to "Class teacher", "subject_teacher" to "Subject teacher",
        "librarian" to "Library manager", "fees_officer" to "Fees department",
        "student" to "Student", "parent" to "Parent / guardian"
    )
    private fun roleLabel(role:String)=roleNames[role] ?: "School member"
    private fun name()=user?.optString("name","Member").orEmpty().ifBlank{"Member"}
    private fun role()=user?.optString("role","").orEmpty()
    private fun forced()=user?.optBoolean("must_change_password",false)==true
    private fun success(status:Int)=status in 200..299

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Ui.theme(this)
        window.addFlags(WindowManager.LayoutParams.FLAG_DRAWS_SYSTEM_BAR_BACKGROUNDS)
        window.statusBarColor=Ui.CANVAS
        window.navigationBarColor=Ui.CANVAS
        @Suppress("DEPRECATION")
        window.decorView.systemUiVisibility=
            if(Ui.SURFACE==Color.WHITE) View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR or View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR else 0
        // Prevent retained screenshots and modern Recents thumbnails from
        // exposing student information or temporary account credentials.
        window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        showLogin()
        if(savedInstanceState != null){
            // Cookie remains memory-only across native activity recreation.
            val generation=requestVersion
            Api.call("GET","/api/auth/me"){res->
                if(generation==requestVersion && !isFinishing && success(res.status) && res.data is JSONObject){
                    user=res.data as JSONObject
                    if(forced())showPassword(true) else showHome()
                }
            }
        }
    }

    private fun contentWidth(parent:LinearLayout):Int =
        if(resources.configuration.screenWidthDp >= 700) Ui.dp(this,640) else ViewGroup.LayoutParams.MATCH_PARENT

    private fun mark():TextView = Ui.text(this,"O",22,Ui.ACCENT_TEXT,true).apply {
        gravity=Gravity.CENTER
        typeface=Ui.displayFont(this@MainActivity)
        background=Ui.round(Ui.BRAND,16f,null,this@MainActivity)
        layoutParams=LinearLayout.LayoutParams(Ui.dp(this@MainActivity,42),Ui.dp(this@MainActivity,42)).apply {
            marginEnd=Ui.dp(this@MainActivity,10)
        }
        contentDescription="ONE"
    }

    private fun heading(value:String,size:Int=24):TextView = Ui.text(this,value,size,Ui.INK,true).apply {
        if(Build.VERSION.SDK_INT>=28) isAccessibilityHeading=true
        typeface=Ui.displayFont(this@MainActivity)
        letterSpacing=-0.035f
    }

    private fun actionBar(back:Boolean):LinearLayout {
        val toolbar=Ui.row(this).apply {
            setPadding(Ui.dp(this@MainActivity,22),Ui.dp(this@MainActivity,10),Ui.dp(this@MainActivity,22),Ui.dp(this@MainActivity,10))
            setBackgroundColor(Ui.CANVAS)
        }
        if(back) {
            toolbar.addView(Ui.button(this,"‹",false){goBack()}.apply{
                setTextSize(29f);contentDescription="Back";setPadding(0,0,0,0)
                layoutParams=LinearLayout.LayoutParams(Ui.dp(this@MainActivity,48),Ui.dp(this@MainActivity,48))
            })
        }else{
            toolbar.addView(mark())
            toolbar.addView(Ui.text(this,"ONE",24,Ui.INK,true).apply{
                typeface=Ui.displayFont(this@MainActivity);letterSpacing=-.045f
                layoutParams=LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT,ViewGroup.LayoutParams.WRAP_CONTENT)
            })
        }
        toolbar.addView(View(this).apply{layoutParams=LinearLayout.LayoutParams(0,1,1f)})
        if(user!=null&&!forced()&&destination in setOf("home","tools")){
            toolbar.addView(Ui.button(this,name().trim().take(1).uppercase().ifBlank{"O"},false){showProfile()}.apply{
                contentDescription="Open account";setTextSize(18f);setPadding(0,0,0,0)
                background=Ui.ripple(this@MainActivity,Ui.SOFT,100f,Ui.LINE);setTextColor(Ui.BRAND)
                layoutParams=LinearLayout.LayoutParams(Ui.dp(this@MainActivity,48),Ui.dp(this@MainActivity,48))
            })
        }
        return toolbar
    }

    /** Fixed, accessible bottom navigation; not displayed during forms or exams. */
    private fun navigation():LinearLayout=Ui.row(this).apply{
        setPadding(Ui.dp(this@MainActivity,16),Ui.dp(this@MainActivity,12),Ui.dp(this@MainActivity,16),Ui.dp(this@MainActivity,9))
        setBackgroundColor(Ui.CANVAS)
        listOf("Home" to "home","Tools" to "tools","Account" to "profile").forEach{(title,target)->
            val active=destination==target
            addView(Ui.vertical(this@MainActivity).apply{
                gravity=Gravity.CENTER
                layoutParams=LinearLayout.LayoutParams(0,ViewGroup.LayoutParams.WRAP_CONTENT,1f)
                isClickable=true;isFocusable=true;isSelected=active
                contentDescription=title
                background=Ui.ripple(this@MainActivity,Ui.CANVAS,16f)
                addView(ModuleGlyph(this@MainActivity,title,Ui.MUTED,active).apply{
                    layoutParams=LinearLayout.LayoutParams(Ui.dp(this@MainActivity,54),Ui.dp(this@MainActivity,54))
                })
                addView(Ui.space(this@MainActivity,6))
                addView(Ui.text(this@MainActivity,title,12,if(active)Ui.INK else Ui.MUTED,active).apply{gravity=Gravity.CENTER})
                setOnClickListener{if(!active)when(target){"home"->showHome();"tools"->showTools();else->showProfile()}}
            })
        }
    }

    /** Creates one native scrolling screen; caller supplies its real controls. */
    fun screen(title:String,subtitle:String="",back:Boolean=true):LinearLayout {
        examBackGuard=null
        ChatRoom.close(this)
        BillingFlow.close(this)
        Ui.theme(this)
        val frame=Ui.vertical(this).apply {
            setBackgroundColor(Ui.CANVAS)
            layoutParams=ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,ViewGroup.LayoutParams.MATCH_PARENT)
        }
        // Support both edge-to-edge Android 15 and older decor-fitted layouts.
        if(Build.VERSION.SDK_INT>=35){
            frame.setOnApplyWindowInsetsListener{view,insets->
                val bars=insets.getInsets(android.view.WindowInsets.Type.systemBars())
                view.setPadding(bars.left,bars.top,bars.right,bars.bottom)
                insets
            }
        }
        frame.addView(actionBar(back))
        val scroll=ScrollView(this).apply {
            isFillViewport=true
            clipToPadding=false
            isVerticalScrollBarEnabled=false
            layoutParams=LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,0,1f)
        }
        val wrap=FrameLayout(this).apply {
            layoutParams=ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,ViewGroup.LayoutParams.WRAP_CONTENT)
        }
        val content=Ui.vertical(this).apply {
            val pad=Ui.dp(this@MainActivity,22)
            setPadding(pad,Ui.dp(this@MainActivity,14),pad,Ui.dp(this@MainActivity,30))
            layoutParams=FrameLayout.LayoutParams(contentWidth(this),ViewGroup.LayoutParams.WRAP_CONTENT,Gravity.TOP or Gravity.CENTER_HORIZONTAL)
        }
        content.addView(heading(title,32))
        if(subtitle.isNotBlank()){
            content.addView(Ui.space(this,7))
            content.addView(Ui.text(this,subtitle,14,Ui.MUTED))
        }
        content.addView(Ui.space(this,26))
        wrap.addView(content);scroll.addView(wrap);frame.addView(scroll)
        if(user!=null&&!forced()&&destination in setOf("home","tools","profile")){frame.addView(Ui.divider(this));frame.addView(navigation())}
        setContentView(frame)
        // Small, one-shot native animation with no perpetual animation while reading.
        if(Build.VERSION.SDK_INT < 26 || android.animation.ValueAnimator.areAnimatorsEnabled()){
            content.alpha=0.78f;content.translationY=Ui.dp(this,7).toFloat()
            content.animate().alpha(1f).translationY(0f).setDuration(220).start()
        }
        return content
    }

    fun toast(msg:String) {
        if(!isFinishing) Toast.makeText(this,msg.take(250),Toast.LENGTH_LONG).show()
    }

    private fun putLabel(parent:LinearLayout,label:String,hint:String,secret:Boolean=false):EditText {
        val title=Ui.text(this,label,13,Ui.INK,true)
        val input=Ui.input(this,hint,secret).apply{id=View.generateViewId()}
        title.labelFor=input.id
        parent.addView(title);parent.addView(Ui.space(this,7));parent.addView(input);parent.addView(Ui.space(this,15))
        return input
    }

    private fun setError(target:TextView,message:String?) {
        target.text=message.orEmpty()
        target.visibility=if(message.isNullOrBlank()) View.GONE else View.VISIBLE
    }

    private fun errorView():TextView=Ui.text(this,"",13,Ui.DANGER,true).apply{
        visibility=View.GONE
        accessibilityLiveRegion=View.ACCESSIBILITY_LIVE_REGION_POLITE
        setPadding(0,0,0,Ui.dp(this@MainActivity,12))
    }

    private fun showLogin(studentOnly:Boolean=false) {
        requestVersion++
        destination=if(studentOnly)"student_login" else "login";user=null
        val root=screen(
            if(studentOnly)"Student sign in" else "Welcome to ONE",
            if(studentOnly)"Access your class, lessons, exams and school notices." else "Your school, in one secure workspace.",
            studentOnly
        )
        val form=Ui.card(this);root.addView(form)
        form.addView(Ui.eyebrow(this,if(studentOnly)"STUDENT ACCOUNT" else "STAFF & GUARDIANS",Ui.BRAND))
        form.addView(Ui.space(this,20))
        form.addView(heading("Sign in",26));form.addView(Ui.space(this,18))
        val username=putLabel(form,"Username",if(studentOnly)"Student username" else "School username").apply {
            inputType=InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_NORMAL or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
            if(Build.VERSION.SDK_INT>=26)setAutofillHints(View.AUTOFILL_HINT_USERNAME)
        }
        val password=putLabel(form,"Password","Your password",true)
        val error=errorView();form.addView(error)
        lateinit var signIn:Button
        signIn=Ui.button(this,"Sign in securely",true){
            if(username.text.toString().isBlank()||password.text.isEmpty()){
                setError(error,"Enter your username and password.");return@button
            }
            val generation=++requestVersion
            signIn.isEnabled=false;signIn.text="Signing in…";setError(error,null)
            val body=JSONObject().put("username",username.text.toString()).put("password",password.text.toString())
            Api.call("POST","/api/auth/login",body){result->
                if(generation!=requestVersion||isFinishing)return@call
                signIn.isEnabled=true;signIn.text="Sign in securely"
                if(success(result.status)&&result.data is JSONObject){
                    val account=result.data as JSONObject
                    val isStudent=account.optString("role")=="student"
                    password.text.clear()
                    if(isStudent!=studentOnly){
                        user=null;signIn.isEnabled=false
                        // Login issued an opaque cookie; revoke it before allowing another attempt.
                        Api.call("POST","/api/auth/logout",JSONObject()){_->
                            if(generation==requestVersion&&!isFinishing){
                                Api.clearSession()
                                signIn.isEnabled=true
                                setError(error,if(isStudent)"Use Student sign in for this account." else "This is not a student account. Use staff & guardian sign in.")
                            }
                        }
                    }else{
                        user=account;username.text.clear()
                        if(forced())showPassword(true) else showHome()
                    }
                } else {password.text.clear();setError(error,result.error.orEmpty().ifBlank{"Unable to sign in. Check your credentials."})}
            }
        }
        form.addView(signIn)
        form.addView(Ui.space(this,15));form.addView(Ui.text(this,"Forgot your password? Ask your school principal or administrator.",12,Ui.MUTED))
        root.addView(Ui.space(this,20))
        val other=Ui.card(this);root.addView(other)
        other.addView(Ui.actionRow(this,if(studentOnly)"Staff & guardian sign in" else "Student sign in",
            if(studentOnly)"Use your school-issued staff or guardian account" else "Lessons, exams and class notices","Student"){Api.clearSession();showLogin(!studentOnly)})
        if(!studentOnly){
            root.addView(Ui.space(this,24))
            root.addView(Ui.section(this,"School registration"));root.addView(Ui.space(this,12))
            val enrollment=Ui.card(this);root.addView(enrollment)
            enrollment.addView(Ui.actionRow(this,"Register a new school","Choose a school plan","School"){Api.clearSession();showPlans()})
            enrollment.addView(Ui.divider(this))
            enrollment.addView(Ui.actionRow(this,"Resume application","Check a submitted registration","Documents"){Api.clearSession();showRecovery()})
            root.addView(Ui.space(this,12))
            val sandbox=Ui.card(this);root.addView(sandbox)
            sandbox.addView(Ui.eyebrow(this,"SANDBOX",Ui.GOLD));sandbox.addView(Ui.space(this,8))
            sandbox.addView(Ui.actionRow(this,"Try test school registration","No real money · use fictional details","Test"){Api.clearSession();showPlans(true)})
            sandbox.addView(Ui.divider(this))
            sandbox.addView(Ui.actionRow(this,"Resume test application","Restore a sandbox checkout","Documents"){Api.clearSession();showRecovery(true)})
        }
        root.addView(Ui.space(this,18))
        root.addView(Ui.text(this,"School accounts are issued only after authorized approval. Never share credentials.",12,Ui.MUTED).apply{gravity=Gravity.CENTER})
    }

    fun showPlans(testOnly:Boolean=false){
        requestVersion++;destination="plans"
        BillingFlow.plans(this,testOnly){plan->showRegistration(plan)}
    }
    private fun showRecovery(testOnly:Boolean=false){
        requestVersion++;destination="recovery"
        BillingFlow.recovery(this,testOnly){id,token->showPayment(id,token,null,testOnly)}
    }
    private fun showPayment(id:String,token:String,plan:BillingPlan?,testOnly:Boolean=plan?.testOnly==true){
        requestVersion++;destination="payment"
        BillingFlow.payment(this,id,token,plan,testOnly)
    }
    fun confirmLeavePayment(){
        android.app.AlertDialog.Builder(this)
            .setTitle("Leave school application?")
            .setMessage("Save your private recovery reference and token first. They are kept only in memory and will be cleared when you leave.")
            .setNegativeButton("Stay",null)
            .setPositiveButton("Leave"){_,_->showLogin()}
            .show()
    }

    private fun showRegistration(plan:BillingPlan) {
        requestVersion++;destination=if(plan.testOnly)"register_test" else "register"
        val root=screen(if(plan.testOnly)"Test school registration" else "Register your school",
            if(plan.testOnly)"Use synthetic school details only. Test checkout will not charge real money."
            else "Institution details for the selected school plan.")
        root.addView(BillingFlow.summary(this,plan))
        root.addView(Ui.space(this,12))
        root.addView(Ui.button(this,"Change school plan",false){showPlans(plan.testOnly)})
        root.addView(Ui.space(this,12))
        val form=Ui.card(this);root.addView(form)
        val school=putLabel(form,"School name","Official school name")
        val board=putLabel(form,"Education board","State Board / CBSE / ICSE")
        val address=putLabel(form,"School address","Street, city and state")
        val udise=putLabel(form,"UDISE+ code (optional)","11-digit school code").apply{inputType=InputType.TYPE_CLASS_NUMBER}
        val principal=putLabel(form,"Principal’s full name","Principal name")
        val email=putLabel(form,"Official contact email","school@example.in").apply{inputType=InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS}
        val phone=putLabel(form,"Contact phone (optional)","+91").apply{inputType=InputType.TYPE_CLASS_PHONE}
        form.addView(Ui.text(this,"Use only official school contact details. School activation requires verified payment and administrator approval.",12,Ui.MUTED));form.addView(Ui.space(this,12))
        val error=errorView();form.addView(error)
        lateinit var submit:Button
        submit=Ui.button(this,"Register & continue to payment",true){
            val required=listOf(school,board,address,principal,email)
            if(required.any { it.text.toString().isBlank() }){
                setError(error,"Complete the required fields.");return@button
            }
            if(udise.text.isNotEmpty()&&!udise.text.toString().matches(Regex("[0-9]{11}"))){
                setError(error,"UDISE+ must have 11 digits.");return@button
            }
            val generation=++requestVersion
            val body=JSONObject().put("name",school.text.toString().trim()).put("board",board.text.toString().trim())
                .put("address",address.text.toString().trim()).put("principal_name",principal.text.toString().trim())
                .put("email",email.text.toString().trim()).put("plan",plan.id)
            if(plan.testOnly)body.put("expected_mode","test")
            if(udise.text.isNotEmpty())body.put("udise_code",udise.text.toString())
            if(phone.text.isNotEmpty())body.put("phone",phone.text.toString().trim())
            submit.isEnabled=false;submit.text="Submitting…";setError(error,null)
            fun submitRegistration(){
            Api.call("POST","/api/registrations",body){res->
                if(generation!=requestVersion||isFinishing)return@call
                submit.isEnabled=true;submit.text="Register & continue to payment"
                if(success(res.status)){
                    required.forEach{it.text.clear()};udise.text.clear();phone.text.clear()
                    val result=res.data as? JSONObject
                    val id=result?.optString("id").orEmpty()
                    val token=result?.optString("payment_token").orEmpty()
                    if(id.isNotBlank()&&token.isNotBlank()){
                        showPayment(id,token,plan)
                    }else{
                        // Do not attempt to charge or claim activation without the
                        // server-issued private payment capability.
                        submit.isEnabled=false
                        setError(error,"Application received but payment details are unavailable. Contact the school platform administrator with reference: "+id)
                    }
                }else setError(error,res.error.orEmpty().ifBlank{"Unable to submit. Please try again."})
            }
            }
            if(plan.testOnly){
                submit.text="Verifying test mode…"
                Api.call("GET","/api/billing/plans"){check->
                    if(generation!=requestVersion||isFinishing)return@call
                    val state=check.data as? JSONObject
                    if(check.status in 200..299 && state?.optString("mode")=="test" && state?.optBoolean("available",false)==true){
                        submit.text="Submitting test application…"
                        submitRegistration()
                    }else{
                        submit.isEnabled=true;submit.text="Register & continue to payment"
                        setError(error,"Test mode is not available on the server. No registration was submitted.")
                    }
                }
            }else submitRegistration()
        }
        form.addView(submit)
    }

    private data class ToolTile(val title:String,val subtitle:String,val feature:String?,val accent:Int,val open:()->Unit)
    private var featureReturnDestination="home"
    private fun toolColor(title:String):Int=when{
        title.contains("fee",true)->Ui.GOLD
        title.contains("exam",true)||title.contains("result",true)||title.contains("grade",true)->Ui.LILAC
        title.contains("library",true)||title.contains("timetable",true)->Ui.BLUE
        else->Ui.BRAND
    }
    private fun toolsForAccount():List<ToolTile>{
        val pages=pagesFor(role())
        val order=when(role()){
            "student"->listOf("Examinations","Announcements","Timetable","Assignments","Published results","Attendance","Student profile","Classes & subjects")
            "principal"->listOf("Students","Attendance","Staff accounts","Announcements","Classes & subjects","Examinations")
            "class_teacher","subject_teacher"->listOf("Attendance","Timetable","Assignments","Examinations","Announcements")
            else->emptyList()
        }
        val ordered=if(order.isEmpty())pages else pages.sortedBy{p->order.indexOf(p.title).let{if(it<0)order.size else it}}
        val tiles=ordered.map{p->ToolTile(p.title,p.actions.size.toString()+" "+(if(p.actions.size==1)"action" else "actions"),pageFeature(p),toolColor(p.title)){showPage(p)}}
        return if(ChatRoom.allowed(role()))tiles+ToolTile("Class conversations","Your class group","chat",Ui.BLUE){showChatRooms()} else tiles
    }
    private fun tile(item:ToolTile):LinearLayout=Ui.card(this).apply{
        minimumHeight=Ui.dp(this@MainActivity,148)
        background=Ui.ripple(this@MainActivity,Ui.SURFACE,24f,Ui.LINE)
        isClickable=true;isFocusable=true
        setOnClickListener{item.open()}
        addView(ModuleGlyph(this@MainActivity,item.title,item.accent).apply{
            layoutParams=LinearLayout.LayoutParams(Ui.dp(this@MainActivity,46),Ui.dp(this@MainActivity,46))
        })
        addView(Ui.space(this@MainActivity,18))
        addView(Ui.text(this@MainActivity,item.title,17,Ui.INK,true).apply{letterSpacing=-.02f})
        addView(Ui.space(this@MainActivity,6))
        addView(Ui.text(this@MainActivity,item.subtitle,12,Ui.MUTED))
    }
    private fun tileGrid(container:LinearLayout,items:List<ToolTile>,searching:Boolean=false){
        container.removeAllViews()
        if(items.isEmpty()){
            container.addView(Ui.card(this).apply{
                addView(Ui.text(this@MainActivity,if(searching)"No matching tools" else "No tools are available",17,Ui.INK,true))
                addView(Ui.space(this@MainActivity,6))
                addView(Ui.text(this@MainActivity,if(searching)"Try a different search term." else "Contact your school administrator to check account access.",13,Ui.MUTED))
            })
            return
        }
        val columns=if(resources.configuration.screenWidthDp<340||resources.configuration.fontScale>1.25f)1 else 2
        items.chunked(columns).forEachIndexed{index,pair->
            if(index>0)container.addView(Ui.space(this,12))
            val row=Ui.row(this).apply{gravity=Gravity.TOP}
            pair.forEachIndexed{i,item->
                row.addView(tile(item).apply{
                    layoutParams=LinearLayout.LayoutParams(0,ViewGroup.LayoutParams.WRAP_CONTENT,1f).apply{
                        if(i>0)marginStart=Ui.dp(this@MainActivity,12)
                    }
                })
            }
            container.addView(row)
        }
    }
    private fun addPlanDetails(card:LinearLayout,data:JSONObject){
        card.removeAllViews()
        val plan=data.optString("plan","legacy")
        card.addView(Ui.eyebrow(this,"YOUR SCHOOL PLAN",Ui.BRAND))
        card.addView(Ui.space(this,10))
        card.addView(heading(if(plan=="legacy")"Existing school" else plan.replaceFirstChar{it.uppercase()},25))
        card.addView(Ui.space(this,6))
        card.addView(Ui.text(this,"School-wide access · no individual payment",13,Ui.MUTED))
        val limits=data.optJSONObject("limits")
        val usage=data.optJSONObject("usage")
        val labels=mapOf("students" to "Students","classes" to "Classes","staff" to "Staff","logical_storage_bytes" to "Record storage")
        limits?.let { values ->
            for((key,label) in labels){
                if(values.isNull(key)||!values.has(key))continue
                val max=values.optLong(key)
                val used=if(usage!=null&&usage.has(key))usage.optLong(key) else null
                fun fmt(v:Long)=if(key=="logical_storage_bytes")String.format(java.util.Locale.US,"%.1f MiB",v/1048576.0) else v.toString()
                card.addView(Ui.space(this,12))
                val row=Ui.row(this)
                row.addView(Ui.text(this,label,13,Ui.MUTED).apply{layoutParams=LinearLayout.LayoutParams(0,ViewGroup.LayoutParams.WRAP_CONTENT,1f)})
                row.addView(Ui.text(this,(used?.let{fmt(it)+" / "}?:"")+fmt(max),13,Ui.INK,true).apply{
                    layoutParams=LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT,ViewGroup.LayoutParams.WRAP_CONTENT)
                })
                card.addView(row)
                if(used!=null&&max>0){
                    val progress=android.widget.ProgressBar(this,null,android.R.attr.progressBarStyleHorizontal).apply{
                        this.max=1000;this.progress=(used.toDouble()/max.toDouble()*1000).coerceIn(0.0,1000.0).toInt()
                        progressTintList=android.content.res.ColorStateList.valueOf(Ui.BRAND)
                        progressBackgroundTintList=android.content.res.ColorStateList.valueOf(Ui.LINE)
                        layoutParams=LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,Ui.dp(this@MainActivity,6))
                        contentDescription=label+" usage"
                    }
                    card.addView(Ui.space(this,6));card.addView(progress)
                }
            }
        }
    }
    fun showHome(){showWorkspace(false)}
    private fun showTools(){showWorkspace(true)}
    private fun showWorkspace(all:Boolean){
        val current=user?:return showLogin()
        if(forced())return showPassword(true)
        requestVersion++;destination=if(all)"tools" else "home"
        val date=java.time.LocalDate.now().format(java.time.format.DateTimeFormatter.ofPattern("EEEE, d MMMM",java.util.Locale.ENGLISH))
        val root=screen(if(all)"Your tools" else "Hi, "+name().trim().substringBefore(" "),
            if(all)roleLabel(role())+" workspace" else date,false)
        val scoped=role()!="platform_admin"&&current.optString("school_id").isNotBlank()
        val items=toolsForAccount()
        var visible=if(scoped) emptyList<ToolTile>() else items
        var query=""
        val grid=Ui.vertical(this)
        val count=heading("—",42)
        val planCard=if(scoped&&!all) Ui.card(this).apply{
            addView(Ui.eyebrow(this@MainActivity,"YOUR SCHOOL PLAN",Ui.BRAND));addView(Ui.space(this@MainActivity,9))
            addView(Ui.text(this@MainActivity,"Checking access…",14,Ui.MUTED))
        } else null
        fun updateGrid(){
            val display=if(all)visible.filter{it.title.contains(query,true)} else visible.take(4)
            count.text=visible.size.toString()
            tileGrid(grid,display,all&&query.isNotBlank())
        }
        if(!all){
            val welcome=Ui.card(this).apply{
                val row=Ui.row(this@MainActivity)
                row.addView(Ui.eyebrow(this@MainActivity,roleLabel(role()),Ui.BRAND).apply{
                    layoutParams=LinearLayout.LayoutParams(0,ViewGroup.LayoutParams.WRAP_CONTENT,1f)
                })
                row.addView(ModuleGlyph(this@MainActivity,"School").apply{
                    layoutParams=LinearLayout.LayoutParams(Ui.dp(this@MainActivity,44),Ui.dp(this@MainActivity,44))
                })
                addView(row);addView(Ui.space(this@MainActivity,12));addView(count)
                addView(Ui.text(this@MainActivity,"Available tools",14,Ui.MUTED));addView(Ui.space(this@MainActivity,22))
                addView(Ui.button(this@MainActivity,"Explore your workspace  ›"){showTools()})
            }
            root.addView(welcome);root.addView(Ui.space(this,26))
            root.addView(Ui.section(this,if(role()=="student")"Your classroom" else "Quick actions"))
            root.addView(Ui.space(this,12))
        }else{
            val search=Ui.input(this,"Find a school tool").apply{
                inputType=InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
                addTextChangedListener(object:android.text.TextWatcher{
                    override fun beforeTextChanged(s:CharSequence?,start:Int,count:Int,after:Int){}
                    override fun onTextChanged(s:CharSequence?,start:Int,before:Int,count:Int){query=s?.toString()?.trim().orEmpty();updateGrid()}
                    override fun afterTextChanged(s:android.text.Editable?){}
                })
            }
            root.addView(search);root.addView(Ui.space(this,20))
        }
        root.addView(grid)
        if(planCard!=null){root.addView(Ui.space(this,24));root.addView(planCard)}
        if(scoped){
            grid.addView(Ui.text(this,"Checking school access…",14,Ui.MUTED))
            // Build the grid after entitlement filtering to avoid blank or orphan cards.
            val token=requestVersion
            Api.call("GET","/api/school/entitlements"){res->
                if(token!=requestVersion||isFinishing||destination!=(if(all)"tools" else "home"))return@call
                val data=res.data as? JSONObject
                if(res.status in 200..299&&data!=null){
                    val features=data.optJSONObject("features")
                    visible=items.filter{it.feature==null||features?.optBoolean(it.feature,true)!=false}
                    planCard?.let{addPlanDetails(it,data)}
                    val locked=items.filter{it !in visible}.mapNotNull{it.feature}.distinct()
                    if(locked.isNotEmpty()&&planCard!=null){
                        planCard.addView(Ui.space(this,16));planCard.addView(Ui.text(this,"Some features are not included in this plan.",12,Ui.MUTED))
                    }
                }else{
                    // The old app allowed modules when plan lookup failed; the API
                    // still checks every request. Show the uncertainty explicitly.
                    visible=items
                    planCard?.removeAllViews();planCard?.addView(Ui.text(this,"School plan unavailable. Access will be checked by the server.",13,Ui.MUTED))
                }
                updateGrid()
            }
        }else updateGrid()
    }

    private fun pageFeature(page:PageSpec):String? {
        val features=page.actions.mapNotNull { action ->
            when {
                action.path.startsWith("/api/exams")||action.path.startsWith("/api/results")||action.path.startsWith("/api/grading")->"exams"
                action.path.startsWith("/api/fees")->"fees"
                action.path.startsWith("/api/library")->"library"
                action.path.startsWith("/api/meetings")||action.path.startsWith("/api/calendar")->"meetings"
                action.path.startsWith("/api/announcements")->"notices"
                else->null
            }
        }.distinct()
        return features.singleOrNull()
    }

    fun pagesFor(role:String):List<PageSpec> =
        IdentityPages.pages(role)+AcademicPages.pages(role)+ExamPages.pages(role)+OperationsPages.pages(role)+CommunicationsPages.pages(role)

    fun showPage(page:PageSpec) {
        if(user==null)return showLogin()
        if(forced())return showPassword(true)
        if(destination in setOf("home","tools"))featureReturnDestination=destination
        requestVersion++;destination="feature"
        FeatureRenderer.show(this,page)
    }

    fun showChatRooms(){
        if(user==null||!ChatRoom.allowed(role()))return showHome()
        if(forced())return showPassword(true)
        if(destination in setOf("home","tools"))featureReturnDestination=destination
        requestVersion++;destination="chat_rooms"
        ChatRoom.showList(this)
    }

    fun showChatRoom(classId:String,name:String){
        if(user==null||!ChatRoom.allowed(role()))return showHome()
        if(forced())return showPassword(true)
        requestVersion++;destination="chat_room"
        ChatRoom.open(this,classId,name)
    }

    override fun onPause(){ChatRoom.pause(this);BillingFlow.pause(this);super.onPause()}
    override fun onResume(){super.onResume();ChatRoom.resume(this);BillingFlow.resume(this)}
    override fun onDestroy(){ChatRoom.close(this);BillingFlow.close(this);super.onDestroy()}

    private fun showProfile() {
        if(user==null)return showLogin()
        if(forced())return showPassword(true)
        requestVersion++;destination="profile"
        val root=screen("Your account","Manage your school identity.",false)
        val panel=Ui.card(this);root.addView(panel)
        panel.gravity=Gravity.CENTER_HORIZONTAL
        panel.addView(Ui.text(this,name().trim().take(1).uppercase().ifBlank{"O"},42,Ui.BRAND,true).apply{
            gravity=Gravity.CENTER
            background=Ui.round(Ui.SOFT,100f,Ui.LINE,this@MainActivity)
            layoutParams=LinearLayout.LayoutParams(Ui.dp(this@MainActivity,100),Ui.dp(this@MainActivity,100))
        })
        panel.addView(Ui.space(this,20))
        panel.addView(heading(name(),27).apply{gravity=Gravity.CENTER})
        panel.addView(Ui.space(this,7))
        panel.addView(Ui.text(this,roleLabel(role()),14,Ui.BRAND,true).apply{gravity=Gravity.CENTER})
        panel.addView(Ui.space(this,24));panel.addView(Ui.divider(this));panel.addView(Ui.space(this,16))
        panel.addView(Ui.eyebrow(this,"Username"));panel.addView(Ui.space(this,5))
        panel.addView(Ui.text(this,user?.optString("username").orEmpty(),17,Ui.INK,true))
        root.addView(Ui.space(this,26));root.addView(Ui.section(this,"Account & security"));root.addView(Ui.space(this,12))
        val settings=Ui.card(this);root.addView(settings)
        settings.addView(Ui.actionRow(this,"Change password","Update your school credentials","Password"){showPassword(false)})
        settings.addView(Ui.divider(this))
        settings.addView(Ui.actionRow(this,"Sign out securely","Close the current school session","Sign out"){logout()})
        root.addView(Ui.space(this,18));root.addView(Ui.text(this,"Account access is restricted to your assigned school and role.",13,Ui.MUTED))
    }

    private fun showPassword(required:Boolean) {
        requestVersion++;destination="password"
        val root=screen("Choose a new password",if(required)"Your temporary password must be changed before continuing." else "Keep your school credentials secure.",!required)
        val form=Ui.card(this);root.addView(form)
        val current=putLabel(form,"Current password","Current password",true)
        val next=putLabel(form,"New password","At least 12 characters",true)
        val repeat=putLabel(form,"Confirm new password","Re-enter new password",true)
        val error=errorView();form.addView(error)
        lateinit var submit:Button
        submit=Ui.button(this,"Update password"){
            val newValue=next.text.toString()
            if(current.text.isEmpty()||newValue.length<12||newValue!=repeat.text.toString()){
                setError(error,"Enter the current password and two matching new passwords of at least 12 characters.");return@button
            }
            val generation=++requestVersion
            submit.isEnabled=false;submit.text="Updating…";setError(error,null)
            val body=JSONObject().put("current_password",current.text.toString()).put("new_password",newValue)
            Api.call("POST","/api/auth/password",body){res->
                if(generation!=requestVersion||isFinishing)return@call
                submit.isEnabled=true;submit.text="Update password"
                current.text.clear();next.text.clear();repeat.text.clear()
                if(success(res.status)&&res.data is JSONObject){
                    user=res.data as JSONObject;toast("Password updated.");showHome()
                }else if(res.status==401){Api.clearSession();showLogin()}
                else setError(error,res.error.orEmpty().ifBlank{"Unable to update password."})
            }
        }
        form.addView(submit)
        root.addView(Ui.space(this,12));root.addView(Ui.button(this,"Sign out",false){logout()})
    }

    fun logout() {
        pendingCsv=null
        val generation=++requestVersion
        destination="logging_out";user=null
        Api.call("POST","/api/auth/logout",JSONObject()){_ ->
            Api.clearSession()
            if(generation==requestVersion && !isFinishing){
                showLogin();toast("Signed out")
            }
        }
        val root=screen("Signing out","Closing your school session.",false)
        root.addView(Ui.text(this,"Please wait…",14,Ui.MUTED))
    }

    private fun goBack() {
        examBackGuard?.let{ it(); return }
        when(destination){
            "plans","recovery","registered"->showLogin()
            "register"->showPlans()
            "register_test"->showPlans(true)
            "payment"->confirmLeavePayment()
            "student_login"->{Api.clearSession();showLogin()}
            "chat_rooms"->if(featureReturnDestination=="tools")showTools() else showHome()
            "chat_room"->showChatRooms()
            "feature"->if(featureReturnDestination=="tools")showTools() else showHome()
            "tools","profile"->showHome()
            "password"->if(forced())logout() else showProfile()
            "logging_out"->Unit
            "home","login"->super.onBackPressed()
            else->if(user==null)showLogin() else showHome()
        }
    }
    private var pendingCsv:String?=null
    fun exportCsv(csv:String) {
        if(csv.toByteArray(Charsets.UTF_8).size>8*1024*1024){toast("Export is too large. Narrow the filter.");return}
        pendingCsv=csv
        try {
            val intent=android.content.Intent(android.content.Intent.ACTION_CREATE_DOCUMENT).apply {
                addCategory(android.content.Intent.CATEGORY_OPENABLE);type="text/csv"
                putExtra(android.content.Intent.EXTRA_TITLE,"ONE-roster.csv")
            }
            startActivityForResult(intent,7301)
        }catch(_:Exception){pendingCsv=null;toast("No file provider available.")}
    }
    @Deprecated("Native document picker callback")
    override fun onActivityResult(requestCode:Int,resultCode:Int,data:android.content.Intent?) {
        super.onActivityResult(requestCode,resultCode,data)
        if(requestCode==7301) {
            val csv=pendingCsv;pendingCsv=null
            if(resultCode==android.app.Activity.RESULT_OK && csv!=null && data?.data!=null && user!=null) {
                try {
                    contentResolver.openOutputStream(data.data!!,"w")?.use{it.write(csv.toByteArray(Charsets.UTF_8))}
                        ?:throw java.io.IOException()
                    toast("CSV saved to your chosen location.")
                }catch(_:Exception){toast("Could not save CSV.")}
            }
        }
    }

    @Deprecated("Native legacy back callback")
    override fun onBackPressed(){goBack()}
}
