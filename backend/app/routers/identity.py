"""Registration, identity lifecycle and platform / principal controls."""
from __future__ import annotations

import hashlib
import os
import re
import secrets
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..core.auth import (
    SESSION_COOKIE, _session_user, audit, audit_op, check_action, create_user,
    current_user, end_session, find_user, hash_password, issue_session, limited,
    make_user, normalize_username, public_user, require, source_ip,
    temporary_password, user_ops, user_scope, valid_login_user,
    validate_password, verify_password,
)
from ..core.store import GLOBAL, Conflict, NotFound, Store, StoreUnavailable, is_vercel
from ..core.plans import (PlanName, plan_prices, school_plan, public_entitlements, school_payment_mode,
                          USAGE_COLLECTION, USAGE_ID, QuotaStore)

router = APIRouter(tags=["Identity & school administration"])

PlatformRole = Literal["platform_admin"]
StaffRole = Literal["class_teacher", "subject_teacher", "librarian", "fees_officer",
                    "student", "parent"]
ManageRole = Literal["class_teacher", "subject_teacher", "librarian", "fees_officer",
                     "student", "parent"]


def _store(request: Request) -> Store:
    return request.app.state.store


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Login(BaseModel):
    # Never strip leading/trailing spaces from passwords.
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=256)


class PasswordChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=12, max_length=256)


class Registration(StrictModel):
    plan: PlanName | None = None
    expected_mode: Literal["test", "live"] | None = None
    name: str = Field(min_length=3, max_length=160)
    address: str = Field(min_length=5, max_length=500)
    board: str = Field(min_length=2, max_length=80)
    udise_code: str | None = Field(default=None, max_length=11)
    principal_name: str = Field(min_length=2, max_length=150)
    email: str = Field(min_length=3, max_length=254)
    phone: str | None = Field(default=None, max_length=30)

    @field_validator("email")
    @classmethod
    def valid_email(cls, value):
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
            raise ValueError("Enter a valid contact email")
        return value.lower()

    @field_validator("udise_code")
    @classmethod
    def valid_udise(cls, value):
        if not value:
            return None
        if not re.fullmatch(r"[0-9]{11}", value):
            raise ValueError("UDISE+ code must contain 11 digits")
        return value


class Approve(StrictModel):
    principal_username: str | None = Field(default=None, max_length=64)


class Reject(StrictModel):
    reason: str | None = Field(default=None, max_length=300)


class SchoolStatus(StrictModel):
    active: bool


class SchoolUpdate(StrictModel):
    name: str | None = Field(default=None, min_length=3, max_length=160)
    address: str | None = Field(default=None, min_length=5, max_length=500)
    board: str | None = Field(default=None, min_length=2, max_length=80)
    udise_code: str | None = Field(default=None, max_length=11)
    principal_name: str | None = Field(default=None, min_length=2, max_length=150)
    email: str | None = Field(default=None, min_length=3, max_length=254)
    phone: str | None = Field(default=None, max_length=30)
    academic_year: str | None = Field(default=None, max_length=30)

    @field_validator("email")
    @classmethod
    def valid_email(cls, value):
        return Registration.valid_email(value) if value is not None else None

    @field_validator("udise_code")
    @classmethod
    def valid_udise(cls, value):
        return Registration.valid_udise(value)


class Assignment(StrictModel):
    class_id: str = Field(min_length=1, max_length=128)
    subject_id: str = Field(min_length=1, max_length=128)


class StaffCreate(StrictModel):
    name: str = Field(min_length=2, max_length=150)
    username: str | None = Field(default=None, max_length=64)
    role: StaffRole
    class_ids: list[str] = Field(default_factory=list, max_length=100)
    subject_ids: list[str] = Field(default_factory=list, max_length=150)
    assignments: list[Assignment] = Field(default_factory=list, max_length=300)
    student_id: str | None = Field(default=None, max_length=128)
    parent_student_ids: list[str] = Field(default_factory=list, max_length=20)


