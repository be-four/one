"""Synthetic provider responses only; these tests must never call the real gateway."""
import hashlib
import hmac
import json
from copy import deepcopy
from urllib.parse import parse_qs,urlsplit

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from backend.app.core.store import SQLiteStore, GLOBAL
from backend.app.routers import billing

TOKEN="synthetic-registration-token-X" * 2
H={"X-One-Action":"1"}
SECRET="synthetic-webhook-secret"
PAYLOAD={"registration_id":"registration-a","token":TOKEN}
LINK="plink_SYNTHETIC001"
PAY="pay_SYNTHETIC001"
ORDER="order_SYNTHETIC001"


@pytest.fixture
def fixture(monkeypatch):
    for key,value in {"ONE_PAYMENT_MODE":"test","RAZORPAY_KEY_ID":"rzp_test_SYNTHETIC001",
                      "RAZORPAY_KEY_SECRET":"not-a-real-secret","RAZORPAY_WEBHOOK_SECRET":SECRET}.items():
        monkeypatch.setenv(key,value)
    monkeypatch.delenv("ONE_COMMERCIAL_DEPLOYMENT",raising=False)
    db=SQLiteStore()
    db.create(GLOBAL,"registrations",{"name":"Synthetic school","status":"pending","plan":"starter",
              "payment_amount_paise":500,"payment_status":"pending",
              "payment_token_hash":hashlib.sha256(TOKEN.encode()).hexdigest()},id="registration-a")
    app=FastAPI()
    app.state.store=db
    app.include_router(billing.router)
    provider={"link":None,"creates":0,"gets":0,"fail_after_create":False,"wrong_amount":False}
    def fake(method,path,data=None):
        provider["gets"]+=1
        if path.startswith("/payment_links?"):
            ref=parse_qs(urlsplit(path).query)["reference_id"][0]
            link=provider["link"]
            return {"payment_links":[deepcopy(link)] if link and link["reference_id"]==ref else []}
        if method=="POST" and path=="/payment_links":
            provider["creates"]+=1
            assert data["accept_partial"] is False and data["amount"]==500 and data["currency"]=="INR"
            assert "customer" not in data and data["notify"]=={"sms":False,"email":False}
            provider["link"]={"id":LINK,"reference_id":data["reference_id"],"amount":500,
                "amount_paid":0,"currency":"INR","accept_partial":False,"upi_link":False,
                "short_url":"https://rzp.io/rzp/synthetic-test","status":"created","payments":None}
            if provider["fail_after_create"]:
                raise billing.ProviderError("simulated accepted request with lost response")
            return deepcopy(provider["link"])
        if path=="/payment_links/"+LINK:
            result=deepcopy(provider["link"])
            if provider["wrong_amount"]: result["amount"]=1000
            return result
        if path=="/payments/"+PAY:
            return {"id":PAY,"order_id":ORDER,"amount":500,"currency":"INR","status":"captured",
                    "captured":True,"amount_refunded":0,"refund_status":None}
        pytest.fail("Unexpected provider request " + path)
    monkeypatch.setattr(billing,"_api",fake)
    with TestClient(app) as c:
        yield c,db,provider
    db.close()


def make_paid(provider):
    provider["link"].update(status="paid",amount_paid=500,order_id=ORDER,
                            payments=[{"payment_id":PAY,"amount":500,"status":"captured"}])


def event_body(provider):
    return json.dumps({"event":"payment_link.paid","payload":{"payment_link":{"entity":provider["link"]}}},separators=(",",":")).encode()


def webhook_headers(raw,event_id="event-a"):
    return {"x-razorpay-signature":hmac.new(SECRET.encode(),raw,hashlib.sha256).hexdigest(),
            "x-razorpay-event-id":event_id,"content-type":"application/json"}


