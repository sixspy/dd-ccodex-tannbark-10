"""实体级互斥，防止并发结批与重复扣面积。

tannbark-10 起另提供「停鼓转入闸」严格单主闸 :func:`acquire_gate`：
- DB 层以 ``UNIQUE(kind, ref_id)`` + ``INSERT ... ON CONFLICT DO NOTHING``
  原子占位，跨连接/跨进程都只有一个持有者；
- 进程内再以按闸键的 :class:`threading.Lock` 串行化关键区，
  保护现行 app 单条 sqlite 连接被线程池共享的形态，避免同连接事务交错。
"""
from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone


class LockContentionError(RuntimeError):
    """闸面被并发请求占用（停鼓转入闸双成防线）。"""


_thread_gates: dict[tuple[str, int], threading.Lock] = {}
_thread_gates_guard = threading.Lock()


def _thread_gate(kind: str, ref_id: int) -> threading.Lock:
    key = (kind.strip(), int(ref_id))
    with _thread_gates_guard:
        lock = _thread_gates.get(key)
        if lock is None:
            lock = threading.Lock()
            _thread_gates[key] = lock
        return lock


@contextmanager
def thread_gate(kind: str, ref_id: int):
    """按闸键的进程内互斥段（与 DB 严格闸配合使用）。"""
    lock = _thread_gate(kind, ref_id)
    lock.acquire()
    try:
        yield
    finally:
        lock.release()


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def acquire(conn: sqlite3.Connection, kind: str, ref_id: int, holder: str, ttl_sec: int = 900) -> None:
    kind = kind.strip()
    conn.execute(
        """
        INSERT INTO mutex_locks (kind, ref_id, holder, acquired_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(kind, ref_id) DO UPDATE SET
          holder=excluded.holder,
          acquired_at=excluded.acquired_at
        WHERE mutex_locks.holder = excluded.holder
        """,
        (kind, ref_id, holder, _now()),
    )
    row = conn.execute(
        "SELECT holder FROM mutex_locks WHERE kind=? AND ref_id=?",
        (kind, ref_id),
    ).fetchone()
    if row and row["holder"] != holder:
        raise PermissionError(f"资源被 {row['holder']} 占用")
    conn.commit()


def release(conn: sqlite3.Connection, kind: str, ref_id: int, holder: str) -> None:
    conn.execute(
        "DELETE FROM mutex_locks WHERE kind=? AND ref_id=? AND holder=?",
        (kind, ref_id, holder),
    )
    conn.commit()


def acquire_gate(
    conn: sqlite3.Connection,
    kind: str,
    ref_id: int,
    holder: str,
    ttl_sec: int = 900,
) -> None:
    """停鼓转入闸专用：严格单主占位，冲突即抛 :class:`LockContentionError`。

    与旧 :func:`acquire` 的区别：不做「同 holder 接管」，每个并发请求使用
    唯一 holder（用户名+随机串），因此同一工段长的双击/双请求也互斥。
    """
    kind = kind.strip()
    ref_id = int(ref_id)
    conn.execute(
        """
        INSERT INTO mutex_locks (kind, ref_id, holder, acquired_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(kind, ref_id) DO NOTHING
        """,
        (kind, ref_id, holder, _now()),
    )
    conn.commit()
    row = conn.execute(
        "SELECT holder FROM mutex_locks WHERE kind=? AND ref_id=?",
        (kind, ref_id),
    ).fetchone()
    if not row:
        raise LockContentionError(f"闸 {kind}:{ref_id} 占位失败")
    if row["holder"] != holder:
        raise LockContentionError(
            f"停鼓转入闸被并发请求 {row['holder']} 占用，本次转入受控拒绝"
        )


def list_locks(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT id, kind, ref_id, holder, acquired_at FROM mutex_locks ORDER BY acquired_at DESC"
    ).fetchall()
    return [dict(r) for r in rows]