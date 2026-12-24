package com.one.school

import android.app.AlertDialog
import android.net.Uri
import android.text.InputFilter
import android.text.InputType
import android.widget.EditText
import android.widget.LinearLayout
import org.json.JSONArray
import org.json.JSONObject

/**
 * Native teacher script review: automatic MCQ scores are read-only, written scores
 * are validated individually and posted with the marks-register record version.
 */
object ExamGrader {
    fun open(activity: MainActivity, register: JSONArray, examId: String) {
        val host = activity.screen("Review answer scripts", "Loading examination question paper.")
        host.addView(Ui.text(activity, "Retrieving question paper…", 15f, Ui.MUTED))
        val base = "/api/exams/" + Uri.encode(examId)
        Api.call("GET", base) { res ->
            if (activity.isDestroyed || activity.isFinishing || !host.isAttachedToWindow) return@call
            val exam = res.data as? JSONObject
            if (res.status !in 200..299 || exam == null) {
                host.removeAllViews()
                host.addView(Ui.text(activity, res.error ?: "Unable to load the question paper.", 16f, Ui.DANGER))
                return@call
            }
            showRegister(activity, exam, register)
        }
    }

    private fun showRegister(activity: MainActivity, exam: JSONObject, register: JSONArray) {
        val rows = (0 until register.length()).mapNotNull { register.optJSONObject(it) }
        val root = activity.screen("Review answer scripts", exam.optString("title") + " · " + exam.optString("subject_name"))
        if (exam.optString("mode") != "online" || exam.optString("status") != "closed") {
            root.addView(Ui.card(activity).apply {
                addView(Ui.text(activity, "Marks editing unavailable", 20f, Ui.INK, true))
                addView(Ui.space(activity, 8))
                addView(Ui.text(activity, "Choose a closed online examination to grade written responses. Offline marks have a separate register; published snapshots are read-only.", 14f, Ui.MUTED))
            })
            return
        }
        val submitted = rows.filter { it.optString("status") in setOf("pending_review", "graded") }
        if (submitted.isEmpty()) {
            root.addView(Ui.text(activity, "There are no submitted answer scripts to review.", 15f, Ui.MUTED))
            return
        }
        root.addView(Ui.card(activity).apply {
            addView(Ui.text(activity, "${submitted.count { it.optString("status") == "pending_review" }} scripts need review", 20f, Ui.BRAND, true))
            addView(Ui.space(activity, 5))
            addView(Ui.text(activity, "${submitted.size} submitted · Review one student at a time", 14f, Ui.MUTED))
        })
        root.addView(Ui.space(activity))
        submitted.sortedBy { if (it.optString("status") == "pending_review") 0 else 1 }.forEach { row ->
            val card = Ui.card(activity)
            card.addView(Ui.text(activity, row.optString("name"), 18f, Ui.INK, true))
            card.addView(Ui.space(activity, 5))
            val status = if (row.optString("status") == "pending_review") "Review required" else "Graded"
            card.addView(Ui.text(activity, "Roll " + row.optString("roll_no", "—") + " · " + status, 14f, Ui.MUTED))
            card.addView(Ui.space(activity, 10))
            card.addView(Ui.button(activity, "Open answer script", false) { review(activity, exam, row, register) })
            root.addView(card)
            root.addView(Ui.space(activity, 8))
        }
    }

