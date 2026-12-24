"""Synthetic identity and data-isolation tests; no real school data is used."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import os
import tempfile
import unittest
from unittest.mock import patch

from fastapi import FastAPI, Request, Depends
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from backend.app.core.auth import bootstrap_admin, can_class, can_subject, current_user
from backend.app.core.store import SQLiteStore, Conflict, NotFound, GLOBAL, expiry_for, init_store, partition
from backend.app.routers.identity import router

H = {"X-One-Action": "1"}
ADMIN_PASS = "Synthetic-Admin-Password!2026"
ADMIN_NEW = "Synthetic-Admin-Changed-Password!"
PRINCIPAL_NEW = "Synthetic-Principal-Changed-Password!"
REG = {
    "name": "Example Model School", "address": "123 Example Lane, Demo City",
    "board": "State", "principal_name": "Example Principal",
    "email": "school@example.invalid", "phone": "0000000000",
    "udise_code": "12345678901",
}


def synthetic_app(store):
    app = FastAPI()
    app.state.store = store
    app.include_router(router)

    @app.exception_handler(Conflict)
    async def conflict(request, exc):
        return JSONResponse({"detail": "Conflict"}, status_code=409)

    @app.exception_handler(NotFound)
    async def missing(request, exc):
        return JSONResponse({"detail": "Not found"}, status_code=404)

    @app.get("/api/test-protected")
    def protected(user=Depends(current_user)):
        return user

    return app


class StoreTests(unittest.TestCase):
    def test_scope_cas_metadata_and_rollback(self):
        store = SQLiteStore()
        a = store.create("school-a", "students", {"name": "A", "version": 999}, "x")
        self.assertEqual(a["version"], 1)
        self.assertIsNone(store.get("school-b", "students", "x"))
        b = store.create("school-b", "students", {"name": "B"}, "x")
        self.assertEqual(b["name"], "B")
        updated = store.update("school-a", "students", "x", {"name": "A2", "id": "fake"}, a["version"])
        self.assertEqual(updated["id"], "x")
        self.assertEqual(updated["version"], 2)
        with self.assertRaises(Conflict):
            store.update("school-a", "students", "x", {"name": "lost"}, a["version"])
        with self.assertRaises(Conflict):
            store.transact([
                {"op": "create", "scope": "school-a", "collection": "students",
                 "id": "temp", "doc": {"name": "Temp"}},
                {"op": "create", "scope": "school-b", "collection": "students",
                 "id": "x", "doc": {"name": "duplicate"}},
            ])
        self.assertIsNone(store.get("school-a", "students", "temp"))
        self.assertEqual(store.list("school-a", "students")[0]["name"], "A2")
        with self.assertRaises(NotFound):
            store.update("school-a", "students", "absent", {"x": "1"})
        # Application-owned expiry fields must not be interpreted as storage TTL.
        store.create("school-a", "exams", {"expires_at": 100}, "historical-exam")
        store.create(GLOBAL, "sessions", {"expires_at": 100}, "expired-session")
        self.assertIsNotNone(store.get("school-a", "exams", "historical-exam"))
        self.assertIsNone(store.get(GLOBAL, "sessions", "expired-session"))
        store.close()

    def test_sqlite_concurrent_single_winner(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "synthetic.db")
            first, second = SQLiteStore(path), SQLiteStore(path)

            def create(store, name):
                try:
                    store.create(GLOBAL, "locks", {"name": name}, "singleton")
                    return "success"
                except Conflict:
                    return "conflict"

            with ThreadPoolExecutor(max_workers=2) as pool:
                outcomes = list(pool.map(lambda p: create(*p), [(first, "A"), (second, "B")]))
            self.assertCountEqual(outcomes, ["success", "conflict"])
            first.close()
            second.close()

    def test_postgres_keys_and_ttl_contract(self):
        document = {"id": "a", "version": 2, "expires_at": 12345, "amount": 12.25}
        self.assertEqual(partition(GLOBAL, "sessions"), "platform#sessions")
        self.assertEqual(expiry_for(partition(GLOBAL, "sessions"), document), 12345)
        self.assertEqual(expiry_for(partition(GLOBAL, "rate_limits"), document), 12345)
        self.assertIsNone(expiry_for(partition("school-1", "exams"), document))
        self.assertIsNone(expiry_for(partition("school-1", "sessions"), document))

    def test_vercel_requires_database(self):
        with patch.dict(os.environ, {"VERCEL": "1", "ONE_DB": ":memory:"}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "DATABASE_URL"):
                init_store()
        with patch.dict(os.environ, {"ONE_DB": ":memory:"}, clear=True):
            db = init_store()
            self.assertIsInstance(db, SQLiteStore)
            db.close()


class IdentityTests(unittest.TestCase):
    def setUp(self):
        self.store = SQLiteStore()
        with patch.dict(os.environ, {
            "ONE_ADMIN_USERNAME": "synthetic.admin",
            "ONE_ADMIN_PASSWORD": ADMIN_PASS,
            "ONE_ADMIN_NAME": "Example Platform Admin",
        }, clear=False):
            bootstrap_admin(self.store)
        self.app = synthetic_app(self.store)
        self.admin = TestClient(self.app)
        self.principal = TestClient(self.app)

    def tearDown(self):
        self.admin.close()
        self.principal.close()
        self.store.close()

    def login(self, client, username, password):
        return client.post("/api/auth/login", headers=H,
                           json={"username": username, "password": password})

    def change(self, client, old, new):
        return client.post("/api/auth/password", headers=H,
                           json={"current_password": old, "new_password": new})

    def setup_school(self):
        self.assertEqual(self.login(self.admin, "synthetic.admin", ADMIN_PASS).status_code, 200)
        self.assertEqual(self.change(self.admin, ADMIN_PASS, ADMIN_NEW).status_code, 200)
        registration = self.admin.post("/api/registrations", headers=H, json=REG)
        self.assertEqual(registration.status_code, 201, registration.text)
        approval = self.admin.post(f"/api/admin/registrations/{registration.json()['id']}/approve",
                                   headers=H, json={"principal_username": "synthetic.principal"})
        self.assertEqual(approval.status_code, 200, approval.text)
        data = approval.json()
        self.assertNotIn("password_hash", data["principal"])
        self.assertNotIn("session_epoch", data["school"])
        self.assertEqual(self.login(self.principal, data["username"], data["temporary_password"]).status_code, 200)
        self.assertEqual(self.change(self.principal, data["temporary_password"], PRINCIPAL_NEW).status_code, 200)
        self.school_id = data["school"]["id"]
        return registration.json()["id"], data

    def test_bootstrap_no_credentials_does_not_create_admin(self):
        empty = SQLiteStore()
        with patch.dict(os.environ, {"ONE_ADMIN_USERNAME": "", "ONE_ADMIN_PASSWORD": ""}, clear=False):
            self.assertIsNone(bootstrap_admin(empty))
        self.assertEqual(empty.list(GLOBAL, "users"), [])
        empty.close()

    def test_first_login_requires_rotation_and_cookie_csrf(self):
        self.assertEqual(self.admin.post("/api/auth/login",
                         json={"username": "synthetic.admin", "password": ADMIN_PASS}).status_code, 403)
        result = self.login(self.admin, "synthetic.admin", ADMIN_PASS)
        self.assertEqual(result.status_code, 200)
        cookie = result.headers.get("set-cookie", "").lower()
        self.assertIn("httponly", cookie)
        self.assertIn("samesite=strict", cookie)
        self.assertTrue(result.json()["must_change_password"])
        self.assertEqual(self.admin.get("/api/auth/me").status_code, 200)
        self.assertNotIn("password_hash", self.admin.get("/api/auth/me").json())
        self.assertEqual(self.admin.get("/api/admin/registrations").status_code, 403)
        old_session = self.admin.cookies.get("one_session")
        changed = self.change(self.admin, ADMIN_PASS, ADMIN_NEW)
        self.assertEqual(changed.status_code, 200, changed.text)
        self.assertFalse(changed.json()["must_change_password"])
        self.assertNotEqual(old_session, self.admin.cookies.get("one_session"))
        self.assertEqual(self.admin.get("/api/admin/registrations").status_code, 200)
        with TestClient(self.app) as stolen:
            stolen.cookies.set("one_session", old_session)
            self.assertEqual(stolen.get("/api/auth/me").status_code, 401)
        forged = self.admin.post("/api/registrations", headers={**H, "Origin": "https://evil.invalid"}, json=REG)
        self.assertEqual(forged.status_code, 403)
        self.assertEqual(self.admin.post("/api/auth/logout", headers=H).status_code, 200)
        self.assertEqual(self.admin.get("/api/auth/me").status_code, 401)

    def test_single_approval_atomic_and_temp_credential_once(self):
        rid, data = self.setup_school()
        second = self.admin.post(f"/api/admin/registrations/{rid}/approve", headers=H)
        self.assertEqual(second.status_code, 409)
        self.assertNotIn("temporary_password", second.json())
        duplicate = self.admin.post("/api/registrations", headers=H, json=REG)
        self.assertEqual(duplicate.status_code, 409)
        self.assertEqual(len(self.store.list(GLOBAL, "schools")), 1)
        self.assertEqual(self.principal.get("/api/admin/registrations").status_code, 403)
        self.assertEqual(self.admin.get("/api/staff").status_code, 403)
        rows = self.principal.get("/api/staff").json()
        self.assertEqual(len(rows), 1)
        self.assertNotIn("password_hash", rows[0])

    def test_suspend_reactivate_and_principal_recovery(self):
        _, data = self.setup_school()
        suspend = self.admin.patch(f"/api/admin/schools/{self.school_id}", headers=H,
                                   json={"active": False})
        self.assertEqual(suspend.status_code, 200, suspend.text)
        self.assertEqual(self.principal.get("/api/auth/me").status_code, 401)
        self.assertEqual(self.login(self.principal, data["username"], PRINCIPAL_NEW).status_code, 401)
        reactivate = self.admin.patch(f"/api/admin/schools/{self.school_id}", headers=H,
                                      json={"active": True})
        self.assertEqual(reactivate.status_code, 200)
        self.assertEqual(self.principal.get("/api/auth/me").status_code, 401)
        reset = self.admin.post(f"/api/admin/schools/{self.school_id}/reset-principal-password", headers=H)
        self.assertEqual(reset.status_code, 200, reset.text)
        self.assertEqual(self.login(self.principal, data["username"], PRINCIPAL_NEW).status_code, 401)
        self.assertEqual(self.login(self.principal, reset.json()["username"], reset.json()["temporary_password"]).status_code, 200)
        self.assertEqual(self.principal.get("/api/staff").status_code, 403)
        self.assertEqual(self.change(self.principal, reset.json()["temporary_password"], PRINCIPAL_NEW).status_code, 200)
        self.assertEqual(self.principal.get("/api/staff").status_code, 200)

    def test_staff_assignment_scope_session_revoke_and_privacy(self):
        self.setup_school()
        school_id = self.school_id
        self.store.create(school_id, "classes", {"name": "Grade 7-A"}, "7a")
        self.store.create(school_id, "classes", {"name": "Grade 8-A"}, "8a")
        self.store.create(school_id, "subjects", {"name": "English", "class_id": "7a"}, "eng")
        self.store.create(school_id, "subjects", {"name": "Science", "class_id": "8a"}, "sci")
        self.store.create("other-school", "classes", {"name": "External"}, "alien")
        invalid = self.principal.post("/api/staff", headers=H, json={
            "name": "Example Teacher", "role": "subject_teacher",
            "class_ids": ["alien"], "subject_ids": ["eng"],
        })
        self.assertEqual(invalid.status_code, 422, invalid.text)
        teacher = self.principal.post("/api/staff", headers=H, json={
            "name": "Example Teacher", "role": "subject_teacher", "username": "synthetic.teacher",
            "class_ids": ["7a", "8a"], "subject_ids": ["eng", "sci"],
        })
        self.assertEqual(teacher.status_code, 201, teacher.text)
        data = teacher.json()
        self.assertNotIn("password_hash", data["user"])
        self.assertTrue(can_class(data["user"], "7a"))
        self.assertFalse(can_subject(data["user"], "8a", "eng"))
        self.assertTrue(can_subject(data["user"], "8a", "sci"))
        self.assertFalse(can_class(data["user"], "alien"))
        with TestClient(self.app) as teacher_client:
            self.assertEqual(self.login(teacher_client, data["username"], data["temporary_password"]).status_code, 200)
            self.assertEqual(self.change(teacher_client, data["temporary_password"], "Synthetic-Teacher-New-Password!").status_code, 200)
            self.assertEqual(teacher_client.get("/api/staff").status_code, 403)
            self.assertNotIn("email", teacher_client.get("/api/school").json())
            reset = self.principal.post(f"/api/staff/{data['user']['id']}/reset-password", headers=H)
            self.assertEqual(reset.status_code, 200)
            self.assertEqual(teacher_client.get("/api/auth/me").status_code, 401)
            with TestClient(self.app) as new_login:
                self.assertEqual(self.login(new_login, reset.json()["username"], reset.json()["temporary_password"]).status_code, 200)
                self.assertTrue(new_login.get("/api/auth/me").json()["must_change_password"])
            deactivated = self.principal.delete(f"/api/staff/{data['user']['id']}", headers=H)
            self.assertEqual(deactivated.status_code, 200)
            self.assertFalse(deactivated.json()["active"])
            self.assertEqual(self.login(teacher_client, reset.json()["username"], reset.json()["temporary_password"]).status_code, 401)
        school_audit = self.principal.get("/api/audit").json()
        self.assertTrue(any(x["action"] == "staff.password.reset" for x in school_audit))
        self.assertNotIn("password_hash", str(school_audit))
        self.assertNotIn(data["temporary_password"], str(school_audit))

    def test_student_accounts_and_parent_link(self):
        self.setup_school()
        self.store.create(self.school_id, "classes", {"name": "7A"}, "7a")
        self.store.create(self.school_id, "students", {"name": "Synthetic pupil", "class_id": "7a"}, "pupil-a")
        payload = {"name": "Demo Pupil", "role": "student", "student_id": "pupil-a"}
        pupil = self.principal.post("/api/staff", headers=H, json=payload)
        self.assertEqual(pupil.status_code, 201, pupil.text)
        self.assertEqual(pupil.json()["user"]["student_id"], "pupil-a")
        dup = self.principal.post("/api/staff", headers=H, json=payload)
        self.assertEqual(dup.status_code, 409)
        parent = self.principal.post("/api/staff", headers=H, json={
            "name": "Example Guardian", "role": "parent", "parent_student_ids": ["pupil-a"],
        })
        self.assertEqual(parent.status_code, 201, parent.text)
        self.assertEqual(parent.json()["user"]["parent_student_ids"], ["pupil-a"])
        self.assertFalse(can_class(parent.json()["user"], "7a"))
        alien = self.principal.post("/api/staff", headers=H, json={
            "name": "Other Guardian", "role": "parent", "parent_student_ids": ["unlinked"],
        })
        self.assertEqual(alien.status_code, 422)

    def test_duplicate_approval_concurrent_one_succeeds(self):
        self.assertEqual(self.login(self.admin, "synthetic.admin", ADMIN_PASS).status_code, 200)
        self.assertEqual(self.change(self.admin, ADMIN_PASS, ADMIN_NEW).status_code, 200)
        r1 = self.admin.post("/api/registrations", headers=H, json=REG).json()["id"]
        r2 = self.admin.post("/api/registrations", headers=H, json={
            **REG, "name": "Second Model School", "udise_code": "12345678902",
            "email": "second@example.invalid",
        }).json()["id"]
        session = self.admin.cookies.get("one_session")

        def approval(registration_id):
            with TestClient(self.app) as client:
                client.cookies.set("one_session", session)
                return client.post(f"/api/admin/registrations/{registration_id}/approve", headers=H).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses = list(pool.map(approval, [r1, r2]))
        self.assertCountEqual(statuses, [200, 409])
        self.assertEqual(len(self.store.list(GLOBAL, "schools")), 1)
        self.assertEqual(len([row for row in self.store.list(GLOBAL, "registrations") if row["status"] == "approved"]), 1)


if __name__ == "__main__":
    unittest.main()
