"""停鼓登记服务（tannbark-10）。

职责：停鼓牌（halt_cards）的登记、撤牌与查询。停鼓牌是
「停鼓转入闸」（backend.policy.evaluate_halt_gate）的唯一状态源：

- ``status='停鼓中'`` 即「牌未撤」，对应独核句
  「停鼓牌未撤，下段账只许影子待转」——本班甲路径下正式账零增行；
- ``status='已撤牌'`` 留痕，闸才放行交接。

本服务与工段交接服务（handoff_flow）必须联改联调，不允许只改一侧交差。
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from typing import Any

from backend import identity, policy


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _fetch_card(conn: sqlite3.Connection, card_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM halt_cards WHERE id=?", (int(card_id),)).fetchone()
    return dict(row) if row else None


def get_card(conn: sqlite3.Connection, card_id: int) -> dict[str, Any]:
    card = _fetch_card(conn, card_id)
    if card is None:
        raise policy.RuleError("停鼓牌不存在")
    return card


def active_card_for_batch(conn: sqlite3.Connection, batch_id: int) -> dict[str, Any] | None:
    """返回某转鼓批次当前未撤的停鼓牌（无则 None）。闸核验只认这个。"""
    row = conn.execute(
        """
        SELECT * FROM halt_cards
        WHERE batch_id=? AND status=?
        ORDER BY id DESC LIMIT 1
        """,
        (int(batch_id), policy.HALT_CARD_ACTIVE_STATUS),
    ).fetchone()
    return dict(row) if row else None


def latest_card_for_batch(conn: sqlite3.Connection, batch_id: int) -> dict[str, Any] | None:
    """该批次最近一张停鼓牌（含已撤），用于交接行溯源挂接。"""
    row = conn.execute(
        "SELECT * FROM halt_cards WHERE batch_id=? ORDER BY id DESC LIMIT 1",
        (int(batch_id),),
    ).fetchone()
    return dict(row) if row else None


def list_cards(
    conn: sqlite3.Connection,
    *,
    active_only: bool = False,
    batch_id: int | None = None,
) -> list[dict[str, Any]]:
    sql = """
        SELECT h.*, b.batch_code, b.status AS batch_status,
               v.vat_code
        FROM halt_cards h
        JOIN tan_batches b ON b.id = h.batch_id
        JOIN tann_vats v ON v.id = b.vat_id
        WHERE 1=1
    """
    params: list[Any] = []
    if active_only:
        sql += " AND h.status=?"
        params.append(policy.HALT_CARD_ACTIVE_STATUS)
    if batch_id is not None:
        sql += " AND h.batch_id=?"
        params.append(int(batch_id))
    sql += " ORDER BY h.id DESC"
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def register_halt(
    conn: sqlite3.Connection,
    user: dict,
    *,
    card_code: str,
    batch_id: int,
    shift: str = "癸班",
    reason: str = "",
    note: str = "",
) -> dict[str, Any]:
    """登记停鼓牌（工段长现场挂牌）。一个在制转鼓批次同时只许一张未撤牌。"""
    card_code = policy.require_text(card_code, "停鼓牌号", min_len=2, max_len=60)
    shift = policy.require_text(shift, "班次", min_len=1, max_len=20)
    reason = (reason or "").strip()
    note = (note or "").strip()

    batch = conn.execute(
        """
        SELECT b.*, v.vat_code
        FROM tan_batches b JOIN tann_vats v ON v.id=b.vat_id
        WHERE b.id=?
        """,
        (int(batch_id),),
    ).fetchone()
    if not batch:
        raise policy.RuleError("转鼓场次不存在")
    if batch["status"] not in ("鞣制中",):
        raise policy.RuleError(f"场次 {batch['batch_code']} 当前为「{batch['status']}」，不能登记中途停鼓")
    if conn.execute(
        "SELECT id FROM halt_cards WHERE card_code=?", (card_code,)
    ).fetchone():
        raise policy.RuleError("停鼓牌号重复")
    active = active_card_for_batch(conn, int(batch_id))
    if active is not None:
        raise policy.RuleError(
            f"转鼓批次 {batch['batch_code']} 已有未撤停鼓牌 {active['card_code']}，"
            "须先撤牌再登记"
        )

    cur = conn.execute(
        """
        INSERT INTO halt_cards
            (card_code, batch_id, shift, reason, status,
             registered_by, registered_at, note)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            card_code,
            int(batch_id),
            shift,
            reason[:200],
            policy.HALT_CARD_ACTIVE_STATUS,
            user["username"],
            _now(),
            note[:300],
        ),
    )
    conn.commit()
    identity.audit(
        conn,
        user["username"],
        "登记停鼓牌",
        f"{card_code} batch={batch['batch_code']} shift={shift} reason={reason[:80]}",
    )
    return get_card(conn, int(cur.lastrowid))


def withdraw_halt(
    conn: sqlite3.Connection,
    user: dict,
    *,
    card_id: int | None = None,
    card_code: str | None = None,
    note: str = "",
) -> dict[str, Any]:
    """撤停鼓牌（牌撤后闸才放行下段交接）。"""
    if card_id is not None:
        card = _fetch_card(conn, int(card_id))
    elif card_code:
        row = conn.execute(
            "SELECT * FROM halt_cards WHERE card_code=?", (card_code.strip(),)
        ).fetchone()
        card = dict(row) if row else None
    else:
        raise policy.RuleError("须指定停鼓牌")
    if card is None:
        raise policy.RuleError("停鼓牌不存在")
    if card["status"] != policy.HALT_CARD_ACTIVE_STATUS:
        raise policy.RuleError(f"停鼓牌 {card['card_code']} 已撤，请勿重复撤牌")

    conn.execute(
        """
        UPDATE halt_cards
        SET status='已撤牌', withdrawn_at=?, withdrawn_by=?, note=?
        WHERE id=?
        """,
        (_now(), user["username"], (note or card["note"])[:300], card["id"]),
    )
    conn.commit()
    identity.audit(
        conn,
        user["username"],
        "撤停鼓牌",
        f"{card['card_code']} by {user['username']} note={(note or '')[:80]}",
    )
    return get_card(conn, card["id"])
