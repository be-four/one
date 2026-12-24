"""Exercise operations against the real transactional SQLite store, using fictional students."""
from datetime import timedelta
from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from backend.app.core.auth import current_user
from backend.app.core.store import SQLiteStore, Conflict
from backend.app.routers.operations import router, _today


def account(role="principal", school="school-a", **kwargs):
    return {"id": "staff-"+role, "name": "Test user", "username": role, "role": role,
            "school_id": school, "student_id": None, "parent_student_ids": [],
            "active": True, **kwargs}


@pytest.fixture
def setup():
    app, db = FastAPI(), SQLiteStore(":memory:")
    app.state.store = db
    users = {"active": account()}
    app.dependency_overrides[current_user] = lambda: users["active"]
    app.include_router(router)
    for school in ("school-a", "school-b"):
        for cls in ("a", "b"):
            db.create(school, "classes", {"name": f"Grade 7 {cls}", "academic_year": "2026-27"}, id=cls)
        for ident, cls, active in [("s1","a",True),("s2","a",True),("s3","b",True),("s4","a",False)]:
            db.create(school, "students", {"name": f"Demo {ident}", "admission_no": ident,
                "class_id": cls, "roll_no": ident, "active": active, "guardian_phone": "private"}, id=ident)
    with TestClient(app) as client:
        yield client, db, users
    db.close()


def post(client, path, body, status=201):
    result = client.post(path, json=body)
    assert result.status_code == status, result.text
    return result.json()


def make_dues(client):
    plan = post(client, "/api/fees/plans", {"title": "Term fee", "class_id": "a",
        "amount_paise": 12345, "due_date": _today().isoformat()})
    path = f"/api/fees/plans/{plan['id']}/assign"
    assert post(client, path, {}, 200) == {"created": 2, "existing": 0, "total": 2}
    assert post(client, path, {}, 200) == {"created": 0, "existing": 2, "total": 2}
    assert client.post(path, json={"student_ids":["s3"]}).status_code == 400
    return {d["student_id"]: d for d in client.get("/api/fees/dues").json()}


def payment(amount=2345, ident="request-01"):
    return {"amount_paise": amount, "method":"cash", "paid_on":_today().isoformat(),
            "request_id":ident, "reference":"CASH-1"}


def test_fees_amounts_void_and_roles(setup):
    c, db, users = setup
    users["active"] = account("fees_officer")
    dues = make_dues(c)
    assert set(dues) == {"s1", "s2"}
    assert "guardian_phone" not in dues["s1"]["student"]
    did = dues["s1"]["id"]
    path = f"/api/fees/dues/{did}/payments"
    p = post(c,path,payment())
    assert p["due"]["outstanding_paise"] == 10000
    assert post(c,path,payment())["payment"]["id"] == p["payment"]["id"]
    assert c.post(path,json=payment(2346)).status_code == 409
    assert c.post(path,json=payment(10001,"request-02")).status_code == 400
    assert c.post(path,json=payment(1.2,"request-02")).status_code == 422
    receipt=f"/api/fees/receipts/{did}/{p['payment']['id']}"
    assert c.get(receipt).status_code == 200
    assert "23.45" in c.get(receipt).text
    native=c.get(receipt+"?format=json")
    assert native.status_code==200 and native.json()["amount_paise"]==2345
    void=f"{path}/{p['payment']['id']}/void"
    assert c.post(void,json={"reason":"wrong amount"}).status_code==403
    users["active"] = account("principal")
    v=post(c,void,{"reason":"wrong amount"},200)
    assert v["due"]["outstanding_paise"] == 12345
    assert v["payment"]["receipt_number"] == p["payment"]["receipt_number"]
    assert v["payment"]["status"] == "void"
    assert len(db.get("school-a","fee_dues",did)["payments"]) == 1
    assert "VOID" in c.get(receipt).text
    assert c.get(receipt+"?format=json").json()["status"]=="void"
    assert c.get("/api/fees/report").json()["totals"]["void_count"] == 1
    assert c.get("/api/fees/report").json()["totals"]["assigned_paise"] == 24690
    assert len(db.list("school-a","audit")) == 5
    users["active"] = account("parent",parent_student_ids=["s2"])
    assert [d["student_id"] for d in c.get("/api/fees/dues").json()] == ["s2"]
    assert c.get(receipt).status_code == 404
    users["active"] = account("student",student_id="s1")
    assert c.get(receipt).status_code == 200
    family = c.get("/api/fees/dues").json()[0]
    assert "recorded_by" not in family["payments"][0]
    assert "assigned_by" not in family
    assert c.post(path,json=payment()).status_code == 403
    users["active"] = account("librarian")
    assert c.get("/api/fees/dues").status_code == 403
    users["active"] = account("principal","school-b")
    assert c.get(receipt).status_code == 404
    assert c.get("/api/fees/dues").json() == []


