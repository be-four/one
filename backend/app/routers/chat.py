"""School-private, class-only text chat with atomic bounded room state.

No public rooms, private messages, attachments, link previews or external calls.
The last 200 messages (or 300 KiB, whichever is smaller) are retained per room.
All mutations compare-and-swap one school/class document to serialize posting,
moderation and room locks. Hidden text is erased rather than returned.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import json
import re
import time
import unicodedata
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..core.auth import audit_op, can_class, current_user
from ..core.store import Conflict, NotFound

router = APIRouter(prefix="/api/chat", tags=["class-chat"])
MODERATORS = {"principal", "class_teacher", "subject_teacher"}
CHAT_ROLES = MODERATORS | {"student"}
COLLECTION = "class_chat"
MAX_MESSAGES = 200
MAX_BYTES = 300 * 1024
WINDOW = 60
MAX_POSTS = 8
MIN_INTERVAL = 2
CURSOR_PATTERN = r"^[a-f0-9]{32}$"
# Plain-text class discussion only. No link or direct-contact sharing.
LINK_PATTERN = re.compile(
    r"(?:\b(?:https?|ftp|file|javascript|data|mailto|tel)\s*[:：]|"
    r"\bwww\s*[.。]|\b(?:[\w-]+[.。])+(?:[a-z]{2,63}|xn--[\w-]+)\b|"
    r"\b[\w.+-]+\s*@\s*[\w-]+|(?:\d[\s().+\-]*){8,})",
    re.IGNORECASE,
)


def clean_text(value: str, max_chars: int, *, allow_links: bool = False) -> str:
    text = unicodedata.normalize("NFKC", value).strip()
    if not 1 <= len(text) <= max_chars:
        raise ValueError(f"Enter between 1 and {max_chars} characters")
    if any(unicodedata.category(c) in {"Cc", "Cf"} and c not in "\n\t\r" for c in text):
        raise ValueError("Unsupported control characters")
    if not allow_links and LINK_PATTERN.search(text):
        raise ValueError("Class chat is for discussion, not sharing links or contact information")
    return text


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ChatPost(Strict):
    text: str = Field(min_length=1, max_length=600)

    @field_validator("text")
    @classmethod
    def valid_text(cls, v):
        return clean_text(v, 600)


class HidePost(Strict):
    reason: str = Field(min_length=1, max_length=160)

    @field_validator("reason")
    @classmethod
    def valid_reason(cls, v):
        return clean_text(v, 160)


class LockRoom(Strict):
    locked: bool


def context(request, user):
    scope = user.get("school_id")
    if not scope or user.get("role") not in CHAT_ROLES or user.get("active") is False:
        raise HTTPException(403, "Class chat is available to enrolled students and assigned teaching staff")
    return request.app.state.store, scope


def active_student(store, scope, user):
    student_id = user.get("student_id")
    if not student_id:
        return None
    student = store.get(scope, "students", student_id)
    if student and student.get("active", True):
        return student
    return None


def access(store, scope, user, class_id):
    cls = store.get(scope, "classes", class_id)
    if not cls:
        raise HTTPException(404, "Class chat room not found")
    if user["role"] == "student":
        student = active_student(store, scope, user)
        if not student or student.get("class_id") != class_id:
            raise HTTPException(404, "Class chat room not found")
    elif not can_class(user, class_id):
        raise HTTPException(404, "Class chat room not found")
    return cls


def state(store, scope, class_id):
    existing = store.get(scope, COLLECTION, class_id)
    return existing or {"locked": False, "messages": [], "recent": {}, "version": 0}


def moderator(user):
    return user["role"] in MODERATORS


def room_view(cls, room, user):
    return {"id": cls["id"], "class_id": cls["id"], "name": cls.get("name", "Class chat"),
            "locked": bool(room.get("locked")), "can_moderate": moderator(user),
            "can_post": moderator(user) or not room.get("locked")}


def message_view(doc, user):
    hidden = bool(doc.get("hidden"))
    return {"id": doc["id"], "author_name": doc["author_name"], "author_role": doc["author_role"],
            "text": None if hidden else doc["text"], "created_at": doc["created_at"],
            "hidden": hidden, "can_moderate": moderator(user) and not hidden,
            "is_mine": doc["author_id"] == user["id"]}


def page_messages(messages, before, limit):
    if before:
        # If a previously issued cursor has fallen outside the bounded
        # retained history, return no older records rather than restart.
        i = next((i for i, d in enumerate(messages) if d["id"] == before), 0)
        messages = messages[:i]
    rows = messages[-limit:]
    return rows, rows[0]["id"] if len(messages) > limit else None


def write_state(store, scope, class_id, current, changes, audit_record=None):
    op = {"scope": scope, "collection": COLLECTION, "id": class_id}
    if current["version"]:
        op.update(op="update", changes=changes, expected_version=current["version"])
    else:
        op.update(op="create", doc={"locked": False, "messages": [], "recent": {}, **changes})
    if audit_record:
        store.transact([op, audit_record])
    elif current["version"]:
        store.update(scope, COLLECTION, class_id, changes, current["version"])
    else:
        store.create(scope, COLLECTION, op["doc"], id=class_id)


def compact(messages, recent):
    messages = messages[-MAX_MESSAGES:]
    while messages and len(json.dumps(
        {"messages": messages, "recent": recent}, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")) > MAX_BYTES:
        messages = messages[1:]
    if not messages:
        raise HTTPException(429, "Class chat is busy. Please wait a moment and retry.")
    return messages


@router.get("/rooms")
def rooms(request: Request, user=Depends(current_user)):
    store, scope = context(request, user)
    if user["role"] == "student":
        student = active_student(store, scope, user)
        if not student:
            return []
        cls = store.get(scope, "classes", student.get("class_id", ""))
        classes = [cls] if cls else []
    else:
        classes = [c for c in store.list(scope, "classes") if can_class(user, c["id"])]
    classes.sort(key=lambda c: (str(c.get("grade", "")), str(c.get("section", "")), c.get("name", "")))
    return [room_view(c, state(store, scope, c["id"]), user) for c in classes]


@router.get("/rooms/{class_id}/messages")
def messages(class_id: str, request: Request,
             limit: int = Query(30, ge=1, le=60),
             before: str | None = Query(None, pattern=CURSOR_PATTERN),
             user=Depends(current_user)):
    store, scope = context(request, user)
    access(store, scope, user, class_id)
    room = state(store, scope, class_id)
    rows, cursor = page_messages(room.get("messages", []), before, limit)
    return {"messages": [message_view(m, user) for m in rows], "next_cursor": cursor,
            "locked": bool(room.get("locked")), "can_post": moderator(user) or not room.get("locked"),
            "can_moderate": moderator(user)}


@router.post("/rooms/{class_id}/messages", status_code=201)
def send_message(class_id: str, body: ChatPost, request: Request, user=Depends(current_user)):
    store, scope = context(request, user)
    access(store, scope, user, class_id)
    student = active_student(store, scope, user) if user["role"] == "student" else None
    doc = {"id": uuid4().hex, "author_id": user["id"],
           "author_name": str((student or user).get("name", "School member"))[:120],
           "author_role": user["role"], "text": body.text, "hidden": False,
           "created_at": datetime.now(timezone.utc).isoformat()}
    for _ in range(12):
        access(store, scope, user, class_id)
        room = state(store, scope, class_id)
        if room.get("locked") and not moderator(user):
            raise HTTPException(409, "This room is locked by a teacher; students cannot post until it is reopened")
        stamp = time.time()
        recent = {
            name: [t for t in timestamps if t > stamp - WINDOW]
            for name, timestamps in room.get("recent", {}).items()
        }
        recent = {name: timestamps for name, timestamps in recent.items() if timestamps}
        own = recent.get(user["id"], [])
        if len(own) >= MAX_POSTS or own and stamp - own[-1] < MIN_INTERVAL:
            retry = max(1, int(WINDOW - (stamp-own[0])) + 1) if len(own) >= MAX_POSTS else MIN_INTERVAL
            raise HTTPException(429, "Please slow down before sending another message", headers={"Retry-After": str(retry)})
        recent[user["id"]] = own + [stamp]
        new_messages = compact(deepcopy(room.get("messages", [])) + [doc], recent)
        try:
            write_state(store, scope, class_id, room, {"messages": new_messages, "recent": recent})
            return message_view(doc, user)
        except (Conflict, NotFound):
            continue
    raise HTTPException(409, "The class chat changed concurrently. Please retry.")


@router.post("/rooms/{class_id}/messages/{message_id}/hide")
def hide_message(class_id: str, message_id: str, body: HidePost, request: Request, user=Depends(current_user)):
    store, scope = context(request, user)
    access(store, scope, user, class_id)
    if not moderator(user):
        raise HTTPException(403, "Only class moderators may hide messages")
    for _ in range(12):
        access(store, scope, user, class_id)
        room = state(store, scope, class_id)
        rows = deepcopy(room.get("messages", []))
        item = next((m for m in rows if m["id"] == message_id), None)
        if not item:
            raise HTTPException(404, "Message not found")
        if item.get("hidden"):
            return message_view(item, user)
        item["hidden"] = True
        item.pop("text", None)
        # The author and timestamp remain in the thread for context; hidden
        # content is never persisted in the moderation audit.
        try:
            write_state(store, scope, class_id, room, {"messages": rows},
                        audit_op(user, "chat.message.hide", "class_chat_message", message_id,
                                 {"class_id": class_id, "reason": body.reason}))
            return message_view(item, user)
        except (Conflict, NotFound):
            continue
    raise HTTPException(409, "The class chat changed concurrently. Please retry.")


@router.patch("/rooms/{class_id}")
def lock_room(class_id: str, body: LockRoom, request: Request, user=Depends(current_user)):
    store, scope = context(request, user)
    cls = access(store, scope, user, class_id)
    if not moderator(user):
        raise HTTPException(403, "Only class moderators may change room posting settings")
    for _ in range(12):
        cls = access(store, scope, user, class_id)
        room = state(store, scope, class_id)
        if bool(room.get("locked")) == body.locked:
            return room_view(cls, room, user)
        try:
            write_state(store, scope, class_id, room, {"locked": body.locked},
                        audit_op(user, "chat.room.lock" if body.locked else "chat.room.unlock",
                                 "class_chat", class_id))
            return room_view(cls, {"locked": body.locked}, user)
        except (Conflict, NotFound):
            continue
    raise HTTPException(409, "The class chat changed concurrently. Please retry.")
