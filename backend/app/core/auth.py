"""Fail-closed identity, opaque sessions and school/class authorization."""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import time
import uuid
from functools import lru_cache
from typing import Any

from fastapi import Depends, HTTPException, Request, Response

from .store import GLOBAL, Conflict, NotFound, Store, is_vercel
from .plans import enforce_school_feature, school_payment_access_allowed

SESSION_COOKIE = "one_session"
ROLES = frozenset({"platform_admin", "principal", "class_teacher", "subject_teacher",
                   "librarian", "fees_officer", "student", "parent"})
SCHOOL_ROLES = ROLES - {"platform_admin"}
MUTATIONS = {"POST", "PUT", "PATCH", "DELETE"}
USERNAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{2,63}$")
# OWASP's scrypt fallback at N=2^15,r=8,p=3; 32 MiB working memory.
_SCRYPT_N, _SCRYPT_R, _SCRYPT_P = 2**15, 8, 3
_MAXMEM = 128 * 1024 * 1024

_SAFE_USER_FIELDS = frozenset({
    "id", "name", "username", "role", "school_id", "class_ids", "subject_ids",
    "assignments", "student_id", "parent_student_ids", "active",
    "must_change_password", "created_at", "updated_at", "version",
})


def normalize_username(username: str) -> str:
    normalized = username.strip().lower()
    if not USERNAME_PATTERN.fullmatch(normalized):
        raise HTTPException(
            400, "Username must be 3–64 characters: letters, numbers, dot, dash or underscore."
        )
    return normalized


def validate_password(password: str) -> str:
    if not isinstance(password, str) or len(password) < 12 or len(password) > 256:
        raise HTTPException(422, "Use a password or passphrase of 12–256 characters.")
    if len(password.encode("utf-8")) > 1024 or password.isspace():
        raise HTTPException(422, "Choose a valid password or passphrase.")
    return password


def _derive(password: str, salt: bytes, n: int, r: int, p: int) -> str:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p,
                          dklen=32, maxmem=_MAXMEM).hex()


def hash_password(password: str) -> str:
    validate_password(password)
    salt = secrets.token_bytes(16)
    digest = _derive(password, salt, _SCRYPT_N, _SCRYPT_R, _SCRYPT_P)
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt.hex()}${digest}"


@lru_cache(maxsize=1)
def _dummy_hash():
    # This value is not a usable account credential. It equalizes the expensive
    # password verification step for unknown/disabled usernames.
    salt = b"one-dummy-hash!!"
    digest = _derive("invalid-account", salt, _SCRYPT_N, _SCRYPT_R, _SCRYPT_P)
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt.hex()}${digest}"


def verify_password(password: str, encoded: str | None) -> bool:
    if not isinstance(password, str) or len(password) > 256 or len(password.encode("utf-8")) > 1024:
        return False
    missing = not encoded
    try:
        algorithm, n, r, p, salt, expected = (encoded or _dummy_hash()).split("$")
        if algorithm != "scrypt" or (int(n), int(r), int(p)) != (_SCRYPT_N, _SCRYPT_R, _SCRYPT_P):
            return False
        actual = _derive(password, bytes.fromhex(salt), int(n), int(r), int(p))
        return bool(hmac.compare_digest(actual, expected) and not missing)
    except (ValueError, TypeError, AttributeError):
        return False


def temporary_password() -> str:
    return secrets.token_urlsafe(21)


def user_scope(user: dict) -> str:
    scope = user.get("school_id")
    return scope if isinstance(scope, str) and scope else GLOBAL


def public_user(user: dict) -> dict:
    safe = {key: value for key, value in user.items() if key in _SAFE_USER_FIELDS}
    safe.setdefault("class_ids", [])
    safe.setdefault("subject_ids", [])
    safe.setdefault("assignments", [])
    safe.setdefault("student_id", None)
    safe.setdefault("parent_student_ids", [])
    safe.setdefault("must_change_password", False)
    return safe


