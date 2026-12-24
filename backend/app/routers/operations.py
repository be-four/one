"""School-specific financial receipts and library circulation.

Amounts are integer paise. Payment and loan histories are embedded in their own
versioned aggregate so concurrent updates cannot over-collect fees or double-issue
copies. Prior entries are never deleted. This is an offline record keeper, not a
payment processor or external lending service.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
from html import escape
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Query
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from ..core.auth import require, audit_op
from ..core.store import Conflict, NotFound, GLOBAL

router = APIRouter(prefix="/api", tags=["Fees and Library"])

FINANCE = ("principal", "fees_officer")
LIBRARY = ("principal", "librarian")
OWN = ("student", "parent")
IST = timezone(timedelta(hours=5, minutes=30))
Money = Annotated[int, Field(strict=True, gt=0, le=100_000_000)]
Identifier = Annotated[str, Field(min_length=1, max_length=160)]
Text = Annotated[str, Field(min_length=1, max_length=160)]
Notes = Annotated[str, Field(max_length=500)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class FeePlan(Input):
    title: Text
    class_id: Identifier
    amount_paise: Money
    due_date: date
    description: Notes = ""


class AssignFees(Input):
    student_ids: list[Identifier] | None = Field(default=None, max_length=500)


class RecordPayment(Input):
    amount_paise: Money
    method: Literal["cash", "upi", "bank_transfer", "cheque", "other"]
    paid_on: date
    reference: Annotated[str, Field(max_length=120)] = ""
    note: Notes = ""
    request_id: Annotated[str, Field(min_length=8, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")]


class VoidPayment(Input):
    reason: Annotated[str, Field(min_length=5, max_length=500)]


class BookInput(Input):
    accession_no: Annotated[str, Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9][A-Za-z0-9. /_-]*$")]
    title: Text
    author: Annotated[str, Field(max_length=160)] = ""
    isbn: Annotated[str, Field(max_length=32)] = ""
    category: Annotated[str, Field(max_length=80)] = ""
    shelf: Annotated[str, Field(max_length=80)] = ""


class BookEdit(Input):
    title: Text | None = None
    author: Annotated[str, Field(max_length=160)] | None = None
    isbn: Annotated[str, Field(max_length=32)] | None = None
    category: Annotated[str, Field(max_length=80)] | None = None
    shelf: Annotated[str, Field(max_length=80)] | None = None
    active: bool | None = None


class IssueBook(Input):
    student_id: Identifier
    due_date: date
    request_id: Annotated[str, Field(min_length=8, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")]


class ReturnBook(Input):
    loan_id: Identifier


def _today() -> date:
    return datetime.now(IST).date()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _store(request: Request, user: dict):
    scope = user.get("school_id")
    if not scope or user.get("role") == "platform_admin":
        raise HTTPException(403, "School access required")
    return request.app.state.store, scope


def _get(store, scope, collection, ident, message="Record not found"):
    doc = store.get(scope, collection, ident)
    if not doc:
        raise HTTPException(404, message)
    return doc


def _cas(store, scope, collection, doc, changes, user, action, entity, details=None):
    try:
        return store.transact([
            {"op": "update", "scope": scope, "collection": collection, "id": doc["id"],
             "changes": changes, "expected_version": doc["version"]},
            audit_op(user, action, entity, doc["id"], details),
        ])[0]
    except NotFound:
        raise HTTPException(404, "Record no longer exists") from None
    except Conflict:
        raise HTTPException(409, "Record changed. Please refresh and retry.") from None


def _create(store, scope, collection, ident, doc, user, action, entity, details=None):
    return store.transact([
        {"op": "create", "scope": scope, "collection": collection, "id": ident, "doc": doc},
        audit_op(user, action, entity, ident, details),
    ])[0]


def _student(store, scope, ident, active=False):
    student = _get(store, scope, "students", ident, "Student not found")
    if active and not student.get("active", True):
        raise HTTPException(400, "Student is not active")
    return student


def _own_ids(user):
    if user.get("role") == "student":
        return {user.get("student_id")} - {None, ""}
    if user.get("role") == "parent":
        values = user.get("parent_student_ids") or []
        return {item for item in values if isinstance(item, str)} if isinstance(values, list) else set()
    return set()


def _student_minimal(student: dict) -> dict:
    return {k: student.get(k) for k in ("id", "name", "admission_no", "class_id", "roll_no", "active")}


def _people(store, scope, user, active_only=True):
    own = _own_ids(user)
    students = [s for s in store.list(scope, "students") if (not active_only or s.get("active", True))
                and (user["role"] not in OWN or s.get("id") in own)]
    return sorted((_student_minimal(x) for x in students), key=lambda s: (str(s.get("class_id") or ""), str(s.get("name") or "").casefold()))


def _due_id(plan_id, student_id):
    return sha256((plan_id + "\x00" + student_id).encode()).hexdigest()[:40]


def _balance(doc):
    paid = sum(p["amount_paise"] for p in doc.get("payments", []) if p.get("status") == "recorded")
    return doc["amount_paise"] - paid, paid


def _fee_view(doc, student=None, family=False):
    outstanding, paid = _balance(doc)
    if family:
        doc = {k: v for k, v in doc.items() if k != "assigned_by"}
        doc["payments"] = [{k: v for k, v in p.items()
                            if k not in {"recorded_by", "voided_by", "request_id", "note"}}
                           for p in doc.get("payments", [])]
    return {**doc, "paid_paise": paid, "outstanding_paise": outstanding,
            "student": _student_minimal(student) if student else None,
            "status": "paid" if outstanding == 0 else ("overdue" if doc["due_date"] < _today().isoformat() else ("partial" if paid else "unpaid"))}


def _require_due(store, scope, due_id, user):
    doc = _get(store, scope, "fee_dues", due_id, "Fee due not found")
    if user["role"] in OWN and doc.get("student_id") not in _own_ids(user):
        raise HTTPException(404, "Fee due not found")
    return doc


@router.get("/fees/students")
def fee_students(request: Request, user: dict = Depends(require(*FINANCE, *OWN))):
    store, scope = _store(request, user)
    return _people(store, scope, user, active_only=False)


@router.get("/fees/plans")
def fee_plans(request: Request, user: dict = Depends(require(*FINANCE))):
    store, scope = _store(request, user)
    return sorted(store.list(scope, "fee_plans"), key=lambda x: (x.get("due_date", ""), x.get("title", "")))


@router.post("/fees/plans", status_code=201)
def add_fee_plan(body: FeePlan, request: Request, user: dict = Depends(require(*FINANCE))):
    store, scope = _store(request, user)
    school_class = _get(store, scope, "classes", body.class_id, "Class not found")
    doc = _create(store, scope, "fee_plans", uuid4().hex, {**body.model_dump(mode="json"),
        "academic_year": school_class.get("academic_year", ""), "class_name": school_class.get("name", ""),
        "created_by": user["id"]}, user, "fee.plan.created", "fee_plan", {"class_id": body.class_id})
    return doc


@router.post("/fees/plans/{plan_id}/assign")
def assign_fee_plan(plan_id: str, body: AssignFees, request: Request, user: dict = Depends(require(*FINANCE))):
    store, scope = _store(request, user)
    plan = _get(store, scope, "fee_plans", plan_id, "Fee plan not found")
    roster = {s["id"]: s for s in store.list(scope, "students") if s.get("class_id") == plan["class_id"] and s.get("active", True)}
    ids = list(roster) if body.student_ids is None else list(dict.fromkeys(body.student_ids))
    if not ids:
        raise HTTPException(400, "No active students selected")
    if len(ids) > 500:
        raise HTTPException(400, "Assign at most 500 students at once")
    if any(s not in roster for s in ids):
        raise HTTPException(400, "Selected students must be active members of this class")
    created = existing = 0
    for sid in ids:
        did = _due_id(plan_id, sid)
        try:
            _create(store, scope, "fee_dues", did, {"student_id": sid, "plan_id": plan_id,
                "title": plan["title"], "class_id": plan["class_id"], "academic_year": plan.get("academic_year", ""),
                "amount_paise": plan["amount_paise"], "due_date": plan["due_date"], "payments": [],
                "assigned_by": user["id"]}, user, "fee.due.assigned", "fee_due", {"plan_id": plan_id})
            created += 1
        except Conflict:
            existing += 1
    return {"created": created, "existing": existing, "total": len(ids)}


@router.get("/fees/dues")
def fee_dues(request: Request, student_id: str | None = Query(None), class_id: str | None = Query(None),
             user: dict = Depends(require(*FINANCE, *OWN))):
    store, scope = _store(request, user)
    own = _own_ids(user)
    if user["role"] in OWN and student_id and student_id not in own:
        raise HTTPException(404, "Student not found")
    # Only return school records and own-child records when accessed by families.
    people = {p["id"]: p for p in _people(store, scope, user, active_only=False)}
    result = []
    for d in store.list(scope, "fee_dues"):
        if user["role"] in OWN and d.get("student_id") not in own:
            continue
        if student_id and d.get("student_id") != student_id:
            continue
        if class_id and d.get("class_id") != class_id:
            continue
        result.append(_fee_view(d, people.get(d.get("student_id")), family=user["role"] in OWN))
    return sorted(result, key=lambda x: (x.get("due_date", ""), x.get("title", ""), str((x.get("student") or {}).get("name", ""))))


@router.post("/fees/dues/{due_id}/payments", status_code=201)
def record_payment(due_id: str, body: RecordPayment, request: Request, user: dict = Depends(require(*FINANCE))):
    store, scope = _store(request, user)
    if body.paid_on > _today():
        raise HTTPException(400, "Payment date cannot be in the future")
    doc = _require_due(store, scope, due_id, user)
    payments = list(doc.get("payments", []))
    payload = body.model_dump(mode="json")
    # Repeating a request after a timeout must not post the fee twice.
    for prev in payments:
        if prev.get("request_id") == body.request_id:
            if any(prev.get(k) != v for k, v in payload.items()):
                raise HTTPException(409, "Payment request ID already used with different details")
            return {"payment": prev, "due": _fee_view(doc)}
    outstanding, _ = _balance(doc)
    if body.amount_paise > outstanding:
        raise HTTPException(400, "Payment exceeds the outstanding amount")
    if len(payments) >= 100:
        raise HTTPException(409, "This due has reached the 100-entry ledger limit")
    # The aggregate ID and monotonic entry position make the receipt unique and
    # stable. A stale writer cannot reserve the same receipt because CAS fails.
    seq = len(payments) + 1
    payment = {**payload, "id": uuid4().hex, "receipt_number": f"R-{due_id.upper()}-{seq:03d}",
               "status": "recorded", "recorded_at": _now(), "recorded_by": user["id"]}
    result = _cas(store, scope, "fee_dues", doc, {"payments": [*payments, payment]}, user, "fee.payment.recorded", "fee_due", {"receipt_number": payment["receipt_number"], "amount_paise": body.amount_paise})
    return {"payment": payment, "due": _fee_view(result)}


@router.post("/fees/dues/{due_id}/payments/{payment_id}/void")
def void_payment(due_id: str, payment_id: str, body: VoidPayment, request: Request, user: dict = Depends(require("principal"))):
    store, scope = _store(request, user)
    doc = _require_due(store, scope, due_id, user)
    payments = [dict(p) for p in doc.get("payments", [])]
    selected = next((p for p in payments if p.get("id") == payment_id), None)
    if not selected:
        raise HTTPException(404, "Receipt not found")
    if selected.get("status") == "void":
        if selected.get("void_reason") != body.reason:
            raise HTTPException(409, "This receipt has already been voided")
        return {"payment": selected, "due": _fee_view(doc)}
    selected.update(status="void", void_reason=body.reason, voided_by=user["id"], voided_at=_now())
    updated = _cas(store, scope, "fee_dues", doc, {"payments": payments}, user, "fee.payment.voided", "fee_due",
          {"receipt_number": selected["receipt_number"], "reason": body.reason})
    return {"payment": selected, "due": _fee_view(updated)}


@router.get("/fees/report")
def fees_report(request: Request, user: dict = Depends(require(*FINANCE))):
    store, scope = _store(request, user)
    rows = store.list(scope, "fee_dues")
    classes: dict[str, dict] = {}
    totals = {"assigned_paise": 0, "paid_paise": 0, "outstanding_paise": 0, "overdue_paise": 0, "due_count": 0, "payment_count": 0, "void_count": 0}
    for d in rows:
        outstanding, paid = _balance(d)
        row = classes.setdefault(d["class_id"], {"class_id": d["class_id"], "assigned_paise": 0, "paid_paise": 0, "outstanding_paise": 0, "overdue_paise": 0, "due_count": 0})
        vals = {"assigned_paise": d["amount_paise"], "paid_paise": paid, "outstanding_paise": outstanding,
                "overdue_paise": outstanding if d["due_date"] < _today().isoformat() else 0, "due_count": 1}
        for k, v in vals.items():
            row[k] += v
            totals[k] += v
        for p in d.get("payments", []):
            totals["payment_count" if p.get("status") == "recorded" else "void_count"] += 1
    return {"totals": totals, "classes": list(classes.values()), "currency": "INR", "as_of": _today().isoformat()}


def _money(paise):
    return f"₹{paise // 100:,}.{paise % 100:02d}"


@router.get("/fees/receipts/{due_id}/{payment_id}", response_class=HTMLResponse)
def receipt(due_id: str, payment_id: str, request: Request, format: Literal["html","json"] = "html", user: dict = Depends(require(*FINANCE, *OWN))):
    store, scope = _store(request, user)
    doc = _require_due(store, scope, due_id, user)
    payment = next((p for p in doc.get("payments", []) if p.get("id") == payment_id), None)
    if not payment:
        raise HTTPException(404, "Receipt not found")
    info = store.get(scope, "students", doc["student_id"]) or {}
    school = store.get(GLOBAL, "schools", scope) or {}
    if format == "json":
        return JSONResponse({
            "school": school.get("name") or school.get("school_name") or "ONE · School",
            "receipt_number": payment["receipt_number"], "student_name": info.get("name", ""),
            "admission_no": info.get("admission_no", ""), "fee": doc["title"],
            "amount_paise": payment["amount_paise"], "amount_inr": _money(payment["amount_paise"]),
            "paid_on": payment["paid_on"], "method": payment["method"],
            "reference": payment.get("reference", ""), "status": payment.get("status", "recorded"),
            "void_reason": payment.get("void_reason") if payment.get("status") == "void" else None,
            "notice": "Recorded offline payment. Not bank or payment-provider confirmation."
        }, headers={"Cache-Control": "no-store"})
    def h(value):
        return escape(str(value if value is not None else ""), quote=True)
    rows = [("Receipt number", payment["receipt_number"]), ("Student", info.get("name", "")),
            ("Admission number", info.get("admission_no", "")), ("Fee", doc["title"]),
            ("Recorded payment", _money(payment["amount_paise"])), ("Payment date", payment["paid_on"]),
            ("Method", payment["method"].replace("_", " ").title()), ("Reference", payment.get("reference", "")),
            ("Status", "VOID" if payment.get("status") == "void" else "Recorded")]
    if payment.get("status") == "void":
        rows.append(("Void reason", payment.get("void_reason", "")))
    content = "".join(f"<tr><th>{h(k)}</th><td>{h(v)}</td></tr>" for k, v in rows)
    return HTMLResponse(f'''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Fee receipt</title><style>body{{font-family:Arial,sans-serif;margin:28px;color:#15283d}}main{{max-width:700px;margin:auto}}header{{border-bottom:2px solid #15283d;padding-bottom:12px}}h1{{margin:0 0 5px;font-size:24px}}table{{width:100%;border-collapse:collapse;margin-top:24px;overflow-wrap:anywhere}}th,td{{text-align:left;border-bottom:1px solid #dbe2ea;padding:13px 5px}}th{{width:36%;font-size:13px}}footer{{font-size:12px;color:#4b5a6a;margin-top:24px}}@media print{{body{{margin:0}}.noprint{{display:none}}}}</style><main><header><h1>{h(school.get("name") or school.get("school_name") or "ONE · School")}</h1><div>School fee receipt · Offline payment record · INR</div></header><table>{content}</table><footer>Generated from the school's financial register. This document is a record of a manually entered payment, not confirmation from a bank or payment provider. <p class="noprint">Use your browser's Print or Save as PDF option.</p></footer></main></html>''', headers={"Cache-Control": "no-store", "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"})


# ---- Library: one record per physical accession, one active circulation loan. ----

def _accession_id(number):
    return sha256(number.strip().casefold().encode()).hexdigest()[:40]


def _current_loan(book):
    return next((p for p in reversed(book.get("loans", [])) if not p.get("returned_at")), None)


def _book_view(book, staff=False):
    loan = _current_loan(book)
    view = {k: book.get(k) for k in ("id", "accession_no", "title", "author", "isbn", "category", "shelf", "active", "version")}
    view["available"] = bool(book.get("active", True) and loan is None)
    view["status"] = "retired" if not book.get("active", True) else ("issued" if loan else "available")
    if staff:
        view["current_loan"] = loan
    return view


@router.get("/library/students")
def library_students(request: Request, user: dict = Depends(require(*LIBRARY))):
    store, scope = _store(request, user)
    return _people(store, scope, user)


@router.get("/library/catalog")
def catalog(request: Request, q: str = Query("", max_length=120), user: dict = Depends(require(*LIBRARY, *OWN))):
    store, scope = _store(request, user)
    staff = user["role"] in LIBRARY
    q = q.casefold().strip()
    books = [_book_view(b, staff) for b in store.list(scope, "library_books")
             if (staff or b.get("active", True)) and (not q or any(q in str(b.get(k) or "").casefold() for k in ("title", "author", "accession_no", "isbn", "category")))]
    return sorted(books, key=lambda b: (str(b.get("title", "")).casefold(), str(b.get("accession_no", ""))))


@router.post("/library/books", status_code=201)
def add_book(body: BookInput, request: Request, user: dict = Depends(require(*LIBRARY))):
    store, scope = _store(request, user)
    ident = _accession_id(body.accession_no)
    try:
        book = _create(store, scope, "library_books", ident, {**body.model_dump(mode="json"), "active": True, "loans": [], "created_by": user["id"]}, user, "library.book.added", "library_book", {"accession_no": body.accession_no})
    except Conflict:
        raise HTTPException(409, "Accession number already exists in this school") from None
    return _book_view(book, True)


@router.patch("/library/books/{book_id}")
def edit_book(book_id: str, body: BookEdit, request: Request, user: dict = Depends(require(*LIBRARY))):
    store, scope = _store(request, user)
    book = _get(store, scope, "library_books", book_id, "Book not found")
    changes = body.model_dump(exclude_none=True)
    if not changes:
        raise HTTPException(400, "No changes supplied")
    if changes.get("active") is False and _current_loan(book):
        raise HTTPException(409, "Return the copy before retiring it")
    updated = _cas(store, scope, "library_books", book, changes, user, "library.book.updated", "library_book", {"fields": list(changes)})
    return _book_view(updated, True)


@router.post("/library/books/{book_id}/issue", status_code=201)
def issue_book(book_id: str, body: IssueBook, request: Request, user: dict = Depends(require(*LIBRARY))):
    store, scope = _store(request, user)
    book = _get(store, scope, "library_books", book_id, "Book not found")
    loans = list(book.get("loans", []))
    for prev in loans:
        if prev.get("request_id") == body.request_id:
            if prev["student_id"] != body.student_id or prev["due_date"] != body.due_date.isoformat():
                raise HTTPException(409, "Issue request ID already used with different details")
            return {"book": _book_view(book, True), "loan": prev}
    if body.due_date < _today() or body.due_date > _today() + timedelta(days=365):
        raise HTTPException(400, "Due date must be today or within one year")
    student = _student(store, scope, body.student_id, active=True)
    if not book.get("active", True):
        raise HTTPException(400, "Book is retired")
    if _current_loan(book):
        raise HTTPException(409, "This copy has already been issued")
    # Document envelopes are bounded; keep a generous finite aggregate size.
    if len(loans) >= 300:
        raise HTTPException(409, "Accession history limit reached; contact the administrator for archival")
    loan = {"id": uuid4().hex, "request_id": body.request_id, "student_id": student["id"],
            "issued_on": _today().isoformat(), "due_date": body.due_date.isoformat(),
            "issued_at": _now(), "issued_by": user["id"], "returned_at": None, "returned_on": None}
    updated = _cas(store, scope, "library_books", book, {"loans": [*loans, loan]}, user, "library.book.issued", "library_book", {"loan_id": loan["id"], "student_id": body.student_id})
    return {"book": _book_view(updated, True), "loan": loan}


@router.post("/library/books/{book_id}/return")
def return_book(book_id: str, body: ReturnBook, request: Request, user: dict = Depends(require(*LIBRARY))):
    store, scope = _store(request, user)
    book = _get(store, scope, "library_books", book_id, "Book not found")
    loans = [dict(p) for p in book.get("loans", [])]
    loan = next((p for p in loans if p.get("id") == body.loan_id), None)
    if not loan:
        raise HTTPException(404, "Loan record not found")
    if loan.get("returned_at"):
        return {"book": _book_view(book, True), "loan": loan}
    loan.update(returned_at=_now(), returned_on=_today().isoformat(), returned_by=user["id"])
    updated = _cas(store, scope, "library_books", book, {"loans": loans}, user, "library.book.returned", "library_book", {"loan_id": loan["id"]})
    return {"book": _book_view(updated, True), "loan": loan}


@router.get("/library/loans")
def loans(request: Request, status: Literal["all", "active", "returned", "overdue"] = "all", student_id: str | None = Query(None),
          user: dict = Depends(require(*LIBRARY, *OWN))):
    store, scope = _store(request, user)
    own = _own_ids(user)
    if student_id and user["role"] in OWN and student_id not in own:
        raise HTTPException(404, "Student not found")
    people = {s["id"]: s for s in _people(store, scope, user, active_only=False)}
    today = _today().isoformat()
    result = []
    for book in store.list(scope, "library_books"):
        for loan in book.get("loans", []):
            if user["role"] in OWN and loan.get("student_id") not in own:
                continue
            if student_id and student_id != loan["student_id"]:
                continue
            state = "returned" if loan.get("returned_at") else ("overdue" if loan["due_date"] < today else "active")
            if status != "all" and not (status == "active" and state in ("active", "overdue")) and state != status:
                continue
            visible = {k: v for k, v in loan.items() if k not in {"issued_by", "returned_by", "request_id"}} if user["role"] in OWN else loan
            result.append({**visible, "status": state, "book_id": book["id"], "book_title": book["title"],
                           "accession_no": book["accession_no"], "student": people.get(loan["student_id"])})
    return sorted(result, key=lambda x: x.get("issued_at", ""), reverse=True)


@router.get("/library/report")
def library_report(request: Request, user: dict = Depends(require(*LIBRARY))):
    store, scope = _store(request, user)
    books = store.list(scope, "library_books")
    counts = {"copies": len(books), "available": 0, "issued": 0, "retired": 0, "overdue": 0, "historical_loans": 0}
    for b in books:
        view = _book_view(b)
        counts[view["status"]] += 1
        counts["historical_loans"] += len(b.get("loans", []))
        loan = _current_loan(b)
        if loan and loan["due_date"] < _today().isoformat():
            counts["overdue"] += 1
    return {"totals": counts, "as_of": _today().isoformat()}
