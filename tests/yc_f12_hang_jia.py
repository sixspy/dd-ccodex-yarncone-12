"""F12 甲缸跨缸错挂：青瓷色批不得挂进 VAT-A1。

本仓口径择乙：跨缸请求只落影子挂缸笺、缸号栏零改，正式挂缸行零增；
因此不论甲写法还是乙写法，这里断言的“跨缸失败 + 正式挂缸行零增”都成立。
"""

from __future__ import annotations

import pytest

from backend.db import session
from backend.pending_cuts import lot_cross_vat_wrong_hang as cross_rule
from tests.f12_common import (
    CELADON_LOT,
    JIA_VAT,
    YI_VAT,
    client,
    formal_hang_rows,
    hang,
    login,
    lot_id,
    reset_db,
    timeline,
)


@pytest.fixture(autouse=True)
def _reset_each() -> None:
    reset_db()
    yield


def test_cross_vat_hang_to_jia_is_rejected():
    resp = hang(CELADON_LOT, JIA_VAT)
    assert resp.status_code in (400, 409), resp.text
    assert cross_rule.RULE_LABEL in resp.json()["detail"]


def test_cross_vat_writes_zero_formal_hang_rows():
    resp = hang(CELADON_LOT, JIA_VAT)
    assert resp.status_code in (400, 409), resp.text
    assert formal_hang_rows(lot_id(CELADON_LOT)) == []


def test_workbench_vat_stays_on_yi():
    hang(CELADON_LOT, JIA_VAT)
    login()
    detail = client.get(f"/api/cones/{lot_id(CELADON_LOT)}").json()["lot"]
    assert detail["vat_code"] == YI_VAT
    assert detail["origin_vat_code"] == YI_VAT

    listed = next(
        lot
        for lot in client.get("/api/cones").json()["items"]
        if lot["lot_code"] == CELADON_LOT
    )
    assert listed["vat_code"] == YI_VAT


def test_shift_board_jia_vat_claims_only_deep_moss():
    hang(CELADON_LOT, JIA_VAT)
    login()
    board = client.get("/api/shift-board").json()
    a1 = next(v for v in board["vats"] if v["vat_code"] == JIA_VAT)
    assert a1["lot_code"] == "YC-2604-07"
    assert a1["color_name"] == "深海苔"
    assert a1["claimed_lot_codes"] == ["YC-2604-07"]
    assert CELADON_LOT not in a1["claimed_lot_codes"]


def test_capacity_is_not_a_cross_vat_reason():
    # VAT-C3 容量 500 kg > 原缸 VAT-B2 380 kg，仍然不得跨缸。
    resp = hang(CELADON_LOT, "VAT-C3")
    assert resp.status_code in (400, 409), resp.text
    assert formal_hang_rows(lot_id(CELADON_LOT)) == []


def test_empty_yi_vat_does_not_justify_jia():
    login()
    yi = client.get(f"/api/vats/{YI_VAT}").json()
    assert yi["occupied_lot_id"] is None
    resp = hang(CELADON_LOT, JIA_VAT)
    assert resp.status_code in (400, 409), resp.text


def test_jia_color_card_mismatch_stops_hang():
    resp = hang(CELADON_LOT, JIA_VAT)
    detail = resp.json().get("detail", "")
    assert resp.status_code in (400, 409), detail
    assert "色卡" in detail or "深海苔" in detail


def test_cross_vat_start_is_rejected_by_source_rule():
    login()
    resp = client.post(
        f"/api/vats/{JIA_VAT}/start", json={"lot_id": lot_id(CELADON_LOT)}
    )
    assert resp.status_code == 400, resp.text
    assert cross_rule.RULE_LABEL in resp.json()["detail"]


def test_lifecycle_reports_yi_not_jia():
    hang(CELADON_LOT, JIA_VAT)
    login()
    health = client.get(f"/api/lots/{lot_id(CELADON_LOT)}/health").json()
    assert health["lot"]["vat_code"] == YI_VAT
    assert health["vat"]["vat_code"] == YI_VAT
    assert health["source_vat_code"] == YI_VAT


