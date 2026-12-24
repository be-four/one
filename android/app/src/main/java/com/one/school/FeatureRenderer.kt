package com.one.school

import android.app.AlertDialog
import android.app.DatePickerDialog
import android.content.Intent
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.net.Uri
import android.print.PrintManager
import android.print.PrintDocumentAdapter
import android.print.PrintAttributes
import android.print.PrintDocumentInfo
import android.graphics.pdf.PdfDocument
import android.graphics.Paint
import android.graphics.Color
import android.os.Bundle
import android.os.CancellationSignal
import android.os.ParcelFileDescriptor
import android.text.InputType
import android.view.View
import android.view.ViewGroup
import android.widget.*
import org.json.*
import java.net.URLEncoder
import java.time.LocalDate
import java.util.Locale
import java.util.UUID
import java.io.FileOutputStream

/** All feature screens are native View hierarchies. Descriptors define API routes,
 * not website markup. Record choices retain internal IDs rather than visible labels. */
object FeatureRenderer {
    private data class Binding(val field:FieldSpec,val read:()->Any?)
    private val variable = Regex("\\{([a-zA-Z0-9_]+)\\}")
    private fun enc(value:String)=URLEncoder.encode(value,"UTF-8").replace("+","%20")
    private fun pretty(s:String):String=s.replace("_"," ").replace("-"," ").replaceFirstChar { it.titlecase(Locale.getDefault()) }
    fun show(activity:MainActivity,page:PageSpec) {
        val v=activity.screen(page.title,page.subtitle)
        if (page.actions.isEmpty()) {
            v.addView(Ui.text(activity,"No available actions.",16,Ui.MUTED));return
        }
        // One compact list of actual actions, grouped by intent; no repeated CTA.
        val groups=page.actions.groupBy{action->
            when(action.method.uppercase()){
                "GET"->"View records"
                "DELETE"->"Manage records"
                else->"Manage records"
            }
        }
        groups.forEach{(title,actions)->
            v.addView(Ui.section(activity,title));v.addView(Ui.space(activity,12))
            val card=Ui.card(activity)
            actions.forEachIndexed{index,action->
                if(index>0)card.addView(Ui.divider(activity))
                card.addView(Ui.actionRow(activity,action.title,action.description,action.title){openForm(activity,page,action)})
            }
            v.addView(card);v.addView(Ui.space(activity,24))
        }
    }

    private fun openForm(a:MainActivity,page:PageSpec,action:ActionSpec) {
        val content=a.screen(action.title,action.description.ifBlank { page.subtitle })
        val form=Ui.card(a);content.addView(form)
        val root=linkedMapOf<String,Binding>()
        action.fields.forEach { f -> root[f.key]=bind(a,form,f,root,root) }
        if(action.fields.isEmpty()) form.addView(Ui.text(a,if(action.method=="GET") "Retrieve current records from your school." else "Review the action before continuing.",15,Ui.MUTED))
        content.addView(Ui.space(a,12))
        val status=Ui.text(a,"",14,Ui.MUTED);content.addView(status)
        var busy=false
        lateinit var submit:Button
        val run={
            if(!busy) {
                try {
                    val values=linkedMapOf<String,Any?>()
                    root.forEach{(k,b)->values[k]=b.read()}
                    val pathKeys=variable.findAll(action.path).map{it.groupValues[1]}.toSet()
                    var path=variable.replace(action.path){m->
                        val k=m.groupValues[1];val x=values[k]?.toString()?.takeIf{it.isNotBlank()}?:throw IllegalArgumentException("Select "+pretty(k)+".")
                        enc(x)
                    }
                    val body=JSONObject()
                    val query=mutableListOf<String>()
                    values.forEach{(key,value)->
                        if(key !in pathKeys && value!=null){
                            if(action.method.equals("GET",true) || action.method.equals("DELETE",true)) query.add(enc(key)+"="+enc(value.toString()))
                            else body.put(key,value)
                        }
                    }
                    if(query.isNotEmpty()) path+=(if(path.contains("?"))"&" else "?")+query.joinToString("&")
                    val invoke={
                        busy=true;submit.isEnabled=false
                        status.text="Connecting securely…";status.setTextColor(Ui.MUTED)
                        Api.call(action.method,path,if(action.method in listOf("GET","DELETE"))null else body){r->
                            if(a.isFinishing||a.isDestroyed||!form.isAttachedToWindow)return@call
                            busy=false;submit.isEnabled=true
                            if(r.status in 200..299 && r.error==null){
                                val examId=values["exam_id"]?.toString()
                                if(action.title.equals("Take or resume online test",true) && r.data is JSONObject && examId!=null) ExamRunner.open(a,r.data,examId)
                                else if(action.title=="Grade written responses" && r.data is JSONArray && examId!=null) ExamGrader.open(a,r.data,examId)
                                else if(action.path.startsWith("/api/results") && action.method=="GET" && r.data is JSONArray) ExamReport.open(a,r.data)
                                else showResult(a,page,action,r.data)
                            } else {
                                status.setTextColor(Ui.DANGER);status.text=r.error?:"Request failed ("+r.status+")."
                            }
                        }
                    }
                    val confirmation=action.confirmation ?: if(action.method.equals("DELETE",true))"This may remove a record permanently. Continue?" else null
                    val safeSummary=values.filterKeys{it in setOf("amount_paise","receipt_number","payment_method","status")}.entries.joinToString("\n"){pretty(it.key)+": "+it.value}
                    if(confirmation!=null) AlertDialog.Builder(a).setTitle("Confirm action").setMessage(confirmation+(if(safeSummary.isBlank())"" else "\n\n"+safeSummary)).setNegativeButton("Cancel",null).setPositiveButton("Confirm"){_,_->invoke()}.show()
                    else invoke()
                }catch(e:IllegalArgumentException){status.setTextColor(Ui.DANGER);status.text=e.message?:"Check the entered details."}
                catch(_:Exception){status.setTextColor(Ui.DANGER);status.text="Check the entered details."}
            }
        }
        submit=Ui.button(a,if(action.method=="GET") "Load records" else "Submit securely",true){run()}
        content.addView(Ui.space(a,8));content.addView(submit)
        content.addView(Ui.space(a,10));content.addView(Ui.button(a,"Back to "+page.title,false){show(a,page)})
        if(action.method=="GET" && action.fields.isEmpty())run()
    }

