package com.one.school

import java.time.LocalDate
import java.time.ZoneId

/**
 * Native, permission-scoped academic operations. Each descriptor is backed by
 * a real ONE API route. User-facing selections expose labels, while requests
 * always carry the scoped record identifier from the server.
 */
object AcademicPages {
    private val weekdays = listOf("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
    private val consent = listOf("not_recorded", "recorded", "withdrawn")
    private val statuses = listOf("present", "absent", "late", "excused")
    private val grades = listOf("Nursery", "LKG", "UKG") + (1..12).map { it.toString() }
    private fun today(): LocalDate = LocalDate.now(ZoneId.of("Asia/Kolkata"))
    private fun cls(required: Boolean = true) = FieldSpec(
        key = "class_id", label = "Class and section", kind = "select",
        required = required, source = "/api/classes", sourceLabel = "name",
        note = if (required) "Choose an accessible class." else "Leave blank for all accessible classes."
    )
    private fun subject(key: String = "subject_id", dependent: Boolean = true) = FieldSpec(
        key = key, label = "Subject", kind = "select",
        source = if (dependent) "/api/subjects?class_id={class_id}" else "/api/subjects",
        sourceLabel = "name", note = "The server checks the subject belongs to the selected class."
    )
    private fun student(key: String = "student_id", dependent: Boolean = false, inactive: Boolean = false) = FieldSpec(
        key = key, label = "Student", kind = "select",
        source = when {
            dependent -> "/api/students?class_id={class_id}"
            inactive -> "/api/students?include_inactive=true"
            else -> "/api/students"
        },
        sourceLabel = "name",
        note = "Only records permitted for your account appear."
    )
    private fun version(note: String = "Optional revision from the selected record. Include it to avoid overwriting another user's changes.") =
        FieldSpec("version", "Record revision", "int", required = false, note = note)
    private fun date(key: String, label: String, default: String = today().toString(), required: Boolean = true) =
        FieldSpec(key, label, "date", required = required, default = default, note = "India Standard Time (YYYY-MM-DD).")
    private fun assignment() = FieldSpec(
        "assignment_id", "Assignment", "select", source = "/api/assignments",
        sourceLabel = "title", note = "Only the author or principal can change an assignment."
    )

    fun pages(role: String): List<PageSpec> {
        val principal = role == "principal"
        val classEditor = role in setOf("principal", "class_teacher")
        val teacher = role in setOf("principal", "class_teacher", "subject_teacher")
        val learner = role in setOf("student", "parent")
        val department = role in setOf("librarian", "fees_officer")
        if (!teacher && !learner && !department) return emptyList()
        val academicPages = mutableListOf<PageSpec>()

        // Classes and subjects are editable only by the principal.
        val catalog = mutableListOf(
            ActionSpec("Browse classes", "GET", "/api/classes",
                description = "See the school classes, sections, grades and academic years you may access."),
            ActionSpec("Browse subjects", "GET", "/api/subjects", fields = listOf(cls(false)),
                description = "Filter by class or explore all available subjects.")
        )
        if (principal) {
            val now = today()
            val startYear = if (now.monthValue < 6) now.year - 1 else now.year
            catalog += ActionSpec("Create a class", "POST", "/api/classes", fields = listOf(
                FieldSpec("name", "Class display name", note = "For example, Grade 7 · Section A"),
                FieldSpec("grade", "Grade", "select", choices = grades),
                FieldSpec("section", "Section", default = "A"),
                FieldSpec("academic_year", "Academic year", default = "$startYear-${startYear + 1}",
                    note = "Use consecutive years, for example 2026-2027.")
            ), description = "Create a distinct class division for the academic year.")
            catalog += ActionSpec("Rename a class", "PATCH", "/api/classes/{class_id}", fields = listOf(
                cls(), FieldSpec("name", "New class name"), version()
            ))
            catalog += ActionSpec("Create a subject", "POST", "/api/subjects", fields = listOf(
                cls(), FieldSpec("name", "Subject name"),
                FieldSpec("code", "Subject code", note = "Letters, digits, hyphens or underscores.")
            ))
            catalog += ActionSpec("Rename a subject", "PATCH", "/api/subjects/{subject_id}", fields = listOf(
                subject(dependent = false), FieldSpec("name", "New subject name"), version()
            ))
        }
        if (!department) academicPages += PageSpec(
            "Classes & subjects", "Class divisions and teaching subjects for your school.", catalog
        )

        val roster = mutableListOf(
            ActionSpec(if (learner) "My student records" else "Browse student roster", "GET", "/api/students",
                fields = buildList {
                    add(cls(false))
                    add(FieldSpec("q", "Search by name, admission or roll", required = false))
                    if (classEditor) add(FieldSpec("include_inactive", "Include inactive students", "bool",
                        required = false, default = "false"))
                },
                description = if (learner) "See your linked student details." else "Browse scoped student records."),
            ActionSpec("View a student record", "GET", "/api/students/{student_id}",
                fields = listOf(student(inactive = classEditor)),
                description = "Open a selected student record and its accessible details.")
        )
        if (classEditor) {
            roster += ActionSpec("Admit a student", "POST", "/api/students", fields = listOf(
                FieldSpec("name", "Full name"),
                FieldSpec("admission_no", "Admission number", note = "Must be unique within the school."),
                cls(), FieldSpec("roll_no", "Roll number"),
                FieldSpec("guardian_name", "Guardian name", required = false, note = "Optional, only if necessary."),
                FieldSpec("consent", "Guardian consent", "select", choices = consent, default = "not_recorded"),
                FieldSpec("active", "Active enrollment", "bool", default = "true")
            ), description = "Register a student without collecting unnecessary personal information.")
            roster += ActionSpec("Edit student details", "PATCH", "/api/students/{student_id}", fields = listOf(
                student(inactive = true),
                FieldSpec("name", "Full name", required = false),
                FieldSpec("roll_no", "Roll number", required = false),
                FieldSpec("guardian_name", "Guardian name", required = false),
                FieldSpec("consent", "Guardian consent", "select", required = false, choices = consent),
                version()
            ), description = "Enter only the changed fields; unfilled optional fields stay unchanged.")
            if (principal) roster += ActionSpec("Transfer to a different class", "PATCH", "/api/students/{student_id}",
                fields = listOf(student(inactive = true), cls(), version()),
                confirmation = "Move this student to the selected class?")
            roster += ActionSpec("Change enrollment status", "PATCH", "/api/students/{student_id}", fields = listOf(
                student(inactive = true),
                FieldSpec("active", "Active enrollment", "bool", default = "false",
                    note = "Disable for withdrawal; enable to reactivate."),
                version()
            ), confirmation = "Update this student's enrollment status?")
            roster += ActionSpec("Export roster CSV", "GET", "/api/students/export.csv", fields = listOf(cls(false)),
                description = "Export the selected roster as an authenticated CSV. Contains personal information.")
        }
        if (!department) academicPages += PageSpec(
            if (learner) "Student profile" else "Students",
            if (learner) "Your own linked academic records." else "Admissions, records and active enrollment.",
            roster
        )

        if (teacher || learner) {
            val attend = mutableListOf(
                ActionSpec("View attendance", "GET", "/api/attendance", fields = listOf(cls(), date("date", "School date")),
                    description = "View saved attendance; pupils and guardians see only their linked records.")
            )
            if (classEditor) attend += ActionSpec("Mark or correct attendance", "PUT", "/api/attendance", fields = listOf(
                cls(), date("date", "School date"),
                FieldSpec("records", "Attendance roster", "objects", children = listOf(
                    student(dependent = true),
                    FieldSpec("status", "Status", "select", choices = statuses, default = "present")
                ), note = "Add one row per selected student. Omitted students retain their previous status."),
                version("First open View attendance. When that date already has records, enter its latest revision; leave blank only on the first save.")
            ), description = "Save the chosen students' attendance with an audit trail.")
            academicPages += PageSpec("Attendance", "Daily pupil attendance and corrections.", attend)

            val timetable = mutableListOf(
                ActionSpec("View timetable", "GET", "/api/timetable", fields = listOf(cls(false)),
                    description = "See weekly lessons ordered by weekday and time.")
            )
            if (principal) {
                timetable += ActionSpec("Schedule a lesson", "POST", "/api/timetable", fields = listOf(
                    cls(), subject(),
                    FieldSpec("day", "Weekday", "select", choices = weekdays, default = "Monday"),
                    FieldSpec("start_time", "Start time", default = "09:00", note = "24-hour HH:mm."),
                    FieldSpec("end_time", "End time", default = "09:45", note = "Must be after the start time."),
                    FieldSpec("room", "Room", required = false)
                ), description = "The server prevents overlapping lessons in the same class.")
                timetable += ActionSpec("Remove a lesson", "DELETE", "/api/timetable/{slot_id}", fields = listOf(
                    FieldSpec("slot_id", "Scheduled lesson", "select", source = "/api/timetable",
                        sourceLabel = "start_time", note = "Check the lesson's day, class and subject before choosing.")
                ), confirmation = "Remove the selected timetable lesson?")
            }
            academicPages += PageSpec("Timetable", "The weekly teaching schedule.", timetable)

            val homework = mutableListOf(
                ActionSpec("View assignments", "GET", "/api/assignments", fields = listOf(cls(false)),
                    description = "Review class assignments and due dates.")
            )
            if (teacher) {
                homework += ActionSpec("Publish assignment", "POST", "/api/assignments", fields = listOf(
                    cls(), subject(), FieldSpec("title", "Assignment title"),
                    FieldSpec("description", "Instructions", "textarea"),
                    date("due_date", "Due date", today().plusDays(1).toString())
                ), description = "Publish homework to students in the selected class.")
                homework += ActionSpec("Edit assignment", "PATCH", "/api/assignments/{assignment_id}", fields = listOf(
                    assignment(), FieldSpec("title", "Assignment title", required = false),
                    FieldSpec("description", "Instructions", "textarea", required = false),
                    date("due_date", "Due date", default = "", required = false),
                    version()
                ), description = "Enter only changed fields. Only your assignments or principal-authorized records can be edited.")
                homework += ActionSpec("Delete assignment", "DELETE", "/api/assignments/{assignment_id}", fields = listOf(
                    assignment()
                ), confirmation = "Permanently delete the selected assignment?")
            }
            academicPages += PageSpec("Assignments", "Classwork, homework and due dates.", homework)
        }
        return academicPages
    }
}