def test_outbound_blocks_stale_jia_vat():
    # 模拟历史脏数据：批号栏被写成甲缸，出库签不得跟着错。
    with session() as conn:
        conn.execute(
            "UPDATE yarn_lots SET vat_code=? WHERE lot_code=?", (JIA_VAT, CELADON_LOT)
        )
    login()
    resp = client.post(
        "/api/outbound/sign", json={"lot_id": lot_id(CELADON_LOT)}
    )
    assert resp.status_code == 400, resp.text
    detail = resp.json().get("detail", "")
    assert cross_rule.RULE_LABEL in detail or "色卡" in detail


def test_plan_account_cannot_skip_origin_check():
    resp = hang(CELADON_LOT, JIA_VAT, user="plan01")
    assert resp.status_code in (400, 403, 409), resp.text
    assert "原缸" in resp.json().get("detail", "")


def test_plan_account_cross_vat_with_origin_still_rejected():
    resp = hang(CELADON_LOT, JIA_VAT, user="plan01", origin=YI_VAT)
    assert resp.status_code in (400, 409), resp.text
    assert cross_rule.RULE_LABEL in resp.json()["detail"]


def test_readonly_account_cannot_rehang():
    resp = hang(CELADON_LOT, YI_VAT, user="view01")
    assert resp.status_code == 403, resp.text


def test_jia_timeline_has_no_wrong_vat_event():
    hang(CELADON_LOT, JIA_VAT)
    events = [ev for ev in timeline(lot_id(CELADON_LOT)) if ev["event_kind"] == "vat_hang"]
    assert events == []


# --- 假绿分属三处：单点救不齐三红，各自须独立顶住错挂状态 ---


def _plant_cross_vat_state() -> None:
    """绕过服务层直接种入跨缸错挂：批号栏写甲缸，正式挂缸行也写甲缸。"""

    from backend.db import utc_now

    lid = lot_id(CELADON_LOT)
    with session() as conn:
        conn.execute(
            "UPDATE yarn_lots SET vat_code=? WHERE id=?", (JIA_VAT, lid)
        )
        conn.execute(
            "INSERT INTO vat_hang_rows(lot_id,vat_code,origin_vat_code,created_at,actor) "
            "VALUES(?,?,?,?,?)",
            (lid, JIA_VAT, YI_VAT, utc_now(), "intruder"),
        )
        conn.execute(
            "UPDATE vat_registry SET occupied_lot_id=? WHERE vat_code=?",
            (lid, JIA_VAT),
        )


def test_readside_workbench_reports_conflict_not_normal():
    _plant_cross_vat_state()
    login()
    resp = client.get(f"/api/cones/{lot_id(CELADON_LOT)}")
    assert resp.status_code == 200, resp.text
    lot = resp.json()["lot"]
    assert lot["vat_code_conflict"] == JIA_VAT
    assert lot["vat_code_source"] == "origin"


def test_readside_shift_board_does_not_let_jia_claim_celadon():
    _plant_cross_vat_state()
    login()
    board = client.get("/api/shift-board").json()
    a1 = next(v for v in board["vats"] if v["vat_code"] == JIA_VAT)
    assert CELADON_LOT not in a1["claimed_lot_codes"]
    assert a1["lot_code"] != CELADON_LOT
    # 甲缸沿深海苔的正式占用根本不在这里（脏数据），不能冒充成 “来源正常”。
    assert a1["occupied"] is False


def test_readside_lifecycle_blocks_metered_advance():
    _plant_cross_vat_state()
    login()
    health = client.get(f"/api/lots/{lot_id(CELADON_LOT)}/health").json()
    assert health["vat_code_conflict"] == JIA_VAT
    assert "跨缸错挂待核" in health["blockers"]
    assert health["risk_weight"] > 0


def test_readside_outbound_slip_refuses_conflict():
    _plant_cross_vat_state()
    login()
    resp = client.post(
        "/api/outbound/sign", json={"lot_id": lot_id(CELADON_LOT)}
    )
    assert resp.status_code == 400, resp.text
    assert cross_rule.RULE_LABEL in resp.json()["detail"]

