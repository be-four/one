package com.one.school

import android.app.AlertDialog
import android.content.ClipData
import android.content.ClipDescription
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.PersistableBundle
import android.view.View
import android.widget.Button
import android.widget.LinearLayout
import org.json.JSONArray
import org.json.JSONObject
import java.math.BigDecimal
import java.net.URI
import java.text.NumberFormat
import java.util.Locale

data class BillingPlan(val id:String,val name:String,val amount:Long,val currency:String,
                       val limits:JSONObject,val mode:String,val available:Boolean,val testOnly:Boolean=false)

/** School registration only; no individual learner or staff payment flow. */
object BillingFlow {
    private var current:PaymentSession?=null
    private var listOwner:MainActivity?=null
    private var listGeneration=0
    fun close(activity:MainActivity){
        if(current?.activity===activity){current?.close();current=null}
        if(listOwner===activity){listOwner=null;listGeneration++}
    }
    fun pause(activity:MainActivity){if(current?.activity===activity)current?.pause()}
    fun resume(activity:MainActivity){if(current?.activity===activity)current?.resume()}
    private fun price(amount:Long,currency:String):String {
        val value=BigDecimal.valueOf(amount,2)
        if(currency=="INR")return NumberFormat.getCurrencyInstance(Locale("en","IN")).format(value)
        return "$currency "+value.toPlainString()
    }
    private fun modeText(mode:String,available:Boolean):String=when{
        !available || mode !in setOf("live","test")->"Payments unavailable · no charge can be made"
        mode=="test"->"TEST MODE · simulated payments only"
        else->"Live school checkout · Razorpay"
    }
    private fun modeColor(mode:String,available:Boolean)=if(mode=="live"&&available)Ui.SUCCESS else Ui.MUTED

