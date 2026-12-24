"""School-wide commercial plans, feature gates and transactional logical usage.

All amounts are one-time school registration payments, in paise. Learners,
guardians and employees never individually pay ONE. Storage is a logical
serialized app-record allowance; it is not a Neon, Vercel or provider quota.
"""
from __future__ import annotations
from collections import defaultdict
import os
import uuid
from typing import Literal

from fastapi import HTTPException

from .store import (Store, GLOBAL, Conflict, NotFound, StoreUnavailable,
                    new_doc, changed_doc, json_doc, validate_ops)

PlanName = Literal["starter", "essential", "premium"]
plan_prices = {"starter": 500, "essential": 1000, "premium": 2000}
feature_names = ("academics", "notices", "exams", "fees", "library", "chat", "meetings")
limit_names = ("students", "classes", "staff", "logical_storage_bytes")


def _limits(students, classes, staff, mib, *, essential=False, premium=False):
    return {
        "students": students, "classes": classes, "staff": staff,
        "logical_storage_bytes": mib * 1024 * 1024,
        "academics": True, "notices": True,
        "exams": essential or premium, "fees": essential or premium,
        "library": essential or premium, "chat": premium, "meetings": premium,
    }


plan_limits = {
    "starter": _limits(50, 5, 10, 10),
    "essential": _limits(250, 15, 30, 50, essential=True),
    "premium": _limits(1000, 40, 100, 150, premium=True),
}
USAGE_COLLECTION = "_plan_usage"
USAGE_ID = "v1"
_INTERNAL_COLLECTIONS = {"audit", "locks", "sessions", "rate_limits", "student_accounts", USAGE_COLLECTION}
_FEATURE_PREFIXES = {
    "exams": ("/api/exams", "/api/results", "/api/grading"),
    "fees": ("/api/fees",), "library": ("/api/library",),
    "chat": ("/api/chat",), "meetings": ("/api/meetings", "/api/calendar"),
}


def school_plan(school: dict) -> str:
    # Existing approved pilot schools have no plan metadata and retain
    # all functionality. A malformed explicit plan is never upgraded to legacy.
    plan = school.get("plan")
    if plan is None or plan == "legacy":
        return "legacy"
    if plan not in plan_limits:
        raise StoreUnavailable("school plan is unavailable")
    return plan


def school_payment_mode(school: dict, store: Store | None = None) -> str:
    """Resolve the approval's immutable payment environment.

    Previous paid-school records may predate this field. Only a matching
    approved registration with verified payment evidence may supply their
    original mode; never silently assume a paid school was verified live.
    """
    plan = school_plan(school)
    mode = school.get("payment_mode")
    if mode in {"test", "live"}:
        return mode
    if plan == "legacy" and mode in {None, "legacy"}:
        return "legacy"
    if mode is not None or store is None or not school.get("registration_id") or not school.get("id"):
        return "unknown"
    registration = store.get(GLOBAL, "registrations", school["registration_id"])
    if (registration and registration.get("status") == "approved"
            and registration.get("school_id") == school["id"]
            and registration.get("plan") == plan
            and registration.get("payment_status") == "paid"
            and registration.get("payment_amount_paise") == plan_prices.get(plan)
            and registration.get("payment_verified_at")
            and str(registration.get("razorpay_payment_id", "")).startswith("pay_")
            and str(registration.get("razorpay_order_id", "")).startswith("order_")
            and registration.get("payment_mode") in {"test", "live"}):
        return registration["payment_mode"]
    return "unknown"


def school_payment_access_allowed(school: dict, store: Store) -> bool:
    """Test approvals never confer access in off/live deployments."""
    mode = school_payment_mode(school, store)
    if mode == "test":
        return os.getenv("ONE_PAYMENT_MODE", "off").strip().lower() == "test"
    return mode in {"legacy", "live"}


def public_entitlements(school: dict, usage: dict | None = None, *, store: Store | None = None) -> dict:
    plan = school_plan(school)
    limits = plan_limits.get(plan)
    mode = school_payment_mode(school, store)
    return {
        "plan": plan,
        "payment_mode": mode,
        "test_school": mode == "test",
        "features": {k: limits[k] if limits else True for k in feature_names},
        "limits": {k: limits[k] if limits else None for k in limit_names},
        "usage": {k: usage[k] for k in limit_names if k in usage} if usage else None,
        "storage_definition": "Logical UTF-8 application records, excluding internal audit, sessions, locks and payment metadata. Not a provider storage allocation.",
        "school_wide": True,
    }


def feature_for_path(path: str) -> str | None:
    for feature, prefixes in _FEATURE_PREFIXES.items():
        if any(path == p or path.startswith(p + "/") for p in prefixes):
            return feature
    return None


def enforce_school_feature(request, user: dict):
    feature = feature_for_path(request.url.path)
    if feature is None or user.get("role") == "platform_admin":
        return
    school = getattr(request.state, "one_school", None)
    if not school:
        scope = user.get("school_id")
        if not scope:
            raise HTTPException(403, "An approved school account is required")
        school = request.app.state.store.get(GLOBAL, "schools", scope)
    if not school:
        raise HTTPException(403, "An approved school account is required")
    plan = school_plan(school)
    if plan != "legacy" and not plan_limits[plan][feature]:
        raise HTTPException(403, f"This feature is not included in your school's {plan.title()} plan. Contact your principal.")


def _empty_usage():
    return {name: 0 for name in limit_names}