class StaffPatch(StrictModel):
    name: str | None = Field(default=None, min_length=2, max_length=150)
    role: ManageRole | None = None
    class_ids: list[str] | None = Field(default=None, max_length=100)
    subject_ids: list[str] | None = Field(default=None, max_length=150)
    assignments: list[Assignment] | None = Field(default=None, max_length=300)
    student_id: str | None = Field(default=None, max_length=128)
    parent_student_ids: list[str] | None = Field(default=None, max_length=20)
    active: bool | None = None


def _unique_strings(values: list[str] | None, label: str) -> list[str]:
    result = []
    for v in values or []:
        if not isinstance(v, str) or not v.strip() or len(v.encode()) > 128:
            raise HTTPException(422, f"Invalid {label} identifier")
        v = v.strip()
        if v not in result:
            result.append(v)
    return result


def _verify_entity(store: Store, scope: str, collection: str, ident: str):
    row = store.get(scope, collection, ident)
    if row is None or row.get("active") is False or row.get("status") in {"archived", "inactive", "withdrawn"}:
        raise HTTPException(422, f"Unknown or inactive {collection.rstrip('s')} assignment")
    return row


def _links(store: Store, scope: str, raw: dict) -> dict:
    """Validate referenced school-owned entities; never trust tenant IDs."""
    role = raw["role"]
    class_ids = _unique_strings(raw.get("class_ids"), "class")
    subject_ids = _unique_strings(raw.get("subject_ids"), "subject")
    parent_student_ids = _unique_strings(raw.get("parent_student_ids"), "student")
    student_id = raw.get("student_id") or None
    pairs = []
    for pair in raw.get("assignments") or []:
        item = dict(pair)
        class_id, subject_id = item.get("class_id"), item.get("subject_id")
        if not class_id or not subject_id:
            raise HTTPException(422, "Assignments require both class and subject")
        entry = {"class_id": class_id, "subject_id": subject_id}
        if entry not in pairs:
            pairs.append(entry)
        if class_id not in class_ids:
            class_ids.append(class_id)
        if subject_id not in subject_ids:
            subject_ids.append(subject_id)

    if role in {"class_teacher", "subject_teacher"}:
        if student_id or parent_student_ids:
            raise HTTPException(422, "Teacher identities do not link to student accounts")
        if not class_ids:
            raise HTTPException(422, "Teachers must be assigned at least one class")
        if role == "subject_teacher" and not subject_ids:
            raise HTTPException(422, "Subject teachers must be assigned at least one subject")
        for class_id in class_ids:
            _verify_entity(store, scope, "classes", class_id)
        inferred_pairs = []
        for subject_id in subject_ids:
            subject = _verify_entity(store, scope, "subjects", subject_id)
            assigned_classes = subject.get("class_ids") or (
                [subject["class_id"]] if subject.get("class_id") else []
            )
            if assigned_classes and not set(class_ids).intersection(assigned_classes):
                raise HTTPException(422, "Subject is not available in any assigned class")
            for class_id in class_ids:
                if not assigned_classes or class_id in assigned_classes:
                    inferred_pairs.append({"class_id": class_id, "subject_id": subject_id})
        if not pairs:
            pairs = inferred_pairs
        for pair in pairs:
            subject = _verify_entity(store, scope, "subjects", pair["subject_id"])
            allowed = subject.get("class_ids") or (
                [subject["class_id"]] if subject.get("class_id") else []
            )
            if allowed and pair["class_id"] not in allowed:
                raise HTTPException(422, "Invalid class and subject combination")
    else:
        # Other roles have entity-specific rights, never implicit class scope.
        if pairs or subject_ids:
            raise HTTPException(422, "Subject assignments are only valid for teaching roles")
        if role == "student":
            if not student_id or parent_student_ids:
                raise HTTPException(422, "A student account requires exactly one student record")
            student = _verify_entity(store, scope, "students", student_id)
            class_ids = [student["class_id"]] if student.get("class_id") else []
        elif role == "parent":
            if student_id or not parent_student_ids:
                raise HTTPException(422, "A parent account requires linked student records")
            class_ids = []
            for ident in parent_student_ids:
                student = _verify_entity(store, scope, "students", ident)
                if student.get("class_id") and student["class_id"] not in class_ids:
                    class_ids.append(student["class_id"])
        else:
            if student_id or parent_student_ids or class_ids:
                raise HTTPException(422, "This role must not have student or class assignments")
    return {
        "class_ids": class_ids, "subject_ids": subject_ids, "assignments": pairs,
        "student_id": student_id, "parent_student_ids": parent_student_ids,
    }


