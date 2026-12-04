"""工段交接服务（tannbark-10）：下工段正式账的唯一写路径。

取舍段（写死，见 README「tannbark-10 取舍段」）
----------------------------------------------
工单要求在甲、乙两条写路径中**择定单一**路径，禁止双轨并行。
本班择定 **甲路径**：

  停鼓态核验 + 下段转入写入 + 重复/余量校验，在同一个
  ``BEGIN IMMEDIATE`` 事务内完成；策略闸（policy.evaluate_halt_gate）
  裁决不通过即抛 RuleError 并 ROLLBACK，``section_handoffs`` 正式区
  不增任何行。

不实现乙路径的「影子转入匣 / 升正迁移」，代码中不存在第二套写入面。

独核句：**停鼓牌未撤，下段账只许影子待转**；甲路径下停鼓未撤的
转入请求被直接拒绝并回滚，正式账零增行（比影子待命更硬的边界）。

争用段另起：闸面 ``halt_transfer_gate``，先过 mutex.thread_gate
（进程内按批次串行，保护现行单连接共享形态），再过 mutex.acquire_gate
（DB UNIQUE 严格单主，跨连接/跨进程防双成）。
"""
from __future__ import annotations

import secrets
import sqlite3
from datetime import datetime, timezone
from typing import Any

from backend import halt_flow, identity, mutex, policy, store

GATE_KIND = policy.HALT_TRANSFER_GATE_KIND  # "halt_transfer_gate"
FORMAL_TABLE = "section_handoffs"
DEFAULT_TO_SECTION = "检选工段"
DEFAULT_FROM_SECTION = "鞣制工段"


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _gate_for_batch(conn: sqlite3.Connection, batch_id: int) -> dict[str, Any]:
    """写入侧闸裁决：只认当前未撤停鼓牌（策略闸唯一口径）。"""
    card = halt_flow.active_card_for_batch(conn, int(batch_id))
    return policy.evaluate_halt_gate(dict(card) if card else None)


def list_handoffs(
    conn: sqlite3.Connection, batch_id: int | None = None
) -> list[dict[str, Any]]:
    sql = """
        SELECT h.*, b.batch_code, b.status AS batch_status,
               v.vat_code, hc.card_code AS linked_card_code
        FROM section_handoffs h
        JOIN tan_batches b ON b.id = h.batch_id
        JOIN tann_vats v ON v.id = b.vat_id
        LEFT JOIN halt_cards hc ON hc.id = h.halt_card_id
        WHERE 1=1
    """
    params: list[Any] = []
    if batch_id is not None:
        sql += " AND h.batch_id=?"
        params.append(int(batch_id))
    sql += " ORDER BY h.id DESC"
    items = [dict(r) for r in conn.execute(sql, params).fetchall()]
    for item in items:
        item["live_gate"] = _gate_for_batch(conn, int(item["batch_id"]))
    return items


def handoff_board(conn: sqlite3.Connection) -> dict[str, Any]:
    """交接页看板：正式账流水 + 可交接候选批次（每个候选带策略闸裁决）。

    页面（frontend/js/views/handoff.js）只允许消费这里的 ``gate`` /
    ``can_transfer`` 着色与按钮闸门，禁止前端自行把停鼓刷成可转绿。
    """
    items = list_handoffs(conn)
    batches = conn.execute(
        """
        SELECT b.*, v.vat_code, r.recipe_code
        FROM tan_batches b
        JOIN tann_vats v ON v.id = b.vat_id
        JOIN liquor_recipes r ON r.id = b.recipe_id
        ORDER BY b.id DESC
        """
    ).fetchall()

    candidates: list[dict[str, Any]] = []
    for row in batches:
        cand = dict(row)
        card = halt_flow.active_card_for_batch(conn, int(cand["id"]))
        gate = policy.evaluate_halt_gate(dict(card) if card else None)
        existing = conn.execute(
            "SELECT id, handoff_code FROM section_handoffs WHERE batch_id=? LIMIT 1",
            (int(cand["id"]),),
        ).fetchone()
        cand["gate"] = gate
        cand["halt_card"] = dict(card) if card else None
        cand["existing_handoff"] = dict(existing) if existing else None
        cand["can_transfer"] = bool(
            gate["allowed"]
            and existing is None
            and cand.get("status") == "鞣制中"
        )
        candidates.append(cand)

    return {"items": items, "candidates": candidates}


