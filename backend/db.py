from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from backend.config import db_path

_SCHEMA = '''
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    username TEXT UNIQUE NOT NULL,
    password TEXT NOT NULL,
    display_name TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'operator'
);

CREATE TABLE IF NOT EXISTS yarn_lots (
    id INTEGER PRIMARY KEY,
    lot_code TEXT UNIQUE NOT NULL,
    color_name TEXT NOT NULL,
    fiber_blend TEXT NOT NULL,
    target_twist_cpm REAL NOT NULL,
    moisture_pct REAL NOT NULL,
    colorfast_pending INTEGER NOT NULL DEFAULT 1,
    archived INTEGER NOT NULL DEFAULT 0,
    sale_grade TEXT NOT NULL DEFAULT 'mass',
    upper_meters REAL,
    lower_meters REAL,
    meters_txn_id TEXT,
    vat_code TEXT,
    origin_vat_code TEXT,
    dye_case_closed INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dye_timeline (
    id INTEGER PRIMARY KEY,
    lot_id INTEGER NOT NULL,
    seq INTEGER NOT NULL,
    event_kind TEXT NOT NULL,
    title TEXT NOT NULL,
    detail TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    actor TEXT NOT NULL,
    FOREIGN KEY (lot_id) REFERENCES yarn_lots(id)
);

CREATE TABLE IF NOT EXISTS vat_registry (
    vat_code TEXT PRIMARY KEY,
    capacity_kg REAL NOT NULL,
    valve_feedback_ok INTEGER NOT NULL DEFAULT 1,
    occupied_lot_id INTEGER,
    occupied_since TEXT,
    color_card TEXT
);

CREATE TABLE IF NOT EXISTS tension_readings (
    id INTEGER PRIMARY KEY,
    lot_id INTEGER NOT NULL,
    creel_side TEXT NOT NULL,
    reading_cn REAL,
    captured_at TEXT NOT NULL,
    shift_estimate_used INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS outbound_slips (
    id INTEGER PRIMARY KEY,
    lot_id INTEGER NOT NULL,
    slip_code TEXT UNIQUE NOT NULL,
    twist_printed INTEGER NOT NULL DEFAULT 0,
    twist_value REAL,
    dye_stamp_ok INTEGER NOT NULL DEFAULT 0,
    cone_stamp_ok INTEGER NOT NULL DEFAULT 0,
    signed_at TEXT,
    released INTEGER NOT NULL DEFAULT 0,
    vat_code TEXT
);

CREATE TABLE IF NOT EXISTS vat_hang_rows (
    id INTEGER PRIMARY KEY,
    lot_id INTEGER NOT NULL UNIQUE,
    vat_code TEXT NOT NULL,
    origin_vat_code TEXT NOT NULL,
    created_at TEXT NOT NULL,
    actor TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS vat_hang_slips (
    id INTEGER PRIMARY KEY,
    lot_id INTEGER NOT NULL,
    requested_vat TEXT NOT NULL,
    origin_vat TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'shadow',
    created_at TEXT NOT NULL,
    actor TEXT NOT NULL
);
'''

# 旧库原地补列，避免历史 data/yarncone.db 缺列后静默写坏。
_COLUMN_MIGRATIONS: tuple[tuple[str, str, str], ...] = (
    ("users", "role", "TEXT NOT NULL DEFAULT 'operator'"),
    ("yarn_lots", "origin_vat_code", "TEXT"),
    ("outbound_slips", "vat_code", "TEXT"),
    ("vat_registry", "color_card", "TEXT"),
)


def _connect(path: Path | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(path or db_path(), check_same_thread=False, timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=10000")
    return conn


@contextmanager
def session(path: Path | None = None) -> Iterator[sqlite3.Connection]:
    conn = _connect(path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@contextmanager
def write_session(path: Path | None = None) -> Iterator[sqlite3.Connection]:
    """写事务：BEGIN IMMEDIATE 把并发挂缸串行化，避免双正式行/双占用。"""
    conn = _connect(path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(path: Path | None = None) -> None:
    with session(path) as conn:
        conn.executescript(_SCHEMA)
        for table, column, decl in _COLUMN_MIGRATIONS:
            existing = {
                r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()
            }
            if column not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {k: row[k] for k in row.keys()}
