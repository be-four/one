"""School communications: synthetic identity, lifecycle and privacy tests."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.core.auth import current_user
from backend.app.core.store import SQLiteStore
from backend.app.routers.communications import router


def account(role="principal", id=None, school="school-a", **kw):
    return {"id": id or role, "name": "Synthetic "+role, "username": role,
            "school_id": school, "role": role, "class_ids": [], "subject_ids": [],
            "assignments": [], "student_id": None, "parent_student_ids": [],
            "active": True, **kw}


@pytest.fixture
def setup():
    app = FastAPI()
    db = SQLiteStore(":memory:")
    app.state.store = db
    for c in ("a", "b"):
        db.create("school-a", "classes", {"name": "Grade 7 "+c.upper(), "grade": "7", "section": c, "academic_year": "2026-2027"}, id=c)
        db.create("school-a", "subjects", {"name": "English", "class_id": c}, id="eng-"+c)
        db.create("school-a", "subjects", {"name": "Maths", "class_id": c}, id="math-"+c)
        db.create("school-a", "students", {"name": "Synthetic student "+c, "admission_no": c, "class_id": c, "roll_no": "1", "active": True}, id="student-"+c)
    db.create("school-a", "students", {"name": "Synthetic second student", "admission_no": "aa", "class_id": "a", "roll_no": "2", "active": True}, id="student-aa")
    state = {"user": account()}
    app.dependency_overrides[current_user] = lambda: state["user"]
    app.include_router(router)
    with TestClient(app) as client:
        yield client, db, state
    db.close()


def post(client, path, data, expected=201):
    r = client.post("/api"+path, json=data)
    assert r.status_code == expected, r.text
    return r.json()


def get(client, path, expected=200):
    r = client.get("/api"+path)
    assert r.status_code == expected, r.text
    return r.json()


def teacher(c="a", id=None):
    return account("class_teacher", id=id, class_ids=[c])


def parent(c="a"):
    return account("parent", id="parent-"+c, parent_student_ids=["student-"+c])


def student(c="a"):
    return account("student", id="learner-"+c, student_id="student-"+c)


def times():
    start = (datetime.now(ZoneInfo("Asia/Kolkata"))+timedelta(days=1)).replace(hour=10, minute=0, second=0, microsecond=0)
    return start, start+timedelta(minutes=30)


def event(**kw):
    start,end=times()
    return {"title": "English discussion", "class_id": "a", "subject_id": "eng-a",
            "meeting_type": "online_class", "starts_at": start.isoformat(), "ends_at": end.isoformat(),
            "join_url": "https://meet.google.com/test-demo-link", **kw}


def test_notice_lifecycle_and_tenant_scope(setup):
    c,db,s=setup
    a=post(c,"/announcements",{"title":"School opens","content":"Welcome","pinned":True})
    s["user"]=parent()
    assert get(c,"/announcements")==[]
    get(c,"/announcements/"+a["id"],404)
    s["user"]=account()
    pub=post(c,"/announcements/"+a["id"]+"/publish",{"version":a["version"]},200)
    assert pub["status"]=="published"
    role=post(c,"/announcements",{"title":"Library","content":"Schedule","audience":"role","audience_role":"librarian"})
    post(c,"/announcements/"+role["id"]+"/publish",{},200)
    s["user"]=teacher()
    post(c,"/announcements",{"title":"Unauthorized","content":"X"},403)
    post(c,"/announcements",{"title":"Unauthorized","content":"X","audience":"class","class_id":"b"},403)
    notice=post(c,"/announcements",{"title":"Class notice","content":"Bring books","audience":"class","class_id":"a"})
    notice=post(c,"/announcements/"+notice["id"]+"/publish",{},200)
    s["user"]=parent()
    rows=get(c,"/announcements")
    assert [x["id"] for x in rows]==[a["id"],notice["id"]]
    assert all("created_by" not in x for x in rows)
    s["user"]=student("b")
    assert [x["id"] for x in get(c,"/announcements")]==[a["id"]]
    get(c,"/announcements/"+notice["id"],404)
    s["user"]=account("librarian")
    assert {x["id"] for x in get(c,"/announcements")}=={a["id"],role["id"]}
    s["user"]=account(school="school-b")
    assert get(c,"/announcements")==[]
    get(c,"/announcements/"+a["id"],404)
    s["user"]=account()
    post(c,"/announcements/"+notice["id"]+"/archive",{},200)
    s["user"]=parent()
    assert [x["id"] for x in get(c,"/announcements")]==[a["id"]]
    assert len(db.list("school-a","audit"))>=6


def test_online_classes_visibility_and_scope(setup):
    c,_,s=setup
    s["user"]=account("subject_teacher",class_ids=["a"],subject_ids=["eng-a"], assignments=[{"class_id":"a","subject_id":"eng-a"}])
    post(c,"/meetings",event(subject_id="math-a"),403)
    post(c,"/meetings",event(subject_id=None),422)
    post(c,"/meetings",event(class_id="b",subject_id="eng-b"),403)
    online=post(c,"/meetings",event())
    assert "join_url" in online
    for u in (parent(),student(),teacher()):
        s["user"]=u
        assert get(c,"/meetings/"+online["id"])["id"]==online["id"]
    s["user"]=parent("b")
    assert get(c,"/meetings")==[]
    get(c,"/meetings/"+online["id"],404)
    s["user"]=account(school="school-b")
    get(c,"/meetings/"+online["id"],404)
    s["user"]=account("platform_admin",school=None)
    get(c,"/meetings",403)


def test_private_parent_appointment_rsvp_and_cancel(setup):
    c,_,s=setup
    s["user"]=teacher()
    appointment=post(c,"/meetings",event(meeting_type="parent_appointment",student_id="student-a"))
    path="/meetings/"+appointment["id"]
    for u in (student(), parent("aa"), teacher(id="another-teacher")):
        s["user"]=u
        assert get(c,"/meetings")==[]
        get(c,path,404)
        post(c,path+"/rsvp",{"response":"yes"},404)
    s["user"]=parent()
    assert get(c,path)["can_rsvp"]
    post(c,path+"/rsvp",{"response":"yes"},200)
    post(c,path+"/rsvp",{"response":"yes"},200)
    post(c,path+"/rsvp",{"response":"maybe"},200)
    assert get(c,path)["my_response"]=="maybe"
    s["user"]=teacher()
    assert get(c,path)["rsvp_summary"]=={"yes":0,"maybe":1,"no":0}
    cancelled=post(c,path+"/cancel",{"reason":"Rescheduled","version":appointment["version"]},200)
    assert cancelled["status"]=="cancelled"
    assert "join_url" not in cancelled
    s["user"]=parent()
    assert "join_url" not in get(c,path)
    post(c,path+"/rsvp",{"response":"yes"},409)


def test_schedule_cas_and_link_validation(setup):
    c,_,s=setup
    for link in ("http://meet.google.com/test","https://127.0.0.1/a","https://user:pass@meet.google.com/a","https://host.local/a","javascript:alert(1)","https://google.com:8000/a"):
        post(c,"/meetings",event(join_url=link),422)
    start,end=times()
    post(c,"/meetings",event(ends_at=start.isoformat()),422)
    # Concurrent calls use the same principal: stale writes must not allow two overlapping events.
    with ThreadPoolExecutor(max_workers=2) as workers:
        responses=list(workers.map(lambda i:c.post("/api/meetings",json=event(title=str(i))),range(2)))
    assert sorted(x.status_code for x in responses)==[201,409]
    existing=get(c,"/meetings")[0]
    s["user"]=teacher(id="other")
    post(c,"/meetings",event(),409)
    s["user"]=teacher("b",id="other")
    post(c,"/meetings",event(class_id="b",subject_id="eng-b"))
    s["user"]=account()
    r=c.patch("/api/meetings/"+existing["id"],json={"title":"Revised title","version":existing["version"]})
    assert r.status_code==200,r.text
    assert c.patch("/api/meetings/"+existing["id"],json={"title":"Stale","version":existing["version"]}).status_code==409


def test_calendar_and_private_notes(setup):
    c,_,s=setup
    start=datetime.now(timezone.utc)-timedelta(seconds=15)
    end=start+timedelta(seconds=30)
    if start.astimezone(ZoneInfo("Asia/Kolkata")).date()!=end.astimezone(ZoneInfo("Asia/Kolkata")).date():
        pytest.skip("At IST day boundary")
    d=post(c,"/meetings",event(starts_at=start.isoformat(),ends_at=end.isoformat()))
    path="/meetings/"+d["id"]
    completed=post(c,path+"/complete",{"attendance_note":"Private staff note"},200)
    assert completed["attendance_note"]=="Private staff note"
    s["user"]=parent("a")
    assert "attendance_note" not in get(c,path)
    assert "join_url" not in get(c,path)
    month=start.astimezone(ZoneInfo("Asia/Kolkata")).strftime("%Y-%m")
    calendar=get(c,"/calendar?month="+month)
    assert calendar["timezone"]=="Asia/Kolkata"
    assert calendar["meetings"][0]["id"]==d["id"]
    assert "attendance_note" not in calendar["meetings"][0]
    s["user"]=parent("b")
    assert get(c,"/calendar?month="+month)["meetings"]==[]
    get(c,"/calendar?month=2026-13",422)
