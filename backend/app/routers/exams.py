"""School-scoped examinations, online attempts, grading and immutable publication."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal
from uuid import uuid4
import json

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..core.auth import audit, can_class, can_subject, current_user
from ..core.store import Conflict, NotFound

router = APIRouter(prefix="/api", tags=["Examinations"])
STAFF = {"principal", "class_teacher", "subject_teacher"}
EXAMS = "exams"
ATTEMPTS = "exam_attempts"
MARKS = "exam_marks"
RESULTS = "exam_results"
MAX_ROSTER = 500
DEFAULT_GRADES = [
    {"minimum": 90, "label": "A+"}, {"minimum": 75, "label": "A"},
    {"minimum": 60, "label": "B"}, {"minimum": 45, "label": "C"},
    {"minimum": 33, "label": "D"}, {"minimum": 0, "label": "Needs improvement"},
]
User = Annotated[dict, Depends(current_user)]
Text = Annotated[str, Field(min_length=1, max_length=160)]
ID = Annotated[str, Field(min_length=1, max_length=128)]
Score = Annotated[float, Field(ge=0, le=1000, allow_inf_nan=False)]
QuestionKind = Literal["mcq", "written"]
Mode = Literal["online", "offline"]


def now() -> datetime:
    return datetime.now(timezone.utc)


def stamp() -> str:
    return now().isoformat()


def parse_date(value: str | None) -> datetime | None:
    if value is None:
        return None
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed.astimezone(timezone.utc)


def fail(status: int, detail: str):
    raise HTTPException(status_code=status, detail=detail)


def scope(user: dict) -> str:
    school = user.get("school_id")
    if not school or user.get("role") == "platform_admin":
        fail(403, "A school account is required.")
    return school


def db(request: Request):
    return request.app.state.store


def update(s, school, collection, key, changes, version):
    try:
        return s.update(school, collection, key, changes, expected_version=version)
    except Conflict:
        fail(409, "This record changed. Reload and try again.")
    except NotFound:
        fail(404, "Record not found.")


def must_get(s, school, collection, key):
    value = s.get(school, collection, key)
    if value is None:
        fail(404, "Record not found.")
    return value


def with_school_staff(user: dict) -> str:
    school = scope(user)
    if user.get("role") not in STAFF:
        fail(403, "Teaching staff access is required.")
    return school


def principal(user: dict) -> str:
    school = scope(user)
    if user.get("role") != "principal":
        fail(403, "Only the school principal may perform this action.")
    return school


def staff_access(user: dict, exam: dict) -> bool:
    return user.get("role") in STAFF and (
        user.get("role") == "principal"
        or (can_class(user, exam["class_id"]) and can_subject(user, exam["class_id"], exam["subject_id"]))
    )


def staff_exam(s, user, exam_id):
    school = with_school_staff(user)
    exam = must_get(s, school, EXAMS, exam_id)
    if not staff_access(user, exam):
        fail(403, "This examination is outside your assigned class or subject.")
    return school, exam


def owned_students(user: dict) -> set[str]:
    if user.get("role") == "student":
        return {user["student_id"]} if user.get("student_id") else set()
    if user.get("role") == "parent":
        return set(user.get("parent_student_ids") or [])
    return set()


def visibility(user: dict, exam: dict) -> bool:
    if exam.get("status") == "archived":
        return False
    if staff_access(user, exam):
        return True
    return exam.get("status") in {"scheduled", "closed", "published"} and bool(
        owned_students(user) & {r["student_id"] for r in exam.get("roster", [])}
    )


def availability(exam: dict) -> str:
    if exam["status"] != "scheduled":
        return exam["status"]
    if exam["mode"] != "online":
        return "scheduled"
    moment = now()
    if moment < parse_date(exam["start_at"]):
        return "upcoming"
    if moment >= parse_date(exam["end_at"]):
        return "ended"
    return "open"


def ensure_online_open(exam):
    if exam["mode"] != "online" or availability(exam) != "open":
        fail(409, "The online exam is not currently open.")


def safe_questions(exam, with_key=False):
    out = []
    for question in exam.get("questions", []):
        public = {k: v for k, v in question.items() if k != "correct_index"}
        if with_key and question["kind"] == "mcq":
            public["correct_index"] = question["correct_index"]
        out.append(public)
    return out


def exam_summary(exam, user, detail=False, student_questions=False):
    # Explicit field whitelist: never serialize roster, internal lock, result snapshot, answers, or keys by accident.
    fields = (
        "id", "version", "title", "class_id", "class_name", "subject_id", "subject_name",
        "academic_year", "mode", "max_marks", "status", "start_at", "end_at",
        "instructions", "created_at", "updated_at", "closed_at", "published_at",
    )
    out = {name: exam.get(name) for name in fields}
    out["availability"] = availability(exam)
    out["question_count"] = len(exam.get("questions", []))
    if staff_access(user, exam):
        out["roster_count"] = len(exam.get("roster", []))
        out["grade_bands"] = exam.get("grade_bands", DEFAULT_GRADES)
        if detail:
            out["questions"] = safe_questions(exam, with_key=True)
    elif detail and student_questions and user.get("role") == "student" and availability(exam) == "open":
        out["questions"] = safe_questions(exam)
    return out


def roster_member(exam, student_id):
    member = next((item for item in exam.get("roster", []) if item["student_id"] == student_id), None)
    if member is None:
        fail(404, "Student is not on this examination roster.")
    return member


def active_student(s, user, exam):
    school = scope(user)
    if user.get("role") != "student" or not user.get("student_id"):
        fail(403, "A linked student account is required.")
    student_id = user["student_id"]
    student = must_get(s, school, "students", student_id)
    if not student.get("active", True) or student.get("class_id") != exam["class_id"]:
        fail(403, "Student is not enrolled in this examination's class.")
    roster_member(exam, student_id)
    return school, student_id


def attempt_key(exam_id, student_id):
    return f"{exam_id}:{student_id}"


@contextmanager
def exam_lock(s, school, exam_id):
    """Serialize closing, final submissions, grading and publication with a versioned short lease.

    The store's CAS is authoritative; the lease also recovers from interrupted operations.
    Each learner's draft has a separate versioned document and does not hold a class-wide lock.
    """
    token = uuid4().hex
    exam = must_get(s, school, EXAMS, exam_id)
    lock = exam.get("_lock") or {}
    if lock.get("until") and parse_date(lock["until"]) > now():
        fail(409, "Another examination operation is in progress. Try again shortly.")
    try:
        exam = s.update(school, EXAMS, exam_id,
                        {"_lock": {"token": token, "until": (now() + timedelta(minutes=2)).isoformat()}},
                        expected_version=exam["version"])
    except Conflict:
        fail(409, "Another examination operation is in progress. Try again shortly.")
    except NotFound:
        fail(404, "Record not found.")
    try:
        yield exam
    finally:
        latest = s.get(school, EXAMS, exam_id)
        if latest and (latest.get("_lock") or {}).get("token") == token:
            try:
                s.update(school, EXAMS, exam_id, {"_lock": None}, expected_version=latest["version"])
            except (Conflict, NotFound):
                # Lease expiration / concurrent recovery means we must not clear another owner's lock.
                pass


def ensure_grading(exam):
    if exam["status"] != "closed":
        fail(409, "Close the examination before recording or editing marks.")


def ensure_not_locked(exam):
    lock = exam.get("_lock") or {}
    if lock.get("until") and parse_date(lock["until"]) > now():
        fail(409, "Another examination operation is in progress.")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Question(Strict):
    kind: QuestionKind
    text: str = Field(min_length=1, max_length=2000)
    points: int = Field(ge=1, le=100)
    options: list[Annotated[str, Field(min_length=1, max_length=300)]] = Field(default_factory=list, max_length=6)
    correct_index: int | None = Field(default=None, ge=0, le=5)

    @model_validator(mode="after")
    def validate_answer(self):
        if self.kind == "mcq":
            if not 2 <= len(self.options) <= 6 or len(set(self.options)) != len(self.options):
                raise ValueError("MCQ requires 2–6 distinct options.")
            if self.correct_index is None or self.correct_index >= len(self.options):
                raise ValueError("Select a valid correct option.")
        elif self.options or self.correct_index is not None:
            raise ValueError("Written questions must not contain an option key.")
        return self


class ExamInput(Strict):
    title: Text
    class_id: ID
    subject_id: ID
    mode: Mode
    max_marks: int = Field(ge=1, le=1000)
    start_at: datetime | None = None
    end_at: datetime | None = None
    instructions: str = Field(default="", max_length=2500)
    questions: list[Question] = Field(default_factory=list, max_length=80)

    @field_validator("start_at", "end_at")
    @classmethod
    def aware(cls, value):
        if value and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("Supply an explicit timezone.")
        return value.astimezone(timezone.utc) if value else None

    @model_validator(mode="after")
    def coherent(self):
        if bool(self.start_at) != bool(self.end_at):
            raise ValueError("Specify both start and end times, or neither.")
        if self.start_at and self.end_at and self.end_at <= self.start_at:
            raise ValueError("End time must be after start time.")
        if self.mode == "online":
            if not self.start_at or not self.end_at or not self.questions:
                raise ValueError("Online tests need questions and a scheduled window.")
            if sum(q.points for q in self.questions) != self.max_marks:
                raise ValueError("Question points must add up to the maximum marks.")
            if self.end_at - self.start_at > timedelta(days=30):
                raise ValueError("Online examination window cannot exceed 30 days.")
        elif self.questions:
            raise ValueError("Offline examinations use a separate marks register.")
        return self


class GradeBand(Strict):
    label: str = Field(min_length=1, max_length=40)
    minimum: float = Field(ge=0, le=100, allow_inf_nan=False)


class GradingInput(Strict):
    bands: list[GradeBand] = Field(min_length=1, max_length=15)

    @model_validator(mode="after")
    def validate_bands(self):
        mins = [b.minimum for b in self.bands]
        if len(set(mins)) != len(mins) or sorted(mins, reverse=True) != mins or mins[-1] != 0:
            raise ValueError("Use distinct descending thresholds ending at 0%.")
        if len({b.label for b in self.bands}) != len(self.bands):
            raise ValueError("Grade labels must be distinct.")
        return self


class AnswerInput(Strict):
    answers: dict[str, str] = Field(default_factory=dict, max_length=80)
    expected_version: int | None = Field(default=None, ge=1)

    @field_validator("answers")
    @classmethod
    def bounded_answers(cls, value):
        if any(len(k) > 128 or len(v) > 4000 for k, v in value.items()):
            raise ValueError("An answer or question identifier is too long.")
        if sum(len(v.encode("utf-8")) for v in value.values()) > 120_000:
            raise ValueError("Combined answers exceed the maximum size.")
        return value


class MarkInput(Strict):
    student_id: ID
    obtained: Score | None = None
    absent: bool = False
    remarks: str = Field(default="", max_length=240)
    expected_version: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def status(self):
        if self.absent == (self.obtained is not None):
            raise ValueError("Provide marks or indicate absence, not both.")
        return self


class ManualGrade(Strict):
    scores: dict[str, Score] = Field(max_length=80)
    remarks: str = Field(default="", max_length=240)
    expected_version: int | None = Field(default=None, ge=1)


def exam_fields(s, school, user, body: ExamInput):
    cls = must_get(s, school, "classes", body.class_id)
    subject = must_get(s, school, "subjects", body.subject_id)
    if subject.get("class_id") != cls["id"]:
        fail(422, "Subject does not belong to the selected class.")
    if not staff_access(user, {"class_id": cls["id"], "subject_id": subject["id"]}):
        fail(403, "Class or subject is not assigned to this account.")
    fields = body.model_dump(mode="json")
    fields["class_name"] = cls.get("name") or f'{cls.get("grade", "")} {cls.get("section", "")}'.strip()
    fields["academic_year"] = cls.get("academic_year", "")
    fields["subject_name"] = subject["name"]
    fields["questions"] = [
        {"id": uuid4().hex, **q.model_dump(mode="json")} for q in body.questions
    ]
    if len(json.dumps(fields, ensure_ascii=False).encode("utf-8")) > 120_000:
        fail(422, "The question paper is too large. Shorten its content.")
    return fields


@router.get("/grading")
def get_grading(request: Request, user: User):
    school = with_school_staff(user)
    cfg = db(request).get(school, "settings", "grading")
    return {"bands": cfg["bands"] if cfg else DEFAULT_GRADES, "version": cfg["version"] if cfg else None}


@router.put("/grading")
def put_grading(body: GradingInput, request: Request, user: User):
    school = principal(user)
    s = db(request)
    changes = {"bands": [b.model_dump() for b in body.bands]}
    existing = s.get(school, "settings", "grading")
    if existing:
        result = update(s, school, "settings", "grading", changes, existing["version"])
    else:
        try:
            result = s.create(school, "settings", changes, id="grading")
        except Conflict:
            fail(409, "Grading settings changed. Reload and try again.")
    audit(s, user, "grading.update", "grading", "grading")
    return {"bands": result["bands"], "version": result["version"]}


@router.get("/exams")
def list_exams(request: Request, user: User, class_id: str | None = None):
    school = scope(user)
    if user.get("role") not in STAFF | {"student", "parent"}:
        fail(403, "Examination access is not available to this role.")
    s = db(request)
    student = s.get(school, "students", user["student_id"]) if user.get("role") == "student" and user.get("student_id") else None
    rows = (
        exam_summary(e, user) for e in s.list(school, EXAMS)
        if visibility(user, e) and (class_id is None or e["class_id"] == class_id)
        and (user.get("role") != "student" or e["status"] != "scheduled"
             or (student and student.get("active", True) and student.get("class_id") == e["class_id"]))
    )
    return sorted(rows, key=lambda e: e.get("created_at") or "", reverse=True)


@router.post("/exams", status_code=201)
def create_exam(body: ExamInput, request: Request, user: User):
    school = with_school_staff(user)
    s = db(request)
    fields = exam_fields(s, school, user, body)
    cfg = s.get(school, "settings", "grading")
    exam = s.create(school, EXAMS, {
        **fields, "status": "draft", "created_by": user["id"],
        "grade_bands": cfg["bands"] if cfg else DEFAULT_GRADES, "roster": [],
    })
    audit(s, user, "exam.create", "exam", exam["id"])
    return exam_summary(exam, user, detail=True)


@router.get("/exams/{exam_id}")
def get_exam(exam_id: str, request: Request, user: User):
    s = db(request)
    exam = must_get(s, scope(user), EXAMS, exam_id)
    if not visibility(user, exam):
        fail(404, "Examination not found.")
    student_questions = False
    if user.get("role") == "student" and exam["status"] == "scheduled":
        # Frozen rosters preserve historical records, but do not confer continued
        # access to live papers after transfer or withdrawal.
        active_student(s, user, exam)
        student_questions = True
    return exam_summary(exam, user, detail=True, student_questions=student_questions)


@router.put("/exams/{exam_id}")
@router.patch("/exams/{exam_id}")
def edit_exam(exam_id: str, body: ExamInput, request: Request, user: User):
    s = db(request)
    school, exam = staff_exam(s, user, exam_id)
    if exam["status"] != "draft":
        fail(409, "Only draft examinations may be edited.")
    ensure_not_locked(exam)
    result = update(s, school, EXAMS, exam_id, exam_fields(s, school, user, body), exam["version"])
    audit(s, user, "exam.update", "exam", exam_id)
    return exam_summary(result, user, detail=True)


@router.delete("/exams/{exam_id}")
def archive_exam(exam_id: str, request: Request, user: User):
    s = db(request)
    school, exam = staff_exam(s, user, exam_id)
    if exam["status"] != "draft":
        fail(409, "Only draft examinations may be archived.")
    ensure_not_locked(exam)
    update(s, school, EXAMS, exam_id, {"status": "archived"}, exam["version"])
    audit(s, user, "exam.archive", "exam", exam_id)
    return {"archived": True}


@router.post("/exams/{exam_id}/schedule")
def schedule_exam(exam_id: str, request: Request, user: User):
    s = db(request)
    school, exam = staff_exam(s, user, exam_id)
    if exam["status"] != "draft":
        fail(409, "Only a draft examination may be scheduled.")
    ensure_not_locked(exam)
    if exam["mode"] == "online" and parse_date(exam["end_at"]) <= now():
        fail(422, "Online examination end time is in the past.")
    students = [st for st in s.list(school, "students")
                if st.get("class_id") == exam["class_id"] and st.get("active", True)]
    if not students:
        fail(422, "The class needs at least one enrolled active student.")
    if len(students) > MAX_ROSTER:
        fail(422, f"An examination roster may contain at most {MAX_ROSTER} students.")
    roster = [{
        "student_id": st["id"], "name": str(st["name"])[:160],
        "admission_no": str(st.get("admission_no", ""))[:64], "roll_no": str(st.get("roll_no", ""))[:32],
    } for st in students]
    if len(json.dumps(roster, ensure_ascii=False).encode("utf-8")) > 120_000:
        fail(422, "The roster metadata is too large. Shorten unusually long identifiers.")
    result = update(s, school, EXAMS, exam_id, {
        "status": "scheduled", "roster": roster, "scheduled_at": stamp(),
    }, exam["version"])
    audit(s, user, "exam.schedule", "exam", exam_id, {"roster_count": len(roster)})
    return exam_summary(result, user)


@router.post("/exams/{exam_id}/close")
def close_exam(exam_id: str, request: Request, user: User):
    s = db(request)
    school, _ = staff_exam(s, user, exam_id)
    with exam_lock(s, school, exam_id) as exam:
        if not staff_access(user, exam):
            fail(403, "Exam access changed.")
        if exam["status"] != "scheduled":
            fail(409, "Only scheduled examinations may be closed.")
        update(s, school, EXAMS, exam_id, {"status": "closed", "closed_at": stamp()}, exam["version"])
        audit(s, user, "exam.close", "exam", exam_id)
    return exam_summary(must_get(s, school, EXAMS, exam_id), user)


def validate_answers(exam, answers):
    by_id = {q["id"]: q for q in exam.get("questions", [])}
    for qid, answer in answers.items():
        q = by_id.get(qid)
        if q is None:
            fail(422, "Answer references an unknown question.")
        if q["kind"] == "mcq" and answer not in {"", *(str(i) for i in range(len(q["options"])))}:
            fail(422, "Invalid answer choice.")
    return answers


def student_attempt(attempt, exam):
    # No answer keys, grader scores, or results are visible here.
    return {
        "id": attempt["id"], "version": attempt["version"],
        "status": attempt["status"], "started_at": attempt.get("started_at"),
        "submitted_at": attempt.get("submitted_at"), "answers": attempt.get("answers", {}),
        "questions": safe_questions(exam) if availability(exam) == "open" else [],
        "end_at": exam.get("end_at"), "availability": availability(exam),
    }


@router.post("/exams/{exam_id}/attempt", status_code=201)
def start_attempt(exam_id: str, request: Request, user: User):
    s = db(request)
    school = scope(user)
    exam = must_get(s, school, EXAMS, exam_id)
    school, student_id = active_student(s, user, exam)
    ensure_online_open(exam)
    key = attempt_key(exam_id, student_id)
    attempt = s.get(school, ATTEMPTS, key)
    if attempt is None:
        try:
            attempt = s.create(school, ATTEMPTS, {
                "exam_id": exam_id, "student_id": student_id,
                "status": "draft", "answers": {}, "started_at": stamp(),
            }, id=key)
            audit(s, user, "exam.attempt.start", "exam", exam_id)
        except Conflict:
            attempt = must_get(s, school, ATTEMPTS, key)
    return student_attempt(attempt, exam)


@router.get("/exams/{exam_id}/attempt")
def get_attempt(exam_id: str, request: Request, user: User):
    s = db(request)
    school = scope(user)
    exam = must_get(s, school, EXAMS, exam_id)
    school, student_id = active_student(s, user, exam)
    if exam["mode"] != "online":
        fail(404, "Online attempt not available.")
    attempt = must_get(s, school, ATTEMPTS, attempt_key(exam_id, student_id))
    return student_attempt(attempt, exam)


def attempt_version(body, attempt):
    if body.expected_version is not None and body.expected_version != attempt["version"]:
        fail(409, "This attempt changed in another tab. Reload before continuing.")


@router.patch("/exams/{exam_id}/attempt")
def save_draft(exam_id: str, body: AnswerInput, request: Request, user: User):
    s = db(request)
    school = scope(user)
    exam = must_get(s, school, EXAMS, exam_id)
    school, student_id = active_student(s, user, exam)
    ensure_online_open(exam)
    attempt = must_get(s, school, ATTEMPTS, attempt_key(exam_id, student_id))
    if attempt["status"] != "draft":
        fail(409, "This examination was already submitted.")
    attempt_version(body, attempt)
    updated = update(s, school, ATTEMPTS, attempt["id"], {
        "answers": validate_answers(exam, body.answers),
    }, attempt["version"])
    return student_attempt(updated, exam)


@router.post("/exams/{exam_id}/attempt/submit")
def submit_attempt(exam_id: str, body: AnswerInput, request: Request, user: User):
    s = db(request)
    school = scope(user)
    original = must_get(s, school, EXAMS, exam_id)
    school, student_id = active_student(s, user, original)
    # Invalid and duplicate calls must not acquire or mutate the class-wide lock.
    # The only lock contenders are provisionally valid, not-yet-submitted attempts.
    key = attempt_key(exam_id, student_id)
    initial = must_get(s, school, ATTEMPTS, key)
    if initial["status"] == "submitted":
        return student_attempt(initial, original)
    ensure_online_open(original)
    attempt_version(body, initial)
    validate_answers(original, body.answers)

    # Final submission is coordinated with closure and publication using the exam lock.
    # Recheck every mutable precondition once the short lease is held.
    with exam_lock(s, school, exam_id) as exam:
        active_student(s, user, exam)
        attempt = must_get(s, school, ATTEMPTS, key)
        if attempt["status"] == "submitted":
            return student_attempt(attempt, exam)  # concurrent duplicate, never regrade
        ensure_online_open(exam)
        attempt_version(body, attempt)
        answers = validate_answers(exam, body.answers)
        scores = {
            q["id"]: q["points"] if answers.get(q["id"]) == str(q["correct_index"]) else 0
            for q in exam["questions"] if q["kind"] == "mcq"
        }
        written = [q["id"] for q in exam["questions"] if q["kind"] == "written"]
        if written:
            total = None
        else:
            total = round(sum(scores.values()), 2)
        updated = update(s, school, ATTEMPTS, attempt["id"], {
            "answers": answers, "status": "submitted", "submitted_at": stamp(),
            "question_scores": scores, "manual_pending": written, "total": total,
            "remarks": "",
        }, attempt["version"])
        audit(s, user, "exam.attempt.submit", "exam", exam_id)
        return student_attempt(updated, exam)


def load_records(s, school, collection, exam_id):
    return {r["student_id"]: r for r in s.list(school, collection) if r.get("exam_id") == exam_id}


def mark_register(s, school, exam):
    online = exam["mode"] == "online"
    records = load_records(s, school, ATTEMPTS if online else MARKS, exam["id"])
    rows = []
    for student in exam.get("roster", []):
        record = records.get(student["student_id"])
        row = {**student, "status": "missing", "obtained": None,
               "version": None, "remarks": "", "max_marks": exam["max_marks"]}
        if online:
            if record and record["status"] == "submitted":
                row.update(
                    status="pending_review" if record.get("manual_pending") else "graded",
                    obtained=record.get("total"), version=record["version"], remarks=record.get("remarks", ""),
                    answers=record.get("answers", {}), question_scores=record.get("question_scores", {}),
                    manual_pending=record.get("manual_pending", []),
                )
            else:
                row["status"] = "draft" if record else "not_attempted"
        elif record:
            row.update(status="absent" if record["absent"] else "graded", obtained=record["obtained"],
                       remarks=record.get("remarks", ""), version=record["version"])
        rows.append(row)
    return rows


@router.get("/exams/{exam_id}/marks")
def list_marks(exam_id: str, request: Request, user: User):
    s = db(request)
    school, exam = staff_exam(s, user, exam_id)
    if exam["status"] == "draft":
        fail(409, "Schedule the examination before viewing its marks register.")
    # During active online examinations never expose draft learner answers; only submitted answers.
    return mark_register(s, school, exam)


@router.post("/exams/{exam_id}/marks")
def record_offline_marks(exam_id: str, body: MarkInput, request: Request, user: User):
    s = db(request)
    school, _ = staff_exam(s, user, exam_id)
    with exam_lock(s, school, exam_id) as exam:
        if not staff_access(user, exam):
            fail(403, "Exam access changed.")
        ensure_grading(exam)
        if exam["mode"] != "offline":
            fail(422, "Use the manual-grade endpoint for online tests.")
        roster_member(exam, body.student_id)
        if body.obtained is not None and body.obtained > exam["max_marks"]:
            fail(422, "Marks exceed the examination maximum.")
        key = attempt_key(exam_id, body.student_id)
        existing = s.get(school, MARKS, key)
        if body.expected_version is not None and (existing is None or existing["version"] != body.expected_version):
            fail(409, "Marks changed. Reload before editing.")
        values = {"exam_id": exam_id, "student_id": body.student_id,
                  "obtained": round(body.obtained, 2) if body.obtained is not None else None,
                  "absent": body.absent, "remarks": body.remarks, "graded_by": user["id"]}
        if existing:
            new = update(s, school, MARKS, key, values, existing["version"])
        else:
            try:
                new = s.create(school, MARKS, values, id=key)
            except Conflict:
                fail(409, "Marks changed. Reload before editing.")
        audit(s, user, "exam.mark.offline", "exam", exam_id, {"student_id": body.student_id})
        return {"student_id": body.student_id, "obtained": new["obtained"],
                "absent": new["absent"], "remarks": new.get("remarks", ""), "version": new["version"]}


@router.patch("/exams/{exam_id}/marks/{student_id}")
def grade_written(exam_id: str, student_id: str, body: ManualGrade, request: Request, user: User):
    s = db(request)
    school, _ = staff_exam(s, user, exam_id)
    with exam_lock(s, school, exam_id) as exam:
        if not staff_access(user, exam):
            fail(403, "Exam access changed.")
        ensure_grading(exam)
        if exam["mode"] != "online":
            fail(422, "Manual grading is only for online tests.")
        roster_member(exam, student_id)
        record = must_get(s, school, ATTEMPTS, attempt_key(exam_id, student_id))
        if record["status"] != "submitted":
            fail(409, "The student has not submitted an attempt.")
        attempt_version(body, record)
        written = {q["id"]: q for q in exam["questions"] if q["kind"] == "written"}
        for key, score in body.scores.items():
            if key not in written:
                fail(422, "Only written-question scores may be manually edited.")
            if score > written[key]["points"]:
                fail(422, "A score exceeds the question maximum.")
        scores = {**record.get("question_scores", {}), **{k: round(v, 2) for k, v in body.scores.items()}}
        pending = [qid for qid in written if qid not in scores]
        total = None if pending else round(sum(scores.values()), 2)
        updated = update(s, school, ATTEMPTS, record["id"], {
            "question_scores": scores, "manual_pending": pending, "total": total,
            "remarks": body.remarks, "graded_by": user["id"],
        }, record["version"])
        audit(s, user, "exam.mark.written", "exam", exam_id, {"student_id": student_id})
        return {"student_id": student_id, "obtained": total, "manual_pending": pending, "version": updated["version"]}


def grade_label(exam, percent):
    if percent is None:
        return None
    return next((band["label"] for band in exam.get("grade_bands", DEFAULT_GRADES)
                 if percent >= band["minimum"]), None)


def publication_rows(s, school, exam):
    rows = mark_register(s, school, exam)
    results, unresolved = [], []
    for row in rows:
        status = row["status"]
        if exam["mode"] == "online" and status in {"draft", "not_attempted"}:
            status = "absent"  # only considered absent after closure
        if status not in {"graded", "absent"}:
            unresolved.append(row["student_id"])
        obtained = row.get("obtained") if status == "graded" else None
        percentage = round(obtained * 100 / exam["max_marks"], 2) if obtained is not None else None
        results.append({
            "student_id": row["student_id"], "name": row["name"], "admission_no": row["admission_no"],
            "roll_no": row["roll_no"], "status": status, "obtained": obtained,
            "max_marks": exam["max_marks"], "percentage": percentage,
            "grade": grade_label(exam, percentage), "remarks": row["remarks"],
        })
    return results, unresolved


def published_rows(s, school, exam):
    """Only the committed snapshot keys are reachable to a reader."""
    if exam.get("status") != "published":
        return []
    rows = []
    for key in exam.get("published_result_ids", []):
        chunk = must_get(s, school, RESULTS, key)
        if chunk.get("exam_id") != exam["id"]:
            fail(503, "Result snapshot is unavailable.")
        rows.extend(chunk["rows"])
    return rows


@router.get("/exams/{exam_id}/preview")
def preview_results(exam_id: str, request: Request, user: User):
    s = db(request)
    school, exam = staff_exam(s, user, exam_id)
    if exam["status"] == "published":
        return {"exam": exam_summary(exam, user), "ready": True, "unresolved": 0,
                "results": published_rows(s, school, exam)}
    ensure_grading(exam)
    rows, unresolved = publication_rows(s, school, exam)
    return {"exam": exam_summary(exam, user), "ready": not unresolved,
            "unresolved": len(unresolved), "results": rows}


@router.post("/exams/{exam_id}/publish")
def publish_results(exam_id: str, request: Request, user: User):
    school = principal(user)
    s = db(request)
    with exam_lock(s, school, exam_id) as exam:
        if exam["status"] == "published":
            return {"published": True, "published_at": exam["published_at"],
                    "count": len(published_rows(s, school, exam))}
        ensure_grading(exam)
        rows, unresolved = publication_rows(s, school, exam)
        if unresolved:
            fail(409, f"{len(unresolved)} student record(s) still require grading or absence marks.")
        published_at = stamp()
        # Write immutable chunks first; no reader sees them before a single CAS commits their IDs.
        # Chunks keep a large roster and UTF-8 text safely below the document envelope size limit.
        publication_id = uuid4().hex
        keys = []
        try:
            for offset in range(0, len(rows), 50):
                key = f"{exam_id}:{publication_id}:{offset}"
                s.create(school, RESULTS, {"exam_id": exam_id, "rows": rows[offset:offset + 50]}, id=key)
                keys.append(key)
            update(s, school, EXAMS, exam_id, {
                "status": "published", "published_at": published_at,
                "published_by": user["id"], "published_result_ids": keys,
            }, exam["version"])
        except Exception:
            # A timeout can be ambiguous. Never remove chunks if the committed exam references them.
            latest = s.get(school, EXAMS, exam_id)
            if latest and latest.get("status") != "published":
                for key in keys:
                    try:
                        s.delete(school, RESULTS, key)
                    except Exception:
                        pass
            raise
        audit(s, user, "exam.publish", "exam", exam_id, {"count": len(rows)})
        return {"published": True, "published_at": published_at, "count": len(rows)}


def authorized_results(s, user, student_id=None, exam_id=None):
    school = scope(user)
    if user.get("role") not in STAFF | {"student", "parent"}:
        fail(403, "Result access is not available to this role.")
    own = owned_students(user)
    if user.get("role") in {"student", "parent"} and student_id and student_id not in own:
        fail(403, "This student is not linked to your account.")
    output = []
    for exam in s.list(school, EXAMS):
        if exam["status"] != "published" or (exam_id and exam["id"] != exam_id):
            continue
        allowed_all = staff_access(user, exam)
        if not allowed_all and not own.intersection(st["student_id"] for st in exam.get("roster", [])):
            continue
        for row in published_rows(s, school, exam):
            if not (allowed_all or row["student_id"] in own):
                continue
            if student_id and row["student_id"] != student_id:
                continue
            output.append({**row, "exam_id": exam["id"], "exam_title": exam["title"],
                           "subject_name": exam["subject_name"], "class_id": exam["class_id"],
                           "class_name": exam["class_name"], "academic_year": exam.get("academic_year", ""),
                           "published_at": exam["published_at"]})
    return sorted(output, key=lambda row: (row["published_at"], row["exam_title"]), reverse=True)


@router.get("/results")
def list_results(request: Request, user: User, exam_id: str | None = None,
                 student_id: str | None = None, offset: int = Query(0, ge=0),
                 limit: int = Query(1000, ge=1, le=2000)):
    return authorized_results(db(request), user, student_id, exam_id)[offset:offset + limit]


@router.get("/results/{student_id}")
def student_results(student_id: str, request: Request, user: User,
                    offset: int = Query(0, ge=0), limit: int = Query(1000, ge=1, le=2000)):
    return authorized_results(db(request), user, student_id)[offset:offset + limit]