def create_handoff(
    conn: sqlite3.Connection,
    user: dict,
    *,
    handoff_code: str,
    batch_id: int,
    to_section: str = DEFAULT_TO_SECTION,
    from_section: str = DEFAULT_FROM_SECTION,
    qty_heads: int = 0,
    area_m2: float = 0.0,
    note: str = "",
) -> dict[str, Any]:
    """办理下段正式交接（甲路径唯一写入口）。

    失败一律抛 policy.RuleError / mutex.LockContentionError，
    由事务上下文回滚，正式表不留半成品行。
    """
    handoff_code = policy.require_text(handoff_code, "交接单号", min_len=2, max_len=60)
    to_section = policy.require_text(to_section, "转入工段", min_len=1, max_len=40)
    from_section = policy.require_text(from_section, "转出工段", min_len=1, max_len=40)
    note = (note or "").strip()

    try:
        qty = int(qty_heads or 0)
    except (TypeError, ValueError) as exc:
        raise policy.RuleError("交接头数须为整数") from exc
    if qty < 0:
        raise policy.RuleError("交接头数不能为负")
    try:
        area = float(area_m2 or 0.0)
    except (TypeError, ValueError) as exc:
        raise policy.RuleError("交接面积须为数字") from exc
    if area < 0:
        raise policy.RuleError("交接面积不能为负")

    batch = conn.execute("SELECT * FROM tan_batches WHERE id=?", (int(batch_id),)).fetchone()
    if not batch:
        raise policy.RuleError("转鼓场次不存在")
    if qty == 0:
        qty = int(batch["head_in"])  # 默认整批半成品交接
    if qty > int(batch["head_in"]):
        raise policy.RuleError("交接头数超过该场次进场头数")
    if conn.execute(
        "SELECT id FROM section_handoffs WHERE handoff_code=?", (handoff_code,)
    ).fetchone():
        raise policy.RuleError("交接单号重复")

    # 唯一 holder：同一席位的并发双击也互不视为重入
    holder = f"{user['username']}#{secrets.token_hex(6)}"

    # 争用段：进程内按闸键串行（共享连接形态）+ DB 严格单主闸（跨连接/进程）
    with mutex.thread_gate(GATE_KIND, int(batch_id)):
        mutex.acquire_gate(conn, GATE_KIND, int(batch_id), holder)
        verdict: dict[str, Any] = {}
        handoff_id: int | None = None
        try:
            with store.immediate_txn(conn):
                # ① 停鼓态核验（策略闸唯一口径）
                verdict = _gate_for_batch(conn, int(batch_id))
                if not verdict["allowed"]:
                    # 抛错 -> immediate_txn ROLLBACK -> 正式区零增行
                    raise policy.RuleError(verdict["message"])

                # ② 正式区重复转入校验：一个转鼓批次只许一条正式交接
                dup = conn.execute(
                    "SELECT id, handoff_code FROM section_handoffs WHERE batch_id=? LIMIT 1",
                    (int(batch_id),),
                ).fetchone()
                if dup:
                    raise policy.RuleError(
                        f"该批次已办理下工段正式交接 {dup['handoff_code']}，禁止重复入账"
                    )

                # ③ 写入下工段正式账（与核验/校验同事务）
                latest_card = halt_flow.latest_card_for_batch(conn, int(batch_id))
                cur = conn.execute(
                    """
                    INSERT INTO section_handoffs
                        (handoff_code, batch_id, halt_card_id,
                         from_section, to_section, qty_heads, area_m2,
                         status, gate_verdict, gate_tone,
                         created_by, created_at, note)
                    VALUES (?, ?, ?, ?, ?, ?, ?, '正式入账', ?, ?, ?, ?, ?)
                    """,
                    (
                        handoff_code,
                        int(batch_id),
                        latest_card["id"] if latest_card else None,
                        from_section,
                        to_section,
                        qty,
                        round(area, 4),
                        verdict["verdict"],
                        verdict["tone"],
                        user["username"],
                        _now(),
                        note[:300],
                    ),
                )
                handoff_id = int(cur.lastrowid)
        finally:
            mutex.release(conn, GATE_KIND, int(batch_id), holder)

    # 事务已提交后再写审计（审计自身提交，不影响正式账边界）
    identity.audit(
        conn,
        user["username"],
        "工段交接正式入账",
        f"{handoff_code} batch={batch['batch_code']} qty={qty} -> {to_section} "
        f"verdict={verdict.get('verdict')}",
    )

    row = conn.execute(
        "SELECT * FROM section_handoffs WHERE id=?", (handoff_id,)
    ).fetchone()
    item = dict(row)
    item["gate"] = verdict
    return item
