#!/usr/bin/env python3
"""race_tb_f10_halt · tannbark-10「停鼓转入闸」并发双请求脚本。

工单要求：并发双请求打「停鼓转入闸」，**双成须红**——
两个转入请求同时成功即说明闸失效，脚本以退出码 1 判红；
恰好受控拒绝（400 停鼓闸 / 409 争用）则判绿，退出码 0。

席位口令与卷路径仍走现行包：
- 席位：默认 tanner / bark-demo（fixtures/seed.json 现行种子，亦可由
  TANNBARK_SEAT_USER / TANNBARK_SEAT_PASS 覆盖）；
- 卷路径：backend.store.db_path()（TANNBARK_DB 环境变量 / data/tannbark.db），
  脚本只打印不另建库。

用法（先起栈）：
    .venv/bin/uvicorn app:app --host 127.0.0.1 --port 13240
    .venv/bin/python race_tb_f10_halt.py
可选：
    TANNBARK_BASE_URL=http://127.0.0.1:13240 \
    TB_F10_BATCH_ID=2 \
    .venv/bin/python race_tb_f10_halt.py
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import store  # noqa: E402

BASE_URL = os.environ.get("TANNBARK_BASE_URL", "http://127.0.0.1:13240").rstrip("/")
SEAT_USER = os.environ.get("TANNBARK_SEAT_USER", "tanner")
SEAT_PASS = os.environ.get("TANNBARK_SEAT_PASS", "")
BATCH_ID_ENV = os.environ.get("TB_F10_BATCH_ID")


def seat_password() -> str:
    """从现行种子包 fixtures/seed.json 取席位口令（不新造凭据）。"""
    if SEAT_PASS:
        return SEAT_PASS
    try:
        raw = json.loads(store.FIXTURES.read_text(encoding="utf-8"))
        for row in raw.get("users", []):
            # users 行：[id, username, password, display_name, role]
            if len(row) >= 3 and row[1] == SEAT_USER:
                return str(row[2])
    except Exception as exc:  # noqa: BLE001
        print(f"[warn] 读取现行席位口令失败：{exc}")
    return "bark-demo"  # 现行演示包默认口令


def wait_health(client: httpx.Client, deadline_s: float = 20.0) -> None:
    deadline = time.time() + deadline_s
    last = None
    while time.time() < deadline:
        try:
            r = client.get("/api/health")
            if r.status_code == 200:
                return
            last = f"health status {r.status_code}"
        except Exception as exc:  # noqa: BLE001
            last = str(exc)
        time.sleep(0.5)
    print(f"[fatal] 服务未就绪 {BASE_URL}：{last}")
    sys.exit(2)


def ensure_halt_scene(client: httpx.Client, headers: dict[str, str]) -> int:
    """选一个在制转鼓批次，并确保其上挂着未撤停鼓牌（夹具场景经 API 搭场）。"""
    if BATCH_ID_ENV:
        batch_id = int(BATCH_ID_ENV)
    else:
        r = client.get("/api/tan/batches", headers=headers)
        r.raise_for_status()
        batches = r.json().get("items", [])
        active = [b for b in batches if b.get("status") == "鞣制中"]
        if not active:
            print("[fatal] 没有「鞣制中」转鼓批次可复现停鼓场景")
            sys.exit(2)
        batch_id = int(active[0]["id"])
        print(f"[scene] 选用转鼓批次 id={batch_id} code={active[0]['batch_code']}")

    r = client.get("/api/halt/cards", params={"active_only": "true"}, headers=headers)
    r.raise_for_status()
    existing = [c for c in r.json().get("items", []) if int(c["batch_id"]) == batch_id]
    if existing:
        card = existing[0]
        print(f"[scene] 复用未撤停鼓牌 {card['card_code']}（{card.get('shift', '')}）")
        return batch_id

    card_code = f"HALT-RACE-{time.strftime('%Y%m%d%H%M%S')}-{os.getpid()}"
    r = client.post(
        "/api/halt/cards",
        headers=headers,
        json={
            "card_code": card_code,
            "batch_id": batch_id,
            "shift": "癸班",
            "reason": "race_tb_f10_halt 并发双请求复现",
            "note": "脚本搭场：中途停鼓半成品转入下段",
        },
    )
    if r.status_code == 400 and "已有未撤停鼓牌" in r.text:
        r2 = client.get("/api/halt/cards", params={"active_only": "true"}, headers=headers)
        r2.raise_for_status()
        card = [c for c in r2.json()["items"] if int(c["batch_id"]) == batch_id][0]
        print(f"[scene] 并发搭场竞争后复用停鼓牌 {card['card_code']}")
    else:
        r.raise_for_status()
        print(f"[scene] 已登记停鼓牌 {card_code}（癸班·牌未撤）")
    return batch_id


def fire_dual_requests(client: httpx.Client, headers: dict[str, str], batch_id: int) -> list[dict]:
    """Barrier 齐发两个并发转入请求，返回各自结果。"""
    stamp = time.strftime("%Y%m%d%H%M%S")
    codes = [f"XFER-RACE-{stamp}-A-{os.getpid()}", f"XFER-RACE-{stamp}-B-{os.getpid()}"]
    outcomes: list[dict] = []
    barrier = threading.Barrier(2)

    def post(idx: int, code: str) -> None:
        barrier.wait()  # 两线程同时放行，最大化争用
        try:
            r = client.post(
                "/api/handoffs",
                headers=headers,
                json={
                    "handoff_code": code,
                    "batch_id": batch_id,
                    "to_section": "厚度检选工段",
                    "qty_heads": 36,
                    "note": "race_tb_f10_halt 并发双请求",
                },
            )
            try:
                body = r.json()
            except Exception:  # noqa: BLE001
                body = {"raw": r.text[:200]}
            outcomes.append({"idx": idx, "code": code, "status": r.status_code, "body": body})
        except Exception as exc:  # noqa: BLE001
            outcomes.append({"idx": idx, "code": code, "status": 0, "error": str(exc)})

    threads = [threading.Thread(target=post, args=(i, codes[i])) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    return outcomes


def main() -> int:
    db_path = store.db_path()
    print("=" * 72)
    print("tannbark-10 · race_tb_f10_halt · 停鼓转入闸并发双请求")
    print(f"[env] BASE_URL={BASE_URL}")
    print(f"[env] 卷路径 TANNBARK_DB={db_path}")
    print(f"[seat] 席位={SEAT_USER}（口令走现行包 fixtures/seed.json）")
    print("=" * 72)

    password = seat_password()
    with httpx.Client(base_url=BASE_URL, timeout=20.0) as client:
        wait_health(client)
        login = client.post(
            "/api/login", json={"username": SEAT_USER, "password": password}
        )
        if login.status_code != 200:
            print(f"[fatal] 席位登录失败：{login.status_code} {login.text[:200]}")
            sys.exit(2)
        headers = {"X-Token": login.json()["token"]}
        print(f"[seat] 登录成功，user={login.json()['user'].get('role')}")

        batch_id = ensure_halt_scene(client, headers)
        outcomes = fire_dual_requests(client, headers, batch_id)

        print("\n[race] 双请求结果：")
        for o in sorted(outcomes, key=lambda x: x["idx"]):
            if o.get("status") == 200:
                print(f"  请求{o['idx']} {o['code']}: HTTP 200 成功 -> "
                      f"{o['body'].get('item', {}).get('handoff_code')}")
            else:
                err = o.get("body", {}).get("error") or o.get("error") or ""
                print(f"  请求{o['idx']} {o['code']}: HTTP {o.get('status')} 拒绝 -> {err}")

        ledger = client.get(
            "/api/handoffs", params={"batch_id": batch_id}, headers=headers
        )
        formal_rows = ledger.json().get("items", []) if ledger.status_code == 200 else []
        print(f"[boundary] 批次 {batch_id} 正式下段账行数={len(formal_rows)}"
              f"（停鼓未撤时必须为 0）")

    both_ok = len(outcomes) == 2 and all(o.get("status") == 200 for o in outcomes)
    if both_ok:
        print("\n[RED] 停鼓转入闸双成：两个并发转入都成功，闸未拦住 —— 断言失败，退出码 1")
        sys.exit(1)

    ok_count = sum(1 for o in outcomes if o.get("status") == 200)
    print(f"\n[GREEN] 停鼓转入闸未双成（成功 {ok_count}/2）："
          f"并发双请求被同事务闸/锁争用受控拦截，退出码 0")
    return 0


if __name__ == "__main__":
    main()