def _public_school(school: dict, store: Store | None = None) -> dict:
    return {**{k: v for k, v in school.items() if k != "session_epoch"},
            "plan": school_plan(school), "payment_mode": school_payment_mode(school, store)}


def _public_identity(request: Request, user: dict) -> dict:
    result = public_user(user)
    if user.get("school_id"):
        school = getattr(request.state, "one_school", None)
        if not school:
            school = _store(request).get(GLOBAL, "schools", user["school_id"])
        if school:
            plan = public_entitlements(school, store=_store(request))
            result.update({"school_plan": plan["plan"], "entitlements": plan})
    return result


def _public_registration(row: dict) -> dict:
    return {k: v for k, v in row.items() if k not in {"payment_token_hash", "payment_token"}}


def _legacy_registration_allowed() -> bool:
    # Only local, non-commercial development may use the old synthetic pilot
    # flow. Hosted applications and payment-enabled deployments require a plan.
    return (not is_vercel() and os.getenv("ONE_COMMERCIAL_DEPLOYMENT") != "1"
            and os.getenv("ONE_PAYMENT_MODE", "off").strip().lower() == "off")


def _school_identity_keys(row: dict) -> list[str]:
    # Always reserve normalized name/address; when provided, reserve the
    # additional UDISE+ identity. This catches an application that omits a
    # code already supplied in another pending/approved application.
    normalized = lambda value: " ".join(str(value or "").casefold().split())
    values = ["name-address:" + normalized(row.get("name")) + ":" + normalized(row.get("address"))]
    if row.get("udise_code"):
        values.insert(0, "udise:" + str(row["udise_code"]))
    return ["approved-school:" + hashlib.sha256(value.encode()).hexdigest() for value in values]


def _duplicate_school(store: Store, row: dict) -> bool:
    keys = set(_school_identity_keys(row))
    return bool(any(store.get(GLOBAL, "locks", key) for key in keys) or any(
        keys.intersection(_school_identity_keys(existing)) for existing in store.list(GLOBAL, "schools")
    ))


def _require_verified_payment(row: dict) -> str:
    plan = row.get("plan")
    if plan not in plan_prices:
        if plan is None and _legacy_registration_allowed():
            return "legacy"
        raise HTTPException(409, "A paid, verified school plan is required before approval")
    mode = os.getenv("ONE_PAYMENT_MODE", "off").strip().lower()
    if mode not in {"test", "live"} or (mode == "live" and os.getenv("ONE_COMMERCIAL_DEPLOYMENT") != "1"):
        raise HTTPException(409, "School payment approval is not enabled in this deployment")
    if (row.get("payment_status") != "paid" or row.get("payment_mode") != mode
            or row.get("payment_amount_paise") != plan_prices[plan]
            or not row.get("payment_verified_at")
            or not str(row.get("razorpay_payment_id","")).startswith("pay_")
            or not str(row.get("razorpay_order_id","")).startswith("order_")):
        raise HTTPException(409, "This school must complete a verified captured plan payment before approval")
    return plan


def _suggest_username(name: str, role: str) -> str:
    base = re.sub(r"[^a-z0-9]+", ".", name.lower()).strip(".")[:24]
    base = base or role.replace("_", ".")
    return f"{base}.{secrets.token_hex(4)}"


