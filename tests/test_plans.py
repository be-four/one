"""Synthetic plan, tenant-quota, and captured-payment approval boundary tests.

No external payment provider calls, credentials, or live school data.
"""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import pytest
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend.app.core.auth import bootstrap_admin, current_user, valid_login_user
from backend.app.core.plans import (quota_store, plan_limits, plan_prices, public_entitlements,
                                    USAGE_COLLECTION, USAGE_ID, school_payment_mode, school_payment_access_allowed)
from backend.app.core.store import SQLiteStore, GLOBAL, Conflict, StoreUnavailable
from backend.app.routers.identity import router

H = {"X-One-Action": "1"}
TEMP = "Synthetic-Plan-Test-Password!"
NEW = "Synthetic-Rotated-Password!"
SAMPLE = {"name": "Synthetic school one", "address": "Demo street, Sample town",
          "board": "State", "principal_name": "Synthetic Principal",
          "email": "school@example.invalid", "udise_code": "12345678901"}


def call(c, method, path, body=None, status=200):
    r = c.request(method,path,json=body,headers=H)
    assert r.status_code == status, r.text
    return r.json()


def test_paid_registration_approval_and_features(monkeypatch):
    monkeypatch.setenv("ONE_PAYMENT_MODE", "test")
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("ONE_ADMIN_USERNAME", "test.admin")
    monkeypatch.setenv("ONE_ADMIN_PASSWORD", TEMP)
    raw=SQLiteStore()
    db=quota_store(raw)
    bootstrap_admin(db)
    app=FastAPI()
    app.state.store=db
    app.include_router(router)
    @app.get("/api/exams/test")
    def exams(user=Depends(current_user)):
        return {"ok": True}
    @app.get("/api/chat/test")
    def chat(user=Depends(current_user)):
        return {"ok": True}
    @app.get("/api/announcements/test")
    def notice(user=Depends(current_user)):
        return {"ok": True}
    try:
        with TestClient(app,base_url="https://testserver") as admin, TestClient(app,base_url="https://testserver") as public, TestClient(app,base_url="https://testserver") as principal:
            call(admin,"POST","/api/auth/login",{"username":"test.admin","password":TEMP})
            call(admin,"POST","/api/auth/password",{"current_password":TEMP,"new_password":NEW})
            call(public,"POST","/api/registrations",SAMPLE,422)
            call(public,"POST","/api/registrations",{**SAMPLE,"plan":"starter","expected_mode":"live"},409)
            assert db.list(GLOBAL,"registrations")==[]
            reg=call(public,"POST","/api/registrations",{**SAMPLE,"plan":"starter","expected_mode":"test"},201)
            assert reg["payment_amount_paise"] == 500 and reg["payment_status"]=="pending"
            assert len(reg["payment_token"]) >= 40
            ident=reg["id"]
            row=db.get(GLOBAL,"registrations",ident)
            assert row["payment_token_hash"]==hashlib.sha256(reg["payment_token"].encode()).hexdigest()
            assert "payment_token" not in row and "expected_mode" not in row
            assert row["payment_mode"]=="test" and reg["payment_mode"]=="test"
            listing=call(admin,"GET","/api/admin/registrations")
            assert "payment_token_hash" not in str(listing) and reg["payment_token"] not in str(listing)
            # Code omission cannot create a second application with same name/address.
            call(public,"POST","/api/registrations",{**SAMPLE,"udise_code":None,"plan":"starter"},409)
            base=f"/api/admin/registrations/{ident}/approve"
            call(admin,"POST",base,{"principal_username":"synthetic.principal"},409)
            # The backend approval boundary accepts only verified evidence.
            proof={"payment_status":"paid","payment_mode":"test","payment_verified_at":"2026-01-01T00:00:00Z",
                   "razorpay_payment_id":"pay_SyntheticOnly","razorpay_order_id":"order_SyntheticOnly",
                   "payment_amount_paise":499}
            db.update(GLOBAL,"registrations",ident,proof)
            call(admin,"POST",base,{"principal_username":"synthetic.principal"},409)
            db.update(GLOBAL,"registrations",ident,{"payment_amount_paise":500})
            monkeypatch.setenv("ONE_PAYMENT_MODE","live")
            monkeypatch.setenv("ONE_COMMERCIAL_DEPLOYMENT","1")
            call(admin,"POST",base,{"principal_username":"synthetic.principal"},409)
            monkeypatch.setenv("ONE_PAYMENT_MODE","test")
            call(admin,"POST",f"/api/admin/registrations/{ident}/reject",{"reason":"Synthetic"},409)
            approval=call(admin,"POST",base,{"principal_username":"synthetic.principal"})
            scope=approval["school"]["id"]
            assert approval["school"]["plan"]=="starter"
            assert approval["school"]["payment_mode"]=="test"
            assert db.get(GLOBAL,"schools",scope)["payment_mode"]=="test"
            assert db.get(scope,USAGE_COLLECTION,USAGE_ID)["staff"]==1
            login=call(principal,"POST","/api/auth/login",{"username":approval["username"],"password":approval["temporary_password"]})
            assert login["school_plan"]=="starter" and login["entitlements"]["features"]["exams"] is False
            call(principal,"POST","/api/auth/password",{"current_password":approval["temporary_password"],"new_password":NEW})
            e=call(principal,"GET","/api/school/entitlements")
            assert e["plan"]=="starter" and e["limits"]["students"]==50 and e["usage"]["staff"]==1
            assert e["payment_mode"]=="test" and e["test_school"] is True
            for mode in ("off","live"):
                monkeypatch.setenv("ONE_PAYMENT_MODE",mode)
                # Existing authenticated session and a fresh login both fail.
                call(principal,"GET","/api/auth/me",status=401)
                call(principal,"GET","/api/school/entitlements",status=401)
                call(principal,"POST","/api/auth/login",{"username":approval["username"],"password":NEW},401)
            monkeypatch.setenv("ONE_PAYMENT_MODE","test")
            call(principal,"POST","/api/auth/login",{"username":approval["username"],"password":NEW})
            call(principal,"GET","/api/school/entitlements")
            call(principal,"GET","/api/exams/test",status=403)
            call(principal,"GET","/api/chat/test",status=403)
            call(principal,"GET","/api/announcements/test")
            # A unique second paid institution is an independent tenant.
            second=call(public,"POST","/api/registrations",{**SAMPLE,"name":"Synthetic school two",
                        "udise_code":"12345678902","plan":"premium"},201)
            i2=second["id"]
            db.update(GLOBAL,"registrations",i2,{**proof,"payment_amount_paise":2000,
                      "razorpay_payment_id":"pay_SyntheticTwo","razorpay_order_id":"order_SyntheticTwo"})
            b=call(admin,"POST",f"/api/admin/registrations/{i2}/approve",{"principal_username":"synthetic.second"})
            assert b["school"]["id"]!=scope and len(db.list(GLOBAL,"schools"))==2
            assert db.get(b["school"]["id"],USAGE_COLLECTION,USAGE_ID)["staff"]==1
            assert public_entitlements({})["features"]["chat"] is True
            # An unpaid rejected application can retry without recovering token.
            third={**SAMPLE,"name":"Synthetic school three","udise_code":"12345678903","plan":"essential"}
            p=call(public,"POST","/api/registrations",third,201)
            rejected=call(admin,"POST",f"/api/admin/registrations/{p['id']}/reject",{"reason":"Demo"})
            assert "payment_token_hash" not in rejected
            q=call(public,"POST","/api/registrations",third,201)
            assert p["id"] != q["id"]
            db.update(GLOBAL,"registrations",q["id"],{"billing_reference":"Synthetic-link"})
            call(admin,"POST",f"/api/admin/registrations/{q['id']}/reject",{},409)
    finally:
        db.close()


