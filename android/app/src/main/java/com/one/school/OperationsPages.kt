package com.one.school

/**
 * Native operation descriptors. Read access and financial mutation rights mirror
 * the FastAPI authorization policy; every request is still checked server-side.
 */
object OperationsPages {
    private const val FEES = "/api/fees"
    private const val LIBRARY = "/api/library"
    private val feeRoles = setOf("principal", "fees_officer")
    private val libraryRoles = setOf("principal", "librarian")
    private val familyRoles = setOf("student", "parent")

    fun pages(role: String): List<PageSpec> = buildList {
        if (role in feeRoles || role in familyRoles) add(feePage(role))
        if (role in libraryRoles || role in familyRoles) add(libraryPage(role))
    }

    private fun select(
        key: String, label: String, endpoint: String, sourceLabel: String = "name",
        required: Boolean = true, note: String = ""
    ) = FieldSpec(key, label, "select", required, source = endpoint, sourceLabel = sourceLabel, note = note)

    private fun due() = select("due_id", "Fee due", "$FEES/dues", "student.name", note = "Open Fee dues first to verify the title, pupil and outstanding amount.")
    private fun plan() = select("plan_id", "Fee plan", "$FEES/plans", "title")
    private fun pupil(required: Boolean = true, endpoint: String = "$FEES/students") =
        select("student_id", "Student", endpoint, required = required)
    private fun copy() = select("book_id", "Physical book copy", "$LIBRARY/catalog", "accession_no",
        note = "Select the accession number, not simply the book title.")
    private fun paymentId() = select("payment_id", "Receipt / payment", "$FEES/dues#payments", "receipt_number",
        note = "Choose a receipt belonging to the selected fee due.")
    private fun amount() = FieldSpec("amount_paise", "Amount (paise)", "int",
        note = "100 paise = ₹1. Enter 123450 for ₹1,234.50. No decimals or currency symbols.")
    private fun requestId() = FieldSpec("request_id", "Request reference", kind = "uuid",
        note = "Unique reference for this operation. Keep unchanged if retrying the same request; generate a new one for a different payment or issue.")
    private fun feePage(role: String): PageSpec {
        val staff = role in feeRoles
        return PageSpec(
            if (staff) "Fees & collections" else "My school fees",
            if (staff) "Fee plans, outstanding dues, offline collections and receipts."
            else "Review your own or linked children's fees and recorded receipts.",
            buildList {
                add(ActionSpec("View fee dues", "GET", "$FEES/dues", buildList {
                    add(pupil(false))
                    if (staff) add(select("class_id", "Class", "/api/classes", required = false))
                }, "Choose a pupil or leave filters blank to see all permitted dues, amounts, status and receipt history."))
                add(ActionSpec("View student accounts", "GET", "$FEES/students",
                    description = "Directory of permitted fee accounts."))
                add(ActionSpec("View printable receipt", "GET", "$FEES/receipts/{due_id}/{payment_id}?format=json",
                    listOf(due(), paymentId()), "Open the original offline payment receipt. Voided receipts remain visible and clearly marked."))
                if (staff) {
                    add(ActionSpec("Fee collection report", "GET", "$FEES/report",
                        description = "Assigned amounts, receipts, outstanding and overdue balances, grouped by class."))
                    add(ActionSpec("View fee plans", "GET", "$FEES/plans",
                        description = "Inspect class fee schedules and due dates."))
                    add(ActionSpec("Create fee plan", "POST", "$FEES/plans", listOf(
                        FieldSpec("title", "Fee plan title"),
                        select("class_id", "Class", "/api/classes"),
                        amount(), FieldSpec("due_date", "Payment due date", "date"),
                        FieldSpec("description", "Description", "textarea", required = false)
                    ), description = "Create the plan before assigning it to students.",
                        confirmation = "Create this fee plan with the specified amount and due date?"))
                    add(ActionSpec("Assign fee to whole class", "POST", "$FEES/plans/{plan_id}/assign", listOf(
                        plan()
                    ), "Creates one due for each active student in the plan's class. Existing dues are not duplicated.",
                        "Assign the selected fee plan to all active students of its class?"))
                    add(ActionSpec("Assign fee to selected students", "POST", "$FEES/plans/{plan_id}/assign", listOf(
                        plan(), FieldSpec("student_ids", "Select active students", "multi", source = "$FEES/students",
                            note = "Select only active students in this plan's class.")
                    ), "Create dues for the selected students only.",
                        "Assign the plan only to the selected students?"))
                    add(ActionSpec("Record payment", "POST", "$FEES/dues/{due_id}/payments", listOf(
                        due(), amount(),
                        FieldSpec("method", "Payment method", "select", choices = listOf("cash", "upi", "bank_transfer", "cheque", "other"), default = "cash"),
                        FieldSpec("paid_on", "Paid on", "date"),
                        FieldSpec("reference", "External payment reference", required = false, note = "Do not enter bank account numbers or sensitive card data."),
                        FieldSpec("note", "Ledger note", "textarea", required = false),
                        requestId()
                    ), "Record only a payment the school has already received. This is not a payment gateway.",
                        "Confirm the payment has been received and the fee due, amount and date are correct. Record this payment?"))
                }
                if (role == "principal") {
                    add(ActionSpec("Void incorrect receipt", "POST", "$FEES/dues/{due_id}/payments/{payment_id}/void",
                        listOf(due(), paymentId(), FieldSpec("reason", "Correction reason", "textarea",
                            note = "Explain the correction in at least five characters.")),
                        "Original receipt remains in the audit history. Voiding restores the outstanding balance.",
                        "Void this receipt? This changes the fee balance and preserves the original record."))
                }
            }
        )
    }