def _school_user_doc(store: Store, user: dict, ident: str) -> dict:
    if user["id"] == ident:
        raise HTTPException(403, "Cannot modify your own principal identity through staff management")
    target = store.get(user["school_id"], "users", ident)
    if target is None or target.get("school_id") != user["school_id"]:
        raise HTTPException(404, "Staff identity not found")
    if target.get("role") in {"principal", "platform_admin"}:
        raise HTTPException(403, "Principal and platform identities cannot be modified here")
    return target


@router.post("/api/auth/login")
def login(body: Login, request: Request, response: Response):
    check_action(request)
    response.headers["Cache-Control"] = "no-store"
    store = _store(request)
    username = body.username.strip().lower()
    source = source_ip(request)
    limited(store, "login-ip", source, 100, 600)
    limited(store, "login-account-ip", f"{username}:{source}", 8, 600)
    # Account existence, disabled status and bad password all have one response.
    user = find_user(store, username) if re.fullmatch(r"[a-z0-9][a-z0-9._-]{2,63}", username) else None
    password_ok = verify_password(body.password, user.get("password_hash") if user else None)
    if not password_ok or not valid_login_user(store, user):
        raise HTTPException(401, "Invalid username or password")
    issue_session(request, response, user)
    return _public_identity(request, user)


@router.get("/api/auth/me")
def auth_me(request: Request, response: Response):
    # The temporary-password screen needs identity even before rotation.
    response.headers["Cache-Control"] = "no-store"
    return _public_identity(request, _session_user(request))


@router.post("/api/auth/logout")
def logout(request: Request, response: Response):
    check_action(request)
    end_session(request, response)
    return {"ok": True}


@router.post("/api/auth/password")
def change_password(body: PasswordChange, request: Request, response: Response):
    user = _session_user(request)
    store = _store(request)
    limited(store, "change-password", user["id"], 8, 600)
    if not verify_password(body.current_password, user.get("password_hash")):
        raise HTTPException(400, "Current password is incorrect")
    validate_password(body.new_password)
    if body.current_password == body.new_password:
        raise HTTPException(422, "Choose a different password")
    changes = {
        "password_hash": hash_password(body.new_password),
        "must_change_password": False, "auth_epoch": secrets.token_hex(16),
    }
    scope = user_scope(user)
    result = store.transact([
        {"op": "update", "scope": scope, "collection": "users", "id": user["id"],
         "changes": changes, "expected_version": user["version"]},
        audit_op(user, "password.changed", "user", user["id"]),
    ])[0]
    issue_session(request, response, result)
    return _public_identity(request, result)


