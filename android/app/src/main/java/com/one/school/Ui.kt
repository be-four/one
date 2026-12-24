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
    var INK = Color.rgb(24, 39, 63); private set
    var MUTED = Color.rgb(91, 107, 129); private set
    var SURFACE = Color.WHITE; private set
    var CANVAS = Color.rgb(246, 248, 252); private set
    var BRAND = Color.rgb(40, 88, 217); private set
    var LINE = Color.rgb(219, 227, 239); private set
    var DANGER = Color.rgb(174, 44, 59); private set
    var SOFT = Color.rgb(232, 239, 255); private set
    var ACCENT_TEXT = Color.WHITE; private set
    var SUCCESS = Color.rgb(0, 124, 93); private set
    private var regular:Typeface?=null
    private var strong:Typeface?=null
    private var display:Typeface?=null
    private fun type(context:Context,name:String,fallback:String)=try{Typeface.createFromAsset(context.assets,"fonts/"+name+".ttf")}catch(_:Exception){Typeface.create(fallback,Typeface.NORMAL)}
    fun displayFont(context:Context):Typeface=display?:type(context,"manrope-700Bold","sans-serif-bold").also{display=it}
    fun theme(context: Context) {
        if(regular==null) regular=type(context,"inter-400Regular","sans-serif")
        if(strong==null) strong=type(context,"inter-700Bold","sans-serif-medium")
        val dark = (context.resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES
        INK = Color.parseColor(if(dark) "#ECF2FF" else "#18273F")
        MUTED = Color.parseColor(if(dark) "#B4C2D9" else "#5B6B81")
        SURFACE = Color.parseColor(if(dark) "#18263D" else "#FFFFFF")
        CANVAS = Color.parseColor(if(dark) "#101B2D" else "#F6F8FC")
        BRAND = Color.parseColor(if(dark) "#A0B8FF" else "#2858D9")
        LINE = Color.parseColor(if(dark) "#34465E" else "#DBE3EF")
        DANGER = Color.parseColor(if(dark) "#FFACB4" else "#AE2C3B")
        SOFT = Color.parseColor(if(dark) "#293F6B" else "#E8EFFF")
        ACCENT_TEXT = Color.parseColor(if(dark) "#102442" else "#FFFFFF")
        SUCCESS = Color.parseColor(if(dark) "#84D9BD" else "#007C5D")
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
        RippleDrawable(ColorStateList.valueOf(if(color==BRAND) 0x35FFFFFF else 0x182858D9), round(color,radius,stroke,context), null)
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
            setTextSize(TypedValue.COMPLEX_UNIT_SP,14f)
            typeface=strong?:Typeface.DEFAULT_BOLD
            setTextColor(if(primary) ACCENT_TEXT else INK)
            background=ripple(context,if(primary) BRAND else SURFACE,14f,if(primary) null else LINE)
            stateListAnimator=null
            minHeight=dp(context,50)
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
            background=round(SURFACE,12f,LINE,context)
            minHeight=dp(context,52)
            layoutParams=LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,ViewGroup.LayoutParams.WRAP_CONTENT)
            setSelectAllOnFocus(false)
            contentDescription=hint
            if(secret) importantForAutofill=View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS
        }
    fun card(context:Context):LinearLayout = vertical(context).apply {
        background=round(SURFACE,18f,LINE,context)
        val pad=dp(context,16)
        setPadding(pad,pad,pad,pad)
    }
}

/** Lightweight native vector glyph with no bitmap/third-party icon dependency. */
class ModuleGlyph(context: Context, private val label: String) : View(context) {
    private val paint=android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG).apply {
        color=Ui.BRAND
        style=android.graphics.Paint.Style.STROKE
        strokeWidth=1.8f
        strokeCap=android.graphics.Paint.Cap.ROUND
        strokeJoin=android.graphics.Paint.Join.ROUND
    }
    init {
        background=Ui.round(Ui.SOFT,12f,null,context)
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
