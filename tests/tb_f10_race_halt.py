"""tb_f10_race_halt · 争用失败测：停鼓转入闸并发双请求「双成须红」。

争用面（另起一段）：**停鼓转入闸**，锁键 ``halt_transfer_gate:<batch_id>``。

断言口径：
- 两个并发转入请求**绝不允许同时成功**（双成 -> 本测试红）；
- 停鼓牌未撤时，双请求的正式下段行增量必须为 0；
- 撤牌放行后，双请求恰好一成、正式账恰好一行，另一请求受控拒绝；
- 锁争用服务（backend/mutex.py）的严格单主闸必须在裸并发下只放一个持有者。

另校验并发双请求脚本 ``race_tb_f10_halt.py`` 工件在位且含双成即退出 1 的红判。
"""
from __future__ import annotations

import threading
import time
from pathlib import Path

import httpx
import pytest

from backend import halt_flow, handoff_flow, mutex, store

ROOT = Path(__file__).resolve().parents[1]
GATE_KIND = "halt_transfer_gate"


def _formal_count(conn, batch_id: int) -> int:
    return int(
        conn.execute(
            "SELECT COUNT(*) FROM section_handoffs WHERE batch_id=?",
            (batch_id,),
        ).fetchone()[0]
    )


# ---------------------------------------------------------------------------
# 1. 锁争用服务：裸双线程抢同一闸，严格单主（红->绿归位 mutex.py）
# ---------------------------------------------------------------------------


