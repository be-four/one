"""Server-only Razorpay Payment Links for the school registration fee.

A stable merchant reference and versioned registration protect against duplicate
links, including ambiguous transport failures. Only authenticated provider API
responses (never a browser redirect or unsigned client status) prove a capture.
No payment information, credentials or applicant contact data is logged.
"""
from __future__ import annotations
import base64
import hashlib
import hmac
import json
import os
import re
from datetime import datetime, timezone
from typing import Annotated, Literal
from urllib.parse import urlencode, urlsplit
from urllib.request import Request as UrlRequest, HTTPRedirectHandler, build_opener
from urllib.error import HTTPError, URLError

from fastapi import APIRouter, Request, HTTPException
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field
from ..core.auth import check_action, limited, source_ip
from ..core.store import GLOBAL, Conflict
from ..core.plans import plan_prices, plan_limits

router = APIRouter(prefix="/api/billing", tags=["Registration billing"])
RZP_API = "https://api.razorpay.com/v1"
URL_HOSTS = {"rzp.io", "razorpay.com", "pay.razorpay.com"}
MAX_PROVIDER_BYTES = 512 * 1024
MAX_WEBHOOK_BYTES = 256 * 1024
REG_COLLECTION = "registrations"
EVENTS = {"payment_link.paid", "payment_link.partially_paid",
          "payment_link.cancelled", "payment_link.expired"}


class BillingInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    registration_id: Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")]
    token: Annotated[str, Field(min_length=24, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")]
    expected_mode: Literal["test", "live"] | None = None


class ProviderError(Exception):
    """Transport or provider response unavailable; do not expose raw content."""


class VerificationError(Exception):
    """The provider's identifiers/amounts or payment state fail verification."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _mode() -> str:
    mode = os.getenv("ONE_PAYMENT_MODE", "off").strip().lower()
    return mode if mode in {"off", "test", "live"} else "off"


def _configured(mode: str) -> bool:
    if mode == "off":
        return False
    if mode == "live" and os.getenv("ONE_COMMERCIAL_DEPLOYMENT", "").lower() not in {"1", "true"}:
        return False
    key = os.getenv("RAZORPAY_KEY_ID", "").strip()
    return (key.startswith("rzp_" + mode + "_") and len(key) > 12
            and bool(os.getenv("RAZORPAY_KEY_SECRET", "").strip())
            and bool(os.getenv("RAZORPAY_WEBHOOK_SECRET", "").strip()))


def _ready():
    mode = _mode()
    if not _configured(mode):
        raise HTTPException(503, "Registration payments are not configured. Contact the school software administrator.")
    return mode


def _ident(value, prefix: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(prefix + r"_[A-Za-z0-9]{6,80}", value):
        raise VerificationError("Invalid provider identifier")
    return value


def _url(value) -> str:
    if not isinstance(value, str) or len(value) > 700 or any(ch.isspace() or ord(ch) < 32 for ch in value) or "\\" in value:
        raise VerificationError("Invalid payment URL")
    try:
        url = urlsplit(value)
        if (url.scheme != "https" or url.hostname not in URL_HOSTS or
            url.username is not None or url.password is not None or url.port not in (None,443)
            or not url.path or url.path == "/" or url.fragment):
            raise VerificationError("Invalid payment URL")
    except ValueError:
        raise VerificationError("Invalid payment URL") from None
    return value


def _api(method: str, path: str, data: dict | None = None) -> dict:
    """Only calls the fixed authenticated HTTPS merchant API; no redirects."""
    if not path.startswith("/") or path.startswith("//") or "#" in path:
        raise ProviderError("Invalid provider route")
    credentials = (os.environ["RAZORPAY_KEY_ID"].strip() + ":" + os.environ["RAZORPAY_KEY_SECRET"]).encode()
    request = UrlRequest(RZP_API + path, data=json.dumps(data).encode() if data is not None else None,
        method=method, headers={"Authorization": "Basic " + base64.b64encode(credentials).decode(),
             "Content-Type": "application/json", "Accept": "application/json"})
    try:
        with build_opener(NoRedirect()).open(request, timeout=8) as response:
            raw = response.read(MAX_PROVIDER_BYTES + 1)
        if len(raw) > MAX_PROVIDER_BYTES:
            raise ProviderError("Provider response is too large")
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            raise ProviderError("Invalid provider response")
        return payload
    except (HTTPError, URLError, TimeoutError, OSError, ValueError):
        raise ProviderError("Payment provider unavailable; retry status later") from None


def _ref(registration_id: str) -> str:
    return "ONE-" + hashlib.sha256(registration_id.encode()).hexdigest()[:32]


def _lookup(store, data: BillingInput):
    reg = store.get(GLOBAL, REG_COLLECTION, data.registration_id)
    known = (reg or {}).get("payment_token_hash") or "0" * 64
    token_hash = hashlib.sha256(data.token.encode()).hexdigest()
    if not hmac.compare_digest(str(known), token_hash) or not reg or reg.get("plan") not in plan_prices:
        raise HTTPException(404, "Registration or payment reference not found")
    return reg


def _amount(reg):
    amount = plan_prices.get(reg.get("plan"))
    if type(amount) is not int or type(reg.get("payment_amount_paise")) is not int or amount != reg["payment_amount_paise"]:
        raise HTTPException(409, "Registration amount requires administrator review")
    return amount


def _public(reg):
    state = reg.get("payment_status", "pending")
    result = {"registration_id": reg["id"], "plan": reg["plan"], "payment_status": state,
              "amount_paise": _amount(reg), "currency": "INR",
              "mode": reg.get("payment_mode") or _mode()}
    if reg.get("razorpay_payment_link_id"):
        result["payment_link_id"] = reg["razorpay_payment_link_id"]
    if state == "pending" and reg.get("payment_url") and _configured(_mode()) and result["mode"] == _mode():
        try:
            result["payment_url"] = _url(reg["payment_url"])
        except VerificationError:
            pass
    return result


def _reserved(store, reg, mode):
    """CAS reserve one stable merchant reference; external idempotency is the
    provider's documented unique-reference rule, not an invented header."""
    ref = _ref(reg["id"])
    latest = store.get(GLOBAL, REG_COLLECTION, reg["id"])
    if not latest or latest.get("status") != "pending":
        raise HTTPException(409, "This registration is no longer pending approval")
    if latest.get("payment_mode") and latest["payment_mode"] != mode:
        raise HTTPException(409, "Payment mode changed, contact administrator to reconcile")
    if latest.get("billing_reference"):
        if latest["billing_reference"] != ref:
            raise HTTPException(409, "Payment reference requires administrator review")
        return latest
    try:
        return store.transact([
            {"op":"update","scope":GLOBAL,"collection":REG_COLLECTION,"id":reg["id"],
             "expected_version":latest["version"], "changes":{"billing_reference":ref,"payment_mode":mode}},
            {"op":"create","scope":GLOBAL,"collection":"billing_refs","id":ref,
             "doc":{"registration_id":reg["id"],"mode":mode}}
        ])[0]
    except Conflict:
        current = store.get(GLOBAL, REG_COLLECTION, reg["id"])
        if current and current.get("billing_reference") == ref and current.get("payment_mode") == mode:
            return current
        raise HTTPException(409, "Payment checkout is being prepared; retry shortly") from None


def _find_link(ref: str):
    data = _api("GET", "/payment_links?" + urlencode({"reference_id":ref}))
    if not isinstance(data.get("payment_links"), list):
        raise ProviderError("Invalid payment link lookup response")
    matches = [row for row in data["payment_links"]
               if isinstance(row,dict) and row.get("reference_id") == ref]
    if len(matches) > 1:
        raise VerificationError("Multiple provider links matched")
    return _ident(matches[0].get("id"), "plink") if matches else None


def _fetch_link(link_id: str):
    return _api("GET", "/payment_links/" + _ident(link_id, "plink"))


def _validate_link(reg, link, link_id):
    expected = _amount(reg)
    if (link.get("id") != link_id or link.get("reference_id") != reg.get("billing_reference")
        or link.get("currency") != "INR" or type(link.get("amount")) is not int or link["amount"] != expected
        or link.get("accept_partial") is True or link.get("upi_link") is True):
        raise VerificationError("Payment link does not match registration")
    known_id = reg.get("razorpay_payment_link_id")
    if known_id and known_id != link_id:
        raise VerificationError("Payment link identifier changed")
    return _url(link.get("short_url"))


def _captured(reg, link):
    amount = _amount(reg)
    if type(link.get("amount_paid")) is not int or link["amount_paid"] != amount:
        raise VerificationError("Provider total does not match")
    order_id = _ident(link.get("order_id"), "order")
    payments = link.get("payments")
    if not isinstance(payments,list) or len(payments) > 100:
        raise VerificationError("Expected payment ledger unavailable")
    # A non-partial link should have exactly one captured payment totaling the plan.
    matches = [x for x in payments if isinstance(x,dict) and x.get("status") == "captured"]
    if len(matches) != 1 or type(matches[0].get("amount")) is not int or matches[0]["amount"] != amount:
        raise VerificationError("Expected single captured payment unavailable")
    payment_id = _ident(matches[0].get("payment_id"), "pay")
    payment = _api("GET", "/payments/" + payment_id)
    if (payment.get("id") != payment_id or payment.get("order_id") != order_id
        or payment.get("currency") != "INR" or type(payment.get("amount")) is not int
        or payment["amount"] != amount or payment.get("status") != "captured" or payment.get("captured") is not True
        or type(payment.get("amount_refunded")) is not int or payment["amount_refunded"] != 0 or payment.get("refund_status") not in (None,"")):
        raise VerificationError("Captured payment does not match")
    return payment_id, order_id


def _persist(store, reg, changes, payment_id=None):
    """Commit verified state and exclusive payment claim atomically. Never
    downgrade a paid receipt because a delayed/out-of-order event arrived."""
    for _ in range(5):
        current = store.get(GLOBAL, REG_COLLECTION, reg["id"])
        if not current or current.get("billing_reference") != reg.get("billing_reference"):
            raise HTTPException(409,"Registration payment reference changed")
        if current.get("payment_status") == "paid":
            if payment_id and current.get("razorpay_payment_id") != payment_id:
                raise HTTPException(409,"Payment identifier requires administrator review")
            return current
        if not payment_id and changes.get("payment_status") == "pending" and current.get("payment_status") in {"review","expired","cancelled"}:
            return current
        incoming_link = changes.get("razorpay_payment_link_id")
        known_link = current.get("razorpay_payment_link_id")
        if incoming_link and known_link and incoming_link != known_link:
            raise HTTPException(409,"Payment link identifier requires administrator review")
        if not payment_id and all(current.get(k)==v for k,v in changes.items()):
            return current
        ops = [{"op":"update","scope":GLOBAL,"collection":REG_COLLECTION,"id":reg["id"],
                "expected_version":current["version"],"changes":changes}]
        if payment_id:
            existing = store.get(GLOBAL,"billing_payments",payment_id)
            if existing and existing.get("registration_id") != reg["id"]:
                raise HTTPException(409,"Payment identifier already belongs to another registration")
            if not existing:
                ops += [{"op":"create","scope":GLOBAL,"collection":"billing_payments",
                         "id":payment_id,"doc":{"registration_id":reg["id"],"mode":reg["payment_mode"]}}]
        try:
            return store.transact(ops)[0]
        except Conflict:
            continue
    raise HTTPException(409,"Payment status changed; retry status")


def _reconcile(store, reg, link_id, mode):
    if reg.get("payment_mode") != mode:
        raise HTTPException(409,"Payment mode changed, contact administrator to reconcile")
    if reg.get("payment_status") == "paid":
        return reg
    try:
        link = _fetch_link(link_id)
        url = _validate_link(reg, link, link_id)
        provider_state = link.get("status")
        update = {"razorpay_payment_link_id":link_id,"payment_url":url}
        if provider_state == "paid":
            payment_id, order_id = _captured(reg,link)
            update.update(payment_status="paid",payment_verified_at=datetime.now(timezone.utc).isoformat(),
                          razorpay_payment_id=payment_id,razorpay_order_id=order_id)
            return _persist(store,reg,update,payment_id)
        if provider_state in {"cancelled","expired"}:
            update["payment_status"] = provider_state
        elif provider_state == "created" and link.get("amount_paid") == 0:
            # A review state requires operator reconciliation; avoid re-enabling a questionable link.
            update["payment_status"] = "review" if reg.get("payment_status") == "review" else "pending"
        else:
            update["payment_status"] = "review"
        return _persist(store,reg,update)
    except VerificationError:
        # Persist only a review state, never provider-supplied unchecked identifiers or URL.
        return _persist(store,reg,{"payment_status":"review","payment_url":None})


def _rate(request, reg=None, checkout=False):
    store = request.app.state.store
    if not reg:
        limited(store,"billing-ip",source_ip(request),80,600)
    if reg:
        limited(store,"billing-checkout" if checkout else "billing-status",reg["id"],8 if checkout else 60,600)


@router.get("/plans")
def plans():
    mode = _mode()
    return {"mode":mode,"available":_configured(mode),"plans":[
        {"id":name,"name":name.title(),"amount_paise":amount,"currency":"INR","limits":plan_limits.get(name,{})}
        for name,amount in plan_prices.items()]}


@router.post("/checkout")
def checkout(data: BillingInput, request: Request):
    check_action(request)
    _rate(request)
    mode = _ready()
    if data.expected_mode is not None and data.expected_mode != mode:
        raise HTTPException(409, "Payment environment changed. Reopen the correct registration mode.")
    store = request.app.state.store
    reg = _lookup(store,data)
    if data.expected_mode is not None and reg.get("payment_mode") not in (None, data.expected_mode):
        raise HTTPException(409, "Registration belongs to a different payment environment.")
    _rate(request,reg,True)
    _amount(reg)
    if reg.get("payment_status") != "pending":
        return _public(reg)
    if reg.get("status") != "pending":
        raise HTTPException(409,"This registration is no longer accepting payments")
    reg = _reserved(store,reg,mode)
    try:
        if reg.get("razorpay_payment_link_id"):
            return _public(_reconcile(store,reg,reg["razorpay_payment_link_id"],mode))
        ref = reg["billing_reference"]
        link_id = _find_link(ref)  # Recover a previously accepted ambiguous creation before retrying.
        if link_id is None:
            try:
                link = _api("POST","/payment_links",{
                    "amount":_amount(reg),"currency":"INR","accept_partial":False,
                    "reference_id":ref,"description":f"ONE school registration - {reg['plan'].title()}",
                    "notify":{"sms":False,"email":False},"reminder_enable":False})
                link_id = _ident(link.get("id"),"plink")
            except ProviderError:
                # If the provider accepted the creation but our response failed,
                # the same unique reference is recoverable and cannot create a duplicate.
                link_id = _find_link(ref)
                if link_id is None:
                    raise
        return _public(_reconcile(store,reg,link_id,mode))
    except ProviderError:
        raise HTTPException(503,"Payment provider unavailable. Keep your registration reference and retry checkout/status.") from None
    except VerificationError:
        return _public(_persist(store,reg,{"payment_status":"review","payment_url":None}))


@router.post("/status")
def status(data: BillingInput, request: Request):
    check_action(request)
    _rate(request)
    if data.expected_mode is not None and data.expected_mode != _mode():
        raise HTTPException(409, "Payment environment changed. Reopen the correct registration mode.")
    store = request.app.state.store
    reg = _lookup(store,data)
    _rate(request,reg)
    if data.expected_mode is not None and reg.get("payment_mode") not in (None, data.expected_mode):
        raise HTTPException(409, "Registration belongs to a different payment environment.")
    if reg.get("payment_status") == "paid" or not reg.get("billing_reference") or not _configured(_mode()):
        return _public(reg)
    try:
        mode = _ready()
        if reg.get("payment_mode") != mode:
            raise HTTPException(409,"Payment mode changed, contact administrator to reconcile")
        link_id = reg.get("razorpay_payment_link_id") or _find_link(reg["billing_reference"])
        if link_id:
            reg = _reconcile(store,reg,link_id,mode)
        return _public(reg)
    except ProviderError:
        raise HTTPException(503,"Payment status unavailable; retry later. Do not make a second payment.") from None
    except VerificationError:
        return _public(_persist(store,reg,{"payment_status":"review","payment_url":None}))


def verify_webhook(raw: bytes, signature: str, secret: str) -> bool:
    if not secret or not re.fullmatch(r"[0-9a-fA-F]{64}", signature or ""):
        return False
    expected = hmac.new(secret.encode(),raw,hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected,signature.lower())


@router.post("/webhook")
async def webhook(request: Request):
    mode = _ready()
    raw = await request.body()
    if len(raw) > MAX_WEBHOOK_BYTES:
        raise HTTPException(413,"Webhook too large")
    if not verify_webhook(raw,request.headers.get("x-razorpay-signature",""),os.getenv("RAZORPAY_WEBHOOK_SECRET","")):
        raise HTTPException(401,"Invalid webhook signature")
    return await run_in_threadpool(_process_webhook, request.app.state.store, mode, raw, request.headers.get("x-razorpay-event-id",""))


def _process_webhook(store, mode, raw, event_id):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,160}",event_id):
        raise HTTPException(400,"Missing webhook event identifier")
    try:
        event = json.loads(raw)
        if not isinstance(event,dict):
            raise ValueError
    except ValueError:
        raise HTTPException(400,"Invalid webhook payload") from None
    if event.get("event") not in EVENTS:
        return {"ok":True}
    digest = hashlib.sha256(raw).hexdigest()
    event_key = hashlib.sha256((mode+":"+event_id).encode()).hexdigest()
    previous = store.get(GLOBAL,"billing_events",event_key)
    if previous:
        if previous.get("body_hash") != digest:
            raise HTTPException(409,"Webhook event identifier conflict")
        return {"ok":True,"duplicate":True}
    # The event ID header is not included in the signature. Also deduplicate
    # identical signed bodies presented with a different event ID.
    body_key = mode+"-"+digest
    if store.get(GLOBAL,"billing_event_bodies",body_key):
        return {"ok":True,"duplicate":True}
    try:
        entity = event["payload"]["payment_link"]["entity"]
        link_id = _ident(entity.get("id"),"plink")
        reference = entity.get("reference_id")
        if not isinstance(reference,str) or not re.fullmatch(r"ONE-[a-f0-9]{32}",reference):
            return {"ok":True,"ignored":True}
        mapping = store.get(GLOBAL,"billing_refs",reference)
        if not mapping or mapping.get("mode") != mode:
            return {"ok":True,"ignored":True}
        reg = store.get(GLOBAL,REG_COLLECTION,mapping["registration_id"])
        if not reg or reg.get("billing_reference") != reference:
            raise HTTPException(409,"Payment reference unavailable")
        result = _reconcile(store,reg,link_id,mode)
        # Do not acknowledge a paid event until the fetched record is fully
        # captured; let Razorpay retry transient provider propagation.
        if event["event"] == "payment_link.paid" and result.get("payment_status") != "paid":
            raise HTTPException(503,"Payment verification pending")
        try:
            store.transact([
                {"op":"create","scope":GLOBAL,"collection":"billing_events","id":event_key,
                 "doc":{"body_hash":digest,"event":event["event"],"registration_id":reg["id"]}},
                {"op":"create","scope":GLOBAL,"collection":"billing_event_bodies","id":body_key,
                 "doc":{"event_key":event_key}}
            ])
        except Conflict:
            previous = store.get(GLOBAL,"billing_events",event_key)
            if previous and previous.get("body_hash") != digest:
                raise HTTPException(409,"Webhook event identifier conflict")
            return {"ok":True,"duplicate":True}
        return {"ok":True}
    except (KeyError,TypeError,AttributeError,VerificationError):
        raise HTTPException(400,"Invalid webhook payment link") from None
    except ProviderError:
        raise HTTPException(503,"Payment verification unavailable") from None
