"""School announcements and private, scheduled meeting coordination.

No provider is contacted by this service. Video calls are hosted through
staff-supplied HTTPS links. Every record is scoped to the authenticated school.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import date, datetime, timezone, timedelta
from typing import Literal
from urllib.parse import urlsplit
from uuid import uuid4
from zoneinfo import ZoneInfo
import ipaddress
import json
import re

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from ..core.auth import audit, can_class, can_subject, current_user
from ..core.store import Conflict, NotFound

router = APIRouter(prefix="/api", tags=["communications"])
IST = ZoneInfo("Asia/Kolkata")
STAFF_TEACHERS = {"principal", "class_teacher", "subject_teacher"}
SCHOOL_ROLES = STAFF_TEACHERS | {"librarian", "fees_officer", "student", "parent"}
AnnouncementAudience = Literal["school", "class", "role"]
AudienceRole = Literal["principal", "class_teacher", "subject_teacher", "librarian", "fees_officer", "student", "parent"]
MeetingType = Literal["online_class", "parent_appointment"]
RSVPChoice = Literal["yes", "maybe", "no"]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class AnnouncementCreate(Model):
    title: str = Field(min_length=1, max_length=140)
    content: str = Field(min_length=1, max_length=4000)
    kind: Literal["announcement", "news", "reminder"] = "announcement"
    audience: AnnouncementAudience = "school"
    class_id: str | None = Field(default=None, max_length=128)
    audience_role: AudienceRole | None = None
    pinned: bool = False


class AnnouncementEdit(Model):
    title: str | None = Field(default=None, min_length=1, max_length=140)
    content: str | None = Field(default=None, min_length=1, max_length=4000)
    kind: Literal["announcement", "news", "reminder"] | None = None
    audience: AnnouncementAudience | None = None
    class_id: str | None = Field(default=None, max_length=128)
    audience_role: AudienceRole | None = None
    pinned: bool | None = None
    version: int | None = Field(default=None, ge=1)


class Version(Model):
    version: int | None = Field(default=None, ge=1)


def check_https(value: str) -> str:
    """Validate a public-looking HTTPS URL without resolving or fetching it."""
    if len(value) > 1500 or any(c.isspace() or ord(c) < 32 for c in value) or "\\" in value:
        raise ValueError("Enter a valid HTTPS meeting link")
    try:
        url = urlsplit(value)
        if url.scheme.lower() != "https" or not url.hostname or url.username is not None or url.password is not None:
            raise ValueError
        if url.port not in (None, 443):
            raise ValueError
        host = url.hostname.lower().rstrip(".")
        try:
            ipaddress.ip_address(host)
        except ValueError:
            pass
        else:
            raise ValueError
        if (
            len(host) > 253 or "." not in host
            or host.endswith((".local", ".internal", ".localhost", ".lan", ".test", ".invalid", ".example"))
            or host == "localhost"
            or not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", p) for p in host.split("."))
        ):
            raise ValueError
    except (ValueError, UnicodeError):
        raise ValueError("Enter a public HTTPS meeting URL, without credentials or a custom port") from None
    return value


class MeetingCreate(Model):
    title: str = Field(min_length=1, max_length=140)
    agenda: str = Field(default="", max_length=1600)
    meeting_type: MeetingType = "online_class"
    class_id: str = Field(min_length=1, max_length=128)
    subject_id: str | None = Field(default=None, max_length=128)
    student_id: str | None = Field(default=None, max_length=128)
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    join_url: str = Field(min_length=1, max_length=1500)

    @field_validator("join_url")
    @classmethod
    def valid_link(cls, value: str) -> str:
        return check_https(value)


class MeetingEdit(Model):
    title: str | None = Field(default=None, min_length=1, max_length=140)
    agenda: str | None = Field(default=None, max_length=1600)
    starts_at: AwareDatetime | None = None
    ends_at: AwareDatetime | None = None
    join_url: str | None = Field(default=None, max_length=1500)
    version: int | None = Field(default=None, ge=1)

    @field_validator("join_url")
    @classmethod
    def valid_link(cls, value: str | None) -> str | None:
        return check_https(value) if value is not None else None


class MeetingCancel(Version):
    reason: str = Field(min_length=1, max_length=200)


class MeetingComplete(Version):
    attendance_note: str = Field(default="", max_length=1200)


class RSVP(Model):
    response: RSVPChoice


def now() -> datetime:
    return datetime.now(timezone.utc)


def iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def dt(value: str | datetime) -> datetime:
    return value if isinstance(value, datetime) else datetime.fromisoformat(value.replace("Z", "+00:00"))


def school_context(request: Request, user: dict):
    scope = user.get("school_id")
    if user.get("role") not in SCHOOL_ROLES or not scope:
        raise HTTPException(403, "This module is for authenticated school members")
    return request.app.state.store, scope


def teacher_only(user: dict):
    if user.get("role") not in STAFF_TEACHERS:
        raise HTTPException(403, "Only the principal or assigned teachers can manage this")


def class_exists(store, scope: str, class_id: str) -> dict:
    doc = store.get(scope, "classes", class_id)
    if not doc:
        raise HTTPException(404, "Class not found")
    return doc


def own_students(store, scope: str, user: dict) -> list[dict]:
    role = user["role"]
    ids = [user.get("student_id")] if role == "student" else (
        (user.get("parent_student_ids") or []) if role == "parent" else []
    )
    return [
        s for sid in ids if sid
        if (s := store.get(scope, "students", sid)) and s.get("active", True)
    ]


def assigned_class(user: dict, class_id: str) -> bool:
    if user.get("role") == "principal":
        return True
    if user.get("role") not in STAFF_TEACHERS:
        return False
    return can_class(user, class_id) or any(
        a.get("class_id") == class_id for a in (user.get("assignments") or [])
        if isinstance(a, dict)
    )


def entitled_class(store, scope: str, user: dict, class_id: str, students: list[dict] | None = None) -> bool:
    if user.get("role") in {"student", "parent"}:
        children = students if students is not None else own_students(store, scope, user)
        return any(s.get("class_id") == class_id for s in children)
    return assigned_class(user, class_id)


def get_or_404(store, scope: str, collection: str, id: str) -> dict:
    doc = store.get(scope, collection, id)
    if doc is None:
        raise HTTPException(404, "Record not found")
    return doc


def checked_update(store, scope, collection, id, changes, version):
    try:
        return store.update(scope, collection, id, changes, expected_version=version)
    except Conflict:
        raise HTTPException(409, "This item changed. Refresh and try again.") from None
    except NotFound:
        raise HTTPException(404, "Record not found") from None


# ---------- Announcements ----------
def manage_announcement(user, doc):
    if user.get("role") == "principal":
        return True
    return (
        user.get("role") in STAFF_TEACHERS
        and doc.get("created_by") == user["id"]
        and doc.get("audience") == "class"
        and assigned_class(user, doc.get("class_id"))
    )


def validate_audience(store, scope, user, fields):
    teacher_only(user)
    audience, class_id, audience_role = fields["audience"], fields.get("class_id"), fields.get("audience_role")
    if audience == "class":
        if not class_id or audience_role:
            raise HTTPException(422, "Select one class without a role filter")
        class_exists(store, scope, class_id)
        if not assigned_class(user, class_id):
            raise HTTPException(403, "You are not assigned to this class")
    elif audience == "role":
        if not audience_role or class_id:
            raise HTTPException(422, "Select one school role without a class filter")
        if user["role"] != "principal":
            raise HTTPException(403, "Only the principal can address an entire school role")
    elif audience == "school":
        if class_id or audience_role:
            raise HTTPException(422, "School-wide posts cannot have a class or role filter")
        if user["role"] != "principal":
            raise HTTPException(403, "Only the principal can publish school-wide notices")
    if fields.get("pinned") and user["role"] != "principal":
        raise HTTPException(403, "Only the principal can pin announcements")


def announcement_visible(store, scope, user, doc, students=None):
    if manage_announcement(user, doc):
        return True
    if doc.get("status") != "published":
        return False
    if doc.get("audience") == "school":
        return True
    if doc.get("audience") == "role":
        return doc.get("audience_role") == user["role"]
    return doc.get("audience") == "class" and entitled_class(
        store, scope, user, doc.get("class_id"), students
    )


def public_announcement(doc, user):
    data = dict(doc)
    # Internal account IDs are not required by students or parents.
    data.pop("created_by", None)
    data["can_manage"] = manage_announcement(user, doc)
    return data


@router.get("/announcements")
def announcements(request: Request, user=Depends(current_user)):
    store, scope = school_context(request, user)
    students = own_students(store, scope, user)
    docs = [d for d in store.list(scope, "announcements") if announcement_visible(store, scope, user, d, students)]
    docs.sort(key=lambda d: (bool(d.get("pinned")), d.get("published_at") or d.get("created_at", "")), reverse=True)
    return [public_announcement(d, user) for d in docs]


@router.get("/announcements/{announcement_id}")
def announcement_detail(announcement_id: str, request: Request, user=Depends(current_user)):
    store, scope = school_context(request, user)
    doc = get_or_404(store, scope, "announcements", announcement_id)
    if not announcement_visible(store, scope, user, doc):
        raise HTTPException(404, "Record not found")
    return public_announcement(doc, user)


@router.post("/announcements", status_code=201)
def announcement_create(body: AnnouncementCreate, request: Request, user=Depends(current_user)):
    store, scope = school_context(request, user)
    fields = body.model_dump()
    validate_audience(store, scope, user, fields)
    doc = store.create(scope, "announcements", {
        **fields, "status": "draft", "created_by": user["id"], "author_name": user["name"], "published_at": None
    })
    audit(store, user, "announcement.create", "announcement", doc["id"], {"audience": fields["audience"]})
    return public_announcement(doc, user)


@router.patch("/announcements/{announcement_id}")
def announcement_edit(announcement_id: str, body: AnnouncementEdit, request: Request, user=Depends(current_user)):
    store, scope = school_context(request, user)
    doc = get_or_404(store, scope, "announcements", announcement_id)
    if not manage_announcement(user, doc):
        raise HTTPException(404, "Record not found")
    if doc["status"] != "draft":
        raise HTTPException(409, "Only drafts may be edited; archive and write a revision instead")
    changes = body.model_dump(exclude_unset=True, exclude={"version"})
    if any(changes.get(key) is None for key in changes if key in {"title", "content", "kind", "audience", "pinned"}):
        raise HTTPException(422, "Required fields cannot be cleared")
    merged = {**doc, **changes}
    validate_audience(store, scope, user, merged)
    out = checked_update(store, scope, "announcements", announcement_id, changes, body.version or doc["version"])
    audit(store, user, "announcement.edit", "announcement", announcement_id)
    return public_announcement(out, user)


@router.post("/announcements/{announcement_id}/publish")
def announcement_publish(announcement_id: str, request: Request, body: Version = Version(), user=Depends(current_user)):
    store, scope = school_context(request, user)
    doc = get_or_404(store, scope, "announcements", announcement_id)
    if not manage_announcement(user, doc):
        raise HTTPException(404, "Record not found")
    if doc["status"] != "draft":
        raise HTTPException(409, "Only drafts may be published")
    validate_audience(store, scope, user, doc)
    out = checked_update(store, scope, "announcements", announcement_id, {
        "status": "published", "published_at": iso(now())
    }, body.version or doc["version"])
    audit(store, user, "announcement.publish", "announcement", announcement_id)
    return public_announcement(out, user)


@router.post("/announcements/{announcement_id}/archive")
def announcement_archive(announcement_id: str, request: Request, body: Version = Version(), user=Depends(current_user)):
    store, scope = school_context(request, user)
    doc = get_or_404(store, scope, "announcements", announcement_id)
    if not manage_announcement(user, doc):
        raise HTTPException(404, "Record not found")
    if doc["status"] == "archived":
        return public_announcement(doc, user)
    out = checked_update(store, scope, "announcements", announcement_id, {
        "status": "archived", "archived_at": iso(now())
    }, body.version or doc["version"])
    audit(store, user, "announcement.archive", "announcement", announcement_id)
    return public_announcement(out, user)


# ---------- Meetings ----------
# Meetings use a per-IST-date document. A compare-and-swap across the daily
# entries ensures two concurrent writers cannot both create overlapping slots.
# No lock or non-persistent cache is required. Individual RSVP records live in
# a separate partition per meeting to avoid growing the per-date document.

def meet_day(start: datetime, end: datetime, *, allow_past=False):
    start, end = dt(start), dt(end)
    if start.tzinfo is None or end.tzinfo is None:
        raise HTTPException(422, "Meeting times must include a timezone")
    if end <= start or end - start > timedelta(hours=6):
        raise HTTPException(422, "A meeting must end after it starts and last no longer than six hours")
    if start.astimezone(IST).date() != end.astimezone(IST).date():
        raise HTTPException(422, "Select a meeting ending on the same Indian school day")
    if not allow_past and start < now() - timedelta(minutes=2):
        raise HTTPException(422, "Schedule a meeting in the future")
    if start > now() + timedelta(days=370):
        raise HTTPException(422, "Schedule no more than one year ahead")
    return start.astimezone(IST).date().isoformat()


def validate_meeting_scope(store, scope, user, fields):
    teacher_only(user)
    class_id, subject_id, student_id = fields["class_id"], fields.get("subject_id"), fields.get("student_id")
    cls = class_exists(store, scope, class_id)
    if not assigned_class(user, class_id):
        raise HTTPException(403, "You are not assigned to this class")
    if subject_id:
        subj = store.get(scope, "subjects", subject_id)
        if not subj or subj.get("class_id") != class_id:
            raise HTTPException(422, "Select a subject belonging to the class")
        if user["role"] == "subject_teacher" and not can_subject(user, class_id, subject_id):
            raise HTTPException(403, "You are not assigned to this subject")
    elif user["role"] == "subject_teacher":
        raise HTTPException(422, "Subject teachers must select their assigned subject")
    if fields["meeting_type"] == "online_class":
        if student_id:
            raise HTTPException(422, "An online class is not a private student appointment")
    else:
        if not student_id:
            raise HTTPException(422, "Select a student for the private parent appointment")
        student = store.get(scope, "students", student_id)
        if not student or not student.get("active", True) or student.get("class_id") != class_id:
            raise HTTPException(422, "Select an active student in the chosen class")
    return cls


def manage_meeting(user, doc):
    if user.get("role") == "principal":
        return True
    if user.get("role") not in STAFF_TEACHERS or doc.get("created_by") != user["id"]:
        return False
    if not assigned_class(user, doc["class_id"]):
        return False
    return user["role"] != "subject_teacher" or bool(
        doc.get("subject_id") and can_subject(user, doc["class_id"], doc["subject_id"])
    )


def meeting_visible(store, scope, user, doc, students=None):
    if manage_meeting(user, doc):
        return True
    if doc["meeting_type"] == "parent_appointment":
        # Private appointment: the host/principal and linked parent only.
        if user.get("role") != "parent":
            return False
        children = students if students is not None else own_students(store, scope, user)
        return any(s["id"] == doc.get("student_id") for s in children)
    return entitled_class(store, scope, user, doc["class_id"], students)


def rsvp_collection(meeting_id):
    return "meeting_rsvps:" + meeting_id


def public_meeting(store, scope, user, doc, *, detail=False):
    data = {k: v for k, v in doc.items() if k != "created_by"}
    manage = manage_meeting(user, doc)
    data["can_manage"] = manage
    live = doc["status"] == "scheduled" and dt(doc["ends_at"]) > now()
    data["can_rsvp"] = live and not manage and user["role"] in {"parent", "student"}
    # Links are only available to the authenticated audience for a scheduled
    # event. Notes are internal to the host and principal.
    if not live:
        data.pop("join_url", None)
    if not manage:
        data.pop("attendance_note", None)
        # The only non-manager viewers of private appointments are parents
        # currently linked to this student; no public list exposes identities.
    if manage and detail:
        replies = store.list(scope, rsvp_collection(doc["id"]))
        data["rsvp_summary"] = {key: sum(1 for r in replies if r.get("response") == key) for key in ("yes", "maybe", "no")}
    elif data["can_rsvp"]:
        response = store.get(scope, rsvp_collection(doc["id"]), user["id"])
        data["my_response"] = response["response"] if response else None
    return data


def day_and_meeting(store, scope, meeting_id):
    try:
        day, token = meeting_id.split(".", 1)
        date.fromisoformat(day)
        if not re.fullmatch(r"[a-f0-9]{32}", token):
            raise ValueError
    except ValueError:
        raise HTTPException(404, "Record not found") from None
    record = store.get(scope, "meeting_days", day)
    if not record:
        raise HTTPException(404, "Record not found")
    for doc in record.get("entries", []):
        if doc["id"] == meeting_id:
            return day, record, doc
    raise HTTPException(404, "Record not found")


def schedule_conflict(entries, candidate):
    start, end = dt(candidate["starts_at"]), dt(candidate["ends_at"])
    for old in entries:
        if old["id"] == candidate["id"] or old.get("status") == "cancelled":
            continue
        if dt(old["starts_at"]) >= end or dt(old["ends_at"]) <= start:
            continue
        if (
            old["created_by"] == candidate["created_by"]
            or (old["meeting_type"] == candidate["meeting_type"] == "online_class" and old["class_id"] == candidate["class_id"])
            or (old["meeting_type"] == candidate["meeting_type"] == "parent_appointment" and old.get("student_id") == candidate.get("student_id"))
        ):
            raise HTTPException(409, "Time slot conflicts with another scheduled school meeting")


def check_daily_size(entries):
    if len(json.dumps(entries, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) > 300 * 1024:
        raise HTTPException(409, "The daily schedule has reached its storage limit")


def meeting_entries(store, scope, start=None, end=None):
    for day in store.list(scope, "meeting_days"):
        value = day.get("date")
        if start and value < start.isoformat() or end and value > end.isoformat():
            continue
        yield from day.get("entries", [])


@router.get("/meetings")
def meetings(request: Request, start: date | None = None, end: date | None = None, user=Depends(current_user)):
    store, scope = school_context(request, user)
    if start and end and (end < start or end - start > timedelta(days=370)):
        raise HTTPException(422, "Select a valid date range of up to one year")
    children = own_students(store, scope, user)
    docs = [d for d in meeting_entries(store, scope, start, end) if meeting_visible(store, scope, user, d, children)]
    docs.sort(key=lambda d: d["starts_at"])
    return [public_meeting(store, scope, user, d) for d in docs]


@router.get("/meetings/{meeting_id}")
def meeting_detail(meeting_id: str, request: Request, user=Depends(current_user)):
    store, scope = school_context(request, user)
    _, _, doc = day_and_meeting(store, scope, meeting_id)
    if not meeting_visible(store, scope, user, doc):
        raise HTTPException(404, "Record not found")
    return public_meeting(store, scope, user, doc, detail=True)


@router.post("/meetings", status_code=201)
def meeting_create(body: MeetingCreate, request: Request, user=Depends(current_user)):
    store, scope = school_context(request, user)
    fields = body.model_dump()
    cls = validate_meeting_scope(store, scope, user, fields)
    day = meet_day(body.starts_at, body.ends_at)
    stamp = iso(now())
    subject = store.get(scope, "subjects", fields["subject_id"]) if fields.get("subject_id") else None
    student = store.get(scope, "students", fields["student_id"]) if fields.get("student_id") else None
    doc = {
        **fields, "starts_at": iso(body.starts_at), "ends_at": iso(body.ends_at),
        "id": day + "." + uuid4().hex, "version": 1, "created_at": stamp, "updated_at": stamp,
        "class_name": cls.get("name", ""), "subject_name": subject.get("name") if subject else None,
        "student_name": student.get("name") if student else None,
        "created_by": user["id"], "host_name": user["name"],
        "status": "scheduled",
    }
    for _ in range(5):
        plan = store.get(scope, "meeting_days", day)
        entries = deepcopy(plan.get("entries", [])) if plan else []
        if len(entries) >= 75:
            raise HTTPException(409, "This school has reached its daily scheduling limit")
        schedule_conflict(entries, doc)
        check_daily_size(entries + [doc])
        try:
            if plan:
                store.update(scope, "meeting_days", day, {"entries": entries + [doc]}, expected_version=plan["version"])
            else:
                store.create(scope, "meeting_days", {"date": day, "entries": [doc]}, id=day)
            break
        except Conflict:
            continue
    else:
        raise HTTPException(409, "Schedule changed concurrently. Retry.")
    audit(store, user, "meeting.create", "meeting", doc["id"], {"meeting_type": doc["meeting_type"], "date": day})
    return public_meeting(store, scope, user, doc)


def change_meeting(request, user, meeting_id, version, action, changes):
    store, scope = school_context(request, user)
    for _ in range(5):
        day, plan, doc = day_and_meeting(store, scope, meeting_id)
        if not manage_meeting(user, doc):
            raise HTTPException(404, "Record not found")
        if version is not None and doc["version"] != version:
            raise HTTPException(409, "The meeting changed. Refresh and retry.")
        if doc["status"] != "scheduled":
            raise HTTPException(409, "Only scheduled meetings may be changed")
        if action == "complete" and dt(doc["starts_at"]) > now():
            raise HTTPException(409, "A meeting cannot be completed before it starts")
        if action == "edit" and dt(doc["starts_at"]) <= now():
            raise HTTPException(409, "A started meeting cannot be edited")
        candidate = {**doc, **changes, "version": doc["version"] + 1, "updated_at": iso(now())}
        if action == "edit":
            new_day = meet_day(dt(candidate["starts_at"]), dt(candidate["ends_at"]))
            if new_day != day:
                raise HTTPException(422, "For another date, create a new appointment and cancel this one")
            schedule_conflict(plan["entries"], candidate)
        entries = [candidate if d["id"] == meeting_id else d for d in plan["entries"]]
        check_daily_size(entries)
        try:
            store.update(scope, "meeting_days", day, {"entries": entries}, expected_version=plan["version"])
            break
        except Conflict:
            continue
    else:
        raise HTTPException(409, "Schedule changed concurrently. Retry.")
    audit(store, user, "meeting." + action, "meeting", meeting_id)
    return public_meeting(store, scope, user, candidate, detail=True)


@router.patch("/meetings/{meeting_id}")
def meeting_edit(meeting_id: str, body: MeetingEdit, request: Request, user=Depends(current_user)):
    changes = body.model_dump(exclude_none=True, exclude={"version"})
    for key in ("starts_at", "ends_at"):
        if key in changes:
            changes[key] = iso(changes[key])
    return change_meeting(request, user, meeting_id, body.version, "edit", changes)


@router.post("/meetings/{meeting_id}/cancel")
def meeting_cancel(meeting_id: str, body: MeetingCancel, request: Request, user=Depends(current_user)):
    return change_meeting(request, user, meeting_id, body.version, "cancel", {
        "status": "cancelled", "cancel_reason": body.reason, "cancelled_at": iso(now())
    })


@router.post("/meetings/{meeting_id}/complete")
def meeting_complete(meeting_id: str, body: MeetingComplete, request: Request, user=Depends(current_user)):
    return change_meeting(request, user, meeting_id, body.version, "complete", {
        "status": "completed", "attendance_note": body.attendance_note, "completed_at": iso(now())
    })


@router.post("/meetings/{meeting_id}/rsvp")
def meeting_rsvp(meeting_id: str, body: RSVP, request: Request, user=Depends(current_user)):
    store, scope = school_context(request, user)
    _, _, doc = day_and_meeting(store, scope, meeting_id)
    if not meeting_visible(store, scope, user, doc):
        raise HTTPException(404, "Record not found")
    if user["role"] not in {"student", "parent"}:
        raise HTTPException(403, "Only enrolled students and linked parents may RSVP")
    if doc["status"] != "scheduled" or dt(doc["ends_at"]) <= now():
        raise HTTPException(409, "This meeting no longer accepts replies")
    collection = rsvp_collection(meeting_id)
    for _ in range(5):
        existing = store.get(scope, collection, user["id"])
        try:
            if existing:
                if existing.get("response") == body.response:
                    return {"meeting_id": meeting_id, "response": body.response}
                store.update(scope, collection, user["id"], {"response": body.response}, expected_version=existing["version"])
            else:
                store.create(scope, collection, {"response": body.response}, id=user["id"])
            break
        except Conflict:
            continue
    else:
        raise HTTPException(409, "RSVP changed concurrently; please retry")
    audit(store, user, "meeting.rsvp", "meeting", meeting_id)
    return {"meeting_id": meeting_id, "response": body.response}


@router.get("/calendar")
def calendar(request: Request, month: str | None = Query(None, pattern=r"^\d{4}-\d{2}$"), user=Depends(current_user)):
    store, scope = school_context(request, user)
    try:
        start = date.fromisoformat((month or now().astimezone(IST).strftime("%Y-%m")) + "-01")
        next_month = date(start.year + (start.month == 12), start.month % 12 + 1, 1)
        end = next_month - timedelta(days=1)
    except ValueError:
        raise HTTPException(422, "Enter a calendar month (YYYY-MM)") from None
    children = own_students(store, scope, user)
    items = [public_meeting(store, scope, user, d) for d in meeting_entries(store, scope, start, end)
             if meeting_visible(store, scope, user, d, children)]
    items.sort(key=lambda d: d["starts_at"])
    return {"month": start.strftime("%Y-%m"), "timezone": "Asia/Kolkata", "meetings": items}
