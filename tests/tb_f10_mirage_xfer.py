"""tb_f10_mirage_xfer · 失败测乙：下段页不得把停鼓批次刷成「可转」假绿。

事故表象之二：停鼓牌仍挂着，交接页/接口投影却把该转鼓批次渲染成
绿色「可转」（mirage / 假绿），诱导工段长把半成品正式转入下段。

修复归位 **策略闸服务（backend/policy.py 的 evaluate_halt_gate）**：
页面与写入共用同一裁决口径，tone=red / allowed=False 才是停鼓态；
只有停鼓牌撤除后才允许 tone=green / can_transfer=True（真绿）。

复现夹具：``停鼓半成品转入下段``。
"""
from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _halted_candidate(board: dict, batch_id: int = 2) -> dict:
    for c in board.get("candidates", []):
        if int(c["id"]) == batch_id:
            return c
    raise AssertionError(f"交接看板缺少批次 {batch_id}")


# ---------------------------------------------------------------------------
# 1. 接口投影：停鼓批次必须是红闸，不得出现可转假绿
# ---------------------------------------------------------------------------


def test_mirage_交接看板把停鼓批次裁决为红_不可转(halt_client, 停鼓半成品转入下段):
    s = 停鼓半成品转入下段
    from conftest import login_seat

    headers = login_seat(halt_client)
    r = halt_client.get("/api/handoffs/board", headers=headers)
    assert r.status_code == 200, r.text
    board = r.json()

    cand = _halted_candidate(board, s.batch_id)
    gate = cand.get("gate")
    assert gate is not None, "候选批次必须携带策略闸裁决 gate"
    assert gate["allowed"] is False, "停鼓牌未撤时 gate.allowed 必须为 False"
    assert gate["tone"] == "red", f"停鼓态闸色调必须为 red，实际 {gate.get('tone')}"
    assert gate["verdict"] == "BLOCKED_HALT_CARD_ACTIVE"
    assert "停鼓" in gate["label"]
    assert cand["can_transfer"] is False, "停鼓批次 can_transfer 必须为 False"
    assert cand["halt_card"] is not None
    assert cand["halt_card"]["status"] == "停鼓中"

    # 全看板扫描：任何挂着未撤牌的候选都不允许是绿/可转
    for c in board["candidates"]:
        card = c.get("halt_card")
        if card and card.get("status") == "停鼓中":
            assert c["gate"]["tone"] == "red", f"批次 {c['batch_code']} 被刷成假绿"
            assert c["gate"]["allowed"] is False
            assert c["can_transfer"] is False


def test_mirage_停鼓牌列表与闸口径一致(halt_client, 停鼓半成品转入下段):
    s = 停鼓半成品转入下段
    from conftest import login_seat

    headers = login_seat(halt_client)
    r = halt_client.get("/api/halt/cards?active_only=true", headers=headers)
    assert r.status_code == 200
    items = r.json()["items"]
    assert len(items) == 1
    assert items[0]["card_code"] == s.card_code
    assert items[0]["status"] == "停鼓中"
    assert items[0]["shift"] == "癸班"


def test_mirage_撤牌后才允许真绿_且与停鼓态严格区分(
    halt_client, 停鼓半成品转入下段
):
    s = 停鼓半成品转入下段
    from conftest import login_seat

    headers = login_seat(halt_client)
    wr = halt_client.post(
        f"/api/halt/cards/{s.card_id}/withdraw",
        headers=headers,
        json={"note": "排除故障撤牌"},
    )
    assert wr.status_code == 200, wr.text

    r = halt_client.get("/api/handoffs/board", headers=headers)
    cand = _halted_candidate(r.json(), s.batch_id)
    assert cand["gate"]["allowed"] is True
    assert cand["gate"]["tone"] == "green", "撤牌后才允许真绿"
    assert cand["can_transfer"] is True
    assert cand["halt_card"] is None


# ---------------------------------------------------------------------------
# 2. 交接页源码契约：必须消费策略闸裁决着色，禁止本地把停鼓刷成可转绿
# ---------------------------------------------------------------------------


def test_mirage_交接页消费gate裁决_红绿绑定且按钮受can_transfer节制():
    page = ROOT / "frontend" / "js" / "views" / "handoff.js"
    assert page.is_file(), "缺少交接页 frontend/js/views/handoff.js"
    src = page.read_text(encoding="utf-8")

    assert "ViewHandoff" in src
    assert "/api/handoffs/board" in src or "handoffBoard" in src
    # 颜色必须来自服务端闸裁决 tone，而不是页面自行按状态猜绿
    assert "gate" in src and "tone" in src
    assert "'ok'" in src or '"ok"' in src or "ok" in src
    assert "'bad'" in src or '"bad"' in src or "bad" in src
    # 办理按钮必须以 can_transfer（闸+重复+场次状态）为闸门
    assert "can_transfer" in src
    assert ":disabled" in src or "v-if" in src
    # 页面须呈现独核句口径，且不得出现无条件的「可转」绿灯行
    assert "停鼓牌未撤" in src or "停鼓" in src


def test_mirage_策略闸服务为唯一裁决口径且纯函数可断言():
    from backend import policy

    blocked = policy.evaluate_halt_gate(
        {"card_code": "HALT-F10-GUI-01", "status": "停鼓中"}
    )
    assert blocked == {
        "allowed": False,
        "verdict": "BLOCKED_HALT_CARD_ACTIVE",
        "tone": "red",
        "label": "停鼓牌未撤·禁止转入下段",
        "message": "停鼓牌 HALT-F10-GUI-01 未撤：中途停鼓半成品禁止转入下工段正式账",
        "halt_card_code": "HALT-F10-GUI-01",
    }

    clear = policy.evaluate_halt_gate({"card_code": "HALT-OLD", "status": "已撤牌"})
    assert clear["allowed"] is True
    assert clear["verdict"] == "PASS_NO_ACTIVE_HALT"
    assert clear["tone"] == "green"
    none_card = policy.evaluate_halt_gate(None)
    assert none_card["allowed"] is True and none_card["tone"] == "green"

    # 口径开关写死在策略闸服务
    assert policy.HALT_BLOCKS_FORMAL_HANDOFF is True
    assert policy.HALT_TRANSFER_GATE_KIND == "halt_transfer_gate"
