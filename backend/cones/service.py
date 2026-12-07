"""纱批络筒核心业务：查询、时间线、米数登记、捻度维护。"""
from __future__ import annotations

from typing import Any

from backend.db import row_to_dict, session, utc_now, write_session
from backend.pending_cuts import archived_lot_blocks_twist_edit
from backend.pending_cuts import bobbin_misalign_blocks_meters
from backend.pending_cuts import finished_missing_dual_stamp
from backend.pending_cuts import lot_cross_vat_wrong_hang
from backend.pending_cuts import moisture_over_limit_blocks_winding
from backend.pending_cuts import up_down_meters_same_transaction
from backend.vat_cards import color_card_source, color_matches_vat


MOISTURE_WINDING_CAP = 7.5


def list_lots(
    *,
    status: str | None = None,
    search: str | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if status:
        clauses.append("status = ?")
        params.append(status)
    if search:
        clauses.append("(lot_code LIKE ? OR color_name LIKE ?)")
        params.extend([f"%{search}%", f"%{search}%"])
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = (
        "SELECT id, lot_code, color_name, fiber_blend, target_twist_cpm, moisture_pct, "
        "colorfast_pending, archived, sale_grade, upper_meters, lower_meters, vat_code, "
        "origin_vat_code, dye_case_closed, status, created_at FROM yarn_lots "
        f"{where} ORDER BY created_at DESC LIMIT ?"
    )
    params.append(limit)
    with session() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [public_lot_view(row_to_dict(r)) for r in rows]  # type: ignore[misc]


def get_lot(lot_id: int) -> dict[str, Any] | None:
    with session() as conn:
        row = conn.execute("SELECT * FROM yarn_lots WHERE id=?", (lot_id,)).fetchone()
    return row_to_dict(row)


def public_lot_view(lot: dict[str, Any] | None) -> dict[str, Any] | None:
    """对外展示口径：缸号以原缸/正式挂缸行为准。

    若批号栏被跨缸错写（vat_code 与原缸不一致），展示层仍回原缸，
    并标记 vat_code_conflict，避免“来源像正常”。
    """
    if not lot:
        return lot
    view = dict(lot)
    origin = lot.get("origin_vat_code") or lot.get("vat_code")
    raw = lot.get("vat_code")
    view["source_vat_code"] = origin
    if origin and raw and raw != origin:
        view["vat_code"] = origin
        view["vat_code_conflict"] = raw
        view["vat_code_source"] = "origin"
    else:
        view["vat_code_source"] = "ledger"
    return view


def get_lot_by_code(lot_code: str) -> dict[str, Any] | None:
    with session() as conn:
        row = conn.execute("SELECT * FROM yarn_lots WHERE lot_code=?", (lot_code,)).fetchone()
    return row_to_dict(row)


def timeline_for_lot(lot_id: int) -> list[dict[str, Any]]:
    with session() as conn:
        rows = conn.execute(
            "SELECT id, lot_id, seq, event_kind, title, detail, occurred_at, actor "
            "FROM dye_timeline WHERE lot_id=? ORDER BY seq ASC, id ASC",
            (lot_id,),
        ).fetchall()
    return [row_to_dict(r) for r in rows]  # type: ignore[misc]


def append_timeline_event(
    conn,
    lot_id: int,
    event_kind: str,
    title: str,
    detail: str,
    actor: str,
) -> None:
    seq_row = conn.execute(
        "SELECT COALESCE(MAX(seq), 0) + 1 AS n FROM dye_timeline WHERE lot_id=?",
        (lot_id,),
    ).fetchone()
    seq = int(seq_row["n"])
    conn.execute(
        "INSERT INTO dye_timeline(lot_id,seq,event_kind,title,detail,occurred_at,actor) "
        "VALUES(?,?,?,?,?,?,?)",
        (lot_id, seq, event_kind, title, detail, utc_now(), actor),
    )


def preview_winding_gate(lot_id: int) -> dict[str, Any]:
    lot = get_lot(lot_id)
    if not lot:
        return {"allowed": False, "reason": "纱批不存在"}
    moisture_check = moisture_over_limit_blocks_winding.check({"lot": lot})
    if lot["moisture_pct"] > MOISTURE_WINDING_CAP:
        return {
            "allowed": False,
            "reason": moisture_over_limit_blocks_winding.RULE_LABEL,
            "moisture_pct": lot["moisture_pct"],
            "pending_stub": moisture_check,
        }
    return {"allowed": True, "moisture_pct": lot["moisture_pct"]}


def record_winding_meters(
    lot_id: int,
    *,
    upper_meters: float,
    lower_meters: float,
    bobbin_aligned: bool,
    actor: str,
) -> dict[str, Any]:
    lot = get_lot(lot_id)
    if not lot:
        raise ValueError("纱批不存在")
    gate = preview_winding_gate(lot_id)
    if not gate.get("allowed"):
        raise ValueError(gate.get("reason", "禁上络筒"))
    if not bobbin_aligned:
        stub = bobbin_misalign_blocks_meters.check({"lot_id": lot_id})
        raise ValueError(bobbin_misalign_blocks_meters.RULE_LABEL)
    txn_id = f"MET-{lot_id}-{utc_now()}"
    with session() as conn:
        conn.execute(
            "UPDATE yarn_lots SET upper_meters=?, lower_meters=?, meters_txn_id=?, "
            "status=? WHERE id=?",
            (upper_meters, lower_meters, txn_id, "wound", lot_id),
        )
        append_timeline_event(
            conn,
            lot_id,
            "winding",
            "络筒米数入账",
            f"上筒 {upper_meters:.1f} m / 下筒 {lower_meters:.1f} m 同笔 {txn_id}",
            actor,
        )
    alignment_stub = up_down_meters_same_transaction.check(
        {"txn_id": txn_id, "upper": upper_meters, "lower": lower_meters}
    )
    return {
        "ok": True,
        "meters_txn_id": txn_id,
        "alignment_stub": alignment_stub,
    }


def update_twist_point(lot_id: int, twist_cpm: float, actor: str) -> dict[str, Any]:
    lot = get_lot(lot_id)
    if not lot:
        raise ValueError("纱批不存在")
    if lot.get("archived"):
        archived_lot_blocks_twist_edit.enforce({"lot_id": lot_id})
    with session() as conn:
        conn.execute(
            "UPDATE yarn_lots SET target_twist_cpm=? WHERE id=?",
            (twist_cpm, lot_id),
        )
        append_timeline_event(
            conn,
            lot_id,
            "twist",
            "捻度点调整",
            f"目标捻度改为 {twist_cpm:.2f} cpm",
            actor,
        )
    return {"ok": True, "target_twist_cpm": twist_cpm}


def attach_vat(
    lot_id: int,
    vat_code: str,
    actor: str,
    *,
    role: str = "operator",
    origin_vat_code: str | None = None,
) -> dict[str, Any]:
    """挂缸登记（口径乙：跨缸先落影子笺，原缸核对相符后原子升正）。

    - 只读账号禁改挂（403）。
    - 计划账号的原缸栏必须填且与原缸相符，空栏直接失败。
    - 挂缸目标必须等于纱批原缸且与缸沿色卡相符；否则落影子挂缸笺，
      缸号栏零改，正式挂缸行零增，抛 ValueError。
    - 升正与原缸核对在同一 BEGIN IMMEDIATE 事务里，并发只留一条正式行。
    """
    if role == "viewer":
        raise PermissionError("只读账号不能改挂")

    lot = get_lot(lot_id)
    if not lot:
        raise ValueError("纱批不存在")
    if not get_vat_row(vat_code):
        raise ValueError("染缸未登记")

    with session() as conn:
        origin_row = conn.execute(
            "SELECT origin_vat_code FROM yarn_lots WHERE id=?", (lot_id,)
        ).fetchone()
    lot_origin = (
        origin_row["origin_vat_code"] if origin_row else None
    ) or lot.get("vat_code")
    if not lot_origin:
        raise ValueError(lot_cross_vat_wrong_hang.RULE_LABEL)

    if role == "planner":
        if not origin_vat_code:
            raise ValueError("计划账号提交的挂缸单原缸栏不得为空")
        if origin_vat_code != lot_origin:
            raise ValueError("计划账号原缸栏与纱批原缸不符，禁止挂缸")

    if vat_code != lot_origin:
        card = color_card_source(vat_code)
        color_note = ""
        if card["color_card"] and card["color_card"] != lot["color_name"]:
            color_note = (
                f"；缸沿色卡为「{card['color_card']}」，"
                f"与纱批色名「{lot['color_name']}」不符，停挂"
            )
        # 跨缸：只落影子笺，vat 栏与正式挂缸行都保持零改。
        with session() as conn:
            conn.execute(
                "INSERT INTO vat_hang_slips(lot_id,requested_vat,origin_vat,status,created_at,actor) "
                "VALUES(?,?,?,?,?,?)",
                (lot_id, vat_code, lot_origin, "shadow", utc_now(), actor),
            )
        raise ValueError(
            f"{lot_cross_vat_wrong_hang.RULE_LABEL}：{lot['lot_code']} 原缸 {lot_origin}，"
            f"不得改挂 {vat_code}；已落影子挂缸笺，待原缸核对升正{color_note}"
        )

    card = color_card_source(vat_code)
    if not color_matches_vat(vat_code, lot["color_name"]):
        raise ValueError(
            f"{lot_cross_vat_wrong_hang.RULE_LABEL}：甲缸沿色卡为「{card['color_card']}」，"
            f"与纱批色名「{lot['color_name']}」不符，停挂"
        )
    lot_cross_vat_wrong_hang.enforce(
        {"lot": lot, "vat_code": vat_code, "origin_vat_code": lot_origin}
    )

    # 原缸核对相符：挂缸行 + 纱批缸号 + 时间线在同一事务内原子升正。
    with write_session() as conn:
        row = conn.execute(
            "SELECT * FROM yarn_lots WHERE id=?", (lot_id,)
        ).fetchone()
        if not row:
            raise ValueError("纱批不存在")
        hang = conn.execute(
            "SELECT vat_code FROM vat_hang_rows WHERE lot_id=?", (lot_id,)
        ).fetchone()
        if hang:
            # 已升正过原缸：幂等成功，不新增正式行、不重复追加时间线。
            return {"ok": True, "vat_code": vat_code, "origin_vat_code": lot_origin}
        conn.execute(
            "INSERT INTO vat_hang_rows(lot_id,vat_code,origin_vat_code,created_at,actor) "
            "VALUES(?,?,?,?,?)",
            (lot_id, vat_code, lot_origin, utc_now(), actor),
        )
        conn.execute(
            "UPDATE yarn_lots SET vat_code=?, origin_vat_code=? WHERE id=?",
            (vat_code, lot_origin, lot_id),
        )
        conn.execute(
            "UPDATE vat_hang_slips SET status='rejected' WHERE lot_id=? AND status='shadow'",
            (lot_id,),
        )
        append_timeline_event(
            conn,
            lot_id,
            "vat_hang",
            "挂缸登记",
            f"染缸 {vat_code} 挂批 {row['lot_code']}（原缸核对相符升正）",
            actor,
        )
    return {"ok": True, "vat_code": vat_code, "origin_vat_code": lot_origin}


def get_vat_row(vat_code: str) -> dict[str, Any] | None:
    with session() as conn:
        row = conn.execute(
            "SELECT * FROM vat_registry WHERE vat_code=?", (vat_code,)
        ).fetchone()
    return row_to_dict(row)


def mark_finished_dual_stamp(lot_id: int, dye_ok: bool, cone_ok: bool, actor: str) -> dict[str, Any]:
    stub = finished_missing_dual_stamp.check({"dye_ok": dye_ok, "cone_ok": cone_ok})
    if not (dye_ok and cone_ok):
        raise ValueError(finished_missing_dual_stamp.RULE_LABEL)
    with session() as conn:
        conn.execute("UPDATE yarn_lots SET status=? WHERE id=?", ("finished", lot_id))
        append_timeline_event(
            conn,
            lot_id,
            "finish",
            "成品双戳齐全",
            "染色戳与络筒戳均已确认",
            actor,
        )
    return {"ok": True, "dual_stamp_stub": stub}


def lot_summary_cards() -> list[dict[str, Any]]:
    with session() as conn:
        rows = conn.execute(
            """
            SELECT status, COUNT(*) AS cnt
            FROM yarn_lots GROUP BY status ORDER BY cnt DESC
            """
        ).fetchall()
    return [{"status": r["status"], "count": r["cnt"]} for r in rows]


def trace_color_source(lot_id: int) -> dict[str, Any]:
    """从签面缸号沿缸沿色卡走回原缸；走不通或撞到别色就停在那一缸。

    规则：色源追到甲缸深海苔即停，不允许再向乙缸倒查充数。
    """
    lot = get_lot(lot_id)
    if not lot:
        return {"ok": False, "reason": "纱批不存在", "chain": []}
    origin = lot.get("origin_vat_code") or lot.get("vat_code")
    with session() as conn:
        slip = conn.execute(
            "SELECT vat_code FROM outbound_slips WHERE lot_id=? ORDER BY id DESC LIMIT 1",
            (lot_id,),
        ).fetchone()
    start = (slip["vat_code"] if slip and slip["vat_code"] else None) or lot.get(
        "vat_code"
    )
    if not start:
        return {"ok": False, "reason": "签面缺缸号", "chain": [], "origin_vat": origin}
    chain: list[str] = []
    cursor: str | None = start
    while cursor and cursor not in chain:
        chain.append(cursor)
        card = color_card_source(cursor)
        card_color = card["color_card"]
        if cursor != origin and card_color and card_color != lot["color_name"]:
            return {
                "ok": False,
                "reason": "追色撞到他缸色卡",
                "chain": chain,
                "stop_vat": cursor,
                "stop_color": card_color,
                "origin_vat": origin,
            }
        if cursor == origin and card_color and card_color != lot["color_name"]:
            return {
                "ok": False,
                "reason": "原缸色卡与纱批色名不符",
                "chain": chain,
                "stop_vat": cursor,
                "stop_color": card_color,
                "origin_vat": origin,
            }
        if cursor == origin:
            break
        nxt = lot.get("origin_vat_code") if cursor == lot.get("vat_code") else None
        cursor = nxt if nxt and nxt != cursor else None
    if origin and origin in chain:
        return {"ok": True, "chain": chain, "origin_vat": origin}
    return {
        "ok": False,
        "reason": "走不回原缸",
        "chain": chain,
        "origin_vat": origin,
    }