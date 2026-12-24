"""Small tenant-scoped, conditional document store for SQLite or DynamoDB.

The live app uses DynamoDB; SQLite is the local development/test adapter.
All callers supply an already-authorized scope and an internal collection name.
Document revisions prevent lost updates. No data-store API uses scans in Dynamo.
"""
from __future__ import annotations

import copy
import datetime as dt
import json
import os
import sqlite3
import threading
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


class DynamoStore(Store):
    """Production store with strongly consistent reads and revision conditions."""

    def __init__(self, table_name: str, client=None):
        if not table_name:
            raise ValueError("table name required")
        if client is None:
            import boto3
            from botocore.config import Config
            client = boto3.client("dynamodb", config=Config(
                connect_timeout=3, read_timeout=8,
                retries={"max_attempts": 3, "mode": "standard"},
            ))
        self.table_name = table_name
        self.client = client

    @staticmethod
    def _key(pk, sk):
        return {"pk": {"S": pk}, "sk": {"S": sk}}

    @staticmethod
    def _item(pk, doc):
        item = {**DynamoStore._key(pk, doc["id"]),
                "version": {"N": str(doc["version"])},
                "payload": {"S": json_doc(doc)}}
        expiry = doc.get("expires_at") if pk in {partition(GLOBAL, "sessions"), partition(GLOBAL, "rate_limits")} else None
        if isinstance(expiry, int):
            item["expires_at"] = {"N": str(expiry)}
        return item

    @staticmethod
    def _decode(item):
        return json.loads(item["payload"]["S"]) if item else None

    @staticmethod
    def _classify(exc):
        response = getattr(exc, "response", {})
        error = response.get("Error", {}).get("Code")
        if error == "ConditionalCheckFailedException":
            return Conflict("record has changed or already exists")
        if error == "TransactionCanceledException":
            reasons = response.get("CancellationReasons") or []
            if any(r.get("Code") in {"ConditionalCheckFailed", "TransactionConflict"} for r in reasons):
                return Conflict("record has changed or already exists")
            if any(r.get("Code") not in {"None", "ConditionalCheckFailed", "TransactionConflict"} for r in reasons):
                return StoreUnavailable("storage temporarily unavailable")
            # A transaction cancellation without per-operation reason may be a
            # conditional race; callers can retry a bounded number of times.
            return Conflict("transaction cancelled; refresh and retry")
        return StoreUnavailable("storage temporarily unavailable")

    def get(self, scope, collection, id):
        try:
            response = self.client.get_item(TableName=self.table_name,
                                            Key=self._key(partition(scope, collection), valid_id(id)),
                                            ConsistentRead=True)
            return self._decode(response.get("Item"))
        except (ValueError, StoreError):
            raise
        except Exception as exc:
            raise self._classify(exc) from exc

    def list(self, scope, collection):
        query = {"TableName": self.table_name,
                 "KeyConditionExpression": "pk = :partition",
                 "ExpressionAttributeValues": {":partition": {"S": partition(scope, collection)}},
                 "ConsistentRead": True}
        results = []
        try:
            while True:
                page = self.client.query(**query)
                results.extend(self._decode(item) for item in page.get("Items", []))
                key = page.get("LastEvaluatedKey")
                if not key:
                    return results
                query["ExclusiveStartKey"] = key
        except (ValueError, StoreError):
            raise
        except Exception as exc:
            raise self._classify(exc) from exc

    def create(self, scope, collection, doc, id=None):
        result = new_doc(doc, id)
        try:
            self.client.put_item(
                TableName=self.table_name, Item=self._item(partition(scope, collection), result),
                ConditionExpression="attribute_not_exists(pk)",
            )
            return result
        except Exception as exc:
            raise self._classify(exc) from exc

    def update(self, scope, collection, id, changes, expected_version=None):
        # Even a blind patch is a read-modify-CAS, with bounded retry.
        attempts = 1 if expected_version is not None else 5
        for attempt in range(attempts):
            previous = self.get(scope, collection, id)
            if previous is None:
                raise NotFound("record not found")
            result = changed_doc(previous, changes, expected_version)
            try:
                self.client.put_item(
                    TableName=self.table_name, Item=self._item(partition(scope, collection), result),
                    ConditionExpression="#v = :previous", ExpressionAttributeNames={"#v": "version"},
                    ExpressionAttributeValues={":previous": {"N": str(previous["version"])}},
                )
                return result
            except Exception as exc:
                mapped = self._classify(exc)
                if not isinstance(mapped, Conflict) or attempt == attempts - 1:
                    raise mapped from exc
        raise Conflict("record has changed; refresh and retry")

    def delete(self, scope, collection, id):
        try:
            self.client.delete_item(
                TableName=self.table_name, Key=self._key(partition(scope, collection), valid_id(id)),
            )
        except Exception as exc:
            raise self._classify(exc) from exc

    def transact(self, operations: list[dict]) -> list[dict | None]:
        validate_ops(operations)
        items, results = [], []
        for op in operations:
            pk, sk = partition(op["scope"], op["collection"]), op["id"]
            if op["op"] == "create":
                result = new_doc(op["doc"], sk)
                items.append({"Put": {
                    "TableName": self.table_name, "Item": self._item(pk, result),
                    "ConditionExpression": "attribute_not_exists(pk)",
                }})
            elif op["op"] == "update":
                previous = self.get(op["scope"], op["collection"], sk)
                if previous is None:
                    raise NotFound("record not found")
                result = changed_doc(previous, op["changes"], op.get("expected_version"))
                items.append({"Put": {
                    "TableName": self.table_name, "Item": self._item(pk, result),
                    "ConditionExpression": "#v = :previous",
                    "ExpressionAttributeNames": {"#v": "version"},
                    "ExpressionAttributeValues": {":previous": {"N": str(previous["version"])}},
                }})
            else:
                params = {"TableName": self.table_name, "Key": self._key(pk, sk)}
                expected = op.get("expected_version")
                if expected is not None:
                    params.update(ConditionExpression="#v = :previous",
                                  ExpressionAttributeNames={"#v": "version"},
                                  ExpressionAttributeValues={":previous": {"N": str(expected)}})
                items.append({"Delete": params})
                result = None
            results.append(result)
        try:
            self.client.transact_write_items(TransactItems=items)
            return results
        except Exception as exc:
            raise self._classify(exc) from exc


def init_store() -> Store:
    """Select persistent DynamoDB in AWS, SQLite only in local environments."""
    table = os.getenv("ONE_TABLE", "").strip()
    if table:
        return DynamoStore(table)
    if os.getenv("AWS_LAMBDA_FUNCTION_NAME"):
        raise RuntimeError("ONE_TABLE is required in Lambda; ephemeral storage is unsafe")
    path = os.getenv("ONE_DB") or os.getenv("ONE_DB_PATH") or "data/one.db"
    return SQLiteStore(path)
