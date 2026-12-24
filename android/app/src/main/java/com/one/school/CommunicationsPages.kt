package com.one.school

/**
 * Native action descriptors for the authenticated school's communications.
 * Every operation calls the FastAPI API directly. The server enforces actual
 * school/role assignments, audience visibility and revision checks.
 */
object CommunicationsPages {
    private val managers = setOf("principal", "class_teacher", "subject_teacher")
    private val schoolRoles = managers + setOf("librarian", "fees_officer", "student", "parent")
    private val roles = listOf("principal", "class_teacher", "subject_teacher", "librarian", "fees_officer", "student", "parent")
    private val noticeKinds = listOf("announcement", "news", "reminder")

    private fun noticeId() = FieldSpec(
        key = "id", label = "Announcement", kind = "select",
        source = "/api/announcements", sourceLabel = "title",
        note = "Choose an announcement you can manage. Only drafts can be edited or published."
    )

    private fun meetingId() = FieldSpec(
        key = "id", label = "Meeting or online class", kind = "select",
        source = "/api/meetings", sourceLabel = "title",
        note = "Only events you are authorised to view appear here."
    )

    private fun classes() = FieldSpec(
        key = "class_id", label = "Class and section", kind = "select",
        source = "/api/classes", sourceLabel = "name"
    )

    private fun subjects(required: Boolean) = FieldSpec(
        key = "subject_id", label = "Subject", kind = "select", required = required,
        source = "/api/subjects", sourceLabel = "name",
        note = if (required) "Choose your assigned subject in the selected class."
        else "Optional. If selected, it must belong to the chosen class."
    )

    private fun student() = FieldSpec(
        key = "student_id", label = "Student for the private parent conference", kind = "select",
        source = "/api/students", sourceLabel = "name",
        note = "Select an active student in the chosen class. Only the linked parent, host and principal see this appointment."
    )

    private fun version() = FieldSpec(
        key = "version", label = "Record revision", kind = "int", required = false,
        note = "If supplied, use the current revision from the record details to prevent stale updates."
    )

    private fun noticeText(edit: Boolean = false) = listOf(
        FieldSpec("title", "Title", required = !edit, note = "Up to 140 characters."),
        FieldSpec("kind", "Notice type", kind = "select", required = !edit,
            choices = noticeKinds, default = if (edit) "" else "announcement"),
        FieldSpec("content", "Message", kind = "textarea", required = !edit,
            note = "Up to 4,000 characters. Never include private student information in notices.")
    )

    private fun newNotice(audience: String, role: String): ActionSpec {
        val fields = noticeText() + FieldSpec(
            key = "audience", label = "Audience", kind = "select",
            choices = listOf(audience), default = audience
        ) + when (audience) {
            "class" -> listOf(classes())
            "role" -> listOf(FieldSpec("audience_role", "School role", kind = "select", choices = roles))
            else -> emptyList()
        } + if (role == "principal")
            listOf(FieldSpec("pinned", "Pin after publication", kind = "bool", required = false, default = "false"))
        else emptyList()

        return ActionSpec(
            title = when (audience) {
                "class" -> "New class notice"
                "role" -> "New role-specific notice"
                else -> "New school-wide notice"
            },
            method = "POST", path = "/api/announcements", fields = fields,
            description = "Save a private draft. The intended audience cannot read it until you explicitly publish."
        )
    }

    private fun announcements(role: String): PageSpec {
        val actions = mutableListOf(
            ActionSpec("All relevant notices", "GET", "/api/announcements",
                description = "See published announcements, school news and reminders intended for you. Staff also see their manageable drafts."),
            ActionSpec("Read announcement", "GET", "/api/announcements/{id}", listOf(noticeId()),
                description = "Read the selected announcement or draft details.")
        )
        if (role in managers) {
            actions += newNotice("class", role)
            if (role == "principal") {
                actions += newNotice("school", role)
                actions += newNotice("role", role)
            }
            actions += ActionSpec(
                "Edit announcement draft", "PATCH", "/api/announcements/{id}",
                listOf(noticeId()) + noticeText(edit = true) + version(),
                description = "Update the title, message or type. Blank fields stay unchanged; the existing audience is preserved."
            )
            actions += ActionSpec(
                "Publish draft", "POST", "/api/announcements/{id}/publish", listOf(noticeId(), version()),
                description = "Make the notice visible to its selected audience in ONE.",
                confirmation = "Publish this notice to its selected audience?"
            )
            actions += ActionSpec(
                "Archive announcement", "POST", "/api/announcements/{id}/archive", listOf(noticeId(), version()),
                description = "Hide the notice from its audience while preserving school records.",
                confirmation = "Archive this notice? It will no longer be visible to the audience."
            )
        }
        return PageSpec("Announcements", "School notices, news and reminders. Published updates are restricted to their intended audience.", actions)
    }