    fun plans(activity:MainActivity,testOnly:Boolean=false,onSelected:(BillingPlan)->Unit){
        val root=activity.screen(if(testOnly)"Test school plans" else "Choose a school plan",
            if(testOnly)"Sandbox checkout only. Live payments are blocked in this flow."
            else "One institution, one plan. All authorized staff, pupils and guardians are included.")
        val box=Ui.card(activity);root.addView(box)
        box.addView(Ui.text(activity,"Loading school plans…",14,Ui.MUTED))
        listOwner=activity;val token=++listGeneration
        Api.call("GET","/api/billing/plans"){res->
            if(token!=listGeneration||listOwner!==activity||activity.isFinishing||!root.isAttachedToWindow)return@call
            val data=res.data as? JSONObject
            box.removeAllViews()
            if(res.status !in 200..299||data==null){
                box.addView(Ui.text(activity,res.error?:"Plans are unavailable. Please try again.",14,Ui.DANGER))
                box.addView(Ui.space(activity));box.addView(Ui.button(activity,"Retry"){activity.showPlans(testOnly)});return@call
            }
            val mode=data.optString("mode","disabled")
            val available=data.optBoolean("available",false)
            val testReady=mode=="test"&&available
            box.addView(Ui.text(activity,if(testOnly && !testReady)"TEST MODE UNAVAILABLE · live checkout blocked" else modeText(mode,available),12,
                if(testOnly && !testReady)Ui.DANGER else modeColor(mode,available),true))
            box.addView(Ui.space(activity,8))
            box.addView(Ui.text(activity,if(available)"Payment is completed only on Razorpay's hosted page. The school is activated after verification and administrator approval."
                else "You can record your application, but payment and activation must wait until the gateway is available. Do not send money elsewhere.",14,Ui.MUTED))
            if(testOnly){
                box.addView(Ui.space(activity,8))
                box.addView(Ui.text(activity,if(testReady)"Server test mode verified. Use fictional institution details only." else "The server is not currently available in test mode. You cannot register or pay in this sandbox flow.",13,Ui.MUTED))
                box.addView(Ui.space(activity,8))
                box.addView(Ui.button(activity,"Refresh test mode",false){activity.showPlans(true)})
            }
            val plans=data.optJSONArray("plans")?:JSONArray()
            if(plans.length()==0){root.addView(Ui.space(activity));root.addView(Ui.text(activity,"No school plans are available.",14,Ui.MUTED))}
            for(i in 0 until plans.length()){
                val item=plans.optJSONObject(i)?:continue
                val id=item.optString("id")
                val amount=item.optLong("amount_paise",-1)
                val currency=item.optString("currency","INR")
                if(id.isBlank()||amount<0||currency!="INR")continue
                val plan=BillingPlan(id,item.optString("name",id),amount,currency,item.optJSONObject("limits")?:JSONObject(),mode,available,testOnly)
                val card=summary(activity,plan)
                card.addView(Ui.space(activity,14))
                card.addView(Ui.button(activity,if(testOnly)"Test "+plan.name else "Select "+plan.name,true){
                    if(!testOnly||testReady)onSelected(plan)
                }.apply{isEnabled=!testOnly||testReady})
                root.addView(Ui.space(activity,12));root.addView(card)
            }
        }
    }
    fun summary(activity:MainActivity,plan:BillingPlan):LinearLayout=Ui.card(activity).apply{
        background=Ui.round(Ui.SURFACE,24f,Ui.LINE,activity)
        addView(Ui.eyebrow(activity,when(plan.id){"starter"->"STARTER";"essential"->"ESSENTIAL";"premium"->"PREMIUM";else->"SCHOOL PLAN"},when(plan.id){"essential"->Ui.BLUE;"premium"->Ui.LILAC;else->Ui.BRAND}))
        addView(Ui.space(activity,14));addView(Ui.text(activity,price(plan.amount,plan.currency),42,Ui.INK,true).apply{typeface=Ui.displayFont(activity);letterSpacing=-.045f})
        addView(Ui.space(activity,5));addView(Ui.text(activity,"One school · "+plan.name,14,Ui.MUTED));addView(Ui.space(activity,18));addView(Ui.divider(activity));addView(Ui.space(activity,12))
        val labels=mapOf("students" to "Students","max_students" to "Students","staff" to "Staff accounts","max_staff" to "Staff accounts",
            "classes" to "Classes","max_classes" to "Classes","storage_mb" to "Storage (MB)")
        val keys=plan.limits.keys()
        while(keys.hasNext()){
            val key=keys.next();val value=plan.limits.opt(key)
            if(value is Number||value is String||value is Boolean){
                addView(Ui.space(activity,4))
                addView(Ui.text(activity,(labels[key]?:key.replace('_',' ').replaceFirstChar{it.uppercase()})+": "+value.toString(),13,Ui.MUTED))
            }
        }
        addView(Ui.space(activity,8));addView(Ui.text(activity,modeText(plan.mode,plan.available),12,modeColor(plan.mode,plan.available),true))
    }
    fun recovery(activity:MainActivity,testOnly:Boolean=false,onResume:(String,String)->Unit){
        val root=activity.screen(if(testOnly)"Resume test application" else "Resume your application",
            if(testOnly)"Use the private recovery details for your sandbox school. Live checkout is blocked."
            else "Use the private payment recovery token issued when your school registered.")
        val form=Ui.card(activity);root.addView(form)
        val reference=Ui.input(activity,"School registration reference")
        val token=Ui.input(activity,"Private payment recovery token",true)
        form.addView(reference);form.addView(Ui.space(activity,12));form.addView(token);form.addView(Ui.space(activity,14))
        form.addView(Ui.button(activity,"Check application status"){
            val id=reference.text.toString().trim();val secret=token.text.toString().trim()
            if(id.isBlank()||secret.isBlank()){activity.toast("Enter both recovery details.");return@button}
            reference.text.clear();token.text.clear();onResume(id,secret)
        })
        form.addView(Ui.space(activity,12));form.addView(Ui.text(activity,"Treat the token like a password. Never share it with anyone or paste it into a web address.",12,Ui.MUTED))
    }
    fun payment(activity:MainActivity,registration:String,secret:String,plan:BillingPlan?,testOnly:Boolean=plan?.testOnly==true){
        val root=activity.screen(if(testOnly)"Test school payment" else "School payment",
            if(testOnly)"Sandbox checkout only. No live payments can be opened."
            else "Your school application requires verified payment and administrator approval.")
        val session=PaymentSession(activity,root,registration,secret,plan,testOnly)
        current=session;session.start()
    }

    /** Strict allowlist; no arbitrary server-supplied redirect, credentials, custom schemes, or embedded web views. */
    private fun hostedCheckout(value:String):Uri?=try{
        val url=URI(value)
        val host=url.host?.lowercase(Locale.ROOT)
        if(url.scheme!="https"||host !in setOf("rzp.io","razorpay.com","pay.razorpay.com")||
            url.port!=-1||url.userInfo!=null||url.fragment!=null||url.rawPath.isNullOrBlank()||url.rawPath=="/"||
            value.any{it.isISOControl()}) null else Uri.parse(url.toASCIIString())
    }catch(_:Exception){null}