def make_user(*, name: str, username: str, role: str, school_id: str | None,
              password: str, must_change_password=True, class_ids=None, subject_ids=None,
              assignments=None, student_id=None, parent_student_ids=None) -> dict:
    if role not in ROLES:
        raise ValueError("unknown role")
    if (role == "platform_admin") != (school_id is None):
        raise ValueError("school identity required for non-platform roles")
    return {
        "name": name, "username": normalize_username(username),
        "role": role, "school_id": school_id,
        "password_hash": hash_password(password),
        "must_change_password": bool(must_change_password),
        "active": True, "auth_epoch": secrets.token_hex(16),
        "class_ids": list(class_ids or []), "subject_ids": list(subject_ids or []),
        "assignments": list(assignments or []), "student_id": student_id,
        "parent_student_ids": list(parent_student_ids or []),
    }


def user_ops(user: dict, ident: str | None = None) -> tuple[str, list[dict]]:
    """Create an identity and unique global username reservation atomically."""
    ident = ident or str(uuid.uuid4())
    scope = user_scope(user)
    username = user["username"]
    return ident, [
        {"op": "create", "scope": GLOBAL, "collection": "usernames",
         "id": username, "doc": {"user_id": ident, "scope": scope}},
        {"op": "create", "scope": scope, "collection": "users",
         "id": ident, "doc": user},
    ]


def create_user(store: Store, user: dict, ident: str | None = None) -> dict:
    _, operations = user_ops(user, ident)
    return store.transact(operations)[1]


def find_user(store: Store, username: str) -> dict | None:
    index = store.get(GLOBAL, "usernames", username)
    if index is None:
        return None
    user = store.get(index["scope"], "users", index["user_id"])
    if not user or user.get("username") != username:
        return None
    return user


def bootstrap_admin(store: Store) -> dict | None:
    """First install only. Reboots never overwrite existing credentials.

    No default username or password. A one-time storage reservation prevents a
    second platform owner from being provisioned after environment changes.
    """
    existing = store.get(GLOBAL, "locks", "platform-admin")
    if existing is not None:
        current = store.get(GLOBAL, "users", existing["user_id"])
        if current and current.get("role") == "platform_admin":
            return public_user(current)
        raise RuntimeError("platform administrator state is inconsistent")
    username = os.getenv("ONE_ADMIN_USERNAME", "").strip()
    password = os.getenv("ONE_ADMIN_PASSWORD", "")
    if not username and not password:
        return None
    if not username or not password:
        raise RuntimeError("configure both ONE_ADMIN_USERNAME and ONE_ADMIN_PASSWORD privately")
    username = normalize_username(username)
    user = make_user(
        name=os.getenv("ONE_ADMIN_NAME", "Platform Administrator").strip() or "Platform Administrator",
        username=username, role="platform_admin", school_id=None, password=password,
        must_change_password=True,
    )
    ident, ops = user_ops(user)
    try:
        result = store.transact([
            {"op": "create", "scope": GLOBAL, "collection": "locks",
             "id": "platform-admin", "doc": {"user_id": ident}},
            *ops,
        ])
    except Conflict:
        reservation = store.get(GLOBAL, "locks", "platform-admin")
        if reservation:
            actual = store.get(GLOBAL, "users", reservation["user_id"])
            if actual and actual.get("role") == "platform_admin":
                return public_user(actual)
        raise RuntimeError("platform administrator setup conflicts with existing identity")
    return public_user(result[2])


def check_action(request: Request) -> None:
    """Reject cookie-authenticated CSRF without accepting arbitrary origins."""
    if request.method.upper() not in MUTATIONS:
        return
    if request.headers.get("x-one-action") != "1":
        raise HTTPException(403, "Missing request action header")
    if request.headers.get("sec-fetch-site", "").lower() == "cross-site":
        raise HTTPException(403, "Cross-site request rejected")
    origin = request.headers.get("origin")
    if origin:
        # Vercel terminates HTTPS before forwarding to the Python runtime;
        # the internal ASGI scheme may still be http. Accept ONLY the public
        # HTTPS origin on the exact request Host, not a caller-controlled
        # forwarded host/scheme and not an HTTP origin or another subdomain.
        host = request.headers.get("host", "").lower()
        public_scheme = "https" if is_vercel() else request.url.scheme
        expected = f"{public_scheme}://{host}"
        if not host or origin.lower() != expected:
            raise HTTPException(403, "Request origin not allowed")