    private fun timeField(key: String, label: String, required: Boolean) = FieldSpec(
        key = key, label = label, required = required, kind = "text",
        note = "Indian Standard Time. Enter YYYY-MM-DDTHH:mm:ss+05:30, for example 2027-01-05T10:30:00+05:30."
    )

    private fun meetingDetails(edit: Boolean = false) = listOf(
        FieldSpec("title", "Meeting title", required = !edit, note = "Up to 140 characters."),
        FieldSpec("agenda", "Agenda or preparation", kind = "textarea", required = false,
            note = "Up to 1,600 characters. Minimise sensitive personal details."),
        timeField("starts_at", "Starts at (IST)", !edit),
        timeField("ends_at", "Ends at (IST)", !edit),
        FieldSpec("join_url", "Video conference HTTPS link", required = !edit,
            note = "Paste a school-approved HTTPS meeting URL. ONE opens the external provider and never records or hosts video.")
    )

    private fun newMeeting(role: String, privateAppointment: Boolean): ActionSpec {
        val meetingType = if (privateAppointment) "parent_appointment" else "online_class"
        val target = listOf(
            FieldSpec("meeting_type", "Event type", kind = "select",
                choices = listOf(meetingType), default = meetingType),
            classes(), subjects(required = role == "subject_teacher")
        ) + if (privateAppointment) listOf(student()) else emptyList()
        return ActionSpec(
            title = if (privateAppointment) "Schedule parent conference" else "Schedule online class",
            method = "POST", path = "/api/meetings", fields = target + meetingDetails(),
            description = if (privateAppointment)
                "Confidential appointment for a linked parent, host and principal. Choose times on the same Indian school day."
            else "Schedule a class video meeting using your approved conference link. Conflicting class or teacher time slots are rejected."
        )
    }

    private fun meetings(role: String): PageSpec {
        val actions = mutableListOf(
            ActionSpec("Meetings and online classes", "GET", "/api/meetings",
                fields = listOf(FieldSpec("start", "From date", kind = "date", required = false),
                    FieldSpec("end", "Through date", kind = "date", required = false)),
                description = "View your upcoming, past and cancelled events. Open a scheduled meeting's HTTPS link to join the external conference."),
            ActionSpec("Meeting details & join", "GET", "/api/meetings/{id}", listOf(meetingId()),
                description = "View the time, agenda and approved meeting link. The host sees RSVP totals and private attendance notes.")
        )
        if (role in managers) {
            actions += newMeeting(role, privateAppointment = false)
            actions += newMeeting(role, privateAppointment = true)
            actions += ActionSpec(
                "Edit scheduled meeting", "PATCH", "/api/meetings/{id}",
                listOf(meetingId()) + meetingDetails(edit = true) + version(),
                description = "Update the meeting title, agenda, link or time before it starts. The audience and calendar date remain unchanged."
            )
            actions += ActionSpec(
                "Complete meeting", "POST", "/api/meetings/{id}/complete",
                listOf(meetingId(), FieldSpec("attendance_note", "Private attendance / follow-up note",
                    kind = "textarea", required = false, note = "Host and principal only. RSVP does not prove attendance."), version()),
                description = "Mark a started meeting completed and optionally record follow-up.",
                confirmation = "Mark this meeting completed? This removes its join link."
            )
            actions += ActionSpec(
                "Cancel scheduled meeting", "POST", "/api/meetings/{id}/cancel",
                listOf(meetingId(), FieldSpec("reason", "Cancellation reason",
                    kind = "textarea", note = "Up to 200 characters; visible to invited members."), version()),
                description = "Cancel the event and revoke the available join link.",
                confirmation = "Cancel this meeting? Invited members will see the cancellation."
            )
        } else if (role in setOf("parent", "student")) {
            actions += ActionSpec(
                "Reply to meeting invitation", "POST", "/api/meetings/{id}/rsvp",
                listOf(meetingId(), FieldSpec("response", "Your reply", kind = "select",
                    choices = listOf("yes", "maybe", "no"))),
                description = "Record attending, maybe or not attending. You can change your reply while the event accepts responses."
            )
        }
        return PageSpec("Meetings", "Online classes and confidential parent conferences. ONE schedules events using approved external video links.", actions)
    }

    private fun calendar(): PageSpec = PageSpec(
        "Calendar", "Your authorised school events in Indian Standard Time.",
        listOf(
            ActionSpec("View monthly agenda", "GET", "/api/calendar",
                fields = listOf(FieldSpec("month", "Month (YYYY-MM)", required = false,
                    note = "Leave blank for the current month, or enter YYYY-MM.")),
                description = "See class meetings and private appointments in the selected month."),
            ActionSpec("Open calendar event", "GET", "/api/meetings/{id}", listOf(meetingId()),
                description = "Read the selected event and join using its approved HTTPS link if available.")
        )
    )

    fun pages(role: String): List<PageSpec> =
        if (role !in schoolRoles) emptyList() else listOf(announcements(role), meetings(role), calendar())
}