def test_plans_token_idempotency_and_status(fixture):
    c,db,provider=fixture
    assert [p["amount_paise"] for p in c.get("/api/billing/plans").json()["plans"]]==[500,1000,2000]
    assert c.post("/api/billing/checkout",headers=H,json={**PAYLOAD,"token":"bad-token-0000000000000000000"}).status_code==404
    first=c.post("/api/billing/checkout",headers=H,json=PAYLOAD)
    assert first.status_code==200,first.text
    assert first.json()["payment_url"].startswith("https://rzp.io/")
    assert "payment_token_hash" not in first.text and "Synthetic school" not in first.text
    assert c.post("/api/billing/checkout",headers=H,json=PAYLOAD).json()==first.json()
    assert provider["creates"]==1
    make_paid(provider)
    result=c.post("/api/billing/status",headers=H,json=PAYLOAD)
    assert result.status_code==200,result.text
    assert result.json()["payment_status"]=="paid"
    assert "payment_url" not in result.json()
    doc=db.get(GLOBAL,"registrations",PAYLOAD["registration_id"])
    assert doc["razorpay_payment_id"]==PAY and doc["razorpay_order_id"]==ORDER and doc["payment_verified_at"]
    assert db.get(GLOBAL,"billing_payments",PAY)["registration_id"]==PAYLOAD["registration_id"]
    before=doc["version"]
    assert c.post("/api/billing/status",headers=H,json=PAYLOAD).json()["payment_status"]=="paid"
    assert db.get(GLOBAL,"registrations",PAYLOAD["registration_id"])["version"]==before


def test_lost_creation_recovery_and_amount_mismatch(fixture):
    c,db,provider=fixture
    provider["fail_after_create"]=True
    assert c.post("/api/billing/checkout",headers=H,json=PAYLOAD).json()["payment_status"]=="pending"
    assert provider["creates"]==1
    make_paid(provider)
    provider["wrong_amount"]=True
    result=c.post("/api/billing/status",headers=H,json=PAYLOAD)
    assert result.json()["payment_status"]=="review"
    assert "payment_url" not in result.json()
    assert db.get(GLOBAL,"billing_payments",PAY) is None
    assert c.post("/api/billing/checkout",headers=H,json=PAYLOAD).json()["payment_status"]=="review"
    assert provider["creates"]==1


def test_signed_webhook_and_replay(fixture):
    c,db,provider=fixture
    assert c.post("/api/billing/checkout",headers=H,json=PAYLOAD).status_code==200
    make_paid(provider)
    raw=event_body(provider)
    headers=webhook_headers(raw)
    assert c.post("/api/billing/webhook",headers=headers,content=raw+b" ").status_code==401
    assert provider["gets"]>0
    result=c.post("/api/billing/webhook",headers=headers,content=raw)
    assert result.status_code==200,result.text
    assert db.get(GLOBAL,"registrations","registration-a")["payment_status"]=="paid"
    calls=provider["gets"]
    assert c.post("/api/billing/webhook",headers=headers,content=raw).json()["duplicate"]
    assert c.post("/api/billing/webhook",headers=webhook_headers(raw,"different-id"),content=raw).json()["duplicate"]
    assert provider["gets"]==calls


def test_live_gate_and_bad_payment_url(fixture,monkeypatch):
    c,db,provider=fixture
    monkeypatch.setenv("ONE_PAYMENT_MODE","live")
    monkeypatch.setenv("RAZORPAY_KEY_ID","rzp_live_SYNTHETIC001")
    assert c.get("/api/billing/plans").json()["available"] is False
    assert c.post("/api/billing/checkout",headers=H,json=PAYLOAD).status_code==503
    assert provider["creates"]==0
    for url in ["http://rzp.io/x","https://rzp.io.attacker.invalid/x","https://rzp.io@evil.invalid/x","https://rzp.io:999/x"]:
        with pytest.raises(billing.VerificationError): billing._url(url)


def test_explicit_test_checkout_fails_closed_if_mode_changes(fixture, monkeypatch):
    c, db, provider = fixture
    test_request = {**PAYLOAD, "expected_mode": "test"}
    first = c.post("/api/billing/checkout", headers=H, json=test_request)
    assert first.status_code == 200
    assert first.json()["mode"] == "test"
    before = provider["gets"]
    monkeypatch.setenv("ONE_PAYMENT_MODE", "live")
    monkeypatch.setenv("ONE_COMMERCIAL_DEPLOYMENT", "1")
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_live_SYNTHETIC001")
    assert c.post("/api/billing/checkout", headers=H, json=test_request).status_code == 409
    assert c.post("/api/billing/status", headers=H, json=test_request).status_code == 409
    assert provider["gets"] == before