def _session_seconds() -> int:
    try:
        seconds = int(os.getenv("ONE_SESSION_SECONDS", str(12 * 3600)))
    except ValueError:
        seconds = 12 * 3600
    return max(900, min(seconds, 86400))


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _secure_cookie(request: Request) -> bool:
    return bool(is_vercel() or request.url.scheme == "https"
                or os.getenv("ONE_COOKIE_SECURE", "").lower() in {"1", "true", "yes"})


def _session_ref(request: Request) -> str | None:
    raw = request.cookies.get(SESSION_COOKIE, "")
    if not 30 <= len(raw) <= 128 or not re.fullmatch(r"[A-Za-z0-9_-]+", raw):
        return None
    return token_digest(raw)


def issue_session(request: Request, response: Response, user: dict) -> None:
    store = request.app.state.store
    previous = _session_ref(request)
    if previous:
        store.delete(GLOBAL, "sessions", previous)
    raw = secrets.token_urlsafe(32)
    seconds = _session_seconds()
    school = store.get(GLOBAL, "schools", user["school_id"]) if user.get("school_id") else None
    if school:
        request.state.one_school = school
    store.create(GLOBAL, "sessions", {
        "scope": user_scope(user), "user_id": user["id"],
        "school_epoch": school.get("session_epoch") if school else None,
        "auth_epoch": user["auth_epoch"], "expires_at": int(time.time()) + seconds,
    }, token_digest(raw))
    response.set_cookie(SESSION_COOKIE, raw, max_age=seconds, path="/",
                        httponly=True, secure=_secure_cookie(request), samesite="strict")
    response.headers["Cache-Control"] = "no-store"


def end_session(request: Request, response: Response) -> None:
    ref = _session_ref(request)
    if ref:
        request.app.state.store.delete(GLOBAL, "sessions", ref)
    response.delete_cookie(SESSION_COOKIE, path="/", httponly=True,
                           secure=_secure_cookie(request), samesite="strict")
    response.headers["Cache-Control"] = "no-store"


def _is_active_school(store: Store, user: dict) -> bool:
    if user.get("role") == "platform_admin":
        return user.get("school_id") is None
    scope = user.get("school_id")
    if not isinstance(scope, str) or not scope or scope == GLOBAL:
        return False
    school = store.get(GLOBAL, "schools", scope)
    return bool(school and school.get("active") is True and school_payment_access_allowed(school, store))


def valid_login_user(store: Store, user: dict | None) -> bool:
    return bool(user and user.get("active") is True and user.get("role") in ROLES
                and _is_active_school(store, user))


def _session_user(request: Request) -> dict:
    """Private server-side record; never return this object directly to clients."""
    check_action(request)
    ref = _session_ref(request)
    store = request.app.state.store
    denied = HTTPException(401, "Sign in to continue")
    if ref is None:
        raise denied
    session = store.get(GLOBAL, "sessions", ref)
    if not session or session.get("expires_at", 0) <= int(time.time()):
        raise denied
    user = store.get(session["scope"], "users", session["user_id"])
    if not valid_login_user(store, user) or not hmac.compare_digest(
            str(user.get("auth_epoch", "")), str(session.get("auth_epoch", "-"))):
        raise denied
    if user.get("school_id"):
        school = store.get(GLOBAL, "schools", user["school_id"])
        if (not school or school.get("session_epoch") != session.get("school_epoch")
                or not school_payment_access_allowed(school, store)):
            raise denied
        request.state.one_school = school
    return user


def current_user(request: Request) -> dict:
    """FastAPI dependency. Only safe fields, and no expired/temp-password access."""
    user = _session_user(request)
    if user.get("must_change_password"):
        raise HTTPException(403, "Change your temporary password before continuing")
    enforce_school_feature(request, user)
    return public_user(user)


