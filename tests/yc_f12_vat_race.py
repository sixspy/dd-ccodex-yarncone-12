"""F12 并发抢挂缸：两人同时把同一批挂向不同缸，只允许原缸升正。

不得出现双正式挂缸行、双缸占用或影子笺被并发升正。
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

from backend.cones import service as cone_svc
from backend.db import session
from backend.main import app
from backend.pending_cuts import lot_cross_vat_wrong_hang as cross_rule
from tests.f12_common import (
    CELADON_LOT,
    JIA_VAT,
    YI_VAT,
    client,
    formal_hang_rows,
    login,
    lot_id,
    lot_row,
    reset_db,
)


@pytest.fixture(autouse=True)
def _reset_each() -> None:
    reset_db()
    yield


def _attach(vat: str):
    try:
        result = cone_svc.attach_vat(
            lot_id(CELADON_LOT),
            vat,
            "并发操作员",
            role="operator",
            origin_vat_code=YI_VAT,
        )
        return "ok", result
    except ValueError as exc:
        return "err", str(exc)


def _slip_statuses() -> list[str]:
    with session() as conn:
        rows = conn.execute(
            "SELECT status FROM vat_hang_slips WHERE lot_id=?",
            (lot_id(CELADON_LOT),),
        ).fetchall()
    return [r["status"] for r in rows]


def test_race_origin_versus_jia_only_origin_wins():
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(_attach, [YI_VAT, JIA_VAT]))
    ok = [r for r in results if r[0] == "ok"]
    err = [r for r in results if r[0] == "err"]
    assert len(ok) == 1
    assert len(err) == 1
    assert cross_rule.RULE_LABEL in err[0][1]
    rows = formal_hang_rows(lot_id(CELADON_LOT))
    assert len(rows) == 1 and rows[0]["vat_code"] == YI_VAT
    assert lot_row(CELADON_LOT)["vat_code"] == YI_VAT


def test_race_two_cross_vats_both_rejected():
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(_attach, [JIA_VAT, "VAT-C3"]))
    assert all(r[0] == "err" for r in results)
    assert all(cross_rule.RULE_LABEL in r[1] for r in results)
    assert formal_hang_rows(lot_id(CELADON_LOT)) == []
    assert lot_row(CELADON_LOT)["vat_code"] == YI_VAT
    assert set(_slip_statuses()) == {"shadow"}


def test_race_duplicate_origin_keeps_single_formal_row():
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(_attach, [YI_VAT] * 4))
    assert all(r[0] == "ok" for r in results)
    rows = formal_hang_rows(lot_id(CELADON_LOT))
    assert len(rows) == 1


def test_race_registry_never_double_occupied():
    login()
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(
                client.post,
                f"/api/vats/{YI_VAT}/start",
                json={"lot_id": lot_id(CELADON_LOT)},
            ),
            pool.submit(
                client.post,
                f"/api/vats/{JIA_VAT}/start",
                json={"lot_id": lot_id(CELADON_LOT)},
            ),
        ]
        responses = [f.result() for f in futures]
    assert responses[0].status_code == 200, responses[0].text
    assert responses[1].status_code == 400, responses[1].text
    with session() as conn:
        a1 = conn.execute(
            "SELECT occupied_lot_id FROM vat_registry WHERE vat_code=?", (JIA_VAT,)
        ).fetchone()
        b2 = conn.execute(
            "SELECT occupied_lot_id FROM vat_registry WHERE vat_code=?", (YI_VAT,)
        ).fetchone()
    assert int(a1["occupied_lot_id"]) == lot_id("YC-2604-07")
    assert int(b2["occupied_lot_id"]) == lot_id(CELADON_LOT)


def test_race_no_shadow_promotion():
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(_attach, [JIA_VAT, YI_VAT, JIA_VAT]))
    assert "promoted" not in _slip_statuses()
    rows = formal_hang_rows(lot_id(CELADON_LOT))
    assert [r["vat_code"] for r in rows] == [YI_VAT]
