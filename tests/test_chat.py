"""Synthetic in-memory integration tests for the private class chat."""
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.core.auth import current_user
from backend.app.core.store import SQLiteStore
from backend.app.routers.chat import router, COLLECTION, MAX_MESSAGES


def account(role, ident=None, scope="school-a", **kw):
    return {"id": ident or role, "name": "Demo "+role, "username": ident or role,
            "role": role, "school_id": scope, "active": True, "class_ids": [],
            "assignments": [], "subject_ids": [], "student_id": None,
            "parent_student_ids": [], **kw}


@pytest.fixture
def setup():
    db = SQLiteStore(":memory:")
    for school in ("school-a", "school-b"):
        for c in ("a", "b"):
            db.create(school, "classes", {"name": "Grade 7 "+c.upper(), "grade": "7", "section": c}, id=c)
            db.create(school, "students", {"name": "Demo learner "+c, "class_id": c, "active": True}, id="learner-"+c)
    app = FastAPI()
    app.state.store = db
    users = {"student-a": account("student", student_id="learner-a"),
             "student-b": account("student", ident="student-b", student_id="learner-b"),
             "teacher-a": account("class_teacher", class_ids=["a"]),
             "teacher-b": account("subject_teacher", ident="teacher-b", assignments=[{"class_id":"b", "subject_id":"english"}]),
             "principal": account("principal"),
             "foreign": account("principal", ident="foreign", scope="school-b"),
             "parent": account("parent", parent_student_ids=["learner-a"]),
             "admin": account("platform_admin", scope=None)}
    # Resolve test identities per request, enabling parallel requests safely.
    from fastapi import Request
    def auth(request: Request):
        return users[request.headers.get("X-Test-User", "student-a")]
    app.dependency_overrides[current_user] = auth
    app.include_router(router)
    with TestClient(app) as c:
        yield c, db, users
    db.close()


def req(c, method, suffix, user="student-a", data=None, expected=200):
    r = c.request(method, "/api/chat"+suffix, headers={"X-Test-User": user}, json=data)
    assert r.status_code == expected, r.text
    return r.json()


def test_role_and_school_scope(setup):
    c,db,users=setup
    assert [x["id"] for x in req(c,"GET","/rooms")]==["a"]
    assert [x["id"] for x in req(c,"GET","/rooms","teacher-b")]==["b"]
    assert len(req(c,"GET","/rooms","principal"))==2
    req(c,"GET","/rooms","parent",expected=403)
    req(c,"GET","/rooms","admin",expected=403)
    req(c,"GET","/rooms/b/messages",expected=404)
    req(c,"POST","/rooms/b/messages",data={"text":"No"},expected=404)
    req(c,"GET","/rooms/a/messages","teacher-b",expected=404)
    m=req(c,"POST","/rooms/a/messages",data={"text":"Hello from class A"},expected=201)
    assert m["author_name"]=="Demo learner a" and m["is_mine"]
    assert "author_id" not in m
    assert req(c,"GET","/rooms/a/messages","foreign")["messages"]==[]
    assert not req(c,"GET","/rooms/a/messages","teacher-a")["messages"][0]["is_mine"]
    assert req(c,"GET","/rooms/a/messages","teacher-a")["messages"][0]["can_moderate"]
    # Enrollment changes are effective immediately, independently of session.
    db.update("school-a","students","learner-a",{"class_id":"b"})
    assert [x["id"] for x in req(c,"GET","/rooms")]==["b"]
    req(c,"GET","/rooms/a/messages",expected=404)
    db.update("school-a","students","learner-a",{"active":False})
    assert req(c,"GET","/rooms")==[]
    req(c,"POST","/rooms/b/messages",data={"text":"Inactive"},expected=404)


