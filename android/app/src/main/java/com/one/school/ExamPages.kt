package com.one.school

/**
 * Native ONE examination menu contracts. Server permissions remain authoritative.
 * All writes use the same FastAPI endpoints as the browser workspace.
 */
object ExamPages {
    private val staff = setOf("principal", "class_teacher", "subject_teacher")

    private fun examId() = FieldSpec(
        "exam_id", "Examination", "select", source = "/api/exams", sourceLabel = "title",
        note = "Only examinations accessible to your account are listed."
    )

    private fun classId(required: Boolean = true) = FieldSpec(
        "class_id", "Class", "select", required = required, source = "/api/classes",
        sourceLabel = "name"
    )

    private fun subjectId() = FieldSpec(
        "subject_id", "Subject", "select", source = "/api/subjects?class_id={class_id}", sourceLabel = "name",
        note = "Choose a subject belonging to the selected class."
    )

    private fun studentId(required: Boolean = true) = FieldSpec(
        "student_id", "Student", "select", required = required, source = "/api/students",
        sourceLabel = "name", note = "The student must belong to the examination roster."
    )

    private fun version() = FieldSpec(
        "expected_version", "Record version", "int", required = false,
        note = "Copy the current version from the attempt or marks register. Leave blank for a new record."
    )

    private fun questionFields() = listOf(
        FieldSpec("kind", "Question type", "select", choices = listOf("mcq", "written"), default = "mcq"),
        FieldSpec("text", "Question", "textarea", note = "Maximum 2,000 characters."),
        FieldSpec("points", "Marks", "int", default = "1", note = "1–100 marks per question."),
        FieldSpec("options", "Answer choices", "multi", required = false,
            note = "For MCQ: enter 2–6 distinct options, one on each line. Leave empty for written answers."),
        FieldSpec("correct_index", "Correct option index", "int", required = false,
            note = "MCQ only: 0 = first choice, 1 = second choice, etc. Do not enter a key for written answers.")
    )

    private fun examFields(online: Boolean) = listOf(
        FieldSpec("title", "Examination title", note = "E.g. Term I English assessment."),
        classId(), subjectId(),
        FieldSpec("mode", "Assessment mode", "select",
            choices = listOf(if (online) "online" else "offline"),
            default = if (online) "online" else "offline"),
        FieldSpec("max_marks", "Maximum marks", "int", default = "100", note = "1–1,000 marks."),
        FieldSpec("start_at", "Start date and time", required = online,
            note = "ISO 8601 with timezone, e.g. 2027-01-20T09:00:00+05:30. Both dates may be omitted for offline tests."),
        FieldSpec("end_at", "End date and time", required = online,
            note = "ISO 8601 with timezone, e.g. 2027-01-20T10:30:00+05:30."),
        FieldSpec("instructions", "Student instructions", "textarea", required = false)
    ) + if (online) listOf(
        FieldSpec("questions", "Question paper", "objects", required = true,
            note = "Add all MCQ and written items. Question marks must equal the examination maximum.",
            children = questionFields())
    ) else emptyList()

    private fun examList() = ActionSpec(
        "Examination schedule", "GET", "/api/exams",
        description = "View available examinations, dates, class, subject and current status."
    )

    private fun examDetail() = ActionSpec(
        "Examination details", "GET", "/api/exams/{exam_id}", listOf(examId()),
        description = "See instructions, schedule and permitted question-paper details."
    )

    private fun staffExamActions() = listOf(
        examList(), examDetail(),
        ActionSpec("Create offline examination", "POST", "/api/exams", examFields(false),
            "Prepare a paper examination and marks register."),
        ActionSpec("Create online test", "POST", "/api/exams", examFields(true),
            "Build a browser or app-based assessment with MCQ and written questions."),
        ActionSpec("Edit offline draft", "PUT", "/api/exams/{exam_id}", listOf(examId()) + examFields(false),
            "Replace all draft examination details. Only unscheduled drafts may be edited."),
        ActionSpec("Edit online draft", "PUT", "/api/exams/{exam_id}", listOf(examId()) + examFields(true),
            "Replace the draft question paper and schedule. Scheduled tests are immutable."),
        ActionSpec("Schedule examination", "POST", "/api/exams/{exam_id}/schedule", listOf(examId()),
            "Lock the question paper and capture the current active class roster.",
            "Schedule this examination? Its roster and question paper will be fixed."),
        ActionSpec("Close examination", "POST", "/api/exams/{exam_id}/close", listOf(examId()),
            "Finish the assessment window and open the grading stage.",
            "Close the examination now? Students will no longer be able to submit."),
        ActionSpec("Archive draft", "DELETE", "/api/exams/{exam_id}", listOf(examId()),
            "Remove an unscheduled draft from the visible examination list.",
            "Archive this draft examination?")
    )

