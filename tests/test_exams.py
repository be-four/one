"""Exam lifecycle, score bounds and tenant/learner access with synthetic fixtures."""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.core.auth import current_user
from backend.app.core.store import SQLiteStore
from backend.app.routers.exams import router


def account(role="principal", school="school-a", **extra):
    return {"id": "test-" + role, "name": "Demo user", "username": role,
            "school_id": school, "role": role, "class_ids": [], "subject_ids": [],
            "assignments": [], "student_id": None, "parent_student_ids": [],
            "active": True, **extra}


@pytest.fixture
def setup():
    app = FastAPI()
    store = SQLiteStore(":memory:")
    app.state.store = store
    who = {"user": account()}
    app.dependency_overrides[current_user] = lambda: who["user"]
    app.include_router(router)
    for school in ["school-a", "school-b"]:
        for cls in ["a", "b"]:
            store.create(school, "classes", {"name": "Grade 7 " + cls, "grade": "7",
                         "section": cls.upper(), "academic_year": "2026-2027"}, id=cls)
            store.create(school, "subjects", {"name": "English", "code": "ENG", "class_id": cls}, id="eng-"+cls)
        for student, cls in [("one","a"), ("two","a"), ("three","b")]:
            store.create(school, "students", {"name": f"Learner {student}", "admission_no": student,
                         "class_id": cls, "roll_no": student, "active": True}, id=student)
    with TestClient(app) as client:
        yield client, store, who
    store.close()


def request(client, method, path, body=None, status=200):
    r=client.request(method,path,json=body)
    assert r.status_code == status, r.text
    return r.json() if r.content else None


def online():
    t=datetime.now(timezone.utc)
    return {"title":"English test", "class_id":"a", "subject_id":"eng-a", "mode":"online",
            "max_marks":10, "start_at":(t-timedelta(minutes=5)).isoformat(),
            "end_at":(t+timedelta(hours=1)).isoformat(),
            "questions":[{"kind":"mcq","text":"Choice?","points":4,"options":["A","B"],"correct_index":1},
                         {"kind":"written","text":"Explain.","points":6}]}


def test_online_lifecycle_and_private_results(setup):
    c, store, who=setup
    payload=online()
    request(c,"POST","/api/exams",{**payload,"max_marks":11},422)
    who["user"]=account("subject_teacher", assignments=[{"class_id":"b","subject_id":"eng-b"}])
    request(c,"POST","/api/exams",payload,403)
    who["user"]=account("principal")
    exam=request(c,"POST","/api/exams",payload,201)
    base="/api/exams/"+exam["id"]
    request(c,"POST",base+"/schedule")
    who["user"]=account("student",student_id="three")
    assert request(c,"GET","/api/exams")==[]
    request(c,"POST",base+"/attempt",status=403)
    who["user"]=account("student",student_id="one")
    detail=request(c,"GET",base)
    assert "correct_index" not in str(detail)
    a=request(c,"POST",base+"/attempt",status=201)
    assert "correct_index" not in str(a)
    assert request(c,"POST",base+"/attempt",status=201)["id"]==a["id"]
    m,w=[q["id"] for q in a["questions"]]
    answers={m:"1",w:"Example response"}
    d=request(c,"PATCH",base+"/attempt",{"answers":answers,"expected_version":a["version"]})
    request(c,"PATCH",base+"/attempt",{"answers":answers,"expected_version":a["version"]},409)
    submitted=request(c,"POST",base+"/attempt/submit",{"answers":answers,"expected_version":d["version"]})
    assert submitted["status"]=="submitted" and "question_scores" not in submitted
    assert request(c,"POST",base+"/attempt/submit",{"answers":{},"expected_version":d["version"]})["answers"]==answers
    request(c,"PATCH",base+"/attempt",{"answers":{}},409)
    assert request(c,"GET","/api/results")==[]
    who["user"]=account("parent",parent_student_ids=["one"])
    request(c,"POST",base+"/attempt",status=403)
    assert request(c,"GET","/api/results")==[]
    who["user"]=account("subject_teacher",assignments=[{"class_id":"a","subject_id":"eng-a"}])
    request(c,"POST",base+"/close")
    assert request(c,"GET",base+"/preview")["unresolved"]==1
    request(c,"PATCH",base+"/marks/one",{"scores":{m:2}},422)
    request(c,"PATCH",base+"/marks/one",{"scores":{w:8}},422)
    assert request(c,"PATCH",base+"/marks/one",{"scores":{w:5}})["obtained"]==9
    request(c,"POST",base+"/publish",status=403)
    who["user"]=account()
    assert request(c,"POST",base+"/publish")["count"]==2
    assert request(c,"POST",base+"/publish")["count"]==2
    request(c,"PATCH",base+"/marks/one",{"scores":{w:6}},409)
    who["user"]=account("student",student_id="one")
    results=request(c,"GET","/api/results")
    assert len(results)==1 and results[0]["obtained"]==9
    request(c,"GET","/api/results/two",status=403)
    who["user"]=account("parent",parent_student_ids=["one"])
    assert len(request(c,"GET","/api/results"))==1
    who["user"]=account("parent",parent_student_ids=["three"])
    assert request(c,"GET","/api/results")==[]
    who["user"]=account(school="school-b")
    assert request(c,"GET","/api/results")==[]
    assert len(store.list("school-a","audit"))>=6