def test_moderation_and_lock_are_privately_audited(setup):
    c,db,_=setup
    message=req(c,"POST","/rooms/a/messages",data={"text":"A private school message"},expected=201)
    ident=message["id"]
    path="/rooms/a/messages/"+ident+"/hide"
    req(c,"POST",path,data={"reason":"No"},expected=403)
    req(c,"POST",path,"teacher-b",data={"reason":"No"},expected=404)
    hidden=req(c,"POST",path,"teacher-a",data={"reason":"Off topic"})
    assert hidden["hidden"] and hidden["text"] is None
    d=req(c,"GET","/rooms/a/messages")["messages"][0]
    assert d["hidden"] and d["text"] is None
    assert "reason" not in d and "author_id" not in d
    stored=db.get("school-a",COLLECTION,"a")["messages"][0]
    assert "text" not in stored
    assert "private school message" not in str(db.list("school-a","audit"))
    req(c,"PATCH","/rooms/a",data={"locked":True},expected=403)
    room=req(c,"PATCH","/rooms/a","teacher-a",{"locked":True})
    assert room["locked"]
    assert not req(c,"GET","/rooms/a/messages")["can_post"]
    req(c,"POST","/rooms/a/messages",data={"text":"Locked"},expected=409)
    req(c,"POST","/rooms/a/messages","teacher-a",data={"text":"The teacher can make announcements."},expected=201)
    req(c,"PATCH","/rooms/a","principal",{"locked":False})
    assert req(c,"GET","/rooms/a/messages")["can_post"]
    assert [a["action"] for a in db.list("school-a","audit")].count("chat.message.hide")==1
    assert {a["action"] for a in db.list("school-a","audit")} >= {"chat.room.lock","chat.room.unlock"}


def test_rate_validation_and_race(setup):
    c,db,_=setup
    for bad in ("https://example.com", "www.example.com", "student@example.com", "Call 12345 67890", "a\u200bb", "x"*601, "  "):
        req(c,"POST","/rooms/a/messages",data={"text":bad},expected=422)
    def post(i):
        return c.post("/api/chat/rooms/a/messages",headers={"X-Test-User":"student-a"},json={"text":"Concurrent "+str(i)})
    with ThreadPoolExecutor(2) as pool:
        rs=list(pool.map(post,range(2)))
    assert sorted(r.status_code for r in rs)==[201,429]
    assert len(db.get("school-a",COLLECTION,"a")["messages"])==1


def test_bounded_pagination(setup):
    c,db,_=setup
    ids=[f"{i:032x}" for i in range(90)]
    docs=[{"id":ident,"author_id":"student-a","author_name":"Test student",
           "author_role":"student","text":f"Msg {i}","hidden":False,
           "created_at":"2027-01-01T00:00:00+00:00"} for i,ident in enumerate(ids)]
    db.create("school-a",COLLECTION,{"locked":False,"messages":docs,"recent":{}},id="a")
    first=req(c,"GET","/rooms/a/messages?limit=30")
    assert [d["id"] for d in first["messages"]]==ids[-30:]
    assert first["next_cursor"]==ids[60]
    second=req(c,"GET","/rooms/a/messages?limit=30&before="+first["next_cursor"])
    assert [d["id"] for d in second["messages"]]==ids[30:60]
    third=req(c,"GET","/rooms/a/messages?limit=30&before="+second["next_cursor"])
    assert [d["id"] for d in third["messages"]]==ids[:30]
    assert third["next_cursor"] is None
    req(c,"GET","/rooms/a/messages?limit=61",expected=422)
    req(c,"GET","/rooms/a/messages?before=bogus",expected=422)
    # A write trims the old history regardless of initial state.
    old=[dict(docs[0],id=f"{i:032x}") for i in range(MAX_MESSAGES)]
    db.update("school-a",COLLECTION,"a",{"messages":old})
    req(c,"POST","/rooms/a/messages",data={"text":"Latest class message"},expected=201)
    state=db.get("school-a",COLLECTION,"a")
    assert len(state["messages"])==MAX_MESSAGES
    assert state["messages"][0]["id"]==old[1]["id"]
