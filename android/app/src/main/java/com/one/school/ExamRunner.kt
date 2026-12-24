package com.one.school

import android.app.AlertDialog
import android.content.res.ColorStateList
import android.net.Uri
import android.os.Handler
import android.os.Looper
import android.text.Editable
import android.text.InputFilter
import android.text.InputType
import android.text.TextWatcher
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.RadioButton
import android.widget.RadioGroup
import android.widget.ProgressBar
import android.widget.TextView
import org.json.JSONArray
import org.json.JSONObject
import java.time.Instant
import java.time.OffsetDateTime
import kotlin.random.Random

/**
 * Native student paper, with a server-enforced deadline, versioned drafts,
 * explicit final submission and bounded contention backoff.
 */
object ExamRunner {
    fun open(activity: MainActivity, result: JSONObject, examId: String) {
        Session(activity, result, examId).open()
    }

    private class Session(
        private val activity: MainActivity,
        private var attempt: JSONObject,
        examId: String
    ) {
        private val endpoint = "/api/exams/" + Uri.encode(examId) + "/attempt"
        private val handler = Handler(Looper.getMainLooper())
        private val deadline = parseDeadline(attempt.optString("end_at"))
        private var version = attempt.optInt("version", 1)
        private var persisted = attempt.optJSONObject("answers") ?: JSONObject()
        private var busy = false
        private var finished = false
        private var expired = false
        private lateinit var root: LinearLayout
        private lateinit var clock: TextView
        private lateinit var progressLabel: TextView
        private lateinit var answerProgress: ProgressBar
        private lateinit var state: TextView
        private lateinit var saveButton: Button
        private lateinit var submitButton: Button
        private lateinit var leaveButton: Button
        private val answers = linkedMapOf<String, () -> String?>()
        private val editable = mutableListOf<View>()
        private var elapsedTicks = 0
        private var lastSave = System.currentTimeMillis()
        private val timer = object : Runnable {
            override fun run() {
                if (!alive()) {
                    handler.removeCallbacksAndMessages(null)
                    return
                }
                if (finished) return
                val remaining = (deadline - System.currentTimeMillis()).coerceAtLeast(0)
                val seconds = remaining / 1000
                clock.text = if (remaining > 0) {
                    String.format(java.util.Locale.US, "%02d:%02d remaining", seconds / 60, seconds % 60)
                } else "Window ended"
                if (remaining == 0L && !expired) {
                    expired = true
                    state.text = "The examination has ended. Unsubmitted drafts are not graded."
                    controls()
                }
                elapsedTicks++
                if (!expired && !busy && elapsedTicks % 5 == 0 &&
                    System.currentTimeMillis() - lastSave >= 10_000L && dirty()) {
                    saveDraft(silent = true)
                }
                handler.postDelayed(this, 1000L)
            }
        }

        fun open() {
            root = activity.screen("Online examination", "ONE · Your private answer script", true)
            val questions = attempt.optJSONArray("questions") ?: JSONArray()
            if (attempt.optString("status") == "submitted") {
                val success = Ui.card(activity)
                success.addView(Ui.text(activity, "Submitted successfully", 22f, Ui.SUCCESS, true))
                success.addView(Ui.space(activity, 8))
                success.addView(Ui.text(activity, "Your final answers have been received. Results will appear after the school publishes them.", 15f, Ui.MUTED))
                root.addView(success)
                root.addView(Ui.space(activity))
                root.addView(Ui.button(activity, "Return to examinations", onClick = ::returnToExams))
                return
            }
            if (questions.length() == 0 || deadline <= 0L) {
                root.addView(Ui.text(activity, "No open question paper is available. Return to the examination schedule to check the current status.", 15f, Ui.MUTED))
                root.addView(Ui.space(activity))
                root.addView(Ui.button(activity, "Return to examinations", onClick = ::returnToExams))
                return
            }

            val summary = Ui.card(activity)
            clock = Ui.text(activity, "Calculating time…", 32f, Ui.BRAND, true).apply{
                typeface=Ui.displayFont(activity)
                letterSpacing=-.04f
            }
            clock.accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_NONE
            summary.addView(Ui.text(activity, "EXAM WINDOW", 12f, Ui.MUTED, true))
            summary.addView(Ui.space(activity, 7))
            summary.addView(clock)
            summary.addView(Ui.space(activity, 8))
            summary.addView(Ui.text(activity, "${questions.length()} questions · One final submission", 14f, Ui.MUTED))
            summary.addView(Ui.space(activity,18))
            progressLabel=Ui.text(activity,"Answer progress",13,Ui.INK,true)
            summary.addView(progressLabel)
            summary.addView(Ui.space(activity,7))
            answerProgress=ProgressBar(activity,null,android.R.attr.progressBarStyleHorizontal).apply {
                max=questions.length()
                progressTintList=ColorStateList.valueOf(Ui.BRAND)
                progressBackgroundTintList=ColorStateList.valueOf(Ui.LINE)
                layoutParams=LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,Ui.dp(activity,8))
                contentDescription="Answered questions"
            }
            summary.addView(answerProgress)
            root.addView(summary)
            root.addView(Ui.space(activity))

            for (i in 0 until questions.length()) {
                val q = questions.optJSONObject(i) ?: continue
                val key = q.optString("id")
                if (key.isBlank()) continue
                val card = Ui.card(activity)
                val kind = q.optString("kind")
                card.addView(Ui.text(activity, "QUESTION ${i + 1}  ·  ${q.optInt("points")} MARKS", 12f, Ui.BRAND, true))
                card.addView(Ui.space(activity, 8))
                card.addView(Ui.text(activity, q.optString("text"), 18f, Ui.INK, true))
                card.addView(Ui.space(activity, 12))

                if (kind == "mcq") {
                    val group = RadioGroup(activity).apply { orientation = RadioGroup.VERTICAL }
                    val ids = mutableListOf<Int>()
                    val options = q.optJSONArray("options") ?: JSONArray()
                    for (j in 0 until options.length()) {
                        val radio = RadioButton(activity).apply {
                            id = View.generateViewId()
                            text = options.optString(j)
                            setTextColor(Ui.INK)
                            textSize = 16f
                            buttonTintList = ColorStateList.valueOf(Ui.BRAND)
                            minHeight = Ui.dp(activity, 50)
                            setPadding(Ui.dp(activity, 7), Ui.dp(activity, 6), Ui.dp(activity, 7), Ui.dp(activity, 6))
                            background = Ui.round(Ui.SURFACE, 12f, Ui.LINE, activity)
                            layoutParams = RadioGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                                bottomMargin = Ui.dp(activity, 8)
                            }
                        }
                        ids.add(radio.id)
                        group.addView(radio)
                        editable.add(radio)
                    }
                    persisted.optString(key).toIntOrNull()?.let { index -> if (index in ids.indices) group.check(ids[index]) }
                    group.setOnCheckedChangeListener { _, _ -> changed() }
                    answers[key] = {
                        val index = ids.indexOf(group.checkedRadioButtonId)
                        if (index >= 0) index.toString() else null
                    }
                    card.addView(group)
                    val clear = Ui.button(activity, "Clear answer", false) { group.clearCheck() }
                    editable.add(clear)
                    card.addView(clear)
                } else {
                    val input = Ui.input(activity, "Write your answer").apply {
                        inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_MULTI_LINE or InputType.TYPE_TEXT_FLAG_CAP_SENTENCES
                        setSingleLine(false)
                        minLines = 4
                        maxLines = 10
                        gravity = Gravity.TOP or Gravity.START
                        filters = arrayOf(InputFilter.LengthFilter(4000))
                        setText(persisted.optString(key))
                        addTextChangedListener(object : TextWatcher {
                            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) = Unit
                            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) = changed()
                            override fun afterTextChanged(s: Editable?) = Unit
                        })
                    }
                    editable.add(input)
                    answers[key] = { input.text.toString() }
                    card.addView(input)
                }
                root.addView(card)
                root.addView(Ui.space(activity))
            }

            updateAnswerProgress()
            state = Ui.text(activity, "Draft loaded. Autosave is enabled every 10 seconds.", 14f, Ui.MUTED)
            state.accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE
            root.addView(state)
            root.addView(Ui.space(activity))
            saveButton = Ui.button(activity, "Save draft", false) { saveDraft() }
            submitButton = Ui.button(activity, "Submit final answers", true, ::confirmSubmit)
            leaveButton = Ui.button(activity, "Save & leave", false, ::confirmLeave)
            root.addView(saveButton)
            root.addView(Ui.space(activity, 8))
            root.addView(submitButton)
            root.addView(Ui.space(activity, 8))
            root.addView(leaveButton)
            root.addView(Ui.space(activity, 16))
            activity.examBackGuard = {
                if (busy) activity.toast("Please wait for the current exam request.") else confirmLeave()
            }
            handler.post(timer)
        }

        private fun alive(): Boolean = !activity.isDestroyed && !activity.isFinishing &&
            ::root.isInitialized && root.isAttachedToWindow

        private fun updateAnswerProgress(){
            if(!::answerProgress.isInitialized || !::progressLabel.isInitialized)return
            val count=answers.values.count{ !it().isNullOrBlank() }
            answerProgress.progress=count
            progressLabel.text="$count of ${answerProgress.max} answered"
        }
        private fun changed() {
            updateAnswerProgress()
            if (::state.isInitialized && !finished && !busy && !expired) state.text = "Unsaved changes…"
        }

        private fun collect(): JSONObject {
            val output = JSONObject()
            answers.forEach { (key, value) -> value()?.let { output.put(key, it) } }
            return output
        }

        private fun dirty(): Boolean {
            val current = collect()
            val keys = (current.keys().asSequence().toSet() + persisted.keys().asSequence().toSet())
            // Blank written answers and omitted fields are equivalent.
            return keys.any { key -> current.optString(key) != persisted.optString(key) }
        }

        private fun body(snapshot: JSONObject) = JSONObject().apply {
            put("answers", snapshot)
            put("expected_version", version)
        }

        private fun controls() {
            if (!::saveButton.isInitialized) return
            editable.forEach { it.isEnabled = !expired && !busy && !finished }
            saveButton.isEnabled = !expired && !busy && !finished
            submitButton.isEnabled = !expired && !busy && !finished
            leaveButton.isEnabled = !busy
            leaveButton.text = if (expired || finished) "Return to examinations" else "Save & leave"
        }

        private fun saveDraft(silent: Boolean = false, then: (() -> Unit)? = null) {
            if (!alive() || busy || expired || finished) return
            val snapshot = collect()
            busy = true
            lastSave = System.currentTimeMillis()
            controls()
            state.text = "Saving draft…"
            Api.call("PATCH", endpoint, body(snapshot)) { response ->
                if (!alive()) return@call
                busy = false
                val data = response.data as? JSONObject
                if (response.status in 200..299 && data != null) {
                    attempt = data
                    version = data.optInt("version", version)
                    persisted = data.optJSONObject("answers") ?: snapshot
                    state.text = if (dirty()) "Draft saved. You have newer unsaved changes." else "All changes saved."
                    if (!silent) activity.toast("Draft saved")
                    controls()
                    then?.invoke()
                } else {
                    val message = response.error ?: "Draft could not be saved."
                    state.text = if (response.status == 409) "Draft changed or window closed. Reopen the examination before editing again." else "Draft not saved. Your answers are still here."
                    if (!silent) activity.toast(message)
                    controls()
                }
            }
        }

        private fun confirmLeave() {
            if (busy || finished || expired || !dirty()) {
                if (!busy) returnToExams()
                return
            }
            AlertDialog.Builder(activity)
                .setTitle("Save and leave?")
                .setMessage("Your draft will be saved. Return to the same attempt before the examination ends.")
                .setNegativeButton("Keep working", null)
                .setPositiveButton("Save & leave") { _, _ -> saveDraft(then = ::returnToExams) }
                .show()
        }

        private fun confirmSubmit() {
            if (!alive() || busy || finished || expired) return
            AlertDialog.Builder(activity)
                .setTitle("Submit final answers?")
                .setMessage("This attempt cannot be edited after submission. Confirm only when you have finished reviewing your answers.")
                .setNegativeButton("Review again", null)
                .setPositiveButton("Submit") { _, _ ->
                    val snapshot = collect()
                    busy = true
                    controls()
                    state.text = "Submitting final answers…"
                    submit(snapshot, 0)
                }
                .show()
        }

        private fun submit(snapshot: JSONObject, retry: Int) {
            if (!alive()) return
            if (System.currentTimeMillis() >= deadline) {
                busy = false
                expired = true
                state.text = "The examination window has ended. Submission was not confirmed; reopen the attempt to check its status."
                controls()
                return
            }
            Api.call("POST", endpoint + "/submit", body(snapshot)) { response ->
                if (!alive()) return@call
                val data = response.data as? JSONObject
                if (response.status in 200..299 && data?.optString("status") == "submitted") {
                    finished = true
                    busy = false
                    handler.removeCallbacksAndMessages(null)
                    state.text = "Submitted successfully. Your school will publish the results."
                    state.setTextColor(Ui.SUCCESS)
                    activity.toast("Examination submitted")
                    controls()
                    return@call
                }
                val backoff = longArrayOf(150, 300, 600, 1200, 1600)
                if (response.status == 409 &&
                    response.error.orEmpty().contains("Another examination operation", true) &&
                    retry < backoff.size) {
                    val delay = backoff[retry] + Random.nextLong(200)
                    if (System.currentTimeMillis() + delay < deadline) {
                        state.text = "Many learners are submitting. Retrying securely…"
                        handler.postDelayed({ submit(snapshot, retry + 1) }, delay)
                        return@call
                    }
                }
                busy = false
                state.text = "Submission not confirmed. Reopen this attempt to check its status, or try again before the window closes."
                activity.toast(response.error ?: "Unable to confirm submission")
                controls()
            }
        }

        private fun returnToExams() {
            finished = true
            handler.removeCallbacksAndMessages(null)
            val page = ExamPages.pages("student").firstOrNull()
            if (page != null) activity.showPage(page) else activity.showHome()
        }

        private fun parseDeadline(value: String): Long = try {
            Instant.parse(value).toEpochMilli()
        } catch (_: Exception) {
            try { OffsetDateTime.parse(value).toInstant().toEpochMilli() } catch (_: Exception) { 0L }
        }
    }
}