def test_offline_absence_bounds_and_grade_snapshot(setup):
    c, store, who=setup
    request(c,"PUT","/api/grading",{"bands":[{"label":"Excellent","minimum":80},{"label":"Developing","minimum":0}]})
    ex=request(c,"POST","/api/exams",{"title":"Paper test","mode":"offline","class_id":"a",
                                      "subject_id":"eng-a","max_marks":50},201)
    base="/api/exams/"+ex["id"]
    request(c,"POST",base+"/schedule")
    request(c,"POST",base+"/close")
    request(c,"POST",base+"/publish",status=409)
    request(c,"POST",base+"/marks",{"student_id":"one","obtained":51},422)
    request(c,"POST",base+"/marks",{"student_id":"one","obtained":49,"absent":True},422)
    request(c,"POST",base+"/marks",{"student_id":"three","obtained":45},404)
    request(c,"POST",base+"/marks",{"student_id":"one","obtained":45})
    request(c,"POST",base+"/marks",{"student_id":"two","absent":True})
    request(c,"PUT","/api/grading",{"bands":[{"label":"New scale","minimum":0}]})
    request(c,"POST",base+"/publish")
    r=request(c,"GET","/api/results/one")[0]
    assert r["grade"]=="Excellent" and r["obtained"]==45
    r=request(c,"GET","/api/results/two")[0]
    assert r["obtained"] is None and r["status"]=="absent"
    who["user"]=account("subject_teacher",assignments=[{"class_id":"b","subject_id":"eng-b"}])
    assert request(c,"GET","/api/results")==[]


def test_future_window_no_answer_keys(setup):
    c, store, who=setup
    p=online()
    t=datetime.now(timezone.utc)
    p["start_at"]=(t+timedelta(hours=1)).isoformat()
    p["end_at"]=(t+timedelta(hours=2)).isoformat()
    ex=request(c,"POST","/api/exams",p,201)
    base="/api/exams/"+ex["id"]
    request(c,"POST",base+"/schedule")
    who["user"]=account("student",student_id="one")
    detail=request(c,"GET",base)
    assert not detail.get("questions") and "correct_index" not in str(detail)
    request(c,"POST",base+"/attempt",status=409)


@pytest.mark.parametrize("change", [{"class_id": "b"}, {"active": False}])
def test_frozen_roster_does_not_grant_live_paper_after_transfer(setup, change):
    c, store, who = setup
    ex = request(c, "POST", "/api/exams", online(), 201)
    base = "/api/exams/" + ex["id"]
    request(c, "POST", base + "/schedule")
    who["user"] = account("student", student_id="one")
    assert request(c, "GET", base)["questions"]
    assert "questions" not in request(c, "GET", "/api/exams")[0]
    attempt = request(c, "POST", base + "/attempt", status=201)
    store.update("school-a", "students", "one", change)
    assert request(c, "GET", "/api/exams") == []
    request(c, "GET", base, status=403)
    request(c, "GET", base + "/attempt", status=403)
    request(c, "POST", base + "/attempt", status=403)
    request(c, "PATCH", base + "/attempt", {"answers":{}, "expected_version":attempt["version"]}, 403)
    who["user"] = account()
    request(c, "POST", base + "/close")
    request(c, "POST", base + "/publish")
    who["user"] = account("student", student_id="one")
    assert request(c, "GET", base)["status"] == "published"
    assert request(c, "GET", "/api/results")[0]["status"] == "absent"


def test_invalid_duplicate_submissions_do_not_contend_for_exam_lease(setup):
    c, store, who = setup
    ex = request(c, "POST", "/api/exams", online(), 201)
    base = "/api/exams/" + ex["id"]
    request(c, "POST", base + "/schedule")
    who["user"] = account("student", student_id="one")

    def version():
        return store.get("school-a", "exams", ex["id"])["version"]

    rev = version()
    request(c, "POST", base + "/attempt/submit", {"answers":{}}, 404)
    assert version() == rev
    a = request(c, "POST", base + "/attempt", status=201)
    q = a["questions"][0]["id"]
    request(c, "POST", base + "/attempt/submit", {"answers":{"invalid":"0"}}, 422)
    assert version() == rev
    request(c, "POST", base + "/attempt/submit", {"answers":{q:"0"}, "expected_version":a["version"]+1}, 409)
    assert version() == rev
    request(c, "POST", base + "/attempt/submit", {"answers":{q:"9"}}, 422)
    assert version() == rev
    request(c, "POST", base + "/attempt/submit", {"answers":{q:"0"}, "expected_version":a["version"]})
    # Simulate another learner holding the lease. Idempotent reads still succeed.
    store.update("school-a", "exams", ex["id"], {"_lock":{"token":"test",
        "until":(datetime.now(timezone.utc)+timedelta(seconds=20)).isoformat()}})
    rev = version()
    assert request(c, "POST", base + "/attempt/submit", {"answers":{}})["status"] == "submitted"
    assert version() == rev
    who["user"] = account("student", student_id="two")
    a2 = request(c, "POST", base + "/attempt", status=201)
    r = c.post(base + "/attempt/submit", json={"answers":{q:"0"}, "expected_version":a2["version"]})
    assert r.status_code == 409 and "Another examination operation" in r.json()["detail"]
    assert version() == rev
    store.update("school-a", "exams", ex["id"], {"_lock":None})
    assert request(c, "POST", base + "/attempt/submit", {"answers":{q:"0"}, "expected_version":a2["version"]})["status"]=="submitted"
