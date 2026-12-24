package com.one.school

import android.content.Context
import android.content.res.ColorStateList
import android.content.res.Configuration
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.RippleDrawable
import android.text.InputType
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView

/** Native design system. Semantic colors are chosen from the current system theme. */
object Ui {
    // ONE Night: neutral, low-glare surfaces and restrained, high-contrast green.
    var INK = Color.parseColor("#F7F8F6"); private set
    var MUTED = Color.parseColor("#A7AEAA"); private set
    var SURFACE = Color.parseColor("#171A18"); private set
    var CANVAS = Color.parseColor("#0C0E0D"); private set
    var BRAND = Color.parseColor("#BDEDC1"); private set
    var LINE = Color.parseColor("#2D3330"); private set
    var DANGER = Color.parseColor("#FFADA9"); private set
    var SOFT = Color.parseColor("#212B24"); private set
    var ACCENT_TEXT = Color.parseColor("#122516"); private set
    var SUCCESS = Color.parseColor("#7BDC9F"); private set
    val BLUE = Color.parseColor("#9DC6FF")
    val GOLD = Color.parseColor("#F3C48A")
    val LILAC = Color.parseColor("#C4B4F5")
    private var regular:Typeface?=null
    private var strong:Typeface?=null
    private var display:Typeface?=null
    private fun type(context:Context,name:String,fallback:String)=try{Typeface.createFromAsset(context.assets,"fonts/"+name+".ttf")}catch(_:Exception){Typeface.create(fallback,Typeface.NORMAL)}
    fun displayFont(context:Context):Typeface=display?:type(context,"manrope-700Bold","sans-serif-bold").also{display=it}
    fun theme(context: Context) {
        if(regular==null) regular=type(context,"inter-400Regular","sans-serif")
        if(strong==null) strong=type(context,"inter-700Bold","sans-serif-medium")
    }
    fun dp(context:Context,n:Float):Int = (n*context.resources.displayMetrics.density+.5f).toInt()
    fun dp(context:Context,n:Int):Int = dp(context,n.toFloat())
    fun round(color:Int,radius:Float,stroke:Int?=null,context:Context):GradientDrawable =
        GradientDrawable().apply {
            setColor(color); cornerRadius = dp(context,radius).toFloat()
            if(stroke != null) setStroke(dp(context,1),stroke)
        }
    fun round(color:Int,radius:Int,stroke:Int?=null,context:Context):GradientDrawable = round(color,radius.toFloat(),stroke,context)
    fun ripple(context:Context,color:Int,radius:Float,stroke:Int?=null):RippleDrawable =
        RippleDrawable(ColorStateList.valueOf(if(color==BRAND) 0x260C2010 else 0x20FFFFFF), round(color,radius,stroke,context), null)
    fun vertical(context:Context):LinearLayout = LinearLayout(context).apply {
        orientation = LinearLayout.VERTICAL
        layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,ViewGroup.LayoutParams.WRAP_CONTENT)
    }
    fun row(context:Context):LinearLayout = LinearLayout(context).apply {
        orientation = LinearLayout.HORIZONTAL
        gravity = Gravity.CENTER_VERTICAL
        layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,ViewGroup.LayoutParams.WRAP_CONTENT)
    }
    fun space(context:Context,height:Int=12):View = View(context).apply {
        layoutParams = LinearLayout.LayoutParams(1,dp(context,height))
        importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
    }
    fun text(context:Context,value:String,size:Float=16f,color:Int=INK,bold:Boolean=false):TextView =
        TextView(context).apply {
            text=value
            setTextSize(TypedValue.COMPLEX_UNIT_SP,size)
            setTextColor(color)
            typeface=if(bold) strong?:Typeface.DEFAULT_BOLD else regular?:Typeface.DEFAULT
            includeFontPadding=false
            setLineSpacing(dp(context,3).toFloat(),1f)
            breakStrategy=android.text.Layout.BREAK_STRATEGY_HIGH_QUALITY
            layoutParams=LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,ViewGroup.LayoutParams.WRAP_CONTENT)
        }
    fun text(context:Context,value:String,size:Int,color:Int=INK,bold:Boolean=false):TextView = text(context,value,size.toFloat(),color,bold)
    fun button(context:Context,label:String,primary:Boolean=true,onClick:()->Unit):Button =
        Button(context).apply {
            text=label
            isAllCaps=false
            setTextSize(TypedValue.COMPLEX_UNIT_SP,15f)
            typeface=strong?:Typeface.DEFAULT_BOLD
            setTextColor(if(primary) ACCENT_TEXT else INK)
            background=ripple(context,if(primary) BRAND else SURFACE,26f,if(primary) null else LINE)
            stateListAnimator=null
            minHeight=dp(context,52)
            setPadding(dp(context,16),dp(context,11),dp(context,16),dp(context,11))
            setOnClickListener { onClick() }
            layoutParams=LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,ViewGroup.LayoutParams.WRAP_CONTENT)
        }
    fun input(context:Context,hint:String,secret:Boolean=false):EditText =
        EditText(context).apply {
            this.hint=hint
            setHintTextColor(MUTED);setTextColor(INK);setTextSize(16f)
            typeface=regular?:Typeface.DEFAULT
            inputType=if(secret) InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
                else InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_SENTENCES
            setSingleLine(true)
            setPadding(dp(context,15),dp(context,12),dp(context,15),dp(context,12))
            background=round(CANVAS,16f,LINE,context)
            minHeight=dp(context,56)
            layoutParams=LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,ViewGroup.LayoutParams.WRAP_CONTENT)
            setSelectAllOnFocus(false)
            contentDescription=hint
            if(secret) importantForAutofill=View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS
        }
    fun card(context:Context):LinearLayout = vertical(context).apply {
        background=round(SURFACE,24f,LINE,context)
        val pad=dp(context,20)
        setPadding(pad,pad,pad,pad)
    }
    fun section(context:Context,title:String):TextView=text(context,title,21,INK,true).apply{
        typeface=displayFont(context);letterSpacing=-.03f
        if(android.os.Build.VERSION.SDK_INT>=28)isAccessibilityHeading=true
    }
    fun eyebrow(context:Context,title:String,color:Int=MUTED):TextView=text(context,title.uppercase(),11,color,true).apply{letterSpacing=.085f}
    fun divider(context:Context):View=View(context).apply{
        setBackgroundColor(LINE)
        layoutParams=LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,dp(context,1))
        importantForAccessibility=View.IMPORTANT_FOR_ACCESSIBILITY_NO
    }
    /** A single touch target with icon, title and optional secondary line. */
    fun actionRow(context:Context,title:String,subtitle:String="",glyph:String=title,onClick:()->Unit):LinearLayout=
        row(context).apply{
            background=ripple(context,SURFACE,18f,null)
            minimumHeight=dp(context,64)
            setPadding(dp(context,2),dp(context,9),dp(context,2),dp(context,9))
            isClickable=true;isFocusable=true
            setOnClickListener{onClick()}
            addView(ModuleGlyph(context,glyph).apply{
                layoutParams=LinearLayout.LayoutParams(dp(context,44),dp(context,44)).apply{marginEnd=dp(context,12)}
            })
            addView(vertical(context).apply{
                layoutParams=LinearLayout.LayoutParams(0,ViewGroup.LayoutParams.WRAP_CONTENT,1f)
                addView(text(context,title,16,INK,true))
                if(subtitle.isNotBlank()){addView(space(context,3));addView(text(context,subtitle,13,MUTED))}
            })
            addView(text(context,"›",23,MUTED).apply{
                gravity=Gravity.CENTER
                layoutParams=LinearLayout.LayoutParams(dp(context,26),ViewGroup.LayoutParams.WRAP_CONTENT)
            })
        }
}