    private fun learnerExamActions(role: String): List<ActionSpec> {
        val common = mutableListOf(examList(), examDetail())
        if (role == "student") {
            // Native controller should intercept Take or resume online test and present the
            // returned questions as actual radio inputs / multiline text answers.
            common.add(ActionSpec("Take or resume online test", "POST", "/api/exams/{exam_id}/attempt",
                listOf(examId()), "Start a single attempt or resume your saved answers before the deadline."))
            common.add(ActionSpec("My attempt status", "GET", "/api/exams/{exam_id}/attempt", listOf(examId()),
                "Check whether your exam answers were saved or submitted."))
        }
        return common
    }

    private fun marksActions(role: String): List<ActionSpec> {
        val actions = mutableListOf(
            ActionSpec("Marks register", "GET", "/api/exams/{exam_id}/marks", listOf(examId()),
                "View each enrolled student's grade, submission status and available answer scripts."),
            ActionSpec("Record offline marks", "POST", "/api/exams/{exam_id}/marks", listOf(
                examId(), studentId(),
                FieldSpec("obtained", "Marks obtained", "decimal", note = "Cannot exceed examination maximum."),
                FieldSpec("absent", "Absent", "bool", default = "false"),
                FieldSpec("remarks", "Remarks", "textarea", required = false),
                version()
            ), "Record or update marks for a student in a closed offline examination."),
            ActionSpec("Record absent student", "POST", "/api/exams/{exam_id}/marks", listOf(
                examId(), studentId(),
                FieldSpec("absent", "Absent", "bool", default = "true"),
                FieldSpec("remarks", "Remarks", "textarea", required = false), version()
            ), "Explicitly record absence rather than awarding zero marks."),
            ActionSpec("Grade written responses", "GET", "/api/exams/{exam_id}/marks", listOf(examId()),
                "Choose a submitted answer script to review. MCQ scores are automatic; grade each written response within its maximum."),
            ActionSpec("Preview examination results", "GET", "/api/exams/{exam_id}/preview", listOf(examId()),
                "Check the result snapshot and identify missing marks before publication.")
        )
        if (role == "principal") actions.add(
            ActionSpec("Publish examination results", "POST", "/api/exams/{exam_id}/publish", listOf(examId()),
                "Commit the final immutable results; students and linked parents see only their own records.",
                "Publish these examination results permanently? All marks must be completed before publication.")
        )
        return actions
    }

    private fun resultsActions(role: String): List<ActionSpec> {
        val actions = mutableListOf(
            ActionSpec("Published results / report cards", "GET", "/api/results",
                listOf(FieldSpec("exam_id", "Filter by examination", "select", required = false,
                    source = "/api/exams", sourceLabel = "title"),
                    FieldSpec("limit", "Records per page", "int", required = false, default = "200"),
                    FieldSpec("offset", "Record offset", "int", required = false, default = "0")),
                "View immutable published results, including recorded marks, grade and percentage. Use native print or export where available.")
        )
        if (role in staff) actions.add(ActionSpec(
            "Student report card", "GET", "/api/results/{student_id}", listOf(studentId()),
            "Review the selected student's published assessment record."))
        return actions
    }

    fun pages(role: String): List<PageSpec> = when {
        role in staff -> buildList {
            add(PageSpec("Examinations", "Plan assessments, create question papers and schedule tests.", staffExamActions()))
            add(PageSpec("Marks and grading", "Manage answer scripts, marks and the publication process.", marksActions(role)))
            add(PageSpec("Published results", "Review and export verified school result records.", resultsActions(role)))
            if (role == "principal") add(PageSpec("Grading policy", "Configure your school's assessment grade thresholds.",
                listOf(
                    ActionSpec("View grading scale", "GET", "/api/grading", description = "Current school-defined percentage bands."),
                    ActionSpec("Update grading scale", "PUT", "/api/grading", listOf(
                        FieldSpec("bands", "Grade bands", "objects", children = listOf(
                            FieldSpec("label", "Grade label"),
                            FieldSpec("minimum", "Minimum percentage", "decimal", note = "0–100 percent, decreasing order.")
                        ), note = "Enter unique thresholds in descending order, ending at zero.")
                    ), "New examinations use this scale. Existing snapshots are unchanged.",
                    "Save this school grading scale for future examinations?")
                )
            ))
        }
        role == "student" || role == "parent" -> listOf(
            PageSpec("Examinations", if (role == "student") "Your tests, schedule and saved attempts." else "Your linked student's examination schedule.", learnerExamActions(role)),
            PageSpec("Published results", "Private school results and report cards.", resultsActions(role))
        )
        else -> emptyList()
    }
}
