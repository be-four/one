"""Tenant-scoped conditional document store for PostgreSQL or local SQLite.

Hosted deployments must use persistent PostgreSQL. All callers provide an
already-authorized scope, and revisions prevent lost updates.
"""
from __future__ import annotations

import copy
import datetime as dt
import json
import os
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import quote


class StoreError(RuntimeError):
    """Base storage error."""


class Conflict(StoreError):
    """Duplicate identity or concurrent modification."""


class NotFound(StoreError):
    """Record does not exist."""


class StoreUnavailable(StoreError):
    """Unexpected transient storage problem."""


GLOBAL = "platform"
_META = {"id", "version", "created_at", "updated_at"}


def utcnow() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def partition(scope: str, collection: str) -> str:
    if not isinstance(scope, str) or not scope or not isinstance(collection, str) or not collection:
        raise ValueError("scope and collection are required")
    return f"{quote(scope, safe='')}#{quote(collection, safe='')}"


def valid_id(value: str) -> str:
    if not isinstance(value, str) or not value or len(value.encode("utf-8")) > 1024:
        raise ValueError("invalid document identifier")
    return value


def json_doc(value: dict) -> str:
    """Use a JSON envelope to preserve ordinary Python/JSON numeric values."""
    if not isinstance(value, dict):
        raise ValueError("document must be a JSON object")
    encoded = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    if len(encoded.encode("utf-8")) > 360 * 1024:
        raise ValueError("document exceeds storage size limit")
    return encoded


def new_doc(doc: dict, id: str | None = None) -> dict:
    ident = valid_id(id if id is not None else str(uuid.uuid4()))
    stamp = utcnow()
    result = {k: copy.deepcopy(v) for k, v in doc.items() if k not in _META}
    result.update(id=ident, version=1, created_at=stamp, updated_at=stamp)
    json_doc(result)
    return result


def changed_doc(existing: dict, changes: dict, expected_version: int | None = None) -> dict:
    if expected_version is not None and existing["version"] != expected_version:
        raise Conflict("record has changed; refresh and retry")
    result = copy.deepcopy(existing)
    result.update({k: copy.deepcopy(v) for k, v in changes.items() if k not in _META})
    result["version"] = existing["version"] + 1
    result["updated_at"] = utcnow()
    json_doc(result)
    return result


class Store:
    """Interface used by routers; concrete adapters implement the same semantics."""

    def get(self, scope: str, collection: str, id: str) -> dict | None:
        raise NotImplementedError

    def list(self, scope: str, collection: str) -> list[dict]:
        raise NotImplementedError

    def create(self, scope: str, collection: str, doc: dict, id: str | None = None) -> dict:
        raise NotImplementedError

    def update(self, scope: str, collection: str, id: str, changes: dict,
               expected_version: int | None = None) -> dict:
        raise NotImplementedError

    def delete(self, scope: str, collection: str, id: str) -> None:
        raise NotImplementedError

    def transact(self, operations: list[dict]) -> list[dict | None]:
        """Atomic create/update/delete operations. Every key can occur once.

        Each op: {op,scope,collection,id,doc} for create,
        {op,scope,collection,id,changes,expected_version?} for update,
        {op,scope,collection,id,expected_version?} for delete.
        Returns affected documents (None for deletes).
        """
        raise NotImplementedError

    def close(self) -> None:
        pass


