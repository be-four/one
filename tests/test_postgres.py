"""Optional integration tests against a disposable real PostgreSQL database.

Set ONE_TEST_PG_DSN to a dedicated database named one_test* (never production).
The default test run is network-free. A test database can be created locally
with PostgreSQL; Neon-specific connectivity requires separate deployment tests.
"""
import os
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from backend.app.core.auth import bootstrap_admin
from backend.app.core.store import (
    Conflict, NotFound, PostgresStore, GLOBAL, init_store,
)


@pytest.fixture
def postgres_dsn(monkeypatch):
    dsn = os.getenv("ONE_TEST_PG_DSN", "").strip()
    if not dsn:
        pytest.skip("No dedicated ONE_TEST_PG_DSN provided")
    from psycopg.conninfo import conninfo_to_dict
    parsed = conninfo_to_dict(dsn)
    if not parsed.get("dbname", "").startswith("one_test"):
        pytest.fail("ONE_TEST_PG_DSN must target a dedicated one_test* database")
    monkeypatch.delenv("VERCEL", raising=False)
    return dsn


def test_real_postgres_atomicity_and_expiry(postgres_dsn):
    prefix = "synthetic-" + uuid4().hex
    scopes = [prefix + "-a", prefix + "-b"]
    a,b = scopes
    stores = [PostgresStore(postgres_dsn), PostgresStore(postgres_dsn)]
    first,second = stores
    try:
        # Two school scopes can use identical document IDs.
        doc = first.create(a,"students",{"name":"Example A","version":999},"pupil")
        assert doc["version"] == 1
        assert second.get(b,"students","pupil") is None
        second.create(b,"students",{"name":"Example B"},"pupil")
        assert first.get(b,"students","pupil")["name"] == "Example B"
        # Cross-pool reads reflect committed data immediately.
        assert second.update(a,"students","pupil",{"roll_no":"1"},doc["version"])["version"] == 2
        assert first.get(a,"students","pupil")["roll_no"] == "1"
        with pytest.raises(Conflict):
            first.update(a,"students","pupil",{"name":"stale"},doc["version"])
        with pytest.raises(NotFound):
            first.update(a,"students","missing",{"name":"invalid"})
        with pytest.raises(Conflict):
            first.transact([
                {"op":"create","scope":a,"collection":"students","id":"temporary","doc":{"name":"Temp"}},
                {"op":"create","scope":b,"collection":"students","id":"pupil","doc":{"name":"Duplicate"}},
            ])
        assert second.get(a,"students","temporary") is None
        # Return order matches router contract even if sorted lock order differs.
        result = first.transact([
            {"op":"update","scope":b,"collection":"students","id":"pupil","changes":{"roll_no":"2"}},
            {"op":"update","scope":a,"collection":"students","id":"pupil","changes":{"roll_no":"3"}},
        ])
        assert [x["roll_no"] for x in result] == ["2","3"]
        def create(s):
            try:
                s.create(a,"locks",{"winner":True},"single")
                return True
            except Conflict:
                return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(list(pool.map(create, stores))) == [False,True]
        # Independent warm pools concurrently update the same revision.
        version = first.get(a,"students","pupil")["version"]
        def update(s):
            try:
                s.update(a,"students","pupil",{"changed":True},version)
                return True
            except Conflict:
                return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(list(pool.map(update, stores))) == [False,True]
        now = int(time.time())
        first.create(a,"exams",{"expires_at":now-172800},"historic")
        first.create(GLOBAL,"sessions",{"expires_at":now-172800},prefix)
        first.create(GLOBAL,"rate_limits",{"expires_at":now+3600},prefix)
        first._next_maintenance = 0
        first.update(a,"students","pupil",{"name":"Maintenance trigger"})
        assert first.get(GLOBAL,"sessions",prefix) is None
        assert first.get(GLOBAL,"rate_limits",prefix) is not None
        assert first.get(a,"exams","historic") is not None
        assert second.get(a,"students","pupil")["name"] == "Maintenance trigger"
        third = PostgresStore(postgres_dsn)
        try:
            assert third.list(a,"students")[0]["id"] == "pupil"
        finally:
            third.close()
    finally:
        # Only this test run's known synthetic keys are removed.
        for scope,collection,ident in [(a,"students","pupil"),(a,"students","temporary"),
            (a,"locks","single"),(a,"exams","historic"),(b,"students","pupil"),
            (GLOBAL,"sessions",prefix),(GLOBAL,"rate_limits",prefix)]:
            first.delete(scope,collection,ident)
        for s in stores:
            s.close()


def test_real_postgres_concurrent_bootstrap(postgres_dsn, monkeypatch):
    """An explicitly empty, dedicated test DB is required for global admin locks."""
    from backend.app.core.auth import find_user
    monkeypatch.setenv("DATABASE_URL",postgres_dsn)
    monkeypatch.setenv("ONE_ADMIN_USERNAME","synthetic.admin."+uuid4().hex[:10])
    monkeypatch.setenv("ONE_ADMIN_PASSWORD","Synthetic-Disposable-Test-2026!")
    first = init_store()
    second = init_store()
    username = os.environ["ONE_ADMIN_USERNAME"]
    admin_id = None
    try:
        if first.get(GLOBAL,"locks","platform-admin"):
            pytest.skip("Dedicated database already has a platform admin; bootstrap not altered")
        with ThreadPoolExecutor(max_workers=2) as pool:
            a,b = list(pool.map(bootstrap_admin,[first,second]))
        assert a["id"] == b["id"]
        admin_id = a["id"]
        assert a["username"] == username
        assert find_user(first,username)["id"] == admin_id
    finally:
        if admin_id:
            first.delete(GLOBAL,"users",admin_id)
            first.delete(GLOBAL,"usernames",username)
            first.delete(GLOBAL,"locks","platform-admin")
        first.close()
        second.close()


def test_vercel_rejects_unencrypted_postgres(monkeypatch):
    monkeypatch.setenv("VERCEL","1")
    with pytest.raises(RuntimeError,match="encrypted"):
        PostgresStore("postgresql://synthetic:synthetic@localhost/one_test?sslmode=disable")