def _contribution(collection: str, record: dict | None) -> dict:
    result = _empty_usage()
    if record is None or collection in _INTERNAL_COLLECTIONS:
        return result
    result["logical_storage_bytes"] = len(json_doc(record).encode("utf-8"))
    if collection == "students":
        result["students"] = 1
    elif collection == "classes":
        result["classes"] = 1
    elif collection == "users" and record.get("role") not in {"student", "parent"}:
        result["staff"] = 1
    return result


class QuotaStore(Store):
    """Decorates the existing Store with transactional per-school allowance checks.

    Counters and affected domain records commit in the SAME Store transaction.
    Existing school document counts are retained even when records are archived.
    Deleting actual records frees logical usage. Concurrent writers share a CAS
    counter, so a stale write fails and cannot silently overshoot storage.
    """

    def __init__(self, base: Store):
        self.base = base

    def get(self, scope, collection, id):
        return self.base.get(scope, collection, id)

    def list(self, scope, collection):
        return self.base.list(scope, collection)

    def create(self, scope, collection, doc, id=None):
        return self.transact([{"op": "create", "scope": scope, "collection": collection,
                               "id": id if id is not None else str(uuid.uuid4()), "doc": doc}])[0]

    def update(self, scope, collection, id, changes, expected_version=None):
        return self.transact([{"op": "update", "scope": scope, "collection": collection,
                               "id": id, "changes": changes, "expected_version": expected_version}])[0]

    def delete(self, scope, collection, id):
        self.transact([{"op": "delete", "scope": scope, "collection": collection, "id": id}])

    def close(self):
        self.base.close()

    def transact(self, operations):
        validate_ops(operations)
        # Preserve original operation/result order, append quota guard(s).
        ops = [dict(op) for op in operations]
        grouped = defaultdict(list)
        new_schools = {}
        for index, op in enumerate(ops):
            if op["collection"] == USAGE_COLLECTION:
                raise StoreUnavailable("quota counters are internal")
            if op["scope"] == GLOBAL:
                if op["collection"] == "schools" and op["op"] == "create":
                    new_schools[op["id"]] = op["doc"]
                continue
            if op["collection"] not in _INTERNAL_COLLECTIONS:
                grouped[op["scope"]].append((index, op))

        for scope in set(grouped) | set(new_schools):
            school = new_schools.get(scope) or self.base.get(GLOBAL, "schools", scope)
            if not school:
                # Unit-test/administrative fixtures outside approved schools
                # cannot be reached by authenticated school users.
                continue
            plan = school_plan(school)
            if plan == "legacy":
                continue
            quota = self.base.get(scope, USAGE_COLLECTION, USAGE_ID)
            creating = scope in new_schools
            if quota is None and not creating:
                raise StoreUnavailable("school quota accounting unavailable")
            if quota is not None and creating:
                raise Conflict("school quota record already exists")
            usage = _empty_usage()
            if quota:
                for key in usage:
                    val = quota.get(key)
                    if type(val) is not int or val < 0:
                        raise StoreUnavailable("school quota accounting unavailable")
                    usage[key] = val
            delta = _empty_usage()
            for index, op in grouped.get(scope, []):
                kind, collection, ident = op["op"], op["collection"], op["id"]
                before = None if kind == "create" else self.base.get(scope, collection, ident)
                after = None
                if kind == "create":
                    after = new_doc(op["doc"], ident)
                elif kind == "update":
                    if before is None:
                        raise NotFound("record not found")
                    after = changed_doc(before, op["changes"], op.get("expected_version"))
                    # Quota measurement and actual write must use the same revision.
                    ops[index]["expected_version"] = before["version"]
                elif before is not None:
                    expected = op.get("expected_version")
                    if expected is not None and expected != before["version"]:
                        raise Conflict("record has changed; refresh and retry")
                    ops[index]["expected_version"] = before["version"]
                elif op.get("expected_version") is not None:
                    raise Conflict("record has changed; refresh and retry")
                else:
                    # An already-missing idempotent delete has no quota delta.
                    # A concurrent create may follow it; guard counter CAS also
                    # prevents deleting a newly created paid-school record.
                    pass
                old = _contribution(collection, before)
                new = _contribution(collection, after)
                for key in delta:
                    delta[key] += new[key] - old[key]

            limits = plan_limits[plan]
            after_usage = {key: usage[key] + delta[key] for key in usage}
            if any(val < 0 for val in after_usage.values()):
                raise StoreUnavailable("school quota accounting unavailable")
            for key, value in after_usage.items():
                # Allow unchanged/reducing usage if limits are tightened later.
                if value > limits[key] and delta[key] > 0:
                    label = {"logical_storage_bytes": "logical storage", "staff": "staff accounts"}.get(key, key)
                    raise HTTPException(409, f"Your school's {plan.title()} plan {label} limit has been reached.")
            if creating:
                ops.append({"op": "create", "scope": scope, "collection": USAGE_COLLECTION,
                            "id": USAGE_ID, "doc": after_usage})
            else:
                # Even zero-delta operations need CAS so an idempotent delete
                # cannot race with another transaction creating this same key.
                ops.append({"op": "update", "scope": scope, "collection": USAGE_COLLECTION,
                            "id": USAGE_ID, "changes": after_usage, "expected_version": quota["version"]})
        if len(ops) > 100:
            raise HTTPException(409, "Please split this operation into smaller batches.")
        return self.base.transact(ops)[:len(operations)]


def quota_store(base: Store) -> QuotaStore:
    return base if isinstance(base, QuotaStore) else QuotaStore(base)
