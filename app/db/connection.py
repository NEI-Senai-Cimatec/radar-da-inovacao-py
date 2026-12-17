"""Conexão unificada SQLite + PostgreSQL com tradução de placeholders '?' / ':name'."""
from __future__ import annotations

import logging
import queue
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from app.config import get_settings

try:
    import psycopg
    from psycopg.rows import dict_row
except ImportError:  # pragma: no cover
    psycopg = None
    dict_row = None


def prepare_pg_sql(sql: str, params: Any = None) -> tuple[str, Any]:
    """Converte placeholders '?' e ':nome' para '%s' / '%(nome)s' do psycopg sem afetar literais ou '::tipo'."""
    out: list[str] = []
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'":
            j = i + 1
            while j < n:
                if sql[j] == "'":
                    if j + 1 < n and sql[j + 1] == "'":
                        j += 2
                        continue
                    break
                j += 1
            end = j if j < n else n - 1
            out.append(sql[i : end + 1].replace("%", "%%"))
            i = end + 1
            continue
        if ch == "?":
            out.append("%s")
            i += 1
            continue
        prev_ok = i > 0 and sql[i - 1] != ":" and not (sql[i - 1].isalnum() or sql[i - 1] == "_")
        next_ok = (i + 1 < n) and (sql[i + 1].isalpha() or sql[i + 1] == "_")
        if ch == ":" and prev_ok and next_ok:
            j = i + 1
            while j < n and (sql[j].isalnum() or sql[j] == "_"):
                j += 1
            name = sql[i + 1 : j]
            out.append(f"%({name})s")
            i = j
            continue
        out.append(ch)
        i += 1
    return "".join(out), params


class Database:
    """Abstração thread-safe sobre SQLite local ou PostgreSQL via DATABASE_URL."""

    def __init__(self, db_path: str | None = None, database_url: str | None = None) -> None:
        settings = get_settings()
        self.db_path = db_path or settings["db_path"]
        self.database_url = (database_url if database_url is not None else settings["database_url"]) or ""
        self.is_postgres = bool(self.database_url.strip())
        self._lock = threading.RLock()
        self._pg_pool: queue.LifoQueue[Any] = queue.LifoQueue(maxsize=4)

    def _borrow_pg_conn(self) -> Any:
        while True:
            try:
                conn = self._pg_pool.get_nowait()
            except queue.Empty:
                break
            if not getattr(conn, "closed", False) and not getattr(conn, "broken", False):
                return conn
            try:
                conn.close()
            except Exception:
                pass
        return psycopg.connect(
            self.database_url,
            row_factory=dict_row,
            connect_timeout=4,
            prepare_threshold=None,
        )

    def _return_pg_conn(self, conn: Any) -> None:
        if getattr(conn, "closed", False) or getattr(conn, "broken", False):
            try:
                conn.close()
            except Exception:
                pass
            return
        try:
            self._pg_pool.put_nowait(conn)
        except queue.Full:
            try:
                conn.close()
            except Exception:
                pass

    @contextmanager
    def connect(self) -> Iterator[Any]:
        if self.is_postgres:
            if psycopg is None:
                raise RuntimeError("psycopg não instalado para conexão PostgreSQL.")
            conn = self._borrow_pg_conn()
            try:
                yield conn
                conn.commit()
            except Exception:
                try:
                    conn.rollback()
                except Exception:
                    pass
                try:
                    conn.close()
                except Exception:
                    pass
                raise
            else:
                self._return_pg_conn(conn)
        else:
            with self._lock:
                if self.db_path and self.db_path != ":memory:":
                    Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
                conn = sqlite3.connect(self.db_path, timeout=30.0, check_same_thread=False)
                conn.row_factory = sqlite3.Row
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute("PRAGMA busy_timeout=15000")
                try:
                    yield conn
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise
                finally:
                    conn.close()

    def _run_sql(self, cur: Any, sql: str, params: Any = None) -> None:
        if self.is_postgres:
            pg_sql, pg_params = prepare_pg_sql(sql, params)
            cur.execute(pg_sql, pg_params or () if not isinstance(pg_params, dict) else pg_params)
        else:
            if params is None:
                cur.execute(sql)
            else:
                cur.execute(sql, params)

    def query(self, sql: str, params: Any = None) -> list[dict[str, Any]]:
        with self.connect() as conn:
            cur = conn.cursor()
            self._run_sql(cur, sql, params)
            rows = cur.fetchall()
            if self.is_postgres:
                return [dict(r) for r in rows]
            return [dict(zip([col[0] for col in cur.description], row)) if not isinstance(row, sqlite3.Row) else dict(row) for row in rows]

    def execute(self, sql: str, params: Any = None) -> int:
        with self.connect() as conn:
            cur = conn.cursor()
            self._run_sql(cur, sql, params)
            return int(cur.rowcount if cur.rowcount is not None and cur.rowcount >= 0 else 0)

    def executescript(self, sql_script: str) -> None:
        with self.connect() as conn:
            if self.is_postgres:
                cur = conn.cursor()
                for stmt in sql_script.split(";"):
                    s = stmt.strip()
                    if s:
                        cur.execute(s)
            else:
                conn.executescript(sql_script)

    def list_columns(self, table_name: str) -> list[str]:
        if self.is_postgres:
            rows = self.query(
                "SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' AND table_name = ? ORDER BY ordinal_position",
                [table_name],
            )
            return [r["column_name"] for r in rows]
        rows = self.query(f"PRAGMA table_info({table_name})")
        return [r["name"] for r in rows]


_DEFAULT_DB: Database | None = None
_DEFAULT_DB_LOCK = threading.Lock()


def get_db() -> Database:
    global _DEFAULT_DB
    if _DEFAULT_DB is None:
        with _DEFAULT_DB_LOCK:
            if _DEFAULT_DB is None:
                db = Database()
                from app.db.schema import init_database

                try:
                    init_database(db)
                except Exception as exc:
                    if not db.is_postgres:
                        raise
                    logging.getLogger(__name__).warning(
                        "PostgreSQL inacessível (%s); usando SQLite local como fallback.", exc
                    )
                    db = Database(database_url="")
                    init_database(db)
                _DEFAULT_DB = db
    return _DEFAULT_DB
