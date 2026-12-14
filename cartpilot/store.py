"""SQLite-backed document store + simulation clock.

A deliberately small persistence layer: JSON documents grouped in collections,
plus a key/value table. SQLite keeps the capstone at zero database cost; the
repository interface is narrow enough to swap for Azure Cosmos DB or
Azure Database for PostgreSQL later.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

IST = timezone(timedelta(hours=5, minutes=30), name="IST")


from functools import wraps


def serialized(fn):
    """Serialize related read/modify/write operations in the single-process demo."""
    @wraps(fn)
    def guarded(self, *args, **kwargs):
        with self.store._lock:
            return fn(self, *args, **kwargs)
    return guarded


class Store:
    def __init__(self, path: str):
        self.path = path
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            if path != ":memory:":
                self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS docs (
                    collection TEXT NOT NULL,
                    id TEXT NOT NULL,
                    owner TEXT,
                    data TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (collection, id)
                );
                CREATE INDEX IF NOT EXISTS ix_docs_owner ON docs(collection, owner);
                CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS audit (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    action TEXT NOT NULL,
                    data TEXT NOT NULL,
                    prev_hash TEXT NOT NULL,
                    hash TEXT NOT NULL
                );
                """
            )

    # ------------------------------------------------------------------ docs
    def put(self, collection: str, doc_id: str, data: dict, owner: str | None = None) -> dict:
        with self._lock:
            self._conn.execute(
                "INSERT INTO docs(collection,id,owner,data,updated_at) VALUES(?,?,?,?,?) "
                "ON CONFLICT(collection,id) DO UPDATE SET owner=excluded.owner, data=excluded.data, "
                "updated_at=excluded.updated_at",
                (collection, doc_id, owner, json.dumps(data, default=str), datetime.now(IST).isoformat()),
            )
        return data

    def get(self, collection: str, doc_id: str) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT data FROM docs WHERE collection=? AND id=?", (collection, doc_id)
            ).fetchone()
        return json.loads(row["data"]) if row else None

    def delete(self, collection: str, doc_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM docs WHERE collection=? AND id=?", (collection, doc_id))

    def list(self, collection: str, owner: str | None = None,
             where: Callable[[dict], bool] | None = None) -> list[dict]:
        with self._lock:
            if owner is None:
                rows = self._conn.execute(
                    "SELECT data FROM docs WHERE collection=? ORDER BY id", (collection,)
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT data FROM docs WHERE collection=? AND owner=? ORDER BY id", (collection, owner)
                ).fetchall()
        docs = [json.loads(r["data"]) for r in rows]
        return [d for d in docs if where(d)] if where else docs

    def count(self, collection: str) -> int:
        with self._lock:
            return self._conn.execute(
                "SELECT COUNT(*) AS n FROM docs WHERE collection=?", (collection,)
            ).fetchone()["n"]

    def put_many(self, collection: str, items: Iterable[tuple[str, dict, str | None]]) -> None:
        now = datetime.now(IST).isoformat()
        with self._lock:
            self._conn.execute("BEGIN")
            try:
                self._conn.executemany(
                    "INSERT OR REPLACE INTO docs(collection,id,owner,data,updated_at) VALUES(?,?,?,?,?)",
                    [(collection, i, o, json.dumps(d, default=str), now) for i, d, o in items],
                )
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise

    # -------------------------------------------------------------------- kv
    def kv_get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            row = self._conn.execute("SELECT v FROM kv WHERE k=?", (key,)).fetchone()
        return json.loads(row["v"]) if row else default

    def kv_set(self, key: str, value: Any) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO kv(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                (key, json.dumps(value, default=str)),
            )

    def kv_incr(self, key: str, amount: float = 1) -> float:
        with self._lock:
            value = (self.kv_get(key, 0) or 0) + amount
            self.kv_set(key, value)
            return value

    # ----------------------------------------------------------------- audit
    def audit_append(self, ts: str, actor: str, action: str, data: str, prev_hash: str, digest: str) -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO audit(ts,actor,action,data,prev_hash,hash) VALUES(?,?,?,?,?,?)",
                (ts, actor, action, data, prev_hash, digest),
            )
            return cur.lastrowid

    def audit_last_hash(self) -> str:
        with self._lock:
            row = self._conn.execute("SELECT hash FROM audit ORDER BY seq DESC LIMIT 1").fetchone()
        return row["hash"] if row else "GENESIS"

    def audit_rows(self, limit: int | None = None, ascending: bool = False) -> list[dict]:
        order = "ASC" if ascending else "DESC"
        sql = f"SELECT * FROM audit ORDER BY seq {order}"
        if limit:
            sql += f" LIMIT {int(limit)}"
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql).fetchall()]

    def raw_execute(self, sql: str, params: tuple = ()) -> None:
        """Used only by tests (e.g. to simulate tampering)."""
        with self._lock:
            self._conn.execute(sql, params)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def snapshot(self):
        """Back up a consistent SQLite image, including uncheckpointed WAL data."""
        if self.path == ":memory:":
            return None
        stamp = datetime.now(IST).strftime("%Y%m%d-%H%M%S-%f")
        target = Path(f"{self.path}.before-{stamp}.db")
        with self._lock:
            target.touch(mode=0o600, exist_ok=False)
            dest = sqlite3.connect(target)
            try:
                self._conn.backup(dest)
            finally:
                dest.close()
        return target

    def wipe(self) -> None:
        with self._lock:
            self._conn.executescript("DELETE FROM docs; DELETE FROM kv; DELETE FROM audit;")


class Clock:
    """Wall clock + persisted simulation offset ("time warp" for demos)."""

    def __init__(self, store: Store):
        self.store = store

    @property
    def offset_days(self) -> float:
        return float(self.store.kv_get("clock.offset_days", 0) or 0)

    def advance(self, days: float) -> datetime:
        self.store.kv_set("clock.offset_days", self.offset_days + days)
        return self.now()

    def now(self) -> datetime:
        return datetime.now(IST) + timedelta(days=self.offset_days)

    def today(self):
        return self.now().date()


def parse_dt(value: str) -> datetime:
    dt = datetime.fromisoformat(value)
    return dt if dt.tzinfo else dt.replace(tzinfo=IST)