@router.post("/api/registrations", status_code=201)
def register_school(body: Registration, request: Request, response: Response):
    check_action(request)
    response.headers["Cache-Control"] = "no-store"
    store = _store(request)
    mode = os.getenv("ONE_PAYMENT_MODE", "off").strip().lower()
    if body.expected_mode is not None and (
        body.expected_mode != mode or body.plan is None
        or (mode == "live" and os.getenv("ONE_COMMERCIAL_DEPLOYMENT") != "1")
    ):
        raise HTTPException(409, "The payment environment has changed. Restart registration in the intended environment.")
    limited(store, "registration-ip", source_ip(request), 8, 3600)
    plan = body.plan
    if plan is None:
        if not _legacy_registration_allowed():
            raise HTTPException(422, "Select a school plan before registering")
        if store.get(GLOBAL, "locks", "approved-school"):
            raise HTTPException(409, "The local pilot already serves an approved school")
    elif _duplicate_school(store, body.model_dump()):
        raise HTTPException(409, "An approved school with this identity already exists")
    data = body.model_dump(exclude={"plan", "expected_mode"})
    token = None
    if plan is not None:
        token = secrets.token_urlsafe(32)
        data.update({"plan": plan, "payment_status": "pending",
                     "payment_amount_paise": plan_prices[plan],
                     "payment_token_hash": hashlib.sha256(token.encode()).hexdigest()})
        # Bind any application begun in an enabled environment before it
        # reaches the provider. A later server mode switch cannot convert a
        # synthetic test application into a live payment checkout.
        if mode == "test" or (mode == "live" and os.getenv("ONE_COMMERCIAL_DEPLOYMENT") == "1"):
            data["payment_mode"] = mode
    if plan is not None:
        ident = str(uuid.uuid4())
        operations = [{"op": "create", "scope": GLOBAL, "collection": "registrations",
                       "id": ident, "doc": {**data, "status": "pending"}}]
        operations.extend(
            {"op": "create", "scope": GLOBAL, "collection": "registration_identities",
             "id": key, "doc": {"registration_id": ident}}
            for key in _school_identity_keys(data)
        )
        try:
            row = store.transact(operations)[0]
        except Conflict:
            raise HTTPException(409, "A school application with this identity already exists. Contact ONE support to continue.") from None
    else:
        row = store.create(GLOBAL, "registrations", {**data, "status": "pending"})
    output = {"id": row["id"], "name": row["name"], "status": row["status"],
              "created_at": row["created_at"]}
    if token:
        output.update({"plan": plan, "payment_status": "pending",
                       "payment_amount_paise": plan_prices[plan], "payment_token": token,
                       "payment_mode": row.get("payment_mode")})
    return output


@router.get("/api/admin/registrations")
def registrations(request: Request, status: str | None = Query(default=None, max_length=20),
                  admin: dict = Depends(require("platform_admin"))):
    rows = _store(request).list(GLOBAL, "registrations")
    if status:
        if status not in {"pending", "approved", "rejected"}:
            raise HTTPException(422, "Invalid registration status")
        rows = [r for r in rows if r.get("status") == status]
    return sorted((_public_registration(row) for row in rows), key=lambda r: r.get("created_at", ""), reverse=True)


@router.post("/api/admin/registrations/{id}/approve")
def approve_school(id: str, request: Request, response: Response, body: Approve | None = None,
                   admin: dict = Depends(require("platform_admin"))):
    store = _store(request)
    registration = store.get(GLOBAL, "registrations", id)
    if not registration:
        raise HTTPException(404, "Registration not found")
    if registration.get("status") != "pending":
        raise HTTPException(409, "Only a pending school can be approved")
    plan = _require_verified_payment(registration)
    lock_ids = ["approved-school"] if plan == "legacy" else _school_identity_keys(registration)
    lock_id = lock_ids[0]
    if store.get(GLOBAL, "locks", lock_id) or (plan != "legacy" and _duplicate_school(store, registration)):
        raise HTTPException(409, "An approved school with this identity already exists")
    if plan != "legacy" and not isinstance(store, QuotaStore):
        raise StoreUnavailable("school plan accounting unavailable")
    school_id = str(uuid.uuid4())
    username = normalize_username(body.principal_username) if body and body.principal_username else _suggest_username(
        registration["principal_name"], "principal"
    )
    temp = temporary_password()
    principal = make_user(
        name=registration["principal_name"], username=username,
        role="principal", school_id=school_id, password=temp,
    )
    principal_id, identity_ops = user_ops(principal)
    school_doc = {
        **{k: registration.get(k) for k in (
            "name", "address", "board", "udise_code", "principal_name", "email", "phone"
        )},
        "registration_id": id, "principal_id": principal_id, "plan": plan,
        "payment_mode": registration["payment_mode"] if plan != "legacy" else "legacy",
        "active": True, "status": "approved", "academic_year": None,
        "session_epoch": secrets.token_hex(16),
    }
    operations = [
        # Paid schools have independent tenant UUIDs; the deterministic lock
        # blocks concurrent duplicate approvals. Local legacy retains one slot.
        {"op": "create", "scope": GLOBAL, "collection": "locks",
         "id": lock_id, "doc": {"school_id": school_id}},
        {"op": "create", "scope": GLOBAL, "collection": "schools",
         "id": school_id, "doc": school_doc},
        *identity_ops,
        {"op": "update", "scope": GLOBAL, "collection": "registrations", "id": id,
         "changes": {"status": "approved", "school_id": school_id, "approved_by": admin["id"]},
         "expected_version": registration["version"]},
        audit_op(admin, "school.approved", "school", school_id, {"registration_id": id, "plan": plan}),
    ]
    operations.extend(
        {"op": "create", "scope": GLOBAL, "collection": "locks",
         "id": key, "doc": {"school_id": school_id}} for key in lock_ids[1:]
    )
    try:
        results = store.transact(operations)
    except Conflict as exc:
        raise HTTPException(409, "Approval no longer available or username is already taken") from exc
    response.headers["Cache-Control"] = "no-store"
    return {"school": _public_school(results[1], store), "principal": public_user(results[3]),
            "username": username, "temporary_password": temp}


