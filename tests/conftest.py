"""tannbark-10 共用夹具。

工单编号 tannbark-10，主链路：「中途停鼓半成品禁转入下工段账」。

本文件提供工单点名的夹具 **「停鼓半成品转入下段」**：
- 自建隔离 SQLite 卷（tmp_path），走现行包 ``backend.store.connect/bootstrap``；
- 席位沿用现行种子包（fixtures/seed.json：tanner / bark-demo，角色 工段长）；
- 现场复刻：癸班转鼓批次 TAN-241125（V-东-01，鞣制中，36 头）中途停鼓，
  停鼓牌 HALT-F10-GUI-01 挂牌未撤，半成品待转下工段。

本班独核，不引用任何邻题夹具或既有 data/tannbark.db。
"""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import store  # noqa: E402

# 现行席位口令（与 fixtures/seed.json、README 一致）
SEAT_USERNAME = "tanner"
SEAT_PASSWORD = "bark-demo"

# 种子中唯一「鞣制中」的转鼓场次：batch_id=2 / TAN-241125 / V-东-01
SCENE_BATCH_ID = 2
SCENE_CARD_CODE = "HALT-F10-GUI-01"


@pytest.fixture()
def tanner_user() -> dict:
    return {"id": 1, "username": SEAT_USERNAME, "display_name": "工段长", "role": "工段长"}


@pytest.fixture()
def halt_db(tmp_path: Path):
    """隔离卷：每个测试一个新库，绝不触碰 data/tannbark.db。"""
    db_path = tmp_path / "tannbark_f10_halt.db"
    conn = store.connect(db_path)
    store.bootstrap(conn)  # 建表 + 导入现行 seed.json
    try:
        yield conn, db_path
    finally:
        conn.close()


@pytest.fixture()
def halt_scenario(halt_db, tanner_user) -> SimpleNamespace:
    """「停鼓半成品转入下段」事故现场（实现落地后通过停鼓登记服务搭场）。"""
    from backend import halt_flow

    conn, db_path = halt_db
    batch = conn.execute(
        "SELECT id, batch_code, vat_id, head_in, status FROM tan_batches WHERE id=?",
        (SCENE_BATCH_ID,),
    ).fetchone()
    assert batch is not None, "种子缺少场景批次 TAN-241125"
    assert batch["status"] == "鞣制中", f"场景批次须在鞣制中，实际 {batch['status']}"

    card = halt_flow.register_halt(
        conn,
        tanner_user,
        card_code=SCENE_CARD_CODE,
        batch_id=SCENE_BATCH_ID,
        shift="癸班",
        reason="癸班中途停鼓：主鼓异响待修",
        note="晨检事故复现：停鼓半成品不得转入下工段正式账",
    )
    return SimpleNamespace(
        conn=conn,
        db_path=db_path,
        user=tanner_user,
        batch_id=SCENE_BATCH_ID,
        batch_code=batch["batch_code"],
        head_in=int(batch["head_in"]),
        card=card,
        card_id=card["id"],
        card_code=SCENE_CARD_CODE,
    )


@pytest.fixture(name="停鼓半成品转入下段")
def halt_scenario_named(halt_scenario) -> SimpleNamespace:
    """工单点名夹具：停鼓半成品转入下段。"""
    return halt_scenario


@pytest.fixture()
def halt_client(halt_scenario):
    """挂接隔离卷的 FastAPI TestClient（复用 app 现行路由与鉴权包）。"""
    from fastapi.testclient import TestClient

    import app as app_module

    old_conn = app_module._conn
    app_module._conn = halt_scenario.conn
    try:
        with TestClient(app_module.app) as client:
            yield client
    finally:
        app_module._conn = old_conn


def login_seat(client, username: str = SEAT_USERNAME, password: str = SEAT_PASSWORD) -> dict:
    """走现行 /api/login 席位口令，返回 X-Token 头。"""
    r = client.post("/api/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"X-Token": r.json()["token"]}