def test_race_锁闸双抢只许一个持有者(停鼓半成品转入下段):
    s = 停鼓半成品转入下段
    outcomes: list[dict] = []
    barrier = threading.Barrier(2)

    def grab(idx: int) -> None:
        conn = store.connect(s.db_path)  # 每个线程独立连接，真实 SQLite 争用
        try:
            barrier.wait()
            try:
                mutex.acquire_gate(conn, GATE_KIND, s.batch_id, holder=f"racer-{idx}")
                outcomes.append({"idx": idx, "won": True})
                time.sleep(0.05)  # 持有一小段，放大争用窗口
                mutex.release(conn, GATE_KIND, s.batch_id, f"racer-{idx}")
            except mutex.LockContentionError as e:
                outcomes.append({"idx": idx, "won": False, "error": str(e)})
        finally:
            conn.close()

    threads = [threading.Thread(target=grab, args=(i,)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)

    assert len(outcomes) == 2
    winners = [o for o in outcomes if o["won"]]
    losers = [o for o in outcomes if not o["won"]]
    assert len(winners) == 1, f"停鼓转入闸出现双主：{outcomes}"
    assert len(losers) == 1
    assert "占用" in losers[0]["error"]


# ---------------------------------------------------------------------------
# 2. 工单核心争用断言：停鼓态双并发转入，双成必须红
# ---------------------------------------------------------------------------


def test_race_停鼓态双并发转入_双成即红且正式行零增长(停鼓半成品转入下段):
    s = 停鼓半成品转入下段
    results: list[dict] = []
    barrier = threading.Barrier(2)

    def xfer(idx: int, code: str) -> None:
        conn = store.connect(s.db_path)
        try:
            barrier.wait()
            try:
                item = handoff_flow.create_handoff(
                    conn,
                    s.user,
                    handoff_code=code,
                    batch_id=s.batch_id,
                    to_section="厚度检选工段",
                    qty_heads=s.head_in,
                    note=f"race dual {idx}",
                )
                results.append({"idx": idx, "ok": True, "code": item["handoff_code"]})
            except Exception as e:  # 受控拒绝（RuleError / LockContentionError）
                results.append({"idx": idx, "ok": False, "error": f"{type(e).__name__}: {e}"})
        finally:
            conn.close()

    t0 = threading.Thread(target=xfer, args=(0, "XFER-RACE-HALT-A"))
    t1 = threading.Thread(target=xfer, args=(1, "XFER-RACE-HALT-B"))
    t0.start(); t1.start()
    t0.join(timeout=15); t1.join(timeout=15)

    assert len(results) == 2, results
    ok_count = sum(1 for r in results if r["ok"])
    # 「停鼓转入闸双成须红」：两个都成功就是事故复现，测试必须判红
    assert not (results[0]["ok"] and results[1]["ok"]), (
        f"停鼓转入闸双成：两个并发转入同时成功 -> {results}"
    )
    assert ok_count == 0, f"停鼓牌未撤，双请求都不得成功：{results}"
    assert _formal_count(s.conn, s.batch_id) == 0
    # 至少一个请求给出可识别的受控拒绝
    assert any(("停鼓" in r["error"] or "占用" in r["error"]) for r in results), results


# ---------------------------------------------------------------------------
# 3. 撤牌放行后双并发：恰好一成、正式账恰好一行（闸不重复放行）
# ---------------------------------------------------------------------------


def test_race_撤牌后双并发_恰好一成且正式账一行(停鼓半成品转入下段):
    s = 停鼓半成品转入下段
    halt_flow.withdraw_halt(s.conn, s.user, card_id=s.card_id, note="race 撤牌")
    results: list[dict] = []
    barrier = threading.Barrier(2)

    def xfer(idx: int, code: str) -> None:
        conn = store.connect(s.db_path)
        try:
            barrier.wait()
            try:
                item = handoff_flow.create_handoff(
                    conn, s.user, handoff_code=code,
                    batch_id=s.batch_id, qty_heads=s.head_in,
                )
                results.append({"idx": idx, "ok": True, "id": item["id"], "code": code})
            except Exception as e:
                results.append({"idx": idx, "ok": False, "error": f"{type(e).__name__}: {e}"})
        finally:
            conn.close()

    threads = [
        threading.Thread(target=xfer, args=(0, "XFER-RACE-OK-A")),
        threading.Thread(target=xfer, args=(1, "XFER-RACE-OK-B")),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=15)

    assert len(results) == 2
    oks = [r for r in results if r["ok"]]
    assert len(oks) == 1, f"撤牌后双并发必须恰好一成：{results}"
    assert _formal_count(s.conn, s.batch_id) == 1
    # 正式账中唯一一行的单号必须就是获胜请求的单号
    codes = [
        r[0]
        for r in s.conn.execute(
            "SELECT handoff_code FROM section_handoffs WHERE batch_id=?",
            (s.batch_id,),
        ).fetchall()
    ]
    assert codes == [oks[0]["code"]], f"正式账单号与获胜请求不一致：{codes} vs {oks}"


# ---------------------------------------------------------------------------
# 4. HTTP 真并发：uvicorn 线程内起现行 app，双请求打 /api/handoffs
# ---------------------------------------------------------------------------


@pytest.fixture()
def race_http_base(tmp_path):
    """起一个真实 uvicorn（守护线程），卷为临时库并搭好停鼓现场。"""
    import socket

    import uvicorn

    import app as app_module

    db_path = tmp_path / "race_http.db"
    conn = store.connect(db_path)
    store.bootstrap(conn)
    user = {"id": 1, "username": "tanner", "display_name": "工段长", "role": "工段长"}
    halt_flow.register_halt(
        conn, user, card_code="HALT-RACE-HTTP", batch_id=2,
        shift="癸班", reason="HTTP 并发双请求",
    )

    old_conn = app_module._conn
    app_module._conn = conn

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()

    config = uvicorn.Config(app_module.app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(config)
    server_thread = threading.Thread(target=server.run, daemon=True)
    server_thread.start()

    base = f"http://127.0.0.1:{port}"
    deadline = time.time() + 15
    while time.time() < deadline:
        try:
            if httpx.get(base + "/api/health", timeout=1.0).status_code == 200:
                break
        except Exception:
            time.sleep(0.1)
    else:
        raise RuntimeError("race http server 未就绪")

    try:
        yield base, conn
    finally:
        server.should_exit = True
        server_thread.join(timeout=8)
        app_module._conn = old_conn
        conn.close()


def test_race_http_双请求打停鼓转入闸_无一双成(race_http_base):
    base, conn = race_http_base
    login = httpx.post(
        base + "/api/login",
        json={"username": "tanner", "password": "bark-demo"},
        timeout=10,
    )
    assert login.status_code == 200, login.text
    headers = {"X-Token": login.json()["token"]}

    outcomes: list[dict] = []
    barrier = threading.Barrier(2)

    def post(idx: int, code: str) -> None:
        barrier.wait()
        try:
            r = httpx.post(
                base + "/api/handoffs",
                headers=headers,
                json={
                    "handoff_code": code,
                    "batch_id": 2,
                    "to_section": "厚度检选工段",
                    "qty_heads": 36,
                },
                timeout=15,
            )
            outcomes.append({"idx": idx, "status": r.status_code, "body": r.json()})
        except Exception as e:
            outcomes.append({"idx": idx, "status": 0, "error": str(e)})

    threads = [
        threading.Thread(target=post, args=(0, "XFER-RACE-HTTP-A")),
        threading.Thread(target=post, args=(1, "XFER-RACE-HTTP-B")),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=25)

    assert len(outcomes) == 2, outcomes
    both_ok = all(o.get("status") == 200 for o in outcomes)
    assert not both_ok, f"停鼓转入闸 HTTP 双成：{outcomes}"
    # 停鼓态下两个请求都应被受控拒绝（400 业务闸 / 409 争用），不得 5xx
    for o in outcomes:
        assert o.get("status") in (400, 409), f"并发请求未被受控拒绝：{o}"
        assert o["body"].get("ok") is False
    assert int(
        conn.execute(
            "SELECT COUNT(*) FROM section_handoffs WHERE batch_id=2"
        ).fetchone()[0]
    ) == 0


# ---------------------------------------------------------------------------
# 5. 并发双请求脚本工件契约：race_tb_f10_halt 在位，双成 -> 退出码 1（红判）
# ---------------------------------------------------------------------------


def test_race_脚本_race_tb_f10_halt_工件与红判契约():
    script = ROOT / "race_tb_f10_halt.py"
    assert script.is_file(), "缺少并发双请求脚本 race_tb_f10_halt.py（仓库根）"
    src = script.read_text(encoding="utf-8")
    assert "httpx" in src
    assert "/api/login" in src
    assert "/api/handoffs" in src
    assert "Barrier" in src or "barrier" in src
    # 双成必须判红并以非零退出
    assert "sys.exit(1)" in src
    assert "双成" in src
    # 席位口令与卷路径走现行包
    assert "bark-demo" in src
    assert "db_path" in src or "TANNBARK_DB" in src
