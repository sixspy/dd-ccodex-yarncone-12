"""染缸缸沿色卡：跨缸挂接与追色的唯一色名依据。

色卡优先读取 vat_registry.color_card；旧库缺列时回退到占缸纱批色名，
再回退到以该缸为原缸的纱批色名。
"""

from __future__ import annotations

from typing import Any

from backend.db import session


def color_card_source(vat_code: str) -> dict[str, Any]:
    with session() as conn:
        vat = conn.execute(
            "SELECT vat_code, color_card, occupied_lot_id FROM vat_registry WHERE vat_code=?",
            (vat_code,),
        ).fetchone()
        if not vat:
            return {"vat_code": vat_code, "color_card": None, "source": "unknown"}
        explicit = vat["color_card"]
        if explicit:
            return {"vat_code": vat_code, "color_card": explicit, "source": "registry"}
        occ = vat["occupied_lot_id"]
        if occ:
            row = conn.execute(
                "SELECT color_name FROM yarn_lots WHERE id=?", (int(occ),)
            ).fetchone()
            if row and row["color_name"]:
                return {
                    "vat_code": vat_code,
                    "color_card": row["color_name"],
                    "source": "occupied_lot",
                }
        row = conn.execute(
            "SELECT color_name FROM yarn_lots WHERE origin_vat_code=? "
            "ORDER BY CASE status WHEN 'dyeing' THEN 0 WHEN 'dyed' THEN 1 "
            "WHEN 'finished' THEN 2 ELSE 3 END, id LIMIT 1",
            (vat_code,),
        ).fetchone()
        if row and row["color_name"]:
            return {
                "vat_code": vat_code,
                "color_card": row["color_name"],
                "source": "origin_lot",
            }
    return {"vat_code": vat_code, "color_card": None, "source": "none"}


def vat_color_card(vat_code: str) -> str | None:
    return color_card_source(vat_code)["color_card"]


def color_matches_vat(vat_code: str, color_name: str) -> bool:
    card = vat_color_card(vat_code)
    if card is None:
        return True  # 无卡可对照时不对色名下结论，交由原缸规则裁决
    return card == color_name