class SQLiteStore(Store):
    def __init__(self, path: str | os.PathLike = ":memory:"):
        self.path = os.fspath(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            # Ensure DB and initial WAL mode starts private before sqlite opens it.
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT, 0o600)
            os.close(fd)
            try:
                os.chmod(self.path, 0o600)
            except OSError:
                pass
        self._lock = threading.RLock()
        self._db = sqlite3.connect(self.path, timeout=15, isolation_level=None,
                                   check_same_thread=False)
        self._db.execute("PRAGMA busy_timeout=15000")
        if self.path != ":memory:":
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA synchronous=FULL")
        self._db.execute("""
            CREATE TABLE IF NOT EXISTS documents (
                pk TEXT NOT NULL,
                sk TEXT NOT NULL,
                version INTEGER NOT NULL,
                payload TEXT NOT NULL,
                expires_at INTEGER,
                PRIMARY KEY(pk,sk)
            )
        """)
        self._db.execute("CREATE INDEX IF NOT EXISTS documents_expiry ON documents(expires_at)")
        # Preserve user-only ownership on local sensitive DB files.
        if self.path != ":memory:":
            try:
                os.chmod(self.path, 0o600)
            except OSError:
                pass

    def _get(self, pk: str, sk: str) -> dict | None:
        row = self._db.execute("SELECT payload FROM documents WHERE pk=? AND sk=?",
                               (pk, sk)).fetchone()
        return json.loads(row[0]) if row else None

    def get(self, scope: str, collection: str, id: str) -> dict | None:
        with self._lock:
            return self._get(partition(scope, collection), valid_id(id))

    def list(self, scope: str, collection: str) -> list[dict]:
        with self._lock:
            rows = self._db.execute("SELECT payload FROM documents WHERE pk=? ORDER BY sk",
                                    (partition(scope, collection),)).fetchall()
            return [json.loads(row[0]) for row in rows]

    def _insert(self, pk: str, doc: dict):
        expiry = doc.get("expires_at") if pk in {partition(GLOBAL, "sessions"), partition(GLOBAL, "rate_limits")} else None
        self._db.execute("INSERT INTO documents VALUES (?,?,?,?,?)",
                         (pk, doc["id"], doc["version"], json_doc(doc),
                          expiry if isinstance(expiry, int) else None))

    def _replace(self, pk: str, doc: dict, previous_version: int):
        expiry = doc.get("expires_at") if pk in {partition(GLOBAL, "sessions"), partition(GLOBAL, "rate_limits")} else None
        cursor = self._db.execute(
            "UPDATE documents SET version=?, payload=?, expires_at=? WHERE pk=? AND sk=? AND version=?",
            (doc["version"], json_doc(doc), expiry if isinstance(expiry, int) else None,
             pk, doc["id"], previous_version),
        )
        if cursor.rowcount != 1:
            raise Conflict("record has changed; refresh and retry")

    def create(self, scope: str, collection: str, doc: dict, id: str | None = None) -> dict:
        result = self.transact([{"op": "create", "scope": scope, "collection": collection,
                                 "id": id or str(uuid.uuid4()), "doc": doc}])
        return result[0]

    def update(self, scope: str, collection: str, id: str, changes: dict,
               expected_version: int | None = None) -> dict:
        return self.transact([{"op": "update", "scope": scope, "collection": collection,
                               "id": id, "changes": changes,
                               "expected_version": expected_version}])[0]

    def delete(self, scope: str, collection: str, id: str) -> None:
        self.transact([{"op": "delete", "scope": scope, "collection": collection, "id": id}])

    def transact(self, operations: list[dict]) -> list[dict | None]:
        validate_ops(operations)
        with self._lock:
            results = []
            self._db.execute("BEGIN IMMEDIATE")
            try:
                for op in operations:
                    pk, sk = partition(op["scope"], op["collection"]), valid_id(op["id"])
                    before = self._get(pk, sk)
                    if op["op"] == "create":
                        if before is not None:
                            raise Conflict("record already exists")
                        result = new_doc(op["doc"], sk)
                        self._insert(pk, result)
                    elif op["op"] == "update":
                        if before is None:
                            raise NotFound("record not found")
                        result = changed_doc(before, op["changes"], op.get("expected_version"))
                        self._replace(pk, result, before["version"])
                    else:
                        expected = op.get("expected_version")
                        if expected is not None and (before is None or before["version"] != expected):
                            raise Conflict("record has changed; refresh and retry")
                        self._db.execute("DELETE FROM documents WHERE pk=? AND sk=?", (pk, sk))
                        result = None
                    results.append(result)
                # Keep only expiring records that are still useful; expiration
                # remains checked at read time independent of this maintenance.
                self._db.execute("DELETE FROM documents WHERE expires_at IS NOT NULL AND expires_at < unixepoch()-86400")
                self._db.execute("COMMIT")
                return results
            except sqlite3.IntegrityError as exc:
                self._db.execute("ROLLBACK")
                raise Conflict("record already exists") from exc
            except Exception:
                self._db.execute("ROLLBACK")
                raise

    def close(self):
        with self._lock:
            self._db.close()


def validate_ops(operations: list[dict]):
    if not operations or len(operations) > 100:
        raise ValueError("transaction requires 1–100 operations")
    keys = set()
    for op in operations:
        if op.get("op") not in {"create", "update", "delete"}:
            raise ValueError("unsupported operation")
        key = (partition(op["scope"], op["collection"]), valid_id(op["id"]))
        if key in keys:
            raise ValueError("a transaction cannot target a document twice")
        keys.add(key)


