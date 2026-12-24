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
        background=Ui.round(Ui.BRAND,12f,null,this@MainActivity)
        layoutParams=LinearLayout.LayoutParams(Ui.dp(this@MainActivity,42),Ui.dp(this@MainActivity,42)).apply {
            marginEnd=Ui.dp(this@MainActivity,10)
        }
        contentDescription="ONE"
    }

    private fun heading(value:String,size:Int=24):TextView = Ui.text(this,value,size,Ui.INK,true).apply {
        if(Build.VERSION.SDK_INT>=28) isAccessibilityHeading=true
        letterSpacing=-0.025f
    }

    private fun actionBar(back:Boolean):LinearLayout {
        val toolbar=Ui.row(this).apply {
            setPadding(Ui.dp(this@MainActivity,18),Ui.dp(this@MainActivity,12),Ui.dp(this@MainActivity,18),Ui.dp(this@MainActivity,12))
            setBackgroundColor(Ui.CANVAS)
        }
        if(back) {
            val arrow=Ui.button(this,"‹",false){ goBack() }.apply {
                setTextSize(26f); contentDescription="Back"
                layoutParams=LinearLayout.LayoutParams(Ui.dp(this@MainActivity,48),Ui.dp(this@MainActivity,48)).apply{marginEnd=Ui.dp(this@MainActivity,10)}
                setPadding(0,0,0,0)
            }
            toolbar.addView(arrow)
        } else toolbar.addView(mark())
        val labels=Ui.vertical(this).apply {
            addView(Ui.text(this@MainActivity,"ONE",22,Ui.INK,true).apply{letterSpacing=-.055f})
            addView(Ui.text(this@MainActivity,"SCHOOL OPERATIONS",10,Ui.MUTED,true).apply{letterSpacing=.12f})
            layoutParams=LinearLayout.LayoutParams(0,ViewGroup.LayoutParams.WRAP_CONTENT,1f)
        }
        toolbar.addView(labels)
        if(user!=null&&!forced()){
            val initial=name().trim().take(1).uppercase().ifBlank{"O"}
            val profile=Ui.button(this,initial,false){ showProfile() }.apply {
                contentDescription="Open account"
                setTextSize(17f)
                setPadding(0,0,0,0)
                background=Ui.ripple(this@MainActivity,Ui.SOFT,14f)
                setTextColor(Ui.BRAND)
                layoutParams=LinearLayout.LayoutParams(Ui.dp(this@MainActivity,48),Ui.dp(this@MainActivity,48))
            }
            toolbar.addView(profile)
        }
        return toolbar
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
        val rule=View(this).apply {
            setBackgroundColor(Ui.LINE)
            layoutParams=LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,Ui.dp(this@MainActivity,1))
        }
        frame.addView(rule)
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
            val pad=Ui.dp(this@MainActivity,18)
            setPadding(pad,Ui.dp(this@MainActivity,24),pad,Ui.dp(this@MainActivity,30))
            layoutParams=FrameLayout.LayoutParams(contentWidth(this),ViewGroup.LayoutParams.WRAP_CONTENT,Gravity.TOP or Gravity.CENTER_HORIZONTAL)
        }
        content.addView(heading(title,30))
        if(subtitle.isNotBlank()){
            content.addView(Ui.space(this,7))
            content.addView(Ui.text(this,subtitle,14,Ui.MUTED))
        }
        content.addView(Ui.space(this,21))
        wrap.addView(content);scroll.addView(wrap);frame.addView(scroll)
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
        val intro=Ui.card(this).apply {
            background=Ui.round(Ui.SOFT,20f,null,this@MainActivity)
            addView(Ui.text(this@MainActivity,if(studentOnly)"ONE / STUDENT" else "ONE / WORKSPACE",11,Ui.BRAND,true).apply{letterSpacing=.10f})
            addView(Ui.space(this@MainActivity,9))
            addView(heading(if(studentOnly)"Your classroom, connected." else "A better school day.",23))
            addView(Ui.space(this@MainActivity,7))
            addView(Ui.text(this@MainActivity,if(studentOnly)"Use the student username and password provided by your school. You can only access your own records and assigned class." else "Staff, administrators and guardians can sign in with their individual school-issued credentials.",14,Ui.MUTED))
        }
        root.addView(intro);root.addView(Ui.space(this,18))
        val form=Ui.card(this);root.addView(form)
        form.addView(heading(if(studentOnly)"Student account" else "Staff & guardian sign in",22));form.addView(Ui.space(this,16))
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
        root.addView(Ui.space(this,14))
        if(studentOnly){
            root.addView(Ui.button(this,"Staff & guardian sign in",false){Api.clearSession();showLogin()})
        }else{
            root.addView(Ui.button(this,"Student sign in",false){Api.clearSession();showLogin(true)})
            root.addView(Ui.space(this,10))
            root.addView(Ui.button(this,"Register a new school",false){Api.clearSession();showPlans()})
            root.addView(Ui.space(this,10))
            root.addView(Ui.button(this,"Try test school registration",false){Api.clearSession();showPlans(true)})
            root.addView(Ui.space(this,10))
            root.addView(Ui.button(this,"Resume school application",false){Api.clearSession();showRecovery()})
            root.addView(Ui.space(this,10))
            root.addView(Ui.button(this,"Resume test school application",false){Api.clearSession();showRecovery(true)})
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

    fun showHome() {
        val current=user ?: return showLogin()
        if(forced())return showPassword(true)
        requestVersion++;destination="home"
        val display=roleLabel(role())
        val isStudent=role()=="student"
        val root=screen(if(isStudent)"My classroom" else "Overview",if(isStudent)"Your school day, at a glance." else display+" workspace",false)
        val banner=Ui.card(this).apply {
            background=Ui.round(Color.rgb(23,50,83),20f,null,this@MainActivity)
            addView(Ui.text(this@MainActivity,if(isStudent)"STUDENT SPACE" else "YOUR SCHOOL DAY",11,0xFFAAC3F5.toInt(),true).apply{letterSpacing=.12f})
            addView(Ui.space(this@MainActivity,11))
            addView(Ui.text(this@MainActivity,"Hello, "+name()+".",27,Color.WHITE,true))
            addView(Ui.space(this@MainActivity,9))
            addView(Ui.text(this@MainActivity,if(isStudent)"Open your lessons, check notices and stay connected with your class." else "Every task, record and conversation, within your authorized school workspace.",14,0xFFCDDAEF.toInt()))
        }
        root.addView(banner);root.addView(Ui.space(this,22))
        val scoped=role()!="platform_admin" && current.optString("school_id").isNotBlank()
        val gatedCards=mutableListOf<Pair<String,LinearLayout>>()
        val planCard=if(scoped)Ui.card(this).apply{
            addView(Ui.text(this@MainActivity,"SCHOOL PLAN",11,Ui.BRAND,true))
            addView(Ui.space(this@MainActivity,7))
            addView(Ui.text(this@MainActivity,"Checking school access…",14,Ui.MUTED))
        }else null
        if(planCard!=null){root.addView(planCard);root.addView(Ui.space(this,12))}
        val allPages=pagesFor(current.optString("role"))
        val order=listOf("Examinations","Announcements","Timetable","Assignments","Published results","Attendance","Student profile","Classes & subjects")
        val pages=if(isStudent)allPages.sortedBy{p->order.indexOf(p.title).let{if(it<0)order.size else it}} else allPages
        if(ChatRoom.allowed(role())){
            val chat=Ui.card(this).apply{
                background=Ui.ripple(this@MainActivity,Ui.SOFT,16f,Ui.LINE)
                addView(Ui.text(this@MainActivity,"Class conversations",18,Ui.BRAND,true))
                addView(Ui.space(this@MainActivity,5))
                addView(Ui.text(this@MainActivity,"Messages and questions in your authorized class group.",13,Ui.INK))
                isClickable=true;isFocusable=true
                setOnClickListener{showChatRooms()}
                contentDescription="Open class conversations"
            }
            gatedCards.add("chat" to chat)
            root.addView(chat);root.addView(Ui.space(this,16))
        }
        root.addView(heading(if(isStudent)"Learning tools" else "Your tools",22))
        root.addView(Ui.space(this,6))
        root.addView(Ui.text(this,if(isStudent)"Exams, school announcements, assignments and your timetable." else "Choose a module to view and manage records.",13,Ui.MUTED))
        root.addView(Ui.space(this,15))
        if(pages.isEmpty()){
            val panel=Ui.card(this)
            panel.addView(Ui.text(this,"No modules are assigned to this account. Contact your administrator.",14,Ui.MUTED))
            root.addView(panel)
        }
        pages.forEach { page ->
            val panel=Ui.card(this).apply {
                background=Ui.ripple(this@MainActivity,Ui.SURFACE,16f,Ui.LINE)
                isClickable=true;isFocusable=true;setOnClickListener{showPage(page)}
                contentDescription=page.title
            }
            val row=Ui.row(this)
            val number=ModuleGlyph(this,page.title).apply{
                layoutParams=LinearLayout.LayoutParams(Ui.dp(this@MainActivity,46),Ui.dp(this@MainActivity,46)).apply{marginEnd=Ui.dp(this@MainActivity,12)}
            }
            val titles=Ui.vertical(this).apply{
                layoutParams=LinearLayout.LayoutParams(0,ViewGroup.LayoutParams.WRAP_CONTENT,1f)
                addView(Ui.text(this@MainActivity,page.title,16,Ui.INK,true))
                if(page.subtitle.isNotBlank()){addView(Ui.space(this@MainActivity,4));addView(Ui.text(this@MainActivity,page.subtitle,12,Ui.MUTED))}
            }
            val arrow=Ui.text(this,"›",25,Ui.MUTED).apply{
                gravity=Gravity.CENTER
                layoutParams=LinearLayout.LayoutParams(Ui.dp(this@MainActivity,30),ViewGroup.LayoutParams.WRAP_CONTENT)
            }
            row.addView(number);row.addView(titles);row.addView(arrow);panel.addView(row)
            pageFeature(page)?.let{gatedCards.add(it to panel)}
            root.addView(panel);root.addView(Ui.space(this,10))
        }
        root.addView(Ui.space(this,8))
        root.addView(Ui.button(this,"Account and security",false){showProfile()})
        if(planCard!=null){
            val token=requestVersion
            Api.call("GET","/api/school/entitlements"){res->
                if(token!=requestVersion||destination!="home"||isFinishing)return@call
                val data=res.data as? JSONObject
                planCard.removeAllViews()
                if(res.status !in 200..299||data==null){
                    planCard.addView(Ui.text(this,"School plan information unavailable. Access is checked by the server.",13,Ui.MUTED))
                    return@call
                }
                val plan=data.optString("plan","legacy")
                planCard.addView(Ui.text(this,"SCHOOL PLAN",11,Ui.BRAND,true))
                planCard.addView(Ui.space(this,5))
                planCard.addView(Ui.text(this,if(plan=="legacy")"Existing school" else plan.replaceFirstChar{it.uppercase()},21,Ui.INK,true))
                planCard.addView(Ui.text(this,"School-wide access · no individual payment",12,Ui.MUTED))
                val limits=data.optJSONObject("limits")
                val usage=data.optJSONObject("usage")
                val labels=mapOf("students" to "Students","classes" to "Classes","staff" to "Staff","logical_storage_bytes" to "Logical record storage")
                limits?.let { values ->
                    for((key,label) in labels){
                        if(values.isNull(key)||!values.has(key))continue
                        val max=values.optLong(key)
                        val used=if(usage!=null&&usage.has(key))usage.optLong(key) else null
                        fun fmt(v:Long)=if(key=="logical_storage_bytes")String.format(java.util.Locale.US,"%.1f MiB",v/1048576.0) else v.toString()
                        planCard.addView(Ui.space(this,5))
                        planCard.addView(Ui.text(this,label+": "+(used?.let{fmt(it)+" / "}?:"")+fmt(max),13,Ui.MUTED))
                    }
                }
                val features=data.optJSONObject("features")
                val locked=gatedCards.filter { (feature,_)->features?.optBoolean(feature,true)==false }
                locked.forEach { (_,card)->card.visibility=View.GONE;card.isEnabled=false }
                if(locked.isNotEmpty()){
                    val names=locked.map{it.first}.distinct().joinToString(", "){it.replaceFirstChar{c->c.uppercase()}}
                    planCard.addView(Ui.space(this,8))
                    planCard.addView(Ui.text(this,"Not included: "+names+". Contact your principal.",12,Ui.MUTED))
                }
            }
        }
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
        requestVersion++;destination="feature"
        FeatureRenderer.show(this,page)
    }

    fun showChatRooms(){
        if(user==null||!ChatRoom.allowed(role()))return showHome()
        if(forced())return showPassword(true)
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
        val root=screen("Your account","Personal account and session controls.")
        val panel=Ui.card(this);root.addView(panel)
        panel.addView(Ui.text(this,name(),24,Ui.INK,true));panel.addView(Ui.space(this,9))
        panel.addView(Ui.text(this,roleLabel(role()),15,Ui.BRAND,true))
        panel.addView(Ui.space(this,15));panel.addView(Ui.text(this,"Username",12,Ui.MUTED))
        panel.addView(Ui.text(this,user?.optString("username").orEmpty(),16,Ui.INK,true))
        root.addView(Ui.space(this,16));root.addView(Ui.button(this,"Change password",false){showPassword(false)})
        root.addView(Ui.space(this,12));root.addView(Ui.button(this,"Sign out securely",false){logout()})
        root.addView(Ui.space(this,16));root.addView(Ui.text(this,"Account access is restricted to the school and role assigned by the administrator.",12,Ui.MUTED))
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
            "chat_rooms"->showHome()
            "chat_room"->showChatRooms()
            "feature","profile"->showHome()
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
