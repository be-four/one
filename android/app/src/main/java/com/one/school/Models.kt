package com.one.school

data class PageSpec(val title:String,val subtitle:String,val actions:List<ActionSpec>)
data class ActionSpec(val title:String,val method:String,val path:String,val fields:List<FieldSpec> = emptyList(),val description:String="",val confirmation:String?=null)
data class FieldSpec(val key:String,val label:String,val kind:String="text",val required:Boolean=true,val choices:List<String> = emptyList(),val source:String?=null,val sourceLabel:String="name",val default:String="",val note:String="",val children:List<FieldSpec> = emptyList())
