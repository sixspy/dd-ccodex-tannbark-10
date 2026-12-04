"""tb_f10_halt_xfer · 失败测甲：停鼓态转入必须同事务拦截，正式区不增行。

工单 tannbark-10 取舍（本文件锁定甲路径口径）：
  甲路径 —— 停鼓态核验与下段转入写入、校验在同一事务；
  闸裁决失败即 ROLLBACK，``section_handoffs``（下工段正式账）不增任何行。

独核句：**停鼓牌未撤，下段账只许影子待转**；本班采甲路径，
停鼓未撤时连影子外的正式行都不得落库（拒绝即零行），不设乙路径影子匣、不双轨。

复现夹具：``停鼓半成品转入下段``（tests/conftest.py，自含隔离卷）。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from backend import halt_flow, handoff_flow
from backend.policy import RuleError

ROOT = Path(__file__).resolve().parents[1]


def _formal_count(conn, batch_id: int) -> int:
    return int(
        conn.execute(
            "SELECT COUNT(*) FROM section_handoffs WHERE batch_id=?",
            (batch_id,),
        ).fetchone()[0]
    )


def _all_formal_codes(conn) -> list[str]:
    return [
        r[0]
        for r in conn.execute(
            "SELECT handoff_code FROM section_handoffs ORDER BY id"
        ).fetchall()
    ]


# ---------------------------------------------------------------------------
# 0. 先用夹具「停鼓半成品转入下段」复现事故现场
# ---------------------------------------------------------------------------


def test_fixture_停鼓半成品转入下段_现场成立(停鼓半成品转入下段):
    s = 停鼓半成品转入下段
    assert s.card["status"] == "停鼓中"
    assert s.card["shift"] == "癸班"
    card = halt_flow.active_card_for_batch(s.conn, s.batch_id)
    assert card is not None
    assert card["card_code"] == s.card_code
    # 事故前正式下段账为空：正是「中途停鼓却转入正式账」要堵的边界
    assert _formal_count(s.conn, s.batch_id) == 0


# ---------------------------------------------------------------------------
# 1. 失败测甲（服务层）：停鼓态强转 -> 抛 RuleError，正式账零增行
# ---------------------------------------------------------------------------


def test_甲_停鼓态转入被同事务拒绝_正式下段行零增长(停鼓半成品转入下段):
    s = 停鼓半成品转入下段
    before = _formal_count(s.conn, s.batch_id)

    with pytest.raises(RuleError) as exc:
        handoff_flow.create_handoff(
            s.conn,
            s.user,
            handoff_code="XFER-F10-JIA-01",
            batch_id=s.batch_id,
            to_section="厚度检选工段",
            qty_heads=s.head_in,
            note="癸班停鼓中强转下工段（事故复现）",
        )

    msg = str(exc.value)
    assert "停鼓" in msg, f"拒绝信息须点明停鼓牌未撤，实际：{msg}"

    # 落库边界可断言：失败后正式区不增行
    assert _formal_count(s.conn, s.batch_id) == before == 0
    assert _all_formal_codes(s.conn) == []
    # 停鼓牌仍然挂着（核验不得顺手撤牌）
    assert halt_flow.active_card_for_batch(s.conn, s.batch_id) is not None


def test_甲_重复尝试仍零行且牌号不被改写(停鼓半成品转入下段):
    s = 停鼓半成品转入下段
    for code in ("XFER-F10-JIA-02", "XFER-F10-JIA-03"):
        with pytest.raises(RuleError):
            handoff_flow.create_handoff(
                s.conn,
                s.user,
                handoff_code=code,
                batch_id=s.batch_id,
                qty_heads=10,
            )
    assert _formal_count(s.conn, s.batch_id) == 0
    card = halt_flow.get_card(s.conn, s.card_id)
    assert card["status"] == "停鼓中"
    assert card["withdrawn_at"] == ""


# ---------------------------------------------------------------------------
# 2. 失败测甲（HTTP 全链路）：POST /api/handoffs 必须 400 且不落正式行
# ---------------------------------------------------------------------------


def test_甲_http_转入接口停鼓态返回400且正式账为空(
    halt_client, 停鼓半成品转入下段
):
    s = 停鼓半成品转入下段
    from conftest import login_seat

    headers = login_seat(halt_client)
    r = halt_client.post(
        "/api/handoffs",
        headers=headers,
        json={
            "handoff_code": "XFER-F10-HTTP-JIA",
            "batch_id": s.batch_id,
            "to_section": "厚度检选工段",
            "qty_heads": s.head_in,
            "note": "HTTP 强转复现",
        },
    )
    assert r.status_code == 400, r.text
    body = r.json()
    assert body["ok"] is False
    assert "停鼓" in body["error"]

    # 接口读回的正式账仍为空
    listing = halt_client.get("/api/handoffs", headers=headers)
    assert listing.status_code == 200
    assert listing.json()["items"] == []
    assert _formal_count(s.conn, s.batch_id) == 0


def test_甲_只读席位无权发起交接(halt_client, 停鼓半成品转入下段):
    from conftest import login_seat

    headers = login_seat(halt_client, "viewer", "bark-demo")
    r = halt_client.post(
        "/api/handoffs",
        headers=headers,
        json={"handoff_code": "XFER-F10-VIEWER", "batch_id": 2, "qty_heads": 1},
    )
    assert r.status_code == 401


# ---------------------------------------------------------------------------
# 3. 正向对照：撤牌后甲路径放行，同事务落一条正式行；再次转入按重复拒绝
#    （证明闸是「看牌」而非一刀切，且写路径只有一条）
# ---------------------------------------------------------------------------


def test_甲_撤牌后放行落正式行_重复转入被拒(停鼓半成品转入下段):
    s = 停鼓半成品转入下段
    withdrawn = halt_flow.withdraw_halt(
        s.conn, s.user, card_id=s.card_id, note="故障排除，撤牌恢复转鼓"
    )
    assert withdrawn["status"] == "已撤牌"
    assert halt_flow.active_card_for_batch(s.conn, s.batch_id) is None

    item = handoff_flow.create_handoff(
        s.conn,
        s.user,
        handoff_code="XFER-F10-OK-01",
        batch_id=s.batch_id,
        to_section="厚度检选工段",
        qty_heads=s.head_in,
    )
    assert item["status"] == "正式入账"
    assert item["gate_verdict"] == "PASS_NO_ACTIVE_HALT"
    assert _formal_count(s.conn, s.batch_id) == 1

    with pytest.raises(RuleError, match="重复"):
        handoff_flow.create_handoff(
            s.conn,
            s.user,
            handoff_code="XFER-F10-OK-02",
            batch_id=s.batch_id,
            qty_heads=1,
        )
    assert _formal_count(s.conn, s.batch_id) == 1


# ---------------------------------------------------------------------------
# 4. 停鼓页契约：页面工件存在、起手页序第一页、文案锁定独核句与甲路径
# ---------------------------------------------------------------------------


def test_停鼓页_工件与口径契约():
    page = ROOT / "frontend" / "js" / "views" / "halt.js"
    assert page.is_file(), "缺少停鼓页 frontend/js/views/halt.js"
    src = page.read_text(encoding="utf-8")
    assert "ViewHalt" in src
    assert "/api/halt/cards" in src or "haltCards" in src
    assert "停鼓牌未撤" in src
    # 停鼓页必须渲染状态标签并提供撤牌动作，不得只做静态展示
    assert "withdraw" in src.lower() or "haltWithdraw" in src


def test_页序_导航中停鼓页先于交接页且两页已挂载():
    app_js = (ROOT / "frontend" / "js" / "app.js").read_text(encoding="utf-8")
    idx_halt = app_js.index('id: "halt"')
    idx_handoff = app_js.index('id: "handoff"')
    assert idx_halt < idx_handoff, "页序须按停鼓页起手，再核交接页"
    assert "ViewHalt" in app_js and "ViewHandoff" in app_js
    html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
    assert "js/views/halt.js" in html
    assert "js/views/handoff.js" in html
    # 停鼓页脚本在 app.js 之前加载
    assert html.index("views/halt.js") < html.index("app.js")
    assert html.index("views/handoff.js") < html.index("app.js")
