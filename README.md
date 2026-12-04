# 制革鞣制台（tannbark）

**所属领域**：其它垂类 · 制革·鞣液封存与成革检选发运

主骨：生皮入池 → 浸酸测值 → 鞣液配方封存 → 鞣制场次结批 → 厚度检选 → 成革库位 → 裁样发运扣皮面积。

## 一键起栈

```bash
cd projects/28-tannbark
docker compose up -d --build
```

浏览器访问：`http://localhost:13240`

- 工段长：`tanner` / `bark-demo`
- 只读：`viewer` / `bark-demo`

## 本地开发

```bash
cd projects/28-tannbark
pip install -r requirements.txt
set TANNBARK_DB=data/tannbark.db
uvicorn app:app --port 13240 --reload
pytest -q
```

## 不变量

1. 未封存鞣液配方禁止开**正式**鞣制结批。
2. 未合格厚度检禁止裁样发运扣皮面积。
3. 外置 pH 计 / 浴温探头为具名空桩（`backend/ph_stub.py`、`backend/bath_temp_stub.py`）。

## tannbark-10 · 中途停鼓半成品禁转入下工段账（取舍段）

**事故口径**：癸班转鼓中途停鼓、停鼓牌未撤，半成品却被转入下工段正式账。
主链路固定为「中途停鼓半成品禁转入下工段账」，编号 `tannbark-10`。

**正确性口径（写死）**：

> 独核句：**停鼓牌未撤，下段账只许影子待转。**
> 落库边界可断言：只要存在 `status='停鼓中'` 的停鼓牌，
> `section_handoffs`（下工段正式账）对该批次的行数增量必须为 **0**。

**路径择定：单一写路径【甲】，禁止双轨并行。**

- 甲路径（本台采用）：`backend/handoff_flow.create_handoff` 在
  `BEGIN IMMEDIATE` 同一事务内完成「停鼓态核验（`policy.evaluate_halt_gate`）
  → 重复入账校验 → 正式行写入」；闸裁决不通过即 `ROLLBACK`，正式区不增行。
  配套 `backend/halt_flow.py`（停鼓登记服务，停鼓牌唯一状态源）联改。
- 乙路径（影子转入匣 + 齐套原子升正）**不实现**：代码中不存在影子表/第二写面，
  不存在两路并用。
- 争用段另起：争用面「停鼓转入闸」，锁键 `halt_transfer_gate:<batch_id>`。
  `backend/mutex.py` 提供严格单主 `acquire_gate`（DB UNIQUE 原子占位）
  与进程内按闸键 `thread_gate`；双并发「双成」由
  `tests/tb_f10_race_halt.py` 与 `race_tb_f10_halt.py` 判红。
- 三红分服务救绿：`tb_f10_halt_xfer.py` ← 停鼓登记服务 + 工段交接服务（同事务边界）；
  `tb_f10_mirage_xfer.py` ← 策略闸服务裁决 + 交接页消费 `gate.tone/can_transfer`（反假绿）；
  `tb_f10_race_halt.py` ← 锁争用服务（严格单主闸）。

**页面核序**：停鼓页（`frontend/js/views/halt.js`）起手 → 交接页
（`frontend/js/views/handoff.js`）→ 转鼓页（鞣制结批，停鼓徽标）→
总览页（停鼓/交接统计卡）→ 外设页（空桩不变）。

**验证**：

```bash
.venv/bin/pytest -q tests/tb_f10_halt_xfer.py tests/tb_f10_mirage_xfer.py tests/tb_f10_race_halt.py
# 起栈后另开终端：
.venv/bin/uvicorn app:app --host 127.0.0.1 --port 13240 &
.venv/bin/python race_tb_f10_halt.py        # 双成 -> 退出码 1（红）；受控拦截 -> 0（绿）
```

席位口令（`tanner/bark-demo`）与卷路径（`TANNBARK_DB` / `data/tannbark.db`）
均沿用现行包，未另造凭据或库路径。