def test_atomic_quota_bytes_and_records(monkeypatch):
    raw=SQLiteStore()
    db=quota_store(raw)
    try:
        # New paid school and its initial principal commit quota metadata together.
        db.transact([
            {"op":"create","scope":GLOBAL,"collection":"schools","id":"paid-a",
             "doc":{"plan":"starter","active":True}},
            {"op":"create","scope":"paid-a","collection":"users","id":"principal",
             "doc":{"role":"principal","name":"Synthetic"}},
        ])
        for i in range(49):
            db.create("paid-a","students",{"name":"Pupil","active":True},str(i))
        def compete(i):
            try:
                db.create("paid-a","students",{"name":"Pupil","active":True},str(i))
                return True
            except (HTTPException,Conflict):
                return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(list(pool.map(compete,[49,50])))==[False,True]
        usage=db.get("paid-a",USAGE_COLLECTION,USAGE_ID)
        assert usage["students"]==50 and len(db.list("paid-a","students"))==50
        db.update("paid-a","students","0",{"active":False})
        assert db.get("paid-a",USAGE_COLLECTION,USAGE_ID)["students"]==50
        with pytest.raises(HTTPException):
            db.create("paid-a","students",{"name":"Over cap"},"overflow")
        assert db.get("paid-a","students","overflow") is None
        old=db.get("paid-a",USAGE_COLLECTION,USAGE_ID)["logical_storage_bytes"]
        db.update("paid-a","students","0",{"name":"Much longer name than initially stored"})
        new=db.get("paid-a",USAGE_COLLECTION,USAGE_ID)["logical_storage_bytes"]
        assert new>old
        # A failing quota transaction cannot commit any of its documents.
        monkeypatch.setitem(plan_limits["starter"],"logical_storage_bytes",new+50)
        with pytest.raises(HTTPException):
            db.transact([
                {"op":"create","scope":"paid-a","collection":"announcements","id":"too-large",
                 "doc":{"title":"X"*250}},
                {"op":"create","scope":"paid-a","collection":"audit","id":"not-committed",
                 "doc":{"action":"test"}},
            ])
        assert db.get("paid-a","announcements","too-large") is None
        assert db.get("paid-a","audit","not-committed") is None
        db.delete("paid-a","students","0")
        assert db.get("paid-a",USAGE_COLLECTION,USAGE_ID)["students"]==49
        # Missing usage metadata is not treated as unlimited.
        raw.create(GLOBAL,"schools",{"plan":"premium"},"bad-paid")
        with pytest.raises(StoreUnavailable):
            db.create("bad-paid","students",{"name":"No counter"},"blocked")
        # Existing pilot keeps its legacy features and no new quota coupling.
        raw.create(GLOBAL,"schools",{"active":True},"legacy")
        assert db.create("legacy","students",{"name":"Legacy pupil"},"ok")
        assert db.get("legacy",USAGE_COLLECTION,USAGE_ID) is None
    finally:
        db.close()


