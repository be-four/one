package com.one.school

/**
 * Native dashboard descriptors for ONE's real identity API. Role-specific
 * navigation improves usability but is never treated as authorization: the
 * server checks every request and the school/identity scope.
 */
object IdentityPages {
    private const val REGISTRATIONS = "/api/admin/registrations"
    private const val SCHOOLS = "/api/admin/schools"
    private const val STAFF = "/api/staff"
    private const val CLASSES = "/api/classes"
    private const val SUBJECTS = "/api/subjects"
    private const val STUDENTS = "/api/students"

    fun pages(role: String): List<PageSpec> = when (role) {
        "platform_admin" -> listOf(registrations(), schoolAdministration(), audit(), account(false))
        "principal" -> listOf(schoolProfile(), teachingAccounts(), departmentAccounts(),
            familyAccounts(), manageStaff(), audit(), account(true))
        "class_teacher", "subject_teacher", "librarian", "fees_officer", "student", "parent" ->
            listOf(account(true))
        else -> emptyList()
    }

    private fun text(key: String, label: String, required: Boolean = true, note: String = "") =
        FieldSpec(key, label, required = required, note = note)
    private fun record(
        key: String, label: String, source: String, required: Boolean = true,
        sourceLabel: String = "name", note: String = ""
    ) = FieldSpec(key, label, kind = "select", required = required,
        source = source, sourceLabel = sourceLabel, note = note)

    private fun multi(key: String, label: String, source: String,
                      required: Boolean = true, note: String = "") =
        FieldSpec(key, label, kind = "multi", required = required, source = source, note = note)

    private fun role(value: String) =
        FieldSpec("role", "Account type", kind = "select", choices = listOf(value), default = value)

    private fun staffTarget() = record("id", "Account", STAFF, sourceLabel = "username",
        note = "Choose the specific employee, pupil or guardian account. Principal credentials are protected.")

    private fun staffName() = text("name", "Full name")
    private fun username() = text("username", "Username (optional)", false,
        "3–64 letters, numbers, dots, dashes or underscores. Leave blank to generate one.")

    private fun schoolFields(required: Boolean) = listOf(
        text("name", "School name", required),
        FieldSpec("address", "Postal address", kind = "textarea", required = required),
        text("board", "Education board", required, "Example: State Board, CBSE or ICSE"),
        text("udise_code", "UDISE+ code", false, "Exactly 11 digits if provided."),
        text("principal_name", "Principal name", required),
        text("email", "Official contact email", required),
        text("phone", "Official contact number", false),
    )

    private fun registrations() = PageSpec(
        "School applications", "Review registration requests and issue a principal login.",
        listOf(
            ActionSpec("Pending applications", "GET", "$REGISTRATIONS?status=pending",
                description = "Inspect school information before approving."),
            ActionSpec("All applications", "GET", REGISTRATIONS,
                description = "View pending, approved and rejected requests."),
            ActionSpec("Approve an application", "POST", "$REGISTRATIONS/{id}/approve", listOf(
                record("id", "Pending school", "$REGISTRATIONS?status=pending"),
                text("principal_username", "Principal username (optional)", false,
                    "Leave blank to create a unique username.")
            ), description = "Approve the school's access and receive its one-time principal password.",
                confirmation = "Approve this school? ONE currently permits one approved school. The administrator must share the temporary password privately."),
            ActionSpec("Reject an application", "POST", "$REGISTRATIONS/{id}/reject", listOf(
                record("id", "Pending school", "$REGISTRATIONS?status=pending"),
                FieldSpec("reason", "Reason", kind = "textarea", required = false,
                    note = "Optional internal reason, up to 300 characters.")
            ), confirmation = "Reject this selected registration request?")
        )
    )

    private fun schoolAdministration() = PageSpec(
        "School access", "Manage access, school status and principal recovery.",
        listOf(
            ActionSpec("Approved schools", "GET", SCHOOLS,
                description = "Review current approved or suspended schools."),
            ActionSpec("Change school access", "PATCH", "$SCHOOLS/{id}", listOf(
                record("id", "School", SCHOOLS),
                FieldSpec("active", "Enable school access", kind = "bool", default = "true",
                    note = "Off suspends every school account, without deleting records. Existing sessions are revoked.")
            ), confirmation = "Apply this access status? Changing school status will revoke its existing sessions."),
            ActionSpec("Reset principal password", "POST", "$SCHOOLS/{id}/reset-principal-password", listOf(
                record("id", "School", SCHOOLS)
            ), description = "Generate a temporary password for first-login rotation.",
                confirmation = "Reset this principal's credentials and revoke existing sessions? Share the new temporary password privately.")
        )
    )

    private fun schoolProfile() = PageSpec(
        "School profile", "Official identity and academic administration.",
        listOf(
            ActionSpec("View school profile", "GET", "/api/school"),
            ActionSpec("Update school profile", "PATCH", "/api/school",
                schoolFields(false) + text("academic_year", "Academic year", false, "Example: 2026-2027"),
                description = "Only filled fields will be changed. Existing data is preserved for blanks.",
                confirmation = "Save the selected school profile changes?")
        )
    )