@router.post("/api/admin/registrations/{id}/reject")
def reject_school(id: str, request: Request, body: Reject | None = None,
                  admin: dict = Depends(require("platform_admin"))):
    store = _store(request)
    row = store.get(GLOBAL, "registrations", id)
    if not row:
        raise HTTPException(404, "Registration not found")
    if row.get("status") != "pending":
        raise HTTPException(409, "Only a pending registration can be rejected")
    if row.get("payment_status") == "paid" or row.get("billing_reference") or row.get("razorpay_payment_link_id"):
        raise HTTPException(409, "Payment or checkout is already associated with this application. Contact payment support before rejecting; no automatic cancellation or refund is performed.")
    operations = [
        {"op": "update", "scope": GLOBAL, "collection": "registrations", "id": id,
         "changes": {"status": "rejected", "rejection_reason": body.reason if body else None,
                     "rejected_by": admin["id"]}, "expected_version": row["version"]},
        audit_op(admin, "school.rejected", "registration", id),
    ]
    # Unpaid rejected requests without any provider checkout may be retried.
    # Never release another application's identity lock.
    if row.get("plan"):
        for key in _school_identity_keys(row):
            lock = store.get(GLOBAL, "registration_identities", key)
            if lock and lock.get("registration_id") == id:
                operations.append({"op": "delete", "scope": GLOBAL,
                                   "collection": "registration_identities", "id": key,
                                   "expected_version": lock["version"]})
    result = store.transact(operations)[0]
    return _public_registration(result)


@router.get("/api/admin/schools")
def list_schools(request: Request, admin: dict = Depends(require("platform_admin"))):
    store = _store(request)
    return [_public_school(row, store) for row in store.list(GLOBAL, "schools")]


@router.patch("/api/admin/schools/{id}")
def set_school_status(id: str, body: SchoolStatus, request: Request,
                      admin: dict = Depends(require("platform_admin"))):
    store = _store(request)
    school = store.get(GLOBAL, "schools", id)
    if not school:
        raise HTTPException(404, "School not found")
    changes = {"active": body.active, "status": "approved" if body.active else "suspended"}
    if body.active != school.get("active"):
        changes["session_epoch"] = secrets.token_hex(16)
    result = store.transact([
        {"op": "update", "scope": GLOBAL, "collection": "schools", "id": id,
         "changes": changes,
         "expected_version": school["version"]},
        audit_op(admin, "school.status.changed", "school", id, {"active": body.active}),
    ])[0]
    return _public_school(result, store)


@router.get("/api/school")
def get_school(request: Request, user: dict = Depends(current_user)):
    if not user.get("school_id"):
        raise HTTPException(403, "No school is associated with this account")
    school = _store(request).get(GLOBAL, "schools", user["school_id"])
    if not school:
        raise HTTPException(404, "School not found")
    if user["role"] == "principal":
        return _public_school(school, _store(request))
    return {**{k: school.get(k) for k in (
        "id", "name", "address", "board", "udise_code", "principal_name", "academic_year", "active"
    )}, "plan": school_plan(school), "payment_mode": school_payment_mode(school, _store(request))}


