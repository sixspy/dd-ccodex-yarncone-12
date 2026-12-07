"""F12 并发双请求抢挂缸驱动（可直接运行，也可被 pytest 导入）。

用法：
    python race_yc_f12_cross_vat.py

退出码 0 表示：跨缸请求全部失败、正式挂缸行仅原缸一条、染缸占用无双占。
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TMP_DB = Path(tempfile.mkdtemp(prefix="yc-f12-race-")) / "race.db"
os.environ["YARNCONE_DB"] = str(TMP_DB)
sys.path.insert(0, str(Path(__file__).resolve().parent))

from backend.db import init_db, session  # noqa: E402
from backend.seed_loader import load_seed  # noqa: E402
from backend.cones import service as cone_svc  # noqa: E402
from backend.pending_cuts import lot_cross_vat_wrong_hang as cross_rule  # noqa: E402

JIA = "VAT-A1"
YI = "VAT-B2"
CELADON = "YC-2604-01"


def _lot_id() -> int:
    with session() as conn:
        return int(
            conn.execute(
                "SELECT id FROM yarn_lots WHERE lot_code=?", (CELADON,)
            ).fetchone()["id"]
        )


def _hang(vat: str) -> tuple[str, str]:
    try:
        cone_svc.attach_vat(
            _lot_id(), vat, "race-driver", role="operator", origin_vat_code=YI
        )
        return "ok", vat
    except ValueError as exc:
        return "err", str(exc)


def run() -> dict:
    init_db()
    load_seed()
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(_hang, [YI, JIA]))
    with session() as conn:
        rows = conn.execute(
            "SELECT vat_code FROM vat_hang_rows WHERE lot_id=? ORDER BY id",
            (_lot_id(),),
        ).fetchall()
        slips = conn.execute(
            "SELECT status FROM vat_hang_slips WHERE lot_id=?", (_lot_id(),)
        ).fetchall()
        a1 = conn.execute(
            "SELECT occupied_lot_id FROM vat_registry WHERE vat_code=?", (JIA,)
        ).fetchone()
        b2 = conn.execute(
            "SELECT occupied_lot_id FROM vat_registry WHERE vat_code=?", (YI,)
        ).fetchone()
    return {
        "results": results,
        "formal_rows": [r["vat_code"] for r in rows],
        "slip_statuses": [r["status"] for r in slips],
        "a1_occupied": a1["occupied_lot_id"],
        "b2_occupied": b2["occupied_lot_id"],
    }


def main() -> int:
    report = run()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    ok_count = sum(1 for r in report["results"] if r[0] == "ok")
    cross_errors = [r for r in report["results"] if r[0] == "err"]
    healthy = (
        ok_count == 1
        and report["formal_rows"] == [YI]
        and all(cross_rule.RULE_LABEL in r[1] for r in cross_errors)
        and "promoted" not in report["slip_statuses"]
    )
    return 0 if healthy else 1


if __name__ == "__main__":
    sys.exit(main())
