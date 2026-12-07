"""F12 乙缸来源侧：原缸 VAT-B2 是青瓷色唯一可升正的挂点。

口径择乙：跨缸先落影子挂缸笺，缸号栏零改；源缸核对相符后才原子升正。
"""

from __future__ import annotations

import pytest

from backend.pending_cuts import lot_cross_vat_wrong_hang as cross_rule
from backend.db import session
from tests.f12_common import (
    CELADON_LOT,
    DEEP_MOSS_LOT,
    JIA_VAT,
    YI_VAT,
    client,
    formal_hang_rows,
    hang,
    login,
    lot_id,
    lot_row,
    reset_db,
)


@pytest.fixture(autouse=True)
def _reset_each() -> None:
    reset_db()
    yield


def _shadow_slips(lot_id_value: int) -> list[dict]:
    with session() as conn:
        rows = conn.execute(
            "SELECT * FROM vat_hang_slips WHERE lot_id=? ORDER BY id",
            (lot_id_value,),
        ).fetchall()
    return [dict(r) for r in rows]


def test_origin_hang_succeeds_and_promotes():
    resp = hang(CELADON_LOT, YI_VAT)
    assert resp.status_code == 200, resp.text
    rows = formal_hang_rows(lot_id(CELADON_LOT))
    assert len(rows) == 1
    assert rows[0]["vat_code"] == YI_VAT
    assert rows[0]["origin_vat_code"] == YI_VAT
    assert lot_row(CELADON_LOT)["vat_code"] == YI_VAT


def test_origin_timeline_matches_formal_row():
    hang(CELADON_LOT, YI_VAT)
    login()
    events = client.get(f"/api/cones/{lot_id(CELADON_LOT)}/timeline").json()["events"]
    last = events[-1]
    assert last["event_kind"] == "vat_hang"
    assert YI_VAT in last["detail"]
    assert JIA_VAT not in last["detail"]


def test_cross_vat_leaves_shadow_slip_only():
    resp = hang(CELADON_LOT, JIA_VAT)
    assert resp.status_code in (400, 409), resp.text
    slips = _shadow_slips(lot_id(CELADON_LOT))
    assert len(slips) == 1
    assert slips[0]["status"] == "shadow"
    assert slips[0]["requested_vat"] == JIA_VAT
    assert slips[0]["origin_vat"] == YI_VAT
    assert formal_hang_rows(lot_id(CELADON_LOT)) == []
    assert lot_row(CELADON_LOT)["vat_code"] == YI_VAT


def test_shadow_not_promoted_even_with_origin_column():
    resp = hang(CELADON_LOT, JIA_VAT, origin=YI_VAT)
    assert resp.status_code in (400, 409), resp.text
    slips = _shadow_slips(lot_id(CELADON_LOT))
    assert slips and all(s["status"] != "promoted" for s in slips)
    assert formal_hang_rows(lot_id(CELADON_LOT)) == []
    assert lot_row(CELADON_LOT)["vat_code"] == YI_VAT


def test_detail_vat_stays_origin_while_shadow_pending():
    hang(CELADON_LOT, JIA_VAT)
    login()
    lot = client.get(f"/api/cones/{lot_id(CELADON_LOT)}").json()["lot"]
    assert lot["vat_code"] == YI_VAT
    # 影子笺不得以“来源正常”的姿态出现在详情页。
    assert lot.get("shadow_vat_code") is None
    assert lot.get("pending_shadow", False) is False


def test_origin_after_shadow_supersedes_it():
    hang(CELADON_LOT, JIA_VAT)
    resp = hang(CELADON_LOT, YI_VAT)
    assert resp.status_code == 200, resp.text
    slips = _shadow_slips(lot_id(CELADON_LOT))
    assert [s["status"] for s in slips] == ["rejected"]
    rows = formal_hang_rows(lot_id(CELADON_LOT))
    assert len(rows) == 1 and rows[0]["vat_code"] == YI_VAT
    assert lot_row(CELADON_LOT)["vat_code"] == YI_VAT


def test_outbound_slip_carries_origin_vat():
    hang(CELADON_LOT, YI_VAT)
    login()
    resp = client.post("/api/outbound/sign", json={"lot_id": lot_id(CELADON_LOT)})
    assert resp.status_code == 200, resp.text
    with session() as conn:
        slip = conn.execute(
            "SELECT * FROM outbound_slips WHERE lot_id=? ORDER BY id DESC",
            (lot_id(CELADON_LOT),),
        ).fetchone()
    assert slip["vat_code"] == YI_VAT


def test_trace_walks_slip_vat_back_to_origin():
    hang(CELADON_LOT, YI_VAT)
    login()
    resp = client.post("/api/outbound/sign", json={"lot_id": lot_id(CELADON_LOT)})
    assert resp.status_code == 200, resp.text
    trace = client.get(f"/api/cones/{lot_id(CELADON_LOT)}/source-trace").json()
    assert trace["ok"] is True
    assert trace["origin_vat"] == YI_VAT
    assert YI_VAT in trace["chain"]


def test_trace_stops_at_jia_deep_moss_and_does_not_pad_yi():
    # 脏签面缸号 = 甲缸；甲缸缸沿是深海苔，追色到此即停，不得倒灌乙缸充数。
    login()
    resp = client.post("/api/outbound/sign", json={"lot_id": lot_id(CELADON_LOT)})
    assert resp.status_code == 200, resp.text
    with session() as conn:
        conn.execute(
            "UPDATE outbound_slips SET vat_code=? WHERE lot_id=?",
            (JIA_VAT, lot_id(CELADON_LOT)),
        )
    trace = client.get(f"/api/cones/{lot_id(CELADON_LOT)}/source-trace").json()
    assert trace["ok"] is False
    assert trace["stop_vat"] == JIA_VAT
    assert trace["stop_color"] == "深海苔"
    assert YI_VAT not in trace["chain"]
    assert trace["chain"] == [JIA_VAT]


def test_deep_moss_source_is_not_celadon():
    login()
    detail = client.get(f"/api/cones/{lot_id(DEEP_MOSS_LOT)}").json()["lot"]
    assert detail["color_name"] == "深海苔"
    assert detail["vat_code"] == JIA_VAT


def test_close_dye_case_rejects_other_vat():
    hang(CELADON_LOT, YI_VAT)
    login()
    resp = client.post(
        f"/api/vats/{JIA_VAT}/close", json={"lot_id": lot_id(CELADON_LOT)}
    )
    assert resp.status_code == 400, resp.text
    assert cross_rule.RULE_LABEL in resp.json()["detail"]


def test_plan_account_origin_column_empty_fails():
    resp = hang(CELADON_LOT, YI_VAT, user="plan01")
    assert resp.status_code == 400, resp.text
    assert "原缸" in resp.json()["detail"]


def test_plan_account_origin_column_mismatch_fails():
    resp = hang(CELADON_LOT, YI_VAT, user="plan01", origin=JIA_VAT)
    assert resp.status_code == 400, resp.text
    assert "原缸" in resp.json()["detail"]
    assert formal_hang_rows(lot_id(CELADON_LOT)) == []


def test_readonly_account_no_promotion():
    resp = hang(CELADON_LOT, YI_VAT, user="view01")
    assert resp.status_code == 403, resp.text
    assert formal_hang_rows(lot_id(CELADON_LOT)) == []
    assert lot_row(CELADON_LOT)["vat_code"] == YI_VAT