    private fun teachingAccounts() = PageSpec(
        "Teacher accounts", "Issue class and subject-specific teacher logins.",
        listOf(
            ActionSpec("Create class teacher", "POST", STAFF, listOf(
                staffName(), username(), role("class_teacher"),
                multi("class_ids", "Assigned classes", CLASSES)
            ), description = "Class teachers can manage attendance and students only in their assigned classes.",
                confirmation = "Create this teacher account? A temporary password will be generated."),
            ActionSpec("Create subject teacher", "POST", STAFF, listOf(
                staffName(), username(), role("subject_teacher"),
                multi("class_ids", "Assigned classes", CLASSES),
                multi("subject_ids", "Assigned subjects", SUBJECTS,
                    note = "Subjects must be attached to the selected classes."),
                FieldSpec("assignments", "Exact class/subject pairs (optional)", kind = "objects", required = false,
                    children = listOf(
                        record("class_id", "Class", CLASSES),
                        record("subject_id", "Subject", SUBJECTS)
                    ),
                    note = "Leave empty to infer valid class/subject pairs.")
            ), description = "Create a subject teacher with explicit teaching permissions.",
                confirmation = "Create this subject teacher account? A temporary password will be generated.")
        )
    )

    private fun departmentAccounts() = PageSpec(
        "Department accounts", "Create separate logins for library and finance operations.",
        listOf(
            ActionSpec("Create library manager", "POST", STAFF,
                listOf(staffName(), username(), role("librarian")),
                description = "The library account manages catalogue and circulation only.",
                confirmation = "Create this library manager account?"),
            ActionSpec("Create fees officer", "POST", STAFF,
                listOf(staffName(), username(), role("fees_officer")),
                description = "The fees account manages fee plans, dues, payments and reports.",
                confirmation = "Create this finance department account?")
        )
    )

    private fun familyAccounts() = PageSpec(
        "Student & parent access", "Link families to their own student records.",
        listOf(
            ActionSpec("Create student login", "POST", STAFF, listOf(
                staffName(), username(), role("student"),
                record("student_id", "Linked student", STUDENTS,
                    note = "Only one login may be linked to each pupil.")
            ), description = "Students may see only their own protected records.",
                confirmation = "Create a login for this student?"),
            ActionSpec("Create guardian login", "POST", STAFF, listOf(
                staffName(), username(), role("parent"),
                multi("parent_student_ids", "Linked children", STUDENTS)
            ), description = "The guardian sees only the selected linked pupils.",
                confirmation = "Create a guardian account linked to these pupils?"),
            ActionSpec("Update guardian links", "PATCH", "$STAFF/{id}", listOf(
                staffTarget(), multi("parent_student_ids", "Linked children", STUDENTS,
                    note = "Select the full replacement list of the guardian's children.")
            ), confirmation = "Replace this guardian's student links? Only the selected pupils will be visible to the guardian.")
        )
    )

    private fun manageStaff() = PageSpec(
        "Manage accounts", "Review school logins, update permissions and reset credentials.",
        listOf(
            ActionSpec("All school accounts", "GET", STAFF),
            ActionSpec("Edit account name", "PATCH", "$STAFF/{id}", listOf(staffTarget(), staffName())),
            ActionSpec("Change teacher assignments", "PATCH", "$STAFF/{id}", listOf(
                staffTarget(),
                multi("class_ids", "Assigned classes", CLASSES,
                    note = "Choose the full replacement class list."),
                multi("subject_ids", "Assigned subjects", SUBJECTS, false,
                    note = "For subject teachers, select the appropriate full replacement list."),
                FieldSpec("assignments", "Exact class/subject pairs (optional)", kind = "objects", required = false,
                    children = listOf(record("class_id", "Class", CLASSES), record("subject_id", "Subject", SUBJECTS)),
                    note = "If selected, these become the explicit allowed class/subject pairs.")
            ), description = "Replace teaching permissions; account roles cannot be changed.",
                confirmation = "Update this teacher's access to the selected classes and subjects?"),
            ActionSpec("Reset account password", "POST", "$STAFF/{id}/reset-password", listOf(staffTarget()),
                description = "Generate a new temporary password. The current password is invalidated.",
                confirmation = "Reset this account's password and revoke active sessions?"),
            ActionSpec("Deactivate account", "DELETE", "$STAFF/{id}", listOf(staffTarget()),
                description = "Disable login without deleting school records.",
                confirmation = "Deactivate the selected account and end its active sessions?"),
            ActionSpec("Change account access", "PATCH", "$STAFF/{id}", listOf(
                staffTarget(),
                FieldSpec("active", "Enable this account", kind = "bool", default = "true")
            ), confirmation = "Apply the chosen access status to this account?")
        )
    )

    private fun audit() = PageSpec(
        "Audit history", "Review administrative actions recorded by ONE.",
        listOf(ActionSpec("Recent audit events", "GET", "/api/audit",
            listOf(FieldSpec("limit", "Maximum events", kind = "int", required = false, default = "200",
                note = "Choose 1–500 events.")),
            description = "View server-recorded activity without passwords, session tokens or other secrets."))
    )

    private fun account(includeSchool: Boolean) = PageSpec(
        "Account & privacy", "Your signed-in identity and account details.",
        buildList {
            add(ActionSpec("My account", "GET", "/api/auth/me"))
            if (includeSchool) add(ActionSpec("My school", "GET", "/api/school"))
            // MainActivity owns sign out and the forced password-rotation flow;
            // this action also exposes the ordinary security settings change.
            add(ActionSpec("Change password", "POST", "/api/auth/password", listOf(
                FieldSpec("current_password", "Current password", kind = "password"),
                FieldSpec("new_password", "New password", kind = "password",
                    note = "Use a unique passphrase of at least 12 characters.")
            ), description = "Changes your password and revokes previous sessions.",
                confirmation = "Change your password?"))
        }
    )
}