def test_library_copy_circulation_and_scope(setup):
    c, db, users = setup
    users["active"] = account("librarian")
    b=post(c,"/api/library/books",{"accession_no":"ACC-1","title":"Math book","author":"Test author"})
    ident=b["id"]; path=f"/api/library/books/{ident}"
    assert c.post("/api/library/books",json={"accession_no":"acc-1","title":"Duplicate"}).status_code==409
    data={"student_id":"s1","due_date":(_today()+timedelta(days=1)).isoformat(),"request_id":"issue-0001"}
    issue=post(c,path+"/issue",data)
    lid=issue["loan"]["id"]
    assert post(c,path+"/issue",data)["loan"]["id"]==lid
    assert c.post(path+"/issue",json={**data,"request_id":"issue-0002","student_id":"s2"}).status_code==409
    assert c.patch(path,json={"active":False}).status_code ==409
    assert not issue["book"]["available"]
    assert c.get("/api/library/report").json()["totals"]["issued"]==1
    users["active"]=account("student",student_id="s1")
    own=c.get("/api/library/loans").json()
    assert len(own)==1 and "request_id" not in own[0] and "issued_by" not in own[0]
    assert "current_loan" not in c.get("/api/library/catalog").json()[0]
    assert c.post(path+"/return",json={"loan_id":lid}).status_code==403
    users["active"]=account("parent",parent_student_ids=["s2"])
    assert c.get("/api/library/loans").json()==[]
    assert c.get("/api/library/loans?student_id=s1").status_code==404
    users["active"]=account("fees_officer")
    assert c.get("/api/library/catalog").status_code==403
    users["active"]=account("librarian")
    # Simulate the passage of time without modifying production clocks.
    row=db.get("school-a","library_books",ident)
    history=row["loans"]
    history[0]["due_date"]=(_today()-timedelta(days=1)).isoformat()
    db.update("school-a","library_books",ident,{"loans":history},expected_version=row["version"])
    assert c.get("/api/library/report").json()["totals"]["overdue"]==1
    assert len(c.get("/api/library/loans?status=overdue").json())==1
    ret=post(c,path+"/return",{"loan_id":lid},200)
    assert ret["book"]["available"]
    assert post(c,path+"/return",{"loan_id":lid},200)["loan"]["returned_at"]==ret["loan"]["returned_at"]
    assert c.patch(path,json={"active":False}).status_code==200
    assert len(db.list("school-a","audit"))==4
    users["active"]=account("student",student_id="s1")
    assert c.get("/api/library/catalog").json()==[]
    assert c.get("/api/library/loans").json()[0]["status"]=="returned"
    users["active"]=account("librarian",school="school-b")
    assert c.get("/api/library/catalog").json()==[]
    assert c.post(path+"/return",json={"loan_id":lid}).status_code==404


def test_atomic_audit_conflict_rolls_back(setup, monkeypatch):
    c, db, users=setup
    dues=make_dues(c)
    did=dues["s1"]["id"]
    original=db.transact
    def reject(ops):
        if any(op["collection"]=="fee_dues" and op["op"]=="update" for op in ops):
            raise Conflict("simulated concurrent write")
        return original(ops)
    monkeypatch.setattr(db,"transact",reject)
    assert c.post(f"/api/fees/dues/{did}/payments",json=payment()).status_code==409
    assert db.get("school-a","fee_dues",did)["payments"]==[]
    assert len(db.list("school-a","audit"))==3
