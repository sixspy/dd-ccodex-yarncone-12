"""F12 跨缸错挂测试共用夹具（不参与 pytest 收集）。"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from backend.db import session
from backend.main import app
from backend.seed_loader import load_seed

client = TestClient(app)

JIA_VAT = "VAT-A1"  # 甲缸：缸沿深海苔
YI_VAT = "VAT-B2"  # 乙缸：青瓷色原缸
CELADON_LOT = "YC-2604-01"
DEEP_MOSS_LOT = "YC-2604-07"


def reset_db() -> None:
    """把库回到种子态，保证每个用例独立。"""
    load_seed()


def login(username: str = "yarn01", password: str | None = None) -> dict[str, Any]:
    resp = client.post(
        "/api/auth/login",
        json={"username": username, "password": password or username},
    )
    assert resp.status_code == 200, (username, resp.status_code, resp.text)
    return resp.json()


def lot_id(lot_code: str) -> int:
    with session() as conn:
        row = conn.execute(
            "SELECT id FROM yarn_lots WHERE lot_code=?", (lot_code,)
        ).fetchone()
    assert row is not None, f"纱批 {lot_code} 不存在"
    return int(row["id"])


def lot_row(lot_code: str) -> dict[str, Any]:
    with session() as conn:
        row = conn.execute(
            "SELECT * FROM yarn_lots WHERE lot_code=?", (lot_code,)
        ).fetchone()
    assert row is not None, f"纱批 {lot_code} 不存在"
    return dict(row)


def formal_hang_rows(lot_id_value: int) -> list[dict[str, Any]]:
    with session() as conn:
        rows = conn.execute(
            "SELECT * FROM vat_hang_rows WHERE lot_id=? ORDER BY id",
            (lot_id_value,),
        ).fetchall()
    return [dict(r) for r in rows]


def timeline(lot_id_value: int) -> list[dict[str, Any]]:
    resp = client.get(f"/api/cones/{lot_id_value}/timeline")
    assert resp.status_code == 200, resp.text
    return resp.json()["events"]


def hang(lot_code: str, vat_code: str, *, user: str = "yarn01", origin: str | None = None):
    login(user)
    body: dict[str, Any] = {"vat_code": vat_code}
    if origin is not None:
        body["origin_vat_code"] = origin
    return client.post(f"/api/cones/{lot_id(lot_code)}/vat-hang", json=body)