    private class PaymentSession(val activity:MainActivity,private val root:LinearLayout,
                                 private val registration:String,secret:String,plan:BillingPlan?,private var testOnly:Boolean){
        private var token=secret
        private val handler=Handler(Looper.getMainLooper())
        private var active=true;private var visible=true;private var generation=0;private var pending=false
        private var checkoutStarted=false;private var remainingPolls=0;private var wasPaused=false
        private var mode=plan?.mode?:"disabled";private var available=plan?.available?:false
        private var status="pending";private var statusVerified=false;private var amount=plan?.amount ?: -1L;private var currency=plan?.currency?:"INR"
        private var planName=plan?.name?:"School plan";private var planId=plan?.id.orEmpty()
        private val label=Ui.text(activity,"Checking verified payment status…",15,Ui.MUTED,true).apply{accessibilityLiveRegion=View.ACCESSIBILITY_LIVE_REGION_POLITE}
        private val priceLabel=Ui.text(activity,if(amount>=0)price(amount,currency) else "Checking amount…",30,Ui.INK,true)
        private val title=Ui.text(activity,planName,18,Ui.INK,true)
        private val modeLabel=Ui.text(activity,modeText(mode,available),12,modeColor(mode,available),true)
        private lateinit var checkout:Button
        private lateinit var refresh:Button
        private val poll=Runnable{refreshStatus()}
        private fun valid()=active&&visible&&!activity.isFinishing&&root.isAttachedToWindow
        private fun live(g:Int)=valid()&&generation==g
        private fun body()=JSONObject().put("registration_id",registration).put("token",token).apply{
            if(testOnly)put("expected_mode","test")
        }
        fun start(){
            val summary=Ui.card(activity).apply{
                background=Ui.round(Ui.SOFT,20f,null,activity)
                addView(Ui.text(activity,"APPLICATION PAYMENT",11,Ui.BRAND,true).apply{letterSpacing=.1f})
                addView(Ui.space(activity,8));addView(title);addView(Ui.space(activity,5));addView(priceLabel)
                addView(Ui.space(activity,8));addView(modeLabel);addView(Ui.space(activity,10));addView(label)
                addView(Ui.space(activity,12));addView(Ui.text(activity,"Registration reference",12,Ui.MUTED))
                addView(Ui.text(activity,registration,13,Ui.INK,true).apply{setTextIsSelectable(true)})
            }
            root.addView(summary);root.addView(Ui.space(activity,16))
            checkout=Ui.button(activity,"Continue to Razorpay"){openCheckout()}
            refresh=Ui.button(activity,"Refresh payment status",false){refreshStatus()}
            root.addView(checkout);root.addView(Ui.space(activity,10));root.addView(refresh);root.addView(Ui.space(activity,12))
            root.addView(Ui.button(activity,"Save recovery details",false){showRecovery()})
            root.addView(Ui.space(activity,12));root.addView(Ui.button(activity,"Return to sign in",false){activity.confirmLeavePayment()})
            root.addView(Ui.space(activity,14))
            root.addView(Ui.text(activity,"The app never collects card or UPI credentials. Complete payment only on the verified Razorpay page and return here. The server checks the payment, not a browser callback.",12,Ui.MUTED))
            controls();root.post{if(valid())loadPlans()}
        }
        private fun controls(){
            checkout.isEnabled=!pending&&statusVerified&&status!="paid"&&available&&mode in setOf("live","test")&&amount>=0&&(!testOnly||mode=="test")
            checkout.text=if(testOnly&&mode!="test")"Live checkout blocked" else if(mode=="test")"Open test checkout" else "Continue to Razorpay"
            if(testOnly&&mode!="test"){modeLabel.text="TEST FLOW · live checkout blocked";modeLabel.setTextColor(Ui.DANGER)}
            refresh.isEnabled=!pending
        }
        private fun loadPlans(){
            val g=generation
            Api.call("GET","/api/billing/plans"){r->
                if(!live(g))return@call
                val data=r.data as? JSONObject
                if(r.status in 200..299&&data!=null){
                    mode=data.optString("mode","disabled");available=data.optBoolean("available",false)
                    modeLabel.text=modeText(mode,available);modeLabel.setTextColor(modeColor(mode,available))
                    val rows=data.optJSONArray("plans")?:JSONArray()
                    for(i in 0 until rows.length()){
                        val p=rows.optJSONObject(i)?:continue
                        if(p.optString("id")==planId){planName=p.optString("name",planName);title.text=planName;break}
                    }
                }else{available=false;modeLabel.text=modeText("disabled",false)}
                refreshStatus()
            }
        }
        private fun refreshStatus(){
            if(!valid()||pending)return
            pending=true;controls();val g=generation
            Api.call("POST","/api/billing/status",body()){r->
                if(!live(g))return@call
                pending=false
                if(r.status in 200..299 && r.data is JSONObject && (r.data as JSONObject).optString("registration_id")==registration){
                    statusVerified=true;consume(r.data as JSONObject)
                }else{statusVerified=false;label.text=r.error?:"Status could not be verified. Try again.";label.setTextColor(Ui.DANGER)}
                controls()
                handler.removeCallbacks(poll)
                if(remainingPolls>0&&status!="paid"&&valid()){remainingPolls--;handler.postDelayed(poll,10_000L)}
            }
        }
        private fun consume(data:JSONObject){
            status=data.optString("payment_status","pending")
            if(data.optString("registration_mode")=="test"||data.optString("payment_mode")=="test")testOnly=true
            mode=data.optString("mode",mode);if(mode !in setOf("test","live"))available=false
            modeLabel.text=modeText(mode,available);modeLabel.setTextColor(modeColor(mode,available))
            val currentAmount=data.optLong("amount_paise",-1)
            val currentCurrency=data.optString("currency","INR")
            if(currentAmount>=0&&currentCurrency=="INR"){amount=currentAmount;currency=currentCurrency;priceLabel.text=price(amount,currency)}
            planId=data.optString("plan",planId)
            if(planName=="School plan"&&planId.isNotBlank()){title.text=planId.replaceFirstChar{it.uppercase()}}
            label.text=when(status){
                "paid"->if(mode=="test")"Test payment verified · awaiting review" else "Payment verified · awaiting school approval"
                "failed","expired","cancelled","canceled"->"Payment not completed · retry or check status"
                "partially_paid","partial","review"->"Payment requires review · awaiting verification"
                else->"Payment pending · no access granted yet"
            }
            label.setTextColor(if(status=="paid")Ui.SUCCESS else Ui.MUTED)
            if(status=="paid"){remainingPolls=0;handler.removeCallbacks(poll)}
        }
        private fun openCheckout(){
            if(!valid()||pending||!checkout.isEnabled)return
            pending=true;controls();val g=generation
            Api.call("POST","/api/billing/checkout",body()){r->
                if(!live(g))return@call
                pending=false
                val data=r.data as? JSONObject
                if(r.status !in 200..299||data==null||data.optString("registration_id")!=registration){
                    statusVerified=false;label.text=r.error?:"Checkout unavailable. Try again later.";label.setTextColor(Ui.DANGER);controls();return@call
                }
                consume(data);controls()
                if(testOnly&&data.optString("mode")!="test"){
                    activity.toast("Test mode changed. Live checkout is blocked.");return@call
                }
                if(status=="paid")return@call
                val uri=hostedCheckout(data.optString("payment_url"))
                if(uri==null){activity.toast("No verified Razorpay checkout link is available.");return@call}
                try{
                    checkoutStarted=true;remainingPolls=0
                    // No payment data enters this app; Android opens the official HTTPS checkout.
                    activity.startActivity(Intent(Intent.ACTION_VIEW,uri).addCategory(Intent.CATEGORY_BROWSABLE))
                }catch(_:Exception){
                    checkoutStarted=false;activity.toast("No browser is available for checkout.")
                }
            }
        }
        private fun showRecovery(){
            if(token.isBlank()||!valid())return
            val privateCode=Ui.text(activity,"Reference:\n$registration\n\nPrivate recovery token:\n$token",13,Ui.INK).apply{
                setTextIsSelectable(true);setPadding(Ui.dp(activity,20),Ui.dp(activity,12),Ui.dp(activity,20),Ui.dp(activity,12))
            }
            AlertDialog.Builder(activity).setTitle("Keep recovery details private")
                .setMessage("Save these details privately before leaving or paying. Anyone with the token can retrieve this application's payment status. Do not share it.")
                .setView(privateCode).setNegativeButton("Close",null)
                .setPositiveButton("Copy privately"){_,_->
                    val clipboard=activity.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                    val clip=ClipData.newPlainText("Private ONE recovery details","$registration\n$token")
                    if(Build.VERSION.SDK_INT>=33)clip.description.extras=PersistableBundle().apply{putBoolean(ClipDescription.EXTRA_IS_SENSITIVE,true)}
                    clipboard.setPrimaryClip(clip);activity.toast("Copied. Store privately and clear the clipboard after use.")
                }.show()
        }
        fun pause(){visible=false;wasPaused=true;generation++;pending=false;handler.removeCallbacks(poll)}
        fun resume(){
            if(!active)return
            visible=true
            if(wasPaused){
                wasPaused=false
                if(checkoutStarted){checkoutStarted=false;remainingPolls=6}
                root.post{if(valid())loadPlans()}
            }
        }
        fun close(){active=false;visible=false;generation++;handler.removeCallbacks(poll);token=""}
    }
}