    private fun libraryPage(role: String): PageSpec {
        val staff = role in libraryRoles
        return PageSpec(
            if (staff) "Library & circulation" else "My library",
            if (staff) "Catalog, physical copies, loans, book returns and overdue reporting."
            else "Browse the school catalog and check your own or linked children's borrowing history.",
            buildList {
                add(ActionSpec("Browse and search catalog", "GET", "$LIBRARY/catalog",
                    listOf(FieldSpec("q", "Search title, author, accession, ISBN or category", required = false)),
                    "See each physical copy and whether it is available."))
                add(ActionSpec(if (staff) "Loan register" else "Borrowing history", "GET", "$LIBRARY/loans",
                    buildList {
                        add(FieldSpec("status", "Loan status", "select", choices = listOf("all", "active", "returned", "overdue"), default = "all"))
                        if (staff) add(pupil(false, "$LIBRARY/students"))
                    }, "Review loans, due dates and return records. Select overdue to find late books."))
                add(ActionSpec("Overdue books", "GET", "$LIBRARY/loans?status=overdue",
                    description = "Only outstanding loans past their due date."))
                if (staff) {
                    add(ActionSpec("Library inventory report", "GET", "$LIBRARY/report",
                        description = "Physical copy counts, active loans, overdue and retired copies."))
                    add(ActionSpec("Eligible students", "GET", "$LIBRARY/students",
                        description = "Active students eligible for school library borrowing."))
                    add(ActionSpec("Register a book copy", "POST", "$LIBRARY/books", listOf(
                        FieldSpec("accession_no", "Unique accession number"),
                        FieldSpec("title", "Book title"),
                        FieldSpec("author", "Author", required = false),
                        FieldSpec("isbn", "ISBN", required = false),
                        FieldSpec("category", "Category", required = false),
                        FieldSpec("shelf", "Shelf location", required = false)
                    ), "Register a unique accession number for every physical copy."))
                    add(ActionSpec("Edit copy information", "PATCH", "$LIBRARY/books/{book_id}", listOf(
                        copy(), FieldSpec("title", "New title", required = false),
                        FieldSpec("author", "New author", required = false),
                        FieldSpec("isbn", "New ISBN", required = false),
                        FieldSpec("category", "New category", required = false),
                        FieldSpec("shelf", "New shelf location", required = false)
                    ), "Leave unchanged fields blank. The accession number cannot be changed."))
                    add(ActionSpec("Retire or restore a copy", "PATCH", "$LIBRARY/books/{book_id}", listOf(
                        copy(), FieldSpec("active", "Active copy", "bool", default = "true",
                            note = "Turn off to retire, on to restore. An issued copy must be returned before retirement.")
                    ), "Retired copies are excluded from the family catalog.",
                        "Change the selected copy's active status?"))
                    add(ActionSpec("Issue a book", "POST", "$LIBRARY/books/{book_id}/issue", listOf(
                        copy(), pupil(true, "$LIBRARY/students"),
                        FieldSpec("due_date", "Return due date", "date"), requestId()
                    ), "Issue one available physical copy to an active student.",
                        "Confirm this copy is being handed to the selected student. Issue now?"))
                    add(ActionSpec("Record a return", "POST", "$LIBRARY/books/{book_id}/return", listOf(
                        copy(), select("loan_id", "Active loan", "$LIBRARY/loans?status=active", "book_title",
                            note = "Choose the loan matching the accession number selected above.")
                    ), "Record the physical book's return. The catalog becomes available again.",
                        "Confirm you have received the physical book and selected its correct loan. Record return?"))
                }
            }
        )
    }
}