def require(*roles: str):
    permitted = frozenset(roles)
    if not permitted or not permitted.issubset(ROLES):
        raise ValueError("require() needs explicit valid roles")

    def dependency(user: dict = Depends(current_user)) -> dict:
        if user.get("role") not in permitted:
            raise HTTPException(403, "You do not have permission for this operation")
        return user

    return dependency


def can_class(user: dict, class_id: str) -> bool:
    if not class_id or not user.get("school_id") or user.get("active") is False:
        return False
    if user.get("role") == "principal":
        return True
    if user.get("role") not in {"class_teacher", "subject_teacher"}:
        return False
    return class_id in user.get("class_ids", []) or any(
        assignment.get("class_id") == class_id
        for assignment in user.get("assignments", []) if isinstance(assignment, dict)
    )


def can_subject(user: dict, class_id: str, subject_id: str) -> bool:
    if not subject_id or not can_class(user, class_id):
        return False
    if user.get("role") == "principal":
        return True
    assignments = user.get("assignments", [])
    subjects = user.get("subject_ids", [])
    if assignments:
        # An explicit pair list is stricter than the Cartesian product.
        return any(a.get("class_id") == class_id and a.get("subject_id") == subject_id
                   for a in assignments if isinstance(a, dict))
    if user.get("role") == "class_teacher":
        return (not subjects) or subject_id in subjects
    return subject_id in subjects


def _safe_audit_value(value: Any, depth=0):
    if depth > 4:
        return "[omitted]"
    if isinstance(value, dict):
        result = {}
        for k, v in list(value.items())[:24]:
            key = str(k)[:80]
            if any(term in key.lower() for term in ("password", "token", "secret", "credential", "cookie", "authorization")):
                continue
            result[key] = _safe_audit_value(v, depth + 1)
        return result
    if isinstance(value, list):
        return [_safe_audit_value(v, depth + 1) for v in value[:24]]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return str(value)[:300]


def audit_doc(user: dict, action: str, entity: str, entity_id: str, details=None) -> dict:
    return {"actor_id": user["id"], "actor_role": user["role"],
            "actor_name": str(user.get("name", ""))[:150],
            "action": str(action)[:100], "entity": str(entity)[:100],
            "entity_id": str(entity_id)[:128], "details": _safe_audit_value(details or {})}


def audit(store: Store, user: dict, action: str, entity: str, entity_id: str, details=None):
    return store.create(user_scope(user), "audit", audit_doc(user, action, entity, entity_id, details))


def audit_op(user, action, entity, entity_id, details=None):
    return {"op": "create", "scope": user_scope(user), "collection": "audit",
            "id": str(uuid.uuid4()), "doc": audit_doc(user, action, entity, entity_id, details)}


def limited(store: Store, bucket: str, key: str, limit: int, window_seconds: int) -> None:
    """Database-backed bounded counter, atomic even across serverless instances."""
    window = int(time.time()) // window_seconds
    digest = hashlib.sha256(f"{bucket}:{key}:{window}".encode()).hexdigest()
    expires = (window + 1) * window_seconds
    for _ in range(8):
        row = store.get(GLOBAL, "rate_limits", digest)
        if row is None:
            try:
                store.create(GLOBAL, "rate_limits", {"count": 1, "expires_at": expires}, digest)
                return
            except Conflict:
                continue
        if row["count"] >= limit:
            raise HTTPException(429, "Too many requests. Wait and try again.",
                                headers={"Retry-After": str(max(1, expires - int(time.time())))})
        try:
            store.update(GLOBAL, "rate_limits", digest, {"count": row["count"] + 1}, row["version"])
            return
        except Conflict:
            continue
    raise HTTPException(429, "Too many requests. Wait and try again.",
                        headers={"Retry-After": "5"})


def source_ip(request: Request) -> str:
    # Do not trust attacker-supplied X-Forwarded-For values. The runtime supplies the ASGI client address; do not trust arbitrary headers.
    return request.client.host if request.client else "unknown"
