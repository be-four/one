"""Synthetic fixtures exercise real SQLite store and academic API authorization."""
from datetime import date, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.core.auth import current_user
from backend.app.core.store import SQLiteStore
from backend.app.routers.academics import router


def account(role="principal", school="school-a", **kwargs):
    return {"id": "staff-"+role, "name": "Demo teacher", "username": role,
            "school_id": school, "role": role, "class_ids": [], "subject_ids": [],
            "assignments": [], "student_id": None, "parent_student_ids": [],
            "active": True, **kwargs}


@pytest.fixture
def setup():
    app = FastAPI()
    db = SQLiteStore(":memory:")
    app.state.store = db
    users = {"active": account()}
    app.dependency_overrides[current_user] = lambda: users["active"]
    app.include_router(router)
    with TestClient(app) as client:
        yield client, db, users
    db.close()


def create(client, path, body):
    response = client.post(path, json=body)
    assert response.status_code == 201, response.text
    return response.json()


def seed(client):
    a = create(client, "/api/classes", {"name":"Grade 7 A","grade":"7","section":"A","academic_year":"2026-2027"})
    b = create(client, "/api/classes", {"name":"Grade 7 B","grade":"7","section":"B","academic_year":"2026-2027"})
    eng = create(client,"/api/subjects",{"class_id":a["id"],"name":"English","code":"ENG"})
    math = create(client,"/api/subjects",{"class_id":a["id"],"name":"Mathematics","code":"MAT"})
    stu1 = create(client,"/api/students",{"name":"Test Learner","admission_no":"A-001","class_id":a["id"],"roll_no":"1","guardian_name":"Guardian","consent":"recorded"})
    stu2 = create(client,"/api/students",{"name":"Other Learner","admission_no":"A-002","class_id":b["id"],"roll_no":"1"})
    return a,b,eng,math,stu1,stu2


def test_class_and_student_uniqueness_and_version(setup):
    client, db, users = setup
    a,b,eng,math,s1,s2 = seed(client)
    dup = client.post("/api/students",json={"name":"Duplicate","admission_no":"a-001","class_id":b["id"],"roll_no":"3"})
    assert dup.status_code == 409
    r = client.patch("/api/students/"+s1["id"],json={"name":"Updated learner","version":s1["version"]})
    assert r.status_code == 200 and r.json()["version"] > s1["version"]
    assert client.patch("/api/students/"+s1["id"],json={"name":"Overwritten","version":s1["version"]}).status_code == 409
    assert client.post("/api/classes",json={"name":"Invalid","grade":"7","section":"C","academic_year":"2026-2029"}).status_code == 422
    assert client.post("/api/subjects",json={"class_id":a["id"],"name":"Repeat","code":"eng"}).status_code==409
    assert len(db.list("school-a","audit")) >= 7


def test_role_scopes_and_cross_school(setup):
    client, db, users = setup
    a,b,eng,math,s1,s2 = seed(client)
    users["active"] = account("class_teacher",class_ids=[a["id"]])
    assert [s["id"] for s in client.get("/api/students").json()] == [s1["id"]]
    assert client.get("/api/students?class_id="+b["id"]).status_code == 403
    assert client.get("/api/students/"+s2["id"]).status_code == 404
    assert client.post("/api/classes",json={"name":"Forbidden","grade":"8","section":"A","academic_year":"2026-2027"}).status_code == 403
    assert client.patch("/api/students/"+s1["id"],json={"class_id":b["id"]}).status_code == 403
    users["active"] = account("subject_teacher",class_ids=[a["id"]],subject_ids=[eng["id"]],assignments=[{"class_id":a["id"],"subject_id":eng["id"]}])
    data=client.get("/api/students").json()
    assert len(data)==1 and "guardian_name" not in data[0] and "consent" not in data[0]
    assert [s["id"] for s in client.get("/api/subjects").json()] == [eng["id"]]
    users["active"] = account("librarian")
    assert len(client.get("/api/students").json())==2
    assert all("guardian_name" not in x for x in client.get("/api/students").json())
    assert client.get("/api/students/export.csv").status_code==403
    users["active"] = account("parent",parent_student_ids=[s2["id"]])
    assert [s["id"] for s in client.get("/api/students").json()] == [s2["id"]]
    assert [c["id"] for c in client.get("/api/classes").json()] == [b["id"]]
    users["active"] = account("principal",school="school-b")
    assert client.get("/api/students").json()==[]
    assert client.get("/api/students/"+s1["id"]).status_code==404