def test_concurrent_duplicate_registration(monkeypatch):
    monkeypatch.setenv("ONE_PAYMENT_MODE", "test")
    monkeypatch.setenv("VERCEL", "1")
    db=quota_store(SQLiteStore())
    app=FastAPI()
    app.state.store=db
    app.include_router(router)
    try:
        def submit(i):
            with TestClient(app,base_url="https://testserver") as c:
                payload={**SAMPLE,"plan":"starter" if i==0 else "premium"}
                if i: payload["udise_code"]=None
                r=c.post("/api/registrations",json=payload,headers=H)
                return r.status_code,r.json()
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes=list(pool.map(submit,range(2)))
        assert sorted(code for code,_ in outcomes)==[201,409]
        assert len(db.list(GLOBAL,"registrations"))==1
        assert [len(body["payment_token"]) for code,body in outcomes if code==201]==[43]
        assert all("payment_token" not in body for code,body in outcomes if code!=201)
    finally:
        db.close()



def test_older_approval_mode_and_live_legacy_compat(monkeypatch):
    db=SQLiteStore()
    try:
        doc={"plan":"starter","active":True,"registration_id":"prior-registration"}
        user={"role":"principal","active":True,"school_id":"previous"}
        school=db.create(GLOBAL,"schools",doc,"previous")
        assert school_payment_mode(school,db)=="unknown"
        assert not school_payment_access_allowed(school,db)
        proof={"status":"approved","school_id":"previous","plan":"starter","payment_status":"paid",
               "payment_mode":"test","payment_amount_paise":500,"payment_verified_at":"2026-01-01",
               "razorpay_payment_id":"pay_Synthetic","razorpay_order_id":"order_Synthetic"}
        db.create(GLOBAL,"registrations",proof,"prior-registration")
        assert school_payment_mode(school,db)=="test"
        legacy=db.create(GLOBAL,"schools",{"active":True},"legacy-school")
        live=db.create(GLOBAL,"schools",{"active":True,"plan":"premium","payment_mode":"live"},"live-school")
        for mode in ("off","live","test"):
            monkeypatch.setenv("ONE_PAYMENT_MODE",mode)
            assert valid_login_user(db,user)==(mode=="test")
            assert school_payment_access_allowed(legacy,db)
            assert school_payment_access_allowed(live,db)
        # Historical live approval is recognized without a marker.
        db.update(GLOBAL,"registrations","prior-registration",{"payment_mode":"live"})
        monkeypatch.setenv("ONE_PAYMENT_MODE","off")
        assert valid_login_user(db,user)
        assert school_payment_mode(school,db)=="live"
    finally:
        db.close()