def is_vercel() -> bool:
    return os.getenv("VERCEL", "").strip().lower() in {"1", "true", "yes"}


def expiry_for(pk: str, doc: dict) -> int | None:
    # Business records are never expired just because they contain a date field.
    if pk not in {partition(GLOBAL, "sessions"), partition(GLOBAL, "rate_limits")}:
        return None
    value = doc.get("expires_at")
    return value if type(value) is int else None


class PostgresStore(Store):
    """Durable Neon-compatible adapter using a small, warm-instance pool.

    The database owns transaction atomicity and row locks. Connections are not
    shared concurrently between threads; server-side prepared statement caching
    is disabled for compatibility with Neon/PgBouncer transaction pooling.
    """

    def __init__(self, dsn: str):
        if not dsn:
            raise RuntimeError("Persistent database connection is required")
        import psycopg
        from psycopg.conninfo import conninfo_to_dict, make_conninfo
        from psycopg_pool import ConnectionPool, PoolTimeout

        self._psycopg = psycopg
        self._pool_timeout = PoolTimeout
        self._maintenance_lock = threading.Lock()
        self._next_maintenance = 0.0
        try:
            params = conninfo_to_dict(dsn)
            # Vercel-hosted databases require TLS. Do not accept a DSN that
            # explicitly disables encryption, falls back to clear text, etc.
            if is_vercel():
                if params.get("sslmode", "require") not in {"require", "verify-ca", "verify-full"}:
                    raise RuntimeError("An encrypted database connection is required")
                params.setdefault("sslmode", "require")
            params["connect_timeout"] = "5"
            params.setdefault("application_name", "one-school")
            self._pool = ConnectionPool(
                make_conninfo(**params), kwargs={"autocommit": True, "prepare_threshold": None},
                min_size=0, max_size=4, timeout=8, max_idle=60, max_lifetime=300,
                reconnect_timeout=8, open=False, name="one-db",
            )
            self._pool.open()
        except (psycopg.Error, ValueError):
            raise RuntimeError("Database connection configuration is invalid") from None
        try:
            self._initialize_schema()
        except Exception:
            self.close()
            raise

    def _classify(self, error):
        if isinstance(error, self._psycopg.Error):
            if error.sqlstate in {"23505", "40001", "40P01", "55P03"}:
                return Conflict("record has changed or already exists; refresh and retry")
        return StoreUnavailable("storage temporarily unavailable")

    def _initialize_schema(self):
        try:
            with self._pool.connection() as conn:
                with conn.transaction():
                    # Concurrent cold starts may encounter a fresh database.
                    # A transaction-level advisory lock is safe with pooled
                    # connections and releases automatically on rollback.
                    conn.execute("SELECT pg_advisory_xact_lock(7270468202601)")
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS public.one_documents (
                            pk TEXT NOT NULL,
                            sk TEXT NOT NULL,
                            version BIGINT NOT NULL CHECK (version > 0),
                            payload TEXT NOT NULL,
                            expires_at BIGINT,
                            PRIMARY KEY (pk, sk)
                        )
                    """)
                    conn.execute("""
                        CREATE INDEX IF NOT EXISTS one_documents_expiry
                        ON public.one_documents (expires_at)
                        WHERE expires_at IS NOT NULL
                    """)
        except (self._psycopg.Error, self._pool_timeout) as exc:
            raise self._classify(exc) from None

    @staticmethod
    def _get(conn, pk: str, sk: str, *, lock=False):
        query = "SELECT payload FROM public.one_documents WHERE pk=%s AND sk=%s"
        if lock:
            query += " FOR UPDATE"
        row = conn.execute(query, (pk, sk)).fetchone()
        return json.loads(row[0]) if row else None

    def get(self, scope, collection, id):
        pk, sk = partition(scope, collection), valid_id(id)
        try:
            with self._pool.connection() as conn:
                return self._get(conn, pk, sk)
        except (self._psycopg.Error, self._pool_timeout) as exc:
            raise self._classify(exc) from None

    def list(self, scope, collection):
        pk = partition(scope, collection)
        try:
            with self._pool.connection() as conn:
                rows = conn.execute(
                    "SELECT payload FROM public.one_documents WHERE pk=%s ORDER BY sk", (pk,)
                ).fetchall()
                return [json.loads(row[0]) for row in rows]
        except (self._psycopg.Error, self._pool_timeout) as exc:
            raise self._classify(exc) from None

    def create(self, scope, collection, doc, id=None):
        return self.transact([{"op": "create", "scope": scope, "collection": collection,
                               "id": id if id is not None else str(uuid.uuid4()), "doc": doc}])[0]

    def update(self, scope, collection, id, changes, expected_version=None):
        return self.transact([{"op": "update", "scope": scope, "collection": collection,
                               "id": id, "changes": changes,
                               "expected_version": expected_version}])[0]

    def delete(self, scope, collection, id):
        self.transact([{"op": "delete", "scope": scope, "collection": collection, "id": id}])

    def transact(self, operations):
        validate_ops(operations)
        results = [None] * len(operations)
        # Acquire locks in a stable order to avoid opposite-order deadlocks.
        # Preserve result ordering expected by existing router callers.
        ordered = sorted(enumerate(operations),
                         key=lambda op: (partition(op[1]["scope"], op[1]["collection"]), op[1]["id"]))
        try:
            with self._pool.connection() as conn:
                with conn.transaction():
                    for index, op in ordered:
                        pk, sk = partition(op["scope"], op["collection"]), valid_id(op["id"])
                        if op["op"] == "create":
                            result = new_doc(op["doc"], sk)
                            cursor = conn.execute(
                                """INSERT INTO public.one_documents(pk,sk,version,payload,expires_at)
                                   VALUES (%s,%s,%s,%s,%s) ON CONFLICT(pk,sk) DO NOTHING""",
                                (pk, sk, result["version"], json_doc(result), expiry_for(pk, result)),
                            )
                            if cursor.rowcount != 1:
                                raise Conflict("record already exists")
                        elif op["op"] == "update":
                            before = self._get(conn, pk, sk, lock=True)
                            if before is None:
                                raise NotFound("record not found")
                            result = changed_doc(before, op["changes"], op.get("expected_version"))
                            cursor = conn.execute(
                                """UPDATE public.one_documents SET version=%s,payload=%s,expires_at=%s
                                   WHERE pk=%s AND sk=%s AND version=%s""",
                                (result["version"], json_doc(result), expiry_for(pk, result),
                                 pk, sk, before["version"]),
                            )
                            if cursor.rowcount != 1:
                                raise Conflict("record has changed; refresh and retry")
                        else:
                            expected = op.get("expected_version")
                            if expected is None:
                                conn.execute("DELETE FROM public.one_documents WHERE pk=%s AND sk=%s", (pk, sk))
                            else:
                                cursor = conn.execute(
                                    "DELETE FROM public.one_documents WHERE pk=%s AND sk=%s AND version=%s",
                                    (pk, sk, expected),
                                )
                                if cursor.rowcount != 1:
                                    raise Conflict("record has changed; refresh and retry")
                            result = None
                        results[index] = result
                # Best-effort, bounded TTL cleanup runs after the mutation has
                # committed, so a cleanup problem cannot roll back the write.
                self._maintain(conn)
            return results
        except (self._psycopg.Error, self._pool_timeout) as exc:
            raise self._classify(exc) from None

    def _maintain(self, conn):
        now = time.monotonic()
        if now < self._next_maintenance or not self._maintenance_lock.acquire(blocking=False):
            return
        try:
            if now < self._next_maintenance:
                return
            self._next_maintenance = now + 60
            cutoff = int(time.time()) - 86400
            try:
                with conn.transaction():
                    conn.execute(
                        """DELETE FROM public.one_documents AS target
                           USING (SELECT pk,sk FROM public.one_documents
                                  WHERE expires_at IS NOT NULL AND expires_at < %s
                                  ORDER BY expires_at LIMIT 250 FOR UPDATE SKIP LOCKED) AS expired
                           WHERE target.pk=expired.pk AND target.sk=expired.sk""", (cutoff,)
                    )
            except self._psycopg.Error:
                # Session validity is checked at auth time, independently of
                # physical expiry cleanup. Retry on a later request.
                pass
        finally:
            self._maintenance_lock.release()

    def close(self):
        self._pool.close()


def init_store() -> Store:
    """Hosted environments fail closed unless persistent PostgreSQL is configured."""
    dsn = (os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL") or "").strip()
    if dsn:
        return PostgresStore(dsn)
    if is_vercel() or os.getenv("AWS_LAMBDA_FUNCTION_NAME"):
        raise RuntimeError("DATABASE_URL is required in hosted deployments; local storage is unsafe")
    path = os.getenv("ONE_DB") or os.getenv("ONE_DB_PATH") or "data/one.db"
    return SQLiteStore(path)
