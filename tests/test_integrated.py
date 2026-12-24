"""Real end-to-end HTTP paths with isolated synthetic school data.

No dependency overrides, external accounts, credentials, or hosted writes.
"""
from contextlib import ExitStack
from concurrent.futures import ThreadPoolExecutor
import os
import subprocess
import sys
import time
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from backend.app.core.store import SQLiteStore

SYNTHETIC_TEMP = "Synthetic-Bootstrap-2026"
SCH = "Synthetic Sample Academy"
ACTION = {"X-One-Action": "1", "Origin": "https://testserver"}
TODAY = date.today().isoformat()
FUTURE = (date.today() + timedelta(days=30)).isoformat()


@pytest.fixture
def real_app(monkeypatch):
    for key in ("VERCEL", "DATABASE_URL", "POSTGRES_URL", "ONE_COOKIE_SECURE", "AWS_LAMBDA_FUNCTION_NAME"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("ONE_DB", ":memory:")
    monkeypatch.setenv("ONE_ADMIN_USERNAME", "synthetic.admin")
    monkeypatch.setenv("ONE_ADMIN_PASSWORD", SYNTHETIC_TEMP)
    from backend.app.main import create_app
    store = SQLiteStore(":memory:")
    app = create_app(store)
    try:
        yield app
    finally:
        store.close()


def call(c, method, path, data=None, expect=200, headers=None):
    r = c.request(method, path, json=data, headers=ACTION if headers is None else headers)
    assert r.status_code == expect, f"{method} {path}: {r.status_code} {r.text[:600]}"
    return r.json() if r.content and "application/json" in r.headers.get("content-type", "") else r


def login(c, username, password):
    u = call(c, "POST", "/api/auth/login", {"username": username, "password": password})
    assert u["username"] == username and "password_hash" not in u and "auth_epoch" not in u
    return u


def rotate(c, username, temporary, role):
    u = login(c, username, temporary)
    assert u["role"] == role and u["must_change_password"]
    call(c, "GET", "/api/staff", expect=403)
    new = "Synthetic-Password-" + role + "-2026"
    u = call(c, "POST", "/api/auth/password", {"current_password": temporary, "new_password": new})
    assert u["role"] == role and not u["must_change_password"]
    assert call(c, "GET", "/api/auth/me")["username"] == username
    return u


def test_real_school_workflows(real_app):
    with ExitStack() as stack:
        def client():
            return stack.enter_context(TestClient(real_app, base_url="https://testserver"))
        public = client()
        admin = client()
        principal = client()
        class_teacher = client()
        subject_teacher = client()
        student = client()
        parent = client()
        fees = client()
        librarian = client()

        # Every account is provisioned through real endpoints and rotates its temporary password.
        r = public.get("/health/live")
        assert r.status_code == 200 and r.json()["status"] == "ok"
        assert r.headers["X-Content-Type-Options"] == "nosniff"
        assert r.headers["X-Frame-Options"] == "DENY"
        assert "frame-ancestors 'none'" in r.headers["Content-Security-Policy"]
        assert public.get("/health/ready").json()["status"] == "ready"
        call(public, "GET", "/api/staff", expect=401)
        call(public, "POST", "/api/auth/login", {"username": "synthetic.admin", "password": SYNTHETIC_TEMP},
             expect=403, headers={})
        call(public, "POST", "/api/auth/login", {"username": "synthetic.admin", "password": SYNTHETIC_TEMP},
             expect=403, headers={"X-One-Action":"1", "Origin":"https://foreign.example"})
        error = public.post("/api/auth/login", json={"username":"synthetic.admin","password":"Sensitive-Do-Not-Echo-"*30},
                            headers=ACTION)
        assert error.status_code == 422 and "Sensitive-Do-Not-Echo" not in error.text
        payload = {"name": SCH, "address":"Sample street, Demo City", "board":"State Board",
                   "udise_code":"01234567890", "principal_name":"Synthetic Principal",
                   "email":"school@example.invalid","phone":"+910000000000"}
        reg = call(public, "POST", "/api/registrations", payload, 201)
        assert reg["status"] == "pending" and "email" not in reg
        assert "no-store" in public.post("/api/auth/login", json={"username":"not-a-user","password":"Not-Real-Password"}, headers=ACTION).headers["Cache-Control"]
        rotate(admin, "synthetic.admin", SYNTHETIC_TEMP, "platform_admin")
        assert call(admin, "GET", "/api/admin/registrations")[0]["id"] == reg["id"]
        credentials = call(admin, "POST", "/api/admin/registrations/" + reg["id"] + "/approve",
                           {"principal_username":"synthetic.principal"})
        scope = credentials["school"]["id"]
        assert scope and credentials["school"]["name"] == SCH
        call(admin, "GET", "/api/students", expect=403)
        call(public, "POST", "/api/registrations", payload, 409)
        rotate(principal, credentials["username"], credentials["temporary_password"], "principal")
        assert "no-store" in principal.get("/api/auth/me").headers["Cache-Control"]
        assert call(principal, "GET", "/api/school")["id"] == scope
        call(principal, "GET", "/api/admin/registrations", expect=403)

        # Real academic setup with two classrooms, three students, and assigned teaching accounts.
        def classroom(section):
            return call(principal, "POST", "/api/classes", {
                "name":"Grade 7 "+section, "grade":"7", "section":section,
                "academic_year":"2026-2027"}, 201)["id"]
        a,b = classroom("A"), classroom("B")
        def subject(cls, name, code):
            return call(principal, "POST", "/api/subjects", {"class_id":cls,"name":name,"code":code},201)["id"]
        english = subject(a, "English", "ENG")
        other = subject(b, "Mathematics", "MAT")
        def enrol(cls, n):
            return call(principal, "POST", "/api/students", {"class_id":cls,"name":"Synthetic Learner "+str(n),
                 "admission_no":"SYN-"+str(n),"roll_no":str(n),"guardian_name":"Synthetic Guardian "+str(n),
                 "consent":"recorded"},201)["id"]
        one,two,three = enrol(a,1),enrol(a,2),enrol(b,3)
        def staff(c, role, **fields):
            username = "synthetic."+role
            result = call(principal, "POST", "/api/staff",
                {"name":"Synthetic "+role.replace("_"," ").title(),"username":username,"role":role,**fields},201)
            assert result["username"] == username
            return rotate(c, username, result["temporary_password"], role)
        staff(class_teacher,"class_teacher",class_ids=[a])
        staff(subject_teacher,"subject_teacher",class_ids=[a],subject_ids=[english],
              assignments=[{"class_id":a,"subject_id":english}])
        staff(student,"student",student_id=one)
        staff(parent,"parent",parent_student_ids=[one])
        staff(fees,"fees_officer")
        staff(librarian,"librarian")

        assert {x["id"] for x in call(class_teacher,"GET","/api/students")} == {one,two}
        assert {x["id"] for x in call(student,"GET","/api/students")} == {one}
        assert {x["id"] for x in call(parent,"GET","/api/students")} == {one}
        call(student,"GET",f"/api/students/{two}",expect=404)
        call(parent,"GET",f"/api/students/{three}",expect=404)
        call(class_teacher,"GET",f"/api/students/{three}",expect=404)
        attendance = {"class_id":a,"date":TODAY,"records":[{"student_id":one,"status":"present"},
                        {"student_id":two,"status":"absent"}]}
        call(class_teacher,"PUT","/api/attendance",attendance)
        call(subject_teacher,"PUT","/api/attendance",attendance,403)
        call(class_teacher,"PUT","/api/attendance",{"class_id":b,"date":TODAY,
             "records":[{"student_id":three,"status":"present"}]},403)
        assert call(student,"GET",f"/api/attendance?class_id={a}&date={TODAY}")["records"] == [
            {"student_id":one,"status":"present"}]
        assert len(call(parent,"GET",f"/api/attendance?class_id={a}&date={TODAY}")["records"]) == 1

        # A teacher may grade the assigned subject, but only the principal publishes.
        exam_data = {"title":"Synthetic English Test","mode":"offline","class_id":a,
                     "subject_id":english,"max_marks":50}
        call(subject_teacher,"POST","/api/exams",{**exam_data,"class_id":b,"subject_id":other},403)
        exam = call(subject_teacher,"POST","/api/exams",exam_data,201)
        base = "/api/exams/"+exam["id"]
        call(subject_teacher,"POST",base+"/schedule")
        call(subject_teacher,"POST",base+"/close")
        call(subject_teacher,"POST",base+"/marks",{"student_id":one,"obtained":44})
        call(subject_teacher,"POST",base+"/marks",{"student_id":two,"obtained":39})
        call(subject_teacher,"POST",base+"/publish",expect=403)
        assert call(student,"GET","/api/results") == []
        assert call(principal,"POST",base+"/publish")["count"] == 2
        assert call(student,"GET","/api/results")[0]["obtained"] == 44
        assert {x["student_id"] for x in call(parent,"GET","/api/results")} == {one}
        call(student,"GET",f"/api/results/{two}",expect=403)
        call(parent,"GET",f"/api/results/{two}",expect=403)
        assert len(call(principal,"GET","/api/results")) == 2

        # Finance and library segregated permissions; own-only family records.
        fee_data={"title":"Synthetic Monthly Fee","class_id":a,"amount_paise":100000,"due_date":FUTURE}
        call(librarian,"POST","/api/fees/plans",fee_data,403)
        plan = call(fees,"POST","/api/fees/plans",fee_data,201)
        assert call(fees,"POST",f"/api/fees/plans/{plan['id']}/assign",{})["created"] == 2
        dues = call(fees,"GET","/api/fees/dues")
        assert len(dues)==2
        due = next(x for x in dues if x["student_id"] == one)
        payment={"amount_paise":100000,"paid_on":TODAY,"method":"cash","request_id":"synthetic-payment-test"}
        rec=call(fees,"POST",f"/api/fees/dues/{due['id']}/payments",payment,201)
        assert rec["payment"]["amount_paise"] == 100000
        assert {x["student_id"] for x in call(student,"GET","/api/fees/dues")} == {one}
        assert {x["student_id"] for x in call(parent,"GET","/api/fees/dues")} == {one}
        call(parent,"GET",f"/api/fees/dues?student_id={two}",expect=404)
        call(class_teacher,"GET","/api/fees/dues",expect=403)
        call(student,"POST",f"/api/fees/dues/{due['id']}/payments",payment,403)
        book_data={"title":"Synthetic Library Book","accession_no":"SYN-BOOK-01","author":"Synthetic Author"}
        call(fees,"POST","/api/library/books",book_data,403)
        book=call(librarian,"POST","/api/library/books",book_data,201)
        call(librarian,"POST",f"/api/library/books/{book['id']}/issue",
             {"student_id":one,"due_date":FUTURE,"request_id":"synthetic-loan-test"},201)
        other_book=call(librarian,"POST","/api/library/books",{**book_data,"accession_no":"SYN-BOOK-02"},201)
        call(librarian,"POST",f"/api/library/books/{other_book['id']}/issue",
             {"student_id":two,"due_date":FUTURE,"request_id":"synthetic-loan-test-2"},201)
        assert {x["student_id"] for x in call(student,"GET","/api/library/loans")} == {one}
        assert {x["student_id"] for x in call(parent,"GET","/api/library/loans")} == {one}
        call(parent,"GET",f"/api/library/loans?student_id={two}",expect=404)
        call(fees,"GET","/api/library/loans",expect=403)
        assert len(call(principal,"GET","/api/library/loans")) == 2
        assert len(call(principal,"GET","/api/audit")) > 20

        # Admin can suspend the school, not view its individual pupil records.
        call(admin,"PATCH",f"/api/admin/schools/{scope}",{"active":False})
        call(student,"GET","/api/auth/me",expect=401)
        call(principal,"GET","/api/auth/me",expect=401)
        call(admin,"PATCH",f"/api/admin/schools/{scope}",{"active":True})
        call(student,"GET","/api/auth/me",expect=401)
        login(student,"synthetic.student","Synthetic-Password-student-2026")
        assert len(call(student,"GET","/api/results")) == 1


def test_vercel_fastapi_entrypoint(real_app, monkeypatch):
    """Hit the root ASGI app consumed by Vercel's FastAPI runtime."""
    from app import app as deployed_entrypoint
    from backend.app.main import app as main_app
    assert deployed_entrypoint is main_app
    with TestClient(deployed_entrypoint, base_url="https://testserver") as c:
        assert c.get("/health/live").status_code == 200
        assert c.get("/health/ready").status_code == 200
        assert c.get("/").status_code == 200
    # Emulate Vercel HTTPS termination: force secure cookies even when the
    # platform's internal ASGI request scheme is reported as http.
    monkeypatch.setenv("VERCEL", "1")
    with TestClient(real_app, base_url="http://testserver") as c:
        response = c.post("/api/auth/login",
                          json={"username": "synthetic.admin", "password": SYNTHETIC_TEMP},
                          headers={"X-One-Action": "1", "Origin": "https://testserver"})
        assert response.status_code == 200
        assert response.json()["role"] == "platform_admin"
        cookie = response.headers["set-cookie"]
        assert "HttpOnly" in cookie and "Secure" in cookie and "SameSite=strict" in cookie
        payload = {"username": "synthetic.admin", "password": SYNTHETIC_TEMP}
        for headers in (
            {"X-One-Action": "1", "Origin": "http://testserver"},
            {"X-One-Action": "1", "Origin": "https://foreign.example", "X-Forwarded-Host":"foreign.example"},
            {"X-One-Action": "1", "Origin": "https://testserver", "Sec-Fetch-Site":"cross-site"},
        ):
            blocked = c.post("/api/auth/login", json=payload, headers=headers)
            assert blocked.status_code == 403
            assert blocked.headers["Cache-Control"] == "no-store"


def test_vercel_build_import_without_database():
    env = {k:v for k,v in os.environ.items() if k not in
           {"DATABASE_URL","POSTGRES_URL","ONE_ADMIN_USERNAME","ONE_ADMIN_PASSWORD","ONE_DB"}}
    env["VERCEL"] = "1"
    process = subprocess.run(
        [sys.executable, "-c", "from app import app; assert app.state.store is None; assert not app.state.store_initialized"],
        env=env, capture_output=True, text=True, timeout=15,
    )
    assert process.returncode == 0, process.stderr


def test_runtime_database_init_lazy_and_fail_closed(monkeypatch):
    from backend.app import main
    monkeypatch.setenv("VERCEL", "1")
    calls = []
    def unavailable():
        calls.append("init")
        raise RuntimeError("Sensitive-DATABASE-URL-Do-Not-Expose")
    monkeypatch.setattr(main, "init_store", unavailable)
    app = main.create_app()
    with TestClient(app, base_url="http://testserver") as c:
        assert c.get("/health/live").status_code == 200
        assert c.get("/").status_code == 200
        assert calls == []
        assert c.post("/api/auth/login", json={}).status_code == 403
        assert calls == []
        r = c.get("/health/ready")
        assert r.status_code == 503 and "Sensitive-DATABASE" not in r.text
        assert r.headers["Cache-Control"] == "no-store"
        assert r.headers["Strict-Transport-Security"] == "max-age=31536000"
        r = c.get("/api/auth/me")
        assert r.status_code == 503 and calls == ["init"]
        assert app.state.store is None and not app.state.store_initialized

        # Simulate a later successful runtime connection; retry backoff is
        # explicitly passed instead of sleeping in the deterministic test.
        supplied = SQLiteStore(":memory:")
        try:
            monkeypatch.setattr(main, "init_store", lambda: supplied)
            monkeypatch.setattr(main, "bootstrap_admin", lambda candidate: None)
            app.state.store_retry_after = 0
            assert c.get("/health/ready").status_code == 200
            assert app.state.store.base is supplied
            assert app.state.store_initialized
            assert c.get("/api/auth/me").status_code == 401
        finally:
            supplied.close()


def test_concurrent_init_single_bootstrap(monkeypatch):
    from backend.app import main
    initialized = SQLiteStore(":memory:")
    calls = []
    def factory():
        calls.append("connect")
        time.sleep(.05)
        return initialized
    def bootstrap(candidate):
        assert candidate.base is initialized
        calls.append("bootstrap")
        time.sleep(.05)
    monkeypatch.setattr(main, "init_store", factory)
    monkeypatch.setattr(main, "bootstrap_admin", bootstrap)
    app = main.create_app()
    def ready(_):
        with TestClient(app, base_url="http://testserver") as c:
            return c.get("/health/ready").status_code
    try:
        with ThreadPoolExecutor(max_workers=5) as pool:
            assert list(pool.map(ready, range(5))) == [200] * 5
        assert calls == ["connect", "bootstrap"]
        assert app.state.store.base is initialized
    finally:
        initialized.close()