    private fun bind(a:MainActivity,box:LinearLayout,f:FieldSpec,local:Map<String,Binding>,root:Map<String,Binding>):Binding{
        if(f.kind=="uuid"){val value=UUID.randomUUID().toString();return Binding(f){value}}
        val title=Ui.text(a,f.label+(if(f.required)" •" else ""),14,Ui.INK,true)
        box.addView(title);box.addView(Ui.space(a,6))
        if(f.note.isNotBlank()){box.addView(Ui.text(a,f.note,12,Ui.MUTED));box.addView(Ui.space(a,7))}
        fun finish(read:()->Any?):Binding {
            box.addView(Ui.space(a,15))
            return Binding(f){
                val x=read()
                if(f.required && (x==null || x is String&&x.isBlank() || x is JSONArray&&x.length()==0)) throw IllegalArgumentException("Complete "+f.label+".")
                x
            }
        }
        if(f.kind=="object" || f.kind=="objects"){
            val rows=mutableListOf<Pair<LinearLayout,Map<String,Binding>>>()
            val container=Ui.vertical(a);box.addView(container)
            fun add(){
                val item=Ui.card(a);val fields=linkedMapOf<String,Binding>()
                f.children.forEach{child->fields[child.key]=bind(a,item,child,fields,root)}
                if(f.kind=="objects")item.addView(Ui.button(a,"Remove this item",false){
                    container.removeView(item);rows.removeAll{it.first===item}
                })
                rows.add(item to fields);container.addView(item);container.addView(Ui.space(a,8))
            }
            if(f.kind=="object" || f.required)add()
            if(f.kind=="objects")box.addView(Ui.button(a,"＋ Add item",false){add()})
            return finish{
                val list=rows.map { (_,bindings)->JSONObject().apply{bindings.forEach{(key,b)->b.read()?.let{put(key,it)}}} }
                if(f.kind=="object")list.firstOrNull()?.takeIf{it.length()>0 || f.required} else if(list.isEmpty()&&!f.required)null else JSONArray(list)
            }
        }
        if(f.kind=="multi" && f.source==null && f.choices.isEmpty()) {
            val edit=Ui.input(a,"Enter one item per line").apply {
                setSingleLine(false); inputType=InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_MULTI_LINE; minLines=3
                if(f.default.isNotBlank())setText(f.default.replace(",", "\n"))
            }
            box.addView(edit)
            return finish{
                val items=edit.text.toString().lines().map{it.trim()}.filter{it.isNotBlank()}
                if(items.isEmpty()&&!f.required)null else JSONArray(items)
            }
        }
        if(f.source!=null || f.kind=="select" || f.kind=="multi" || f.kind=="bool"){
            val many=f.kind=="multi"
            val selected=linkedMapOf<String,String>()
            if(f.default.isNotBlank()){
                if(many)f.default.split(",").filter{it.isNotBlank()}.forEach{selected[it]=pretty(it)}
                else selected[f.default]=pretty(f.default)
            }
            lateinit var button:Button
            fun update(){button.text=if(selected.isEmpty()) "Choose "+f.label.lowercase(Locale.getDefault())+"  ▾" else selected.values.joinToString(", ")+"  ▾"}
            fun select(options:List<Pair<String,String>>){
                if(options.isEmpty()){a.toast("No records available. Create the related record first.");return}
                val all=options.distinctBy{it.first}
                val panel=Ui.vertical(a).apply { setPadding(Ui.dp(a,16),Ui.dp(a,8),Ui.dp(a,16),0) }
                val search=Ui.input(a,"Search")
                panel.addView(search)
                val list=ListView(a).apply{choiceMode=if(many)ListView.CHOICE_MODE_MULTIPLE else ListView.CHOICE_MODE_SINGLE;dividerHeight=0}
                panel.addView(list,LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,Ui.dp(a,280)))
                var filtered=all
                val checked=LinkedHashMap(selected)
                lateinit var dialog:AlertDialog
                fun populate(q:String){
                    filtered=all.filter{it.second.contains(q,true)||it.first.contains(q,true)}
                    list.adapter=ArrayAdapter(a,if(many)android.R.layout.simple_list_item_multiple_choice else android.R.layout.simple_list_item_single_choice,filtered.map{it.second})
                    filtered.forEachIndexed{index,pair->list.setItemChecked(index,checked.containsKey(pair.first))}
                }
                search.addTextChangedListener(object:android.text.TextWatcher{
                    override fun beforeTextChanged(s:CharSequence?,start:Int,count:Int,after:Int){}
                    override fun onTextChanged(s:CharSequence?,start:Int,before:Int,count:Int){populate(s?.toString()?:"")}
                    override fun afterTextChanged(s:android.text.Editable?){}
                })
                dialog=AlertDialog.Builder(a).setTitle(f.label).setView(panel).setNegativeButton("Cancel",null)
                    .setNeutralButton(if(f.required)"Reset" else "Clear"){_,_->selected.clear();update()}
                    .setPositiveButton("Apply"){_,_->selected.clear();selected.putAll(checked);update()}.create()
                list.setOnItemClickListener{_,_,i,_->
                    val item=filtered[i]
                    if(many){if(checked.containsKey(item.first))checked.remove(item.first) else checked[item.first]=item.second}
                    else{selected.clear();selected[item.first]=item.second;update();dialog.dismiss()}
                }
                populate("");dialog.show()
            }
            button=Ui.button(a,"Choose",false){
                val source=f.source
                if(source==null){
                    val opts=if(f.kind=="bool")listOf("true" to "Yes","false" to "No") else f.choices.map{it to pretty(it)}
                    select(opts)
                }else{
                    try{
                        val parts=source.split("#",limit=2)
                        val endpoint=variable.replace(parts[0]){m->
                            val k=m.groupValues[1]
                            val x=(local[k]?:root[k])?.read?.invoke()?.toString()?.takeIf{it.isNotBlank()}?:throw IllegalArgumentException("Select "+pretty(k)+" first.")
                            enc(x)
                        }
                        button.isEnabled=false;button.text="Loading choices…"
                        Api.call("GET",endpoint){r->
                            if(a.isDestroyed||a.isFinishing||!button.isAttachedToWindow)return@call
                            button.isEnabled=true;update()
                            if(r.status !in 200..299){a.toast(r.error?:"Unable to load choices.");return@call}
                            var records=records(r.data)
                            if(parts.size>1)records=records.flatMap{row->records(nested(row,parts[1]))}
                            val opts=records.mapNotNull{row->
                                val id=row.optString("id").ifBlank{row.optString("key")}.ifBlank{row.optString("value")}
                                if(id.isBlank()) null else {
                                    val name=nested(row,f.sourceLabel)?.toString()?.takeIf{it!="null"&&it.isNotBlank()}
                                        ?:listOf("name","title","username","book_title","receipt_number").firstNotNullOfOrNull{key->row.optString(key).takeIf{it.isNotBlank()}}?:id
                                    val extra=listOf("title","section","day","start_time","roll_no","admission_no","accession_no","receipt_number","due_date").mapNotNull{key->row.optString(key).takeIf{it.isNotBlank()&&it!=name&&it!="null"}}.take(3).toMutableList()
                                    if(row.has("outstanding_paise")) extra.add("₹"+String.format(Locale.US,"%.2f",row.optLong("outstanding_paise")/100.0))
                                    if(extra.isEmpty())extra.add("ID "+id.takeLast(6))
                                    id to (name+(if(extra.isEmpty())"" else " · "+extra.joinToString(" · ")))
                                }
                            }
                            select(opts)
                        }
                    }catch(e:IllegalArgumentException){a.toast(e.message?:"Select the related record first.")}
                }
            }
            box.addView(button);update()
            return finish{
                if(many)if(selected.isEmpty()&&!f.required)null else JSONArray(selected.keys.toList())
                else selected.keys.firstOrNull()?.let{if(f.kind=="bool")it=="true" else it}
            }
        }
        val input=Ui.input(a,if(f.required)f.label else f.label+" (optional)",f.kind=="password")
        when(f.kind){
            "int"->input.inputType=InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_FLAG_SIGNED
            "decimal"->input.inputType=InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_FLAG_DECIMAL or InputType.TYPE_NUMBER_FLAG_SIGNED
            "textarea","json"->{input.setSingleLine(false);input.inputType=InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_MULTI_LINE;input.minLines=3}
            "date"->{
                input.inputType=InputType.TYPE_CLASS_TEXT
                input.setOnFocusChangeListener{_,focus->if(focus && input.text.isEmpty()){
                    val now=LocalDate.now();DatePickerDialog(a,{_,year,month,day->input.setText(String.format(Locale.US,"%04d-%02d-%02d",year,month+1,day))},now.year,now.monthValue-1,now.dayOfMonth).show()
                }}
            }
        }
        if(f.default.isNotBlank())input.setText(f.default)
        box.addView(input)
        return finish {
            val raw=input.text.toString().let { if(f.kind=="password")it else it.trim() }
            if(raw.isBlank())null else when(f.kind){
                "int"->raw.toLongOrNull()?:throw IllegalArgumentException(f.label+" must be a whole number.")
                "decimal"->raw.toDoubleOrNull()?.takeIf{it.isFinite()}?:throw IllegalArgumentException(f.label+" must be a number.")
                "json"->try{JSONTokener(raw).nextValue()}catch(_:Exception){throw IllegalArgumentException(f.label+" must be valid structured data.")}
                else->raw
            }
        }
    }

    private fun nested(row:JSONObject,path:String):Any?{
        var current:Any?=row
        path.split(".").forEach{key->current=if(current is JSONObject)(current as JSONObject).opt(key) else null}
        return if(current==JSONObject.NULL)null else current
    }
    private fun records(data:Any?):List<JSONObject> = when(data){
        is JSONArray->(0 until data.length()).mapNotNull{data.optJSONObject(it)}
        is JSONObject->{
            if(data.has("id"))listOf(data) else {
                val preferred=listOf("items","records","results","data","students","subjects","classes","exams","staff","meetings","announcements","dues","books","loans","payments","schools","registrations")
                val arr=preferred.firstNotNullOfOrNull{data.optJSONArray(it)}
                    ?:data.keys().asSequence().mapNotNull{data.optJSONArray(it)}.firstOrNull()
                if(arr!=null)records(arr) else emptyList()
            }
        }
        else->emptyList()
    }
    private fun showResult(a:MainActivity,page:PageSpec,action:ActionSpec,data:Any?){
        val root=a.screen(action.title,page.title)
        val banner=Ui.card(a).apply{
            addView(Ui.eyebrow(a,"REQUEST COMPLETE",Ui.SUCCESS));addView(Ui.space(a,10))
            addView(Ui.text(a,if(data is JSONArray) "${data.length()} records" else "Up to date",25,Ui.INK,true).apply{typeface=Ui.displayFont(a)})
        };root.addView(banner)
        root.addView(Ui.space(a,18))
        if(data==null)root.addView(Ui.text(a,"The request completed successfully.",15,Ui.MUTED))
        else if(data is JSONArray){
            if(data.length()==0)root.addView(Ui.text(a,"No records yet.",18,Ui.MUTED,true))
            else {
                val search=Ui.input(a,"Search records");root.addView(search);root.addView(Ui.space(a,12))
                val list=Ui.vertical(a);root.addView(list)
                fun draw(q:String){
                    list.removeAllViews()
                    val matches=(0 until data.length()).map{data.opt(it)}.filter{it.toString().contains(q,true)}
                    matches.take(200).forEach{render(a,list,it,0)}
                    if(matches.size>200)list.addView(Ui.text(a,"Showing first 200 records. Refine the search.",13,Ui.MUTED))
                    if(matches.isEmpty())list.addView(Ui.text(a,"No matching records.",15,Ui.MUTED))
                }
                search.addTextChangedListener(object:android.text.TextWatcher{
                    override fun beforeTextChanged(s:CharSequence?,start:Int,count:Int,after:Int){}
                    override fun onTextChanged(s:CharSequence?,start:Int,before:Int,count:Int){draw(s?.toString()?:"")}
                    override fun afterTextChanged(s:android.text.Editable?){}
                });draw("")
            }
        }else render(a,root,data,0)
        root.addView(Ui.space(a,12));root.addView(Ui.button(a,"Back to "+page.title,false){show(a,page)})
        val exportAllowed=action.method=="GET" && (action.path=="/api/students/export.csv" || action.path=="/api/fees/report" || action.path=="/api/library/report" || action.path.startsWith("/api/fees/receipts/"))
        if(data!=null && exportAllowed && !containsSecret(data)){
            val plain=plain(data)
            if(action.path=="/api/students/export.csv" && data is String){
                root.addView(Ui.space(a,8));root.addView(Ui.button(a,"Save roster CSV",false){
                    AlertDialog.Builder(a).setTitle("Export student roster?").setMessage("The file contains school records. Save it only to an approved location.").setNegativeButton("Cancel",null).setPositiveButton("Choose location"){_,_->a.exportCsv(data)}.show()
                })
                return
            }
            root.addView(Ui.space(a,8))
            root.addView(Ui.button(a,"Share report",false){
                val intent=Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT,plain)
                if(plain.length>100_000){a.toast("Report too large to share as text. Use Print / save PDF.");return@button}
                AlertDialog.Builder(a).setTitle("Share confidential report?").setMessage("This can contain school records. Choose only a verified recipient.").setNegativeButton("Cancel",null).setPositiveButton("Share"){_,_->a.startActivity(Intent.createChooser(intent,"Share report privately"))}.show()
            })
            root.addView(Ui.space(a,8))
            root.addView(Ui.button(a,"Print / save PDF",false){
                (a.getSystemService(Context.PRINT_SERVICE) as? PrintManager)?.print(action.title,NativeReport(action.title,plain),PrintAttributes.Builder().setMediaSize(PrintAttributes.MediaSize.ISO_A4).build())
            })
        }
    }
    private val secretKeys=setOf("temporary_password","password","password_hash","auth_epoch","session","token")
    private fun containsSecret(x:Any?):Boolean= when(x){
        is JSONObject->x.keys().asSequence().any{it in secretKeys || containsSecret(x.opt(it))}
        is JSONArray->(0 until x.length()).any{containsSecret(x.opt(it))}
        else->false
    }
    private fun render(a:MainActivity,parent:LinearLayout,data:Any?,depth:Int){
        if(depth>4)return
        val card=Ui.card(a)
        when(data){
            is JSONObject->{
                val headingKey=listOf("name","title","student_name","book_title","receipt_number","username").firstOrNull{data.optString(it).isNotBlank()&&data.optString(it)!="null"}
                if(headingKey!=null){
                    card.addView(Ui.text(a,data.optString(headingKey),21,Ui.INK,true).apply{typeface=Ui.displayFont(a);letterSpacing=-.025f})
                    card.addView(Ui.space(a,13));card.addView(Ui.divider(a));card.addView(Ui.space(a,13))
                }
                val keys=data.keys().asSequence().toList()
                keys.filter{it!=headingKey&&it!="password_hash"&&it!="auth_epoch"&&it!="token"}.forEach{key->
                    val value=data.opt(key);if(value==JSONObject.NULL||value==null)return@forEach
                    if(value is JSONArray||value is JSONObject){
                        card.addView(Ui.text(a,pretty(key),13,Ui.BRAND,true))
                        if(value is JSONArray){if(value.length()==0)card.addView(Ui.text(a,"None",13,Ui.MUTED))
                            else (0 until minOf(value.length(),80)).forEach{render(a,card,value.opt(it),depth+1)}}
                        else render(a,card,value,depth+1)
                    }else {
                        if(key in listOf("join_url","meeting_url","conference_url")&&value is String&&value.startsWith("https://")){
                            card.addView(Ui.button(a,"Open meeting",false){try{
                                val uri=Uri.parse(value);if(uri.scheme=="https"&&!uri.host.isNullOrBlank()&&uri.userInfo==null)a.startActivity(Intent(Intent.ACTION_VIEW,uri))
                            }catch(_:Exception){a.toast("Cannot open meeting link.")}})
                        }else {
                            card.addView(Ui.text(a,pretty(key),12,Ui.MUTED,true))
                            val item=Ui.text(a,value.toString(),15,Ui.INK);item.setTextIsSelectable(key!="temporary_password");card.addView(item)
                            if(key=="temporary_password")card.addView(Ui.button(a,"Copy temporary password",false){
                                val clip=ClipData.newPlainText("Temporary password",value.toString())
                                if(android.os.Build.VERSION.SDK_INT>=33)clip.description.extras=android.os.PersistableBundle().apply{putBoolean("android.content.extra.IS_SENSITIVE",true)}
                                (a.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager).setPrimaryClip(clip);a.toast("Copied. Share only with the assigned account holder.")
                            })
                        }
                    }
                    card.addView(Ui.space(a,8))
                }
            }
            is JSONArray->(0 until minOf(data.length(),80)).forEach{render(a,card,data.opt(it),depth+1)}
            else->card.addView(Ui.text(a,plain(data),14,Ui.INK).apply{setTextIsSelectable(true)})
        }
        parent.addView(card);parent.addView(Ui.space(a,10))
    }
    private fun plain(x:Any?):String = when(x){
        null,JSONObject.NULL->""
        is JSONObject->x.keys().asSequence().filter{it !in secretKeys}.joinToString("\n"){pretty(it)+": "+plain(x.opt(it))}
        is JSONArray->(0 until x.length()).joinToString("\n\n"){plain(x.opt(it))}
        is String->x
        else->x.toString()
    }
}

