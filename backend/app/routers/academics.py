"""School-scoped academic records and routine classroom operations.

Every record lookup is constrained to the authenticated user's school. Student and
guardian portals are restricted to the linked children; department staff receive
only minimal identity fields needed for their duties.
"""
from __future__ import annotations

import csv
import hashlib
import io
from datetime import date, datetime
from zoneinfo import ZoneInfo
from uuid import uuid4
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..core.auth import audit, audit_op, can_class, can_subject, current_user, require
from ..core.store import Conflict, NotFound

router = APIRouter(prefix="/api", tags=["Academics"])
STAFF = {"principal", "class_teacher", "subject_teacher"}
PEOPLE = {"student", "parent"}
DEPARTMENTS = {"librarian", "fees_officer"}
Text = Annotated[str, Field(min_length=1, max_length=120)]
Name = Annotated[str, Field(min_length=1, max_length=100)]
Id = Annotated[str, Field(min_length=1, max_length=120)]
Version = Annotated[int, Field(ge=1)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ClassIn(Strict):
    name: Text
    grade: Annotated[str, Field(min_length=1, max_length=35)]
    section: Annotated[str, Field(min_length=1, max_length=25)]
    academic_year: Annotated[str, Field(pattern=r"^20\d{2}-20\d{2}$")]

    @field_validator("academic_year")
    @classmethod
    def consecutive_years(cls, s: str) -> str:
        a, b = map(int, s.split("-"))
        if b != a + 1:
            raise ValueError("Use consecutive academic years (e.g. 2026-2027).")
        return s


class ClassPatch(Strict):
    name: Text
    version: Version | None = None


class SubjectIn(Strict):
    class_id: Id
    name: Text
    code: Annotated[str, Field(min_length=1, max_length=30, pattern=r"^[A-Za-z0-9_-]+$")]


class SubjectPatch(Strict):
    name: Text
    version: Version | None = None


class StudentIn(Strict):
    name: Name
    admission_no: Annotated[str, Field(min_length=1, max_length=60)]
    class_id: Id
    roll_no: Annotated[str, Field(min_length=1, max_length=25)]
    guardian_name: Annotated[str, Field(max_length=100)] | None = None
    consent: Literal["not_recorded", "recorded", "withdrawn"] = "not_recorded"
    active: bool = True


class StudentPatch(Strict):
    name: Name | None = None
    class_id: Id | None = None
    roll_no: Annotated[str, Field(min_length=1, max_length=25)] | None = None
    guardian_name: Annotated[str, Field(max_length=100)] | None = None
    consent: Literal["not_recorded", "recorded", "withdrawn"] | None = None
    active: bool | None = None
    version: Version | None = None


class AttendanceEntry(Strict):
    student_id: Id
    status: Literal["present", "absent", "late", "excused"]


class AttendanceIn(Strict):
    class_id: Id
    date: date
    records: Annotated[list[AttendanceEntry], Field(max_length=500)]
    version: Version | None = None


Weekday = Literal["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


class TimetableIn(Strict):
    class_id: Id
    subject_id: Id
    day: Weekday
    start_time: Annotated[str, Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")]
    end_time: Annotated[str, Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")]
    room: Annotated[str, Field(max_length=40)] = ""


class AssignmentIn(Strict):
    class_id: Id
    subject_id: Id
    title: Text
    description: Annotated[str, Field(min_length=1, max_length=3000)]
    due_date: date


class AssignmentPatch(Strict):
    title: Text | None = None
    description: Annotated[str, Field(min_length=1, max_length=3000)] | None = None
    due_date: date | None = None
    version: Version | None = None


def _scope(user: dict) -> str:
    sid = user.get("school_id")
    if not sid or user.get("role") == "platform_admin":
        raise HTTPException(403, "This operation requires an approved school account.")
    return sid


def _store(request: Request):
    return request.app.state.store


def _id(kind: str, *parts: str) -> str:
    # Scoped deterministic IDs provide a physical uniqueness constraint, even
    # under concurrent registrations. Store partitions supply school isolation.
    key = "\0".join(str(p).strip().casefold() for p in parts)
    return kind + "_" + hashlib.sha256(key.encode()).hexdigest()[:32]


def _record(db, scope, collection, identifier):
    obj = db.get(scope, collection, identifier)
    if not obj:
        raise HTTPException(404, f"{collection.rstrip('s').title()} not found")
    return obj


def _create(db, scope, collection, doc, identifier=None, *, user=None,
            action=None, entity=None, details=None):
    try:
        if user:
            identifier = identifier or str(uuid4())
            return db.transact([
                {"op": "create", "scope": scope, "collection": collection, "id": identifier, "doc": doc},
                audit_op(user, action, entity, identifier, details)
            ])[0]
        return db.create(scope, collection, doc, id=identifier)
    except Conflict:
        raise HTTPException(409, "A record with this identity already exists.") from None


def _update(db, scope, collection, doc, changes, version=None, *, user=None,
            action=None, entity=None, details=None):
    try:
        expected = version if version is not None else doc["version"]
        if user:
            return db.transact([
                {"op": "update", "scope": scope, "collection": collection, "id": doc["id"],
                 "changes": changes, "expected_version": expected},
                audit_op(user, action, entity, doc["id"], details)
            ])[0]
        return db.update(scope, collection, doc["id"], changes, expected_version=expected)
    except NotFound:
        raise HTTPException(404, "Record not found") from None
    except Conflict:
        raise HTTPException(409, "This record changed. Refresh and try again.") from None


def _delete(db, scope, collection, doc, user, action, entity):
    try:
        db.transact([
            {"op": "delete", "scope": scope, "collection": collection,
             "id": doc["id"], "expected_version": doc["version"]},
            audit_op(user, action, entity, doc["id"])
        ])
    except (Conflict, NotFound):
        raise HTTPException(409, "This record changed. Refresh and try again.") from None


def _school_today():
    return datetime.now(ZoneInfo("Asia/Kolkata")).date()


def _linked_students(user: dict) -> set[str]:
    if user["role"] == "student":
        return {user["student_id"]} if user.get("student_id") else set()
    if user["role"] == "parent":
        return set(user.get("parent_student_ids") or [])
    return set()


def _class_access(user, db, scope, class_id) -> bool:
    role = user["role"]
    if role == "principal" or role in DEPARTMENTS:
        return True
    if role in PEOPLE:
        for st_id in _linked_students(user):
            st = db.get(scope, "students", st_id)
            if st and st.get("class_id") == class_id and st.get("active", True):
                return True
        return False
    return role in STAFF and can_class(user, class_id)


def _must_class(user, db, scope, class_id):
    if not _class_access(user, db, scope, class_id):
        raise HTTPException(403, "You do not have access to this class.")
    return _record(db, scope, "classes", class_id)


def _must_edit_class(user, db, scope, class_id):
    if user["role"] not in {"principal", "class_teacher"}:
        raise HTTPException(403, "Class management requires a principal or class teacher.")
    return _must_class(user, db, scope, class_id)


def _must_subject(user, db, scope, class_id, subject_id):
    _must_class(user, db, scope, class_id)
    subject = _record(db, scope, "subjects", subject_id)
    if subject["class_id"] != class_id:
        raise HTTPException(422, "Subject does not belong to the selected class.")
    if user["role"] == "subject_teacher" and not can_subject(user, class_id, subject_id):
        raise HTTPException(403, "Subject is outside your teaching assignment.")
    return subject


def _student_access(user, db, scope, student):
    if user["role"] in PEOPLE:
        return student["id"] in _linked_students(user)
    return _class_access(user, db, scope, student["class_id"])


def _student_view(user, student):
    if user["role"] in {"principal", "class_teacher"} or (
        user["role"] in PEOPLE and student["id"] in _linked_students(user)
    ):
        # Only an authenticated parent/student who owns this row may see
        # guardian status; operational departments and subject teachers cannot.
        return student
    return {k: v for k, v in student.items() if k in {
        "id", "name", "admission_no", "class_id", "roll_no", "active", "version"
    }}


def _visible_students(user, db, scope, class_id=None, include_inactive=False):
    if class_id:
        _must_class(user, db, scope, class_id)
    return [
        _student_view(user, student)
        for student in db.list(scope, "students")
        if (not class_id or student.get("class_id") == class_id)
        and (include_inactive or student.get("active", True))
        and _student_access(user, db, scope, student)
    ]


def _sorted(items, *keys):
    return sorted(items, key=lambda r: tuple(str(r.get(k, "")).casefold() for k in keys))


@router.get("/classes")
def classes(request: Request, user: dict = Depends(current_user)):
    db, scope = _store(request), _scope(user)
    return _sorted([r for r in db.list(scope, "classes")
                    if _class_access(user, db, scope, r["id"])], "academic_year", "grade", "section")


@router.post("/classes", status_code=201)
def create_class(body: ClassIn, request: Request, user: dict = Depends(require("principal"))):
    db, scope = _store(request), _scope(user)
    data = body.model_dump()
    record = _create(db, scope, "classes", data,
                     _id("cls", body.academic_year, body.grade, body.section),
                     user=user, action="class.create", entity="class")
    return record


@router.patch("/classes/{class_id}")
def update_class(class_id: str, body: ClassPatch, request: Request,
                 user: dict = Depends(require("principal"))):
    db, scope = _store(request), _scope(user)
    rec = _record(db, scope, "classes", class_id)
    result = _update(db, scope, "classes", rec, {"name": body.name}, body.version,
                     user=user, action="class.update", entity="class")
    return result


@router.get("/subjects")
def subjects(request: Request, class_id: str | None = None, user: dict = Depends(current_user)):
    db, scope = _store(request), _scope(user)
    if class_id:
        _must_class(user, db, scope, class_id)
    return _sorted([
        row for row in db.list(scope, "subjects")
        if (not class_id or row["class_id"] == class_id)
        and _class_access(user, db, scope, row["class_id"])
        and (user["role"] != "subject_teacher" or can_subject(user, row["class_id"], row["id"]))
    ], "class_id", "name")


@router.post("/subjects", status_code=201)
def create_subject(body: SubjectIn, request: Request, user: dict = Depends(require("principal"))):
    db, scope = _store(request), _scope(user)
    _must_class(user, db, scope, body.class_id)
    data = body.model_dump()
    data["code"] = body.code.upper()
    rec = _create(db, scope, "subjects", data, _id("sub", body.class_id, body.code),
                  user=user, action="subject.create", entity="subject")
    return rec


@router.patch("/subjects/{subject_id}")
def update_subject(subject_id: str, body: SubjectPatch, request: Request,
                   user: dict = Depends(require("principal"))):
    db, scope = _store(request), _scope(user)
    rec = _record(db, scope, "subjects", subject_id)
    result = _update(db, scope, "subjects", rec, {"name": body.name}, body.version,
                     user=user, action="subject.update", entity="subject")
    return result


@router.get("/students")
def students(request: Request, class_id: str | None = None,
             q: Annotated[str, Query(max_length=100)] = "",
             include_inactive: bool = False, user: dict = Depends(current_user)):
    db, scope = _store(request), _scope(user)
    rows = _visible_students(user, db, scope, class_id,
                             include_inactive and user["role"] in {"principal", "class_teacher"})
    needle = q.strip().casefold()
    if needle:
        rows = [r for r in rows if any(needle in str(r.get(k, "")).casefold()
                                      for k in ("name", "admission_no", "roll_no"))]
    return _sorted(rows, "class_id", "roll_no", "name")


def _csv_cell(value):
    text = "" if value is None else str(value)
    # Prevent spreadsheet formula injection from arbitrary record strings.
    if text.lstrip().startswith(("=", "+", "-", "@")) or text.startswith(("\t", "\r", "\n")):
        return "'" + text
    return text


@router.get("/students/export.csv")
def export_students(request: Request, class_id: str | None = None,
                    user: dict = Depends(require("principal", "class_teacher"))):
    db, scope = _store(request), _scope(user)
    rows = _visible_students(user, db, scope, class_id, include_inactive=True)
    out = io.StringIO()
    keys = ("admission_no", "name", "class_id", "roll_no", "guardian_name", "consent", "active")
    writer = csv.writer(out)
    writer.writerow(keys)
    for row in _sorted(rows, "class_id", "roll_no"):
        writer.writerow([_csv_cell(row.get(k, "")) for k in keys])
    audit(db, user, "student.export", "student", class_id or "all", {"count": len(rows)})
    return StreamingResponse(iter([out.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": 'attachment; filename="student-roster.csv"',
                                      "Cache-Control": "private, no-store"})


@router.post("/students", status_code=201)
def create_student(body: StudentIn, request: Request,
                   user: dict = Depends(require("principal", "class_teacher"))):
    db, scope = _store(request), _scope(user)
    _must_edit_class(user, db, scope, body.class_id)
    doc = body.model_dump()
    rec = _create(db, scope, "students", doc, _id("stu", body.admission_no),
                  user=user, action="student.create", entity="student")
    return rec


@router.get("/students/{student_id}")
def get_student(student_id: str, request: Request, user: dict = Depends(current_user)):
    db, scope = _store(request), _scope(user)
    row = _record(db, scope, "students", student_id)
    if not _student_access(user, db, scope, row):
        raise HTTPException(404, "Student not found")
    return _student_view(user, row)


@router.patch("/students/{student_id}")
def update_student(student_id: str, body: StudentPatch, request: Request,
                   user: dict = Depends(require("principal", "class_teacher"))):
    db, scope = _store(request), _scope(user)
    row = _record(db, scope, "students", student_id)
    _must_edit_class(user, db, scope, row["class_id"])
    data = body.model_dump(exclude_unset=True, exclude={"version"})
    if "class_id" in data:
        if data["class_id"] is None:
            raise HTTPException(422, "Class cannot be empty.")
        if data["class_id"] != row["class_id"] and user["role"] != "principal":
            raise HTTPException(403, "Only the principal can transfer students between classes.")
        _must_edit_class(user, db, scope, data["class_id"])
    if any(data.get(k, True) is None for k in ("name", "roll_no", "active", "consent")):
        raise HTTPException(422, "Required fields cannot be null.")
    if not data:
        return row
    updated = _update(db, scope, "students", row, data, body.version, user=user,
                      action="student.update", entity="student", details={"fields": sorted(data)})
    return updated


@router.get("/attendance")
def attendance(request: Request, class_id: str, date: date,
               user: dict = Depends(require("principal", "class_teacher", "subject_teacher", "student", "parent"))):
    db, scope = _store(request), _scope(user)
    _must_class(user, db, scope, class_id)
    rec = db.get(scope, "attendance", _id("att", class_id, date.isoformat()))
    if not rec:
        return {"class_id": class_id, "date": date.isoformat(), "records": [], "version": None}
    if user["role"] in PEOPLE:
        # Do not expose other pupils' attendance to students or guardians.
        return {"class_id": class_id, "date": date.isoformat(),
                "records": [x for x in rec.get("records", []) if x["student_id"] in _linked_students(user)],
                "version": rec.get("version")}
    return rec


@router.put("/attendance")
def save_attendance(body: AttendanceIn, request: Request,
                    user: dict = Depends(require("principal", "class_teacher"))):
    db, scope = _store(request), _scope(user)
    _must_edit_class(user, db, scope, body.class_id)
    if body.date > _school_today():
        raise HTTPException(422, "Attendance cannot be marked for a future date.")
    ids = [r.student_id for r in body.records]
    if len(ids) != len(set(ids)):
        raise HTTPException(422, "Each student can only appear once.")
    member_ids = {s["id"] for s in db.list(scope, "students")
                  if s.get("class_id") == body.class_id and s.get("active", True)}
    if any(s not in member_ids for s in ids):
        raise HTTPException(422, "Attendance contains a student outside this active class roster.")
    identifier = _id("att", body.class_id, body.date.isoformat())
    old = db.get(scope, "attendance", identifier)
    status_by_student = {r["student_id"]: r["status"] for r in (old or {}).get("records", [])}
    status_by_student.update({r.student_id: r.status for r in body.records})
    data = {
        "class_id": body.class_id, "date": body.date.isoformat(),
        "records": [{"student_id": sid, "status": status} for sid, status in sorted(status_by_student.items())],
        "marked_by": user["id"]
    }
    details = {"class_id": body.class_id, "date": body.date.isoformat(), "count": len(ids)}
    if old:
        if body.version is None:
            raise HTTPException(409, "Reload the saved attendance before updating it.")
        rec = _update(db, scope, "attendance", old, data, body.version,
                      user=user, action="attendance.save", entity="attendance", details=details)
    else:
        if body.version is not None:
            raise HTTPException(409, "Attendance record does not exist. Reload.")
        rec = _create(db, scope, "attendance", data, identifier,
                      user=user, action="attendance.save", entity="attendance", details=details)
    return rec


@router.get("/timetable")
def timetable(request: Request, class_id: str | None = None,
              user: dict = Depends(require("principal", "class_teacher", "subject_teacher", "student", "parent"))):
    db, scope = _store(request), _scope(user)
    if class_id:
        _must_class(user, db, scope, class_id)
    rows = [r for r in db.list(scope, "timetable")
            if (not class_id or r.get("class_id") == class_id)
            and _class_access(user, db, scope, r["class_id"])]
    order = {day: i for i, day in enumerate(("Monday", "Tuesday", "Wednesday",
                "Thursday", "Friday", "Saturday", "Sunday"))}
    return sorted(rows, key=lambda r: (order.get(r["day"], 7), r["start_time"], r["class_id"]))


@router.post("/timetable", status_code=201)
def create_timetable(body: TimetableIn, request: Request,
                     user: dict = Depends(require("principal"))):
    db, scope = _store(request), _scope(user)
    _must_subject(user, db, scope, body.class_id, body.subject_id)
    if body.start_time >= body.end_time:
        raise HTTPException(422, "End time must follow start time.")
    # The CAS guard serializes all additions/deletions for this class/day. Read
    # it *before* scanning slots; concurrent overlapping inserts cannot commit.
    lock_id = _id("tlock", body.class_id, body.day)
    lock = db.get(scope, "timetable_locks", lock_id)
    rows = db.list(scope, "timetable")
    for row in rows:
        if (row["day"] == body.day and row["class_id"] == body.class_id
            and row["start_time"] < body.end_time and body.start_time < row["end_time"]):
            raise HTTPException(409, "This class already has an overlapping lesson.")
    identifier = _id("slot", body.class_id, body.day, body.start_time)
    try:
        rec = db.transact([
            _timetable_guard(scope, lock_id, lock),
            {"op": "create", "scope": scope, "collection": "timetable",
             "id": identifier, "doc": body.model_dump()},
            audit_op(user, "timetable.create", "timetable", identifier)
        ])[1]
    except Conflict:
        raise HTTPException(409, "Schedule changed concurrently. Reload before adding another lesson.") from None
    return rec


def _timetable_guard(scope, lock_id, current):
    if current:
        return {"op": "update", "scope": scope, "collection": "timetable_locks",
                "id": lock_id, "changes": {"revision": current.get("revision", 0) + 1},
                "expected_version": current["version"]}
    return {"op": "create", "scope": scope, "collection": "timetable_locks",
            "id": lock_id, "doc": {"revision": 1}}


@router.delete("/timetable/{slot_id}", status_code=204)
def delete_timetable(slot_id: str, request: Request,
                     user: dict = Depends(require("principal"))):
    db, scope = _store(request), _scope(user)
    slot = _record(db, scope, "timetable", slot_id)
    lock_id = _id("tlock", slot["class_id"], slot["day"])
    lock = db.get(scope, "timetable_locks", lock_id)
    try:
        db.transact([
            _timetable_guard(scope, lock_id, lock),
            {"op": "delete", "scope": scope, "collection": "timetable",
             "id": slot_id, "expected_version": slot["version"]},
            audit_op(user, "timetable.delete", "timetable", slot_id)
        ])
    except (Conflict, NotFound):
        raise HTTPException(409, "Schedule changed concurrently. Reload and try again.") from None


@router.get("/assignments")
def assignments(request: Request, class_id: str | None = None,
                user: dict = Depends(require("principal", "class_teacher", "subject_teacher", "student", "parent"))):
    db, scope = _store(request), _scope(user)
    if class_id:
        _must_class(user, db, scope, class_id)
    rows = [r for r in db.list(scope, "assignments")
            if (not class_id or r["class_id"] == class_id)
            and _class_access(user, db, scope, r["class_id"])
            and (user["role"] != "subject_teacher" or can_subject(user, r["class_id"], r["subject_id"]))]
    return sorted(rows, key=lambda r: (r["due_date"], r["title"]))


@router.post("/assignments", status_code=201)
def create_assignment(body: AssignmentIn, request: Request,
                      user: dict = Depends(require("principal", "class_teacher", "subject_teacher"))):
    db, scope = _store(request), _scope(user)
    _must_subject(user, db, scope, body.class_id, body.subject_id)
    if body.due_date < _school_today():
        raise HTTPException(422, "Assignment due date cannot be in the past.")
    data = body.model_dump(mode="json")
    data["teacher_id"] = user["id"]
    rec = _create(db, scope, "assignments", data, user=user, action="assignment.create", entity="assignment")
    return rec


@router.patch("/assignments/{assignment_id}")
def update_assignment(assignment_id: str, body: AssignmentPatch, request: Request,
                      user: dict = Depends(require("principal", "class_teacher", "subject_teacher"))):
    db, scope = _store(request), _scope(user)
    old = _record(db, scope, "assignments", assignment_id)
    _must_subject(user, db, scope, old["class_id"], old["subject_id"])
    if user["role"] != "principal" and old.get("teacher_id") != user["id"]:
        raise HTTPException(403, "Only the assignment author or principal may edit it.")
    data = body.model_dump(mode="json", exclude_unset=True, exclude={"version"})
    if any(v is None for v in data.values()):
        raise HTTPException(422, "Assignment fields cannot be null.")
    if body.due_date and body.due_date < _school_today():
        raise HTTPException(422, "Assignment due date cannot be in the past.")
    updated = _update(db, scope, "assignments", old, data, body.version,
                      user=user, action="assignment.update", entity="assignment")
    return updated


@router.delete("/assignments/{assignment_id}", status_code=204)
def delete_assignment(assignment_id: str, request: Request,
                      user: dict = Depends(require("principal", "class_teacher", "subject_teacher"))):
    db, scope = _store(request), _scope(user)
    old = _record(db, scope, "assignments", assignment_id)
    _must_subject(user, db, scope, old["class_id"], old["subject_id"])
    if user["role"] != "principal" and old.get("teacher_id") != user["id"]:
        raise HTTPException(403, "Only the assignment author or principal may delete it.")
    _delete(db, scope, "assignments", old, user, "assignment.delete", "assignment")
