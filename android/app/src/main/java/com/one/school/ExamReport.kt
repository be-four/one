package com.one.school

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Typeface
import android.graphics.pdf.PdfDocument
import android.os.Bundle
import android.os.CancellationSignal
import android.os.ParcelFileDescriptor
import android.print.PageRange
import android.print.PrintAttributes
import android.print.PrintDocumentAdapter
import android.print.PrintDocumentInfo
import android.print.PrintManager
import android.view.View
import android.widget.AdapterView
import android.widget.ArrayAdapter
import android.widget.LinearLayout
import android.widget.Spinner
import android.widget.TextView
import org.json.JSONArray
import org.json.JSONObject
import java.io.FileOutputStream
import java.util.Locale

/**
 * Native presentation and Android print / save-as-PDF for published result snapshots.
 * Every printable document is scoped to the selected student and year/filter.
 */
object ExamReport {
    fun open(activity: MainActivity, result: JSONArray) {
        val rows = (0 until result.length()).mapNotNull { result.optJSONObject(it) }
        val root = activity.screen("Published results", "Review and export only the published records in this response.")
        if (rows.isEmpty()) {
            root.addView(Ui.card(activity).apply {
                addView(Ui.text(activity, "No published results", 20f, Ui.INK, true))
                addView(Ui.space(activity, 7))
                addView(Ui.text(activity, "Your school has not published results for this selection.", 14f, Ui.MUTED))
            })
            return
        }
        val people = rows.groupBy { it.optString("student_id") }.values.toList()
        val pick = Spinner(activity).apply {
            contentDescription = "Choose a student"
            adapter = ArrayAdapter(activity, android.R.layout.simple_spinner_dropdown_item,
                people.map { it.first().optString("name") + " · " + it.first().optString("admission_no") })
        }
        val yearPick = Spinner(activity).apply { contentDescription = "Academic year" }
        val select = Ui.card(activity)
        select.addView(Ui.text(activity, "Student", 13f, Ui.MUTED, true))
        select.addView(pick)
        select.addView(Ui.space(activity, 12))
        select.addView(Ui.text(activity, "Academic year", 13f, Ui.MUTED, true))
        select.addView(yearPick)
        root.addView(select)
        root.addView(Ui.space(activity))
        val body = Ui.vertical(activity)
        root.addView(body)
        var years = listOf("")
        var selected = emptyList<JSONObject>()

        fun render() {
            val student = people.getOrNull(pick.selectedItemPosition) ?: people.first()
            val year = years.getOrNull(yearPick.selectedItemPosition).orEmpty()
            selected = student.filter { year.isEmpty() || it.optString("academic_year") == year }
            val summary = Ui.card(activity)
            val name = student.first().optString("name")
            summary.addView(Ui.text(activity, name, 23f, Ui.INK, true))
            summary.addView(Ui.space(activity, 6))
            summary.addView(Ui.text(activity, "Admission: " + student.first().optString("admission_no", "—") +
                " · Roll: " + student.first().optString("roll_no", "—"), 14f, Ui.MUTED))
            val totals = totals(selected)
            summary.addView(Ui.space(activity, 12))
            summary.addView(Ui.text(activity, "${number(totals.first)} / ${number(totals.second)} marks", 23f, Ui.BRAND, true))
            summary.addView(Ui.text(activity, if (totals.second > 0) "${number(100 * totals.first / totals.second)}% weighted score · absent assessments excluded"
                else "No graded records in this selection.", 13f, Ui.MUTED))
            summary.addView(Ui.space(activity, 13))
            summary.addView(Ui.button(activity, "Print / Save as PDF", true) {
                if (selected.isEmpty()) activity.toast("Select a report with published records.")
                else print(activity, selected.toList())
            })
            body.removeAllViews()
            body.addView(summary)
            body.addView(Ui.space(activity))
            selected.forEach { r ->
                val card = Ui.card(activity)
                card.addView(Ui.text(activity, r.optString("subject_name"), 18f, Ui.INK, true))
                card.addView(Ui.space(activity, 4))
                card.addView(Ui.text(activity, r.optString("exam_title") + " · " + r.optString("academic_year"), 14f, Ui.MUTED))
                card.addView(Ui.space(activity, 8))
                card.addView(Ui.text(activity, score(r), 21f, Ui.BRAND, true))
                card.addView(Ui.text(activity, "Grade: " + r.optString("grade", "—").takeUnless { it == "null" }.orEmpty().ifBlank { "—" } +
                    " · " + r.optString("status").replaceFirstChar { it.uppercase() }, 14f, Ui.MUTED))
                if (r.optString("remarks").isNotBlank()) card.addView(Ui.text(activity, r.optString("remarks"), 13f, Ui.MUTED))
                body.addView(card)
                body.addView(Ui.space(activity, 8))
            }
        }
        fun setYears() {
            val student = people.getOrNull(pick.selectedItemPosition) ?: people.first()
            years = listOf("") + student.map { it.optString("academic_year") }.filter { it.isNotBlank() }.distinct()
            yearPick.adapter = ArrayAdapter(activity, android.R.layout.simple_spinner_dropdown_item,
                years.map { it.ifBlank { "All available years" } })
            render()
        }
        pick.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent: AdapterView<*>?, view: View?, position: Int, id: Long) = setYears()
            override fun onNothingSelected(parent: AdapterView<*>?) = Unit
        }
        yearPick.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent: AdapterView<*>?, view: View?, position: Int, id: Long) = render()
            override fun onNothingSelected(parent: AdapterView<*>?) = Unit
        }
        setYears()
    }

    private fun number(value: Double): String = if (!value.isFinite()) "—"
        else String.format(Locale.US, "%.2f", value).trimEnd('0').trimEnd('.')

    private fun score(row: JSONObject): String = if (row.optString("status") == "absent") "Absent"
        else number(row.optDouble("obtained", Double.NaN)) + " / " + number(row.optDouble("max_marks", Double.NaN))

    private fun totals(rows: List<JSONObject>): Pair<Double, Double> {
        val graded = rows.filter { it.optString("status") == "graded" && it.optDouble("obtained", Double.NaN).isFinite() }
        return Pair(graded.sumOf { it.optDouble("obtained") }, graded.sumOf { it.optDouble("max_marks") })
    }

    private fun print(activity: MainActivity, rows: List<JSONObject>) {
        val printer = activity.getSystemService(Context.PRINT_SERVICE) as? PrintManager
        if (printer == null) { activity.toast("Android printing is unavailable on this device."); return }
        val name = rows.first().optString("name", "Student")
        val job = "ONE Report Card - " + name.take(70)
        printer.print(job, Adapter(rows), PrintAttributes.Builder().setMediaSize(PrintAttributes.MediaSize.ISO_A4)
            .setColorMode(PrintAttributes.COLOR_MODE_COLOR).build())
    }

    private class Adapter(private val rows: List<JSONObject>) : PrintDocumentAdapter() {
        private val pages = rows.chunked(9)

        override fun onLayout(oldAttributes: PrintAttributes?, newAttributes: PrintAttributes?,
            cancellationSignal: CancellationSignal?, callback: LayoutResultCallback?, extras: Bundle?) {
            if (cancellationSignal?.isCanceled == true) { callback?.onLayoutCancelled(); return }
            val info = PrintDocumentInfo.Builder("ONE-Report-Card.pdf")
                .setContentType(PrintDocumentInfo.CONTENT_TYPE_DOCUMENT).setPageCount(pages.size).build()
            callback?.onLayoutFinished(info, true)
        }

        override fun onWrite(pageRanges: Array<out PageRange>?, destination: ParcelFileDescriptor?,
            cancellationSignal: CancellationSignal?, callback: WriteResultCallback?) {
            if (destination == null) { callback?.onWriteFailed("No print destination."); return }
            val requested = pages.indices.filter { index ->
                pageRanges == null || pageRanges.any { index >= it.start && index <= it.end }
            }
            if (requested.isEmpty()) { callback?.onWriteFailed("No pages selected."); return }
            val pdf = PdfDocument()
            try {
                requested.forEach { index ->
                    if (cancellationSignal?.isCanceled == true) { callback?.onWriteCancelled(); return }
                    val page = pdf.startPage(PdfDocument.PageInfo.Builder(595, 842, index + 1).create())
                    draw(page.canvas, pages[index], index, pages.size)
                    pdf.finishPage(page)
                }
                FileOutputStream(destination.fileDescriptor).use { pdf.writeTo(it) }
                callback?.onWriteFinished(requested.map { PageRange(it, it) }.toTypedArray())
            } catch (e: Exception) {
                callback?.onWriteFailed("Unable to produce this report.")
            } finally { pdf.close() }
        }

        private fun draw(canvas: Canvas, pageRows: List<JSONObject>, index: Int, pageCount: Int) {
            val paint = Paint(Paint.ANTI_ALIAS_FLAG)
            fun text(value: String, x: Float, y: Float, size: Float = 11f, bold: Boolean = false,
                     color: Int = Color.rgb(24, 39, 63), maxWidth: Float = 510f) {
                paint.color = color
                paint.textSize = size
                paint.typeface = Typeface.create("sans-serif", if (bold) Typeface.BOLD else Typeface.NORMAL)
                val line = value.replace(Regex("[\n\r\t]+"), " ")
                val count = paint.breakText(line, true, maxWidth - 9f, null)
                val visible = if (count < line.length) line.take(count) + "…" else line
                canvas.drawText(visible, x, y, paint)
            }
            fun line(y: Float) {
                paint.color = Color.rgb(212, 222, 235)
                paint.strokeWidth = 0.8f
                canvas.drawLine(36f, y, 559f, y, paint)
            }
            val person = rows.first()
            val t = totals(rows)
            canvas.drawColor(Color.WHITE)
            text("ONE  /  SCHOOL RECORDS", 36f, 45f, 12f, true, Color.rgb(40, 88, 217))
            text("Published assessment report", 36f, 72f, 23f, true)
            text(person.optString("name"), 36f, 101f, 18f, true)
            text("Admission " + person.optString("admission_no", "—") + " · Roll " + person.optString("roll_no", "—"), 36f, 119f)
            text("Selected records: " + number(t.first) + " / " + number(t.second) +
                if (t.second > 0) " · " + number(t.first * 100 / t.second) + "%" else "", 36f, 143f, 14f, true)
            line(156f)
            text("ASSESSMENT / SUBJECT", 36f, 174f, 10f, true)
            text("MARKS", 390f, 174f, 10f, true, maxWidth = 84f)
            text("GRADE", 484f, 174f, 10f, true, maxWidth = 75f)
            var y = 193f
            pageRows.forEach { r ->
                text(r.optString("exam_title"), 36f, y, 13f, true, maxWidth = 345f)
                text(r.optString("subject_name") + " · " + r.optString("academic_year"), 36f, y + 15f, maxWidth = 345f)
                text(score(r), 390f, y, 11f, true, maxWidth = 88f)
                text(r.optString("grade").takeUnless { it == "null" }.orEmpty().ifBlank { "—" }, 484f, y, 11f, true, maxWidth = 75f)
                val remarks = r.optString("remarks")
                if (remarks.isNotBlank()) text(remarks, 36f, y + 31f, 10f, maxWidth = 510f)
                line(y + 39f)
                y += 56f
            }
            text("Published school records. Grade labels follow the school's policy.", 36f, 785f, 10f)
            text("Absent assessments are excluded from weighted scores. Page ${index + 1} of $pageCount", 36f, 800f, 10f)
        }
    }
}
