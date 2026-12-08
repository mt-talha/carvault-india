"""PostgreSQL database connection adapter and connection pool (psycopg3)."""

from __future__ import annotations

import functools
import itertools
import re
from typing import Any, Iterable

import psycopg
from psycopg_pool import ConnectionPool

_SCHEMA_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")


def _validate_schema_name(schema: str) -> str:
    if not _SCHEMA_NAME_RE.match(schema):
        raise ValueError(f"Invalid PostgreSQL schema name: {schema!r}")
    return schema


class HybridRow(dict):
    """Dict row that also supports positional indexing (row[0]) alongside row['col']."""

    def __getitem__(self, key: str | int) -> Any:  # type: ignore[override]
        if isinstance(key, int):
            if key >= 0:
                try:
                    return next(itertools.islice(self.values(), key, None))
                except StopIteration as exc:
                    raise IndexError("row index out of range") from exc
            return list(self.values())[key]
        return super().__getitem__(key)


def _hybrid_row_factory(cursor: Any):
    if cursor.description is None:
        return None
    cols = [d.name for d in cursor.description]

    def _make_row(values: tuple[Any, ...]) -> HybridRow:
        return HybridRow(zip(cols, values))

    return _make_row


@functools.lru_cache(maxsize=512)
def translate_qmark_sql(sql: str) -> str:
    """Convert '?' placeholders outside quotes to '%s' and escape literal '%'."""
    out: list[str] = []
    in_single = False
    in_double = False
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'" and not in_double:
            if in_single and i + 1 < n and sql[i + 1] == "'":
                out.append("''")
                i += 2
                continue
            in_single = not in_single
            out.append(ch)
        elif ch == '"' and not in_single:
            in_double = not in_double
            out.append(ch)
        elif ch == "?" and not in_single and not in_double:
            out.append("%s")
        elif ch == "%":
            out.append("%%")
        else:
            out.append(ch)
        i += 1
    return "".join(out)


class PgCursorWrapper:
    """Thin cursor wrapper exposing fetchone/fetchall/rowcount/lastrowid."""

    def __init__(self, cur: Any, lastrowid: int | None = None) -> None:
        self._cur = cur
        self.lastrowid = lastrowid

    @property
    def rowcount(self) -> int:
        return self._cur.rowcount

    def fetchone(self) -> HybridRow | None:
        return self._cur.fetchone()

    def fetchall(self) -> list[HybridRow]:
        return self._cur.fetchall()


class PgConnectionAdapter:
    """Connection wrapper around a psycopg3 connection (pooled or standalone)."""

    def __init__(self, raw_conn: psycopg.Connection[Any], pool: ConnectionPool | None = None) -> None:
        self._raw = raw_conn
        self._pool = pool
        self._closed = False
        self._tx_depth = 0

    def execute(self, sql: str, params: Iterable[Any] | None = None) -> PgCursorWrapper:
        cur = self._raw.cursor(row_factory=_hybrid_row_factory)
        param_tuple = tuple(params) if params is not None else ()
        if not param_tuple:
            cur.execute(sql)
        else:
            pg_sql = translate_qmark_sql(sql)
            cur.execute(pg_sql, param_tuple)
        lastrowid = None
        stripped = sql.lstrip().upper()
        if stripped.startswith("INSERT ") and "RETURNING" in stripped:
            row = cur.fetchone()
            if row is not None:
                lastrowid = row[0]
        return PgCursorWrapper(cur, lastrowid=lastrowid)

    def executemany(self, sql: str, seq_of_params: Iterable[Iterable[Any]]) -> None:
        rows = [tuple(p) for p in seq_of_params]
        if not rows:
            return
        pg_sql = translate_qmark_sql(sql)
        with self._raw.cursor() as cur:
            cur.executemany(pg_sql, rows)

    def executescript(self, sql_script: str) -> None:
        with self._raw.cursor() as cur:
            cur.execute(sql_script)
        self._raw.commit()

    def commit(self) -> None:
        self._raw.commit()

    def rollback(self) -> None:
        self._raw.rollback()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            if not self._raw.closed:
                self._raw.rollback()
        except Exception:
            pass
        if self._pool is not None:
            self._pool.putconn(self._raw)
        else:
            self._raw.close()

    def __enter__(self) -> PgConnectionAdapter:
        self._tx_depth += 1
        return self

    def __exit__(self, exc_type: Any, _exc: Any, _tb: Any) -> None:
        self._tx_depth = max(0, self._tx_depth - 1)
        if self._tx_depth == 0:
            if exc_type is None:
                self._raw.commit()
            else:
                self._raw.rollback()


DbConnection = PgConnectionAdapter


def create_pg_pool(
    database_url: str,
    *,
    min_size: int = 2,
    max_size: int = 20,
    schema: str | None = None,
) -> ConnectionPool:
    kwargs: dict[str, Any] | None = None
    if schema:
        safe_schema = _validate_schema_name(schema)
        kwargs = {"options": f"-c search_path={safe_schema},public"}
    return ConnectionPool(
        conninfo=database_url,
        kwargs=kwargs,
        min_size=min_size,
        max_size=max_size,
        check=ConnectionPool.check_connection,
        open=True,
    )


def acquire_from_pool(pool: ConnectionPool) -> PgConnectionAdapter:
    return PgConnectionAdapter(pool.getconn(), pool=pool)


def connect_postgres(database_url: str, *, schema: str | None = None) -> PgConnectionAdapter:
    if schema:
        safe_schema = _validate_schema_name(schema)
        raw = psycopg.connect(database_url, options=f"-c search_path={safe_schema},public")
    else:
        raw = psycopg.connect(database_url)
    return PgConnectionAdapter(raw)