    private fun review(activity: MainActivity, exam: JSONObject, row: JSONObject, register: JSONArray) {
        val root = activity.screen("Grade answer script", row.optString("name") + " · " + exam.optString("title"))
        val questions = exam.optJSONArray("questions") ?: JSONArray()
        val responses = row.optJSONObject("answers") ?: JSONObject()
        val scores = row.optJSONObject("question_scores") ?: JSONObject()
        val fields = linkedMapOf<String, Pair<EditText, Double>>()
        var dirty = false
        var busy = false
        for (i in 0 until questions.length()) {
            val q = questions.optJSONObject(i) ?: continue
            val key = q.optString("id")
            val max = q.optInt("points")
            val card = Ui.card(activity)
            card.addView(Ui.text(activity, "QUESTION ${i + 1} · $max MARKS", 12f, Ui.BRAND, true))
            card.addView(Ui.space(activity, 8))
            card.addView(Ui.text(activity, q.optString("text"), 17f, Ui.INK, true))
            card.addView(Ui.space(activity, 12))
            val raw = responses.optString(key)
            if (q.optString("kind") == "mcq") {
                val options = q.optJSONArray("options") ?: JSONArray()
                val chosen = raw.toIntOrNull()?.let { options.optString(it) }.orEmpty().ifBlank { "Not answered" }
                val correct = options.optString(q.optInt("correct_index", -1))
                card.addView(Ui.text(activity, "Selected: $chosen", 16f, Ui.INK))
                card.addView(Ui.space(activity, 5))
                card.addView(Ui.text(activity, "Correct: $correct", 14f, Ui.MUTED))
                card.addView(Ui.space(activity, 6))
                card.addView(Ui.text(activity, "Automatic score: ${scores.opt(key) ?: 0} / $max", 15f, Ui.SUCCESS, true))
            } else {
                card.addView(Ui.text(activity, "STUDENT RESPONSE", 12f, Ui.MUTED, true))
                card.addView(Ui.space(activity, 6))
                card.addView(Ui.text(activity, raw.ifBlank { "Not answered" }, 16f, Ui.INK).apply {
                    background = Ui.round(Ui.CANVAS, 10f, Ui.LINE, activity)
                    val pad = Ui.dp(activity, 12)
                    setPadding(pad, pad, pad, pad)
                    setTextIsSelectable(true)
                })
                card.addView(Ui.space(activity, 14))
                val input = Ui.input(activity, "Marks obtained (0–$max)").apply {
                    inputType = InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_FLAG_DECIMAL
                    if (scores.has(key) && !scores.isNull(key)) setText(scores.opt(key).toString())
                    addTextChangedListener(object : android.text.TextWatcher {
                        override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) = Unit
                        override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) { dirty = true }
                        override fun afterTextChanged(s: android.text.Editable?) = Unit
                    })
                }
                fields[key] = input to max.toDouble()
                card.addView(input)
            }
            root.addView(card)
            root.addView(Ui.space(activity, 8))
        }
        val finalCard = Ui.card(activity)
        val remarks = Ui.input(activity, "Optional teacher remarks").apply {
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_MULTI_LINE
            setSingleLine(false)
            minLines = 2
            filters = arrayOf(InputFilter.LengthFilter(240))
            setText(row.optString("remarks"))
            addTextChangedListener(object : android.text.TextWatcher {
                override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) = Unit
                override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) { dirty = true }
                override fun afterTextChanged(s: android.text.Editable?) = Unit
            })
        }
        finalCard.addView(Ui.text(activity, "Teacher feedback", 16f, Ui.INK, true))
        finalCard.addView(Ui.space(activity, 8))
        finalCard.addView(remarks)
        finalCard.addView(Ui.space(activity, 12))
        val status = Ui.text(activity, "", 14f, Ui.MUTED)
        finalCard.addView(status)
        val save = Ui.button(activity, "Save reviewed marks") {
            if (busy) return@button
            val marks = JSONObject()
            fields.forEach { (key, pair) ->
                val value = pair.first.text.toString().trim().toDoubleOrNull()
                if (value == null || !value.isFinite() || value < 0 || value > pair.second) {
                    pair.first.error = "Enter marks between 0 and ${pair.second.toInt()}"
                    pair.first.requestFocus()
                    return@button
                }
                marks.put(key, value)
            }
            val payload = JSONObject().apply {
                put("scores", marks)
                put("remarks", remarks.text.toString().trim())
                put("expected_version", row.optInt("version"))
            }
            busy = true
            status.text = "Saving marks…"
            val endpoint = "/api/exams/" + Uri.encode(exam.optString("id")) + "/marks/" + Uri.encode(row.optString("student_id"))
            Api.call("PATCH", endpoint, payload) { res ->
                if (activity.isDestroyed || activity.isFinishing || !root.isAttachedToWindow) return@call
                busy = false
                val data = res.data as? JSONObject
                if (res.status in 200..299 && data != null) {
                    dirty = false
                    row.put("version", data.optInt("version"))
                    row.put("obtained", data.opt("obtained"))
                    row.put("manual_pending", data.optJSONArray("manual_pending"))
                    row.put("status", if ((data.optJSONArray("manual_pending")?.length() ?: 0) == 0) "graded" else "pending_review")
                    val combined = row.optJSONObject("question_scores") ?: JSONObject()
                    marks.keys().forEach { key -> combined.put(key, marks.get(key)) }
                    row.put("question_scores", combined)
                    row.put("remarks", remarks.text.toString().trim())
                    activity.toast("Reviewed marks saved")
                    showRegister(activity, exam, register)
                } else {
                    status.setTextColor(Ui.DANGER)
                    status.text = res.error ?: "Unable to save marks. Refresh before retrying."
                }
            }
        }
        finalCard.addView(Ui.space(activity, 6))
        finalCard.addView(save)
        root.addView(finalCard)
        root.addView(Ui.space(activity))
        activity.examBackGuard = {
            if (busy) activity.toast("Wait for the current grading request.")
            else if (!dirty) showRegister(activity, exam, register)
            else AlertDialog.Builder(activity).setTitle("Leave answer script?")
                .setMessage("Unsaved written marks will be discarded.")
                .setNegativeButton("Keep grading", null)
                .setPositiveButton("Leave") { _, _ -> showRegister(activity, exam, register) }.show()
        }
    }
}