/** Lightweight native vector glyph with no bitmap/third-party icon dependency. */
class ModuleGlyph(context: Context, private val label: String, private val accent: Int=Ui.BRAND, private val selected:Boolean=false) : View(context) {
    private val paint=android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG).apply {
        color=if(selected)Ui.ACCENT_TEXT else accent
        style=android.graphics.Paint.Style.STROKE
        strokeWidth=1.8f
        strokeCap=android.graphics.Paint.Cap.ROUND
        strokeJoin=android.graphics.Paint.Join.ROUND
    }
    init {
        background=Ui.round(if(selected)Ui.BRAND else Ui.SOFT,100f,null,context)
        importantForAccessibility=IMPORTANT_FOR_ACCESSIBILITY_NO
    }
    override fun onDraw(canvas: android.graphics.Canvas){
        super.onDraw(canvas)
        val scale=kotlin.math.min(width,height)*.55f/24f
        canvas.save()
        canvas.translate((width-24*scale)/2f,(height-24*scale)/2f)
        canvas.scale(scale,scale)
        fun line(x:Float,y:Float,x2:Float,y2:Float)=canvas.drawLine(x,y,x2,y2,paint)
        fun rect(x:Float,y:Float,x2:Float,y2:Float)=canvas.drawRoundRect(x,y,x2,y2,2f,2f,paint)
        fun circle(x:Float,y:Float,r:Float)=canvas.drawCircle(x,y,r,paint)
        fun path(vararg coords:Float){
            if(coords.size<4)return
            val p=android.graphics.Path();p.moveTo(coords[0],coords[1])
            for(i in 2 until coords.size step 2)p.lineTo(coords[i],coords[i+1])
            canvas.drawPath(p,paint)
        }
        when {
            label=="Home"->{path(3f,11f,12f,4f,21f,11f);path(5f,10f,5f,21f,10f,21f,10f,15f,14f,15f,14f,21f,19f,21f,19f,10f)}
            label=="Tools"->{rect(3f,3f,10f,10f);rect(14f,3f,21f,10f);rect(3f,14f,10f,21f);rect(14f,14f,21f,21f)}
            label.contains("chat",true)||label.contains("conversation",true)->{rect(3f,4f,21f,17f);path(7f,17f,5f,21f,12f,17f);line(7f,9f,17f,9f);line(7f,12f,14f,12f)}
            label.contains("password",true)||label.contains("sign out",true)->{rect(4f,10f,20f,21f);circle(12f,15f,1f);path(8f,10f,8f,7f,10f,3f,14f,3f,16f,7f,16f,10f)}
            label.contains("profile",true)||label.contains("account",true)||label.contains("guardian",true)->{circle(12f,7f,4f);path(4f,21f,4f,17f,7f,13f,17f,13f,20f,17f,20f,21f)}
            label.contains("exam",true)||label.contains("test",true)->{rect(5f,3f,19f,21f);path(8f,9f,10f,11f,13f,7f);line(8f,15f,16f,15f)}
            label.contains("fee",true)->{rect(3f,5f,21f,19f);line(3f,10f,21f,10f);line(7f,15f,12f,15f)}
            label.contains("library",true)->{rect(3f,4f,9f,20f);rect(10f,4f,16f,20f);path(18f,4f,21f,4f,23f,19f,20f,20f,18f,4f)}
            label.contains("meet",true)->{rect(3f,5f,16f,19f);path(16f,10f,21f,7f,21f,17f,16f,14f)}
            label.contains("calendar",true)||label.contains("timetable",true)||label.contains("attendance",true)->{rect(3f,5f,21f,21f);line(3f,10f,21f,10f);line(8f,3f,8f,7f);line(16f,3f,16f,7f);path(7f,15f,10f,18f,17f,13f)}
            label.contains("result",true)||label.contains("mark",true)||label.contains("grading",true)->{path(4f,3f,4f,20f,21f,20f);line(8f,16f,8f,12f);line(13f,16f,13f,8f);line(18f,16f,18f,5f)}
            label.contains("account",true)||label.contains("student",true)||label.contains("staff",true)->{circle(12f,7f,4f);path(4f,21f,4f,17f,7f,13f,17f,13f,20f,17f,20f,21f)}
            label.contains("school",true)||label.contains("class",true)->{path(3f,10f,12f,4f,21f,10f,21f,20f,3f,20f,3f,10f);path(9f,20f,9f,14f,15f,14f,15f,20f)}
            label.contains("announc",true)->{path(3f,10f,9f,10f,21f,5f,21f,19f,9f,14f,3f,14f,3f,10f);path(7f,14f,9f,21f,13f,21f,11f,15f)}
            label.contains("audit",true)||label.contains("security",true)->{path(12f,3f,4f,6f,4f,13f,8f,18f,12f,22f,16f,18f,20f,13f,20f,6f,12f,3f);path(8f,12f,11f,15f,16f,9f)}
            else->{rect(5f,3f,19f,21f);line(8f,8f,16f,8f);line(8f,12f,16f,12f);line(8f,16f,13f,16f)}
        }
        canvas.restore()
    }
}