@router.get("/api/school/entitlements")
def entitlements(request: Request, user: dict = Depends(current_user)):
    scope = user.get("school_id")
    if not scope:
        raise HTTPException(403, "No school is associated with this account")
    store = _store(request)
    school = store.get(GLOBAL, "schools", scope)
    if not school:
        raise HTTPException(404, "School not found")
    usage = None
    if school_plan(school) != "legacy":
        usage = store.get(scope, USAGE_COLLECTION, USAGE_ID)
        if not usage:
            raise StoreUnavailable("school quota accounting unavailable")
    return public_entitlements(school, usage if user.get("role") == "principal" else None, store=store)


@router.patch("/api/school")
def update_school(body: SchoolUpdate, request: Request,
                  user: dict = Depends(require("principal"))):
    store = _store(request)
    scope = user["school_id"]
    school = store.get(GLOBAL, "schools", scope)
    if school is None:
        raise HTTPException(404, "School not found")
    changes = body.model_dump(exclude_unset=True)
    for key in {"name", "address", "board", "principal_name", "email"}:
        if key in changes and changes[key] is None:
            raise HTTPException(422, f"{key} cannot be empty")
    if not changes:
        return _public_school(school, _store(request))
    result = store.transact([
        {"op": "update", "scope": GLOBAL, "collection": "schools", "id": scope,
         "changes": changes, "expected_version": school["version"]},
        audit_op(user, "school.updated", "school", scope, {"fields": sorted(changes)}),
    ])[0]
    return _public_school(result, store)


@router.get("/api/staff")
def list_staff(request: Request, user: dict = Depends(require("principal"))):
    rows = _store(request).list(user["school_id"], "users")
    return sorted((public_user(row) for row in rows),
                  key=lambda row: (row.get("role") != "principal", row.get("name", "").lower()))


@router.post("/api/staff", status_code=201)
def add_staff(body: StaffCreate, request: Request, response: Response,
              user: dict = Depends(require("principal"))):
    store = _store(request)
    scope = user["school_id"]
    school = store.get(GLOBAL, "schools", scope)
    if not school:
        raise HTTPException(404, "School not found")
    feature = {"librarian": "library", "fees_officer": "fees"}.get(body.role)
    if feature and not public_entitlements(school)["features"][feature]:
        raise HTTPException(403, f"This department is not included in your school's plan.")
    data = body.model_dump()
    links = _links(store, scope, data)
    username = normalize_username(body.username) if body.username else _suggest_username(body.name, body.role)
    temp = temporary_password()
    identity = make_user(
        name=body.name, username=username, role=body.role, school_id=scope,
        password=temp, **links,
    )
    new_id, operations = user_ops(identity)
    # Ensure one authoritative account per pupil. Guardians may legitimately
    # have several linked children and a child may have several guardians.
    if body.role == "student":
        operations.append({"op": "create", "scope": scope, "collection": "student_accounts",
                           "id": links["student_id"], "doc": {"user_id": new_id}})
    operations.append(audit_op(user, "staff.created", "user", new_id, {"role": body.role}))
    try:
        result = store.transact(operations)[1]
    except Conflict as exc:
        raise HTTPException(409, "Username or student identity already exists") from exc
    response.headers["Cache-Control"] = "no-store"
    return {"user": public_user(result), "username": username, "temporary_password": temp}