def test_attendance_atomic_roster_and_parent_visibility(setup):
    client,db,users=setup
    a,b,eng,math,s1,s2=seed(client)
    date_string=date.today().isoformat()
    wrong={"class_id":a["id"],"date":date_string,"records":[{"student_id":s2["id"],"status":"absent"}]}
    assert client.put("/api/attendance",json=wrong).status_code==422
    body={"class_id":a["id"],"date":date_string,"records":[{"student_id":s1["id"],"status":"present"}]}
    r=client.put("/api/attendance",json=body)
    assert r.status_code==200,r.text
    sheet=r.json()
    assert sheet["records"][0]["status"]=="present"
    assert client.put("/api/attendance",json=body).status_code==409
    body["version"]=sheet["version"]; body["records"][0]["status"]="late"
    assert client.put("/api/attendance",json=body).status_code==200
    assert client.put("/api/attendance",json=body).status_code==409
    users["active"]=account("parent",parent_student_ids=[s1["id"]])
    r=client.get(f"/api/attendance?class_id={a['id']}&date={date_string}")
    assert r.status_code==200 and r.json()["records"]==[{"student_id":s1["id"],"status":"late"}]
    assert client.put("/api/attendance",json=body).status_code==403
    assert client.get(f"/api/attendance?class_id={b['id']}&date={date_string}").status_code==403


def test_timetable_assignment_and_export(setup):
    client,db,users=setup
    a,b,eng,math,s1,s2=seed(client)
    slot={"class_id":a["id"],"subject_id":eng["id"],"day":"Monday","start_time":"09:00","end_time":"09:45","room":"7A"}
    r=create(client,"/api/timetable",slot)
    assert client.post("/api/timetable",json={**slot,"start_time":"09:30","end_time":"10:00"}).status_code==409
    assert client.post("/api/timetable",json={**slot,"start_time":"10:30","end_time":"10:00"}).status_code==422
    # Quoted and formula-like names remain safe in spreadsheets.
    client.patch("/api/students/"+s1["id"],json={"name":"=1+1"})
    csv=client.get("/api/students/export.csv")
    assert csv.status_code==200 and "'=1+1" in csv.text
    users["active"]=account("subject_teacher",class_ids=[a["id"]],subject_ids=[eng["id"]],assignments=[{"class_id":a["id"],"subject_id":eng["id"]}])
    assignment={"class_id":a["id"],"subject_id":eng["id"],"title":"Read chapter","description":"Write five sentences","due_date":(date.today()+timedelta(days=1)).isoformat()}
    rec=create(client,"/api/assignments",assignment)
    assert client.post("/api/assignments",json={**assignment,"subject_id":math["id"]}).status_code==403
    users["active"]=account("student",student_id=s1["id"])
    assert len(client.get("/api/assignments").json())==1
    assert client.delete("/api/assignments/"+rec["id"]).status_code==403
    users["active"]=account("parent",parent_student_ids=[s2["id"]])
    assert client.get("/api/assignments").json()==[]
    assert client.get("/api/timetable").json()==[]


def test_concurrent_timetable_overlap_is_rejected(setup):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    client,db,users=setup
    a,b,eng,math,s1,s2=seed(client)
    gate=Barrier(2)
    def attempt(start,end):
        gate.wait(timeout=5)
        return client.post("/api/timetable",json={
            "class_id":a["id"],"subject_id":eng["id"],"day":"Tuesday",
            "start_time":start,"end_time":end,"room":"7A"
        }).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        left=pool.submit(attempt,"09:00","09:45")
        right=pool.submit(attempt,"09:30","10:15")
        assert sorted([left.result(timeout=10),right.result(timeout=10)])==[201,409]
    assert len(client.get("/api/timetable").json())==1