/** Android's native print sheet; builds text PDF pages without a WebView. */
private class NativeReport(private val title:String,private val content:String):PrintDocumentAdapter(){
    private var attrs:PrintAttributes?=null
    override fun onLayout(oldAttributes:PrintAttributes?,newAttributes:PrintAttributes,cancellationSignal:CancellationSignal,callback:LayoutResultCallback,extras:Bundle?){
        attrs=newAttributes
        if(cancellationSignal.isCanceled){callback.onLayoutCancelled();return}
        callback.onLayoutFinished(PrintDocumentInfo.Builder("ONE-report.pdf").setContentType(PrintDocumentInfo.CONTENT_TYPE_DOCUMENT).setPageCount(PrintDocumentInfo.PAGE_COUNT_UNKNOWN).build(),true)
    }
    override fun onWrite(pages:Array<android.print.PageRange>,destination:ParcelFileDescriptor,cancellationSignal:CancellationSignal,callback:WriteResultCallback){
        val doc=PdfDocument()
        try{
            val lines=content.split("\n").flatMap{line->if(line.isEmpty())listOf("")else line.chunked(86)}
            val grouped=if(lines.isEmpty())listOf(emptyList())else lines.chunked(45)
            val paint=Paint(Paint.ANTI_ALIAS_FLAG).apply{color=Color.rgb(24,39,63);textSize=10f}
            grouped.forEachIndexed{idx,group->
                if(cancellationSignal.isCanceled){callback.onWriteCancelled();return}
                val page=doc.startPage(PdfDocument.PageInfo.Builder(595,842,idx+1).create())
                paint.textSize=17f;paint.isFakeBoldText=true;page.canvas.drawText(title.take(55),34f,46f,paint)
                paint.isFakeBoldText=false;paint.textSize=10f
                group.forEachIndexed{i,line->page.canvas.drawText(line,34f,75f+i*16f,paint)}
                page.canvas.drawText("ONE School • "+(idx+1),34f,815f,paint);doc.finishPage(page)
            }
            FileOutputStream(destination.fileDescriptor).use{doc.writeTo(it)}
            callback.onWriteFinished(arrayOf(android.print.PageRange.ALL_PAGES))
        }catch(_:Exception){callback.onWriteFailed("Could not prepare the report.")}
        finally{doc.close()}
    }
}