@router.patch("/api/staff/{id}")
def edit_staff(id: str, body: StaffPatch, request: Request,
               user: dict = Depends(require("principal"))):
    store = _store(request)
    scope = user["school_id"]
    target = _school_user_doc(store, user, id)
    changes = body.model_dump(exclude_unset=True)
    if "name" in changes and changes["name"] is None:
        raise HTTPException(422, "Name cannot be empty")
    if "role" in changes and changes["role"] != target["role"]:
        raise HTTPException(422, "An existing account's role cannot be changed; create a new role-specific account")
    changes.pop("role", None)
    if "active" in changes and changes["active"] is None:
        raise HTTPException(422, "Active must be true or false")
    if "student_id" in changes and changes["student_id"] != target.get("student_id"):
        raise HTTPException(422, "A student account cannot be reassigned to another pupil")
    linked_keys = {"class_ids", "subject_ids", "assignments", "student_id", "parent_student_ids"}
    if linked_keys.intersection(changes):
        merged = {**target, **changes}
        if {"class_ids", "subject_ids"}.intersection(changes) and "assignments" not in changes:
            merged["assignments"] = []
        links = _links(store, scope, merged)
        changes.update(links)
    if not changes:
        return public_user(target)
    if "active" in changes and target.get("active") != changes["active"]:
        changes["auth_epoch"] = secrets.token_hex(16)
    result = store.transact([
        {"op": "update", "scope": scope, "collection": "users", "id": id,
         "changes": changes, "expected_version": target["version"]},
        audit_op(user, "staff.updated", "user", id,
                 {"fields": [key for key in sorted(changes) if key != "auth_epoch"]}),
    ])[0]
    return public_user(result)


@router.delete("/api/staff/{id}")
def deactivate_staff(id: str, request: Request, user: dict = Depends(require("principal"))):
    store = _store(request)
    target = _school_user_doc(store, user, id)
    if not target.get("active"):
        return public_user(target)
    result = store.transact([
        {"op": "update", "scope": user["school_id"], "collection": "users", "id": id,
         "changes": {"active": False, "auth_epoch": secrets.token_hex(16)},
         "expected_version": target["version"]},
        audit_op(user, "staff.deactivated", "user", id),
    ])[0]
    return public_user(result)


@router.post("/api/staff/{id}/reset-password")
def reset_staff(id: str, request: Request, response: Response,
                user: dict = Depends(require("principal"))):
    store = _store(request)
    target = _school_user_doc(store, user, id)
    if not target.get("active"):
        raise HTTPException(409, "Reactivate this account before resetting its password")
    temp = temporary_password()
    result = store.transact([
        {"op": "update", "scope": user["school_id"], "collection": "users", "id": id,
         "changes": {"password_hash": hash_password(temp), "must_change_password": True,
                     "auth_epoch": secrets.token_hex(16)}, "expected_version": target["version"]},
        audit_op(user, "staff.password.reset", "user", id),
    ])[0]
    response.headers["Cache-Control"] = "no-store"
    return {"username": result["username"], "temporary_password": temp}


@router.post("/api/admin/schools/{id}/reset-principal-password")
def reset_principal(id: str, request: Request, response: Response,
                    admin: dict = Depends(require("platform_admin"))):
    store = _store(request)
    school = store.get(GLOBAL, "schools", id)
    if not school:
        raise HTTPException(404, "School not found")
    principal = store.get(id, "users", school["principal_id"])
    if not principal or principal.get("role") != "principal":
        raise HTTPException(409, "Principal identity is unavailable")
    temp = temporary_password()
    result = store.transact([
        {"op": "update", "scope": id, "collection": "users", "id": principal["id"],
         "changes": {"password_hash": hash_password(temp), "must_change_password": True,
                     "auth_epoch": secrets.token_hex(16)}, "expected_version": principal["version"]},
        audit_op(admin, "principal.password.reset", "school", id),
    ])[0]
    response.headers["Cache-Control"] = "no-store"
    return {"username": result["username"], "temporary_password": temp}


@router.get("/api/audit")
def audit_log(request: Request, limit: int = Query(default=200, ge=1, le=500),
              user: dict = Depends(require("principal", "platform_admin"))):
    rows = _store(request).list(user_scope(user), "audit")
    return sorted(rows, key=lambda row: (row.get("created_at", ""), row["id"]),
                  reverse=True)[:limit]
