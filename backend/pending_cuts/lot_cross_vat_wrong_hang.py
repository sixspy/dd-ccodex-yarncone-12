"""裁切：纱批号跨缸错挂致错源

口径（择乙）：跨缸错挂先写入影子挂缸笺，缸号栏升正前保持零改；
源缸核对相符后原子升正。正式挂缸行只允许原缸。
"""

from __future__ import annotations

from typing import Any

from backend.vat_cards import color_card_source

RULE_LABEL = "纱批号跨缸错挂致错源"


def _origin_of(lot: dict[str, Any], context: dict[str, Any]) -> str | None:
    return (
        context.get("origin_vat_code")
        or lot.get("origin_vat_code")
        or lot.get("vat_code")
    )


def check(context: dict[str, Any] | None = None) -> dict[str, Any]:
    """判定挂缸请求：spec 中的 vat 必须是纱批原缸且与缸沿色卡相符。"""
    ctx = context or {}
    lot = ctx.get("lot") or {}
    target = ctx.get("vat_code")
    origin = _origin_of(lot, ctx)
    color = lot.get("color_name")
    status = "ok"
    detail = ""
    if not origin:
        status = "missing_origin"
        detail = "纱批缺原缸，禁止挂缸"
    elif target and target != origin:
        status = "cross_vat"
        detail = f"原缸 {origin}，不得改挂 {target}"
    elif target and color:
        card = color_card_source(target)
        if card["color_card"] and card["color_card"] != color:
            status = "color_mismatch"
            detail = (
                f"缸沿色卡为「{card['color_card']}」，与纱批色名「{color}」不符，停挂"
            )
    return {
        "status": status,
        "rule": RULE_LABEL,
        "module": "lot_cross_vat_wrong_hang",
        "origin_vat_code": origin,
        "detail": detail,
        "context": ctx,
    }


def enforce(context: dict[str, Any]) -> None:
    """硬闸：任何跨缸、缺原缸、色卡不符的挂缸请求都不得静默放行。"""
    result = check(context)
    if result["status"] != "ok":
        suffix = f"：{result['detail']}" if result.get("detail") else ""
        raise ValueError(f"{RULE_LABEL}{suffix}")
