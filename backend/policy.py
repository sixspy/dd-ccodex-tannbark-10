"""业务不变量与校验。"""
from __future__ import annotations


class RuleError(Exception):
    """可预期业务拒绝。"""


class PermError(PermissionError):
  pass


def require_text(value: str, label: str, min_len: int = 1, max_len: int = 120) -> str:
    v = (value or "").strip()
    if len(v) < min_len:
        raise RuleError(f"{label}不能为空")
    if len(v) > max_len:
        raise RuleError(f"{label}过长")
    return v


def require_positive(n: float, label: str) -> float:
    try:
        x = float(n)
    except (TypeError, ValueError) as exc:
        raise RuleError(f"{label}须为数字") from exc
    if x <= 0:
        raise RuleError(f"{label}须大于零")
    return x


def require_non_negative(n: float, label: str) -> float:
    try:
        x = float(n)
    except (TypeError, ValueError) as exc:
        raise RuleError(f"{label}须为数字") from exc
    if x < 0:
        raise RuleError(f"{label}不能为负")
    return x


# 浸酸 pH 合理区间（演示口径）
PICKLE_PH_MIN = 1.8
PICKLE_PH_MAX = 3.2

# 厚度检选合格带（毫米）
GAUGE_THICK_MIN = 0.9
GAUGE_THICK_MAX = 1.6

# 未封存鞣液禁止正式结批
LIQUOR_MUST_SEAL_FOR_FORMAL = True

# 厚度不合格禁止裁样发运扣面积
GAUGE_MUST_PASS_FOR_CUT = True

# ===== tannbark-10 · 停鼓转入闸 =====
# 正确性口径（写死，不得在页面或服务里另开口径、不得双轨）：
#   独核句：停鼓牌未撤，下段账只许影子待转。
#   本班择定【甲路径】：停鼓态核验与下段转入写入、校验同事务，
#   闸裁决不通过即 ROLLBACK，正式区 section_handoffs 零增行。
#   不实现乙路径影子转入匣，禁止两路并用。
HALT_CARD_ACTIVE_STATUS = "停鼓中"
HALT_TRANSFER_GATE_KIND = "halt_transfer_gate"
HALT_BLOCKS_FORMAL_HANDOFF = True

# 闸裁决色调：red=停鼓冻结（假绿排查对象），green=牌已撤放行
GATE_TONE_BLOCKED = "red"
GATE_TONE_PASS = "green"
GATE_VERDICT_BLOCKED = "BLOCKED_HALT_CARD_ACTIVE"
GATE_VERDICT_PASS = "PASS_NO_ACTIVE_HALT"


def evaluate_halt_gate(card: dict | None) -> dict:
    """停鼓转入闸的唯一裁决口径。

    写入服务（handoff_flow）与页面投影（handoff_board / 交接页）共用本函数，
    页面不得自行按状态猜绿——这是 tb_f10_mirage_xfer 假绿红测的归位点。

    ``card`` 为停鼓牌行（dict）或 None（该批次无停鼓牌）。
    """
    if card is not None and card.get("status") == HALT_CARD_ACTIVE_STATUS:
        code = str(card.get("card_code") or "").strip()
        return {
            "allowed": False,
            "verdict": GATE_VERDICT_BLOCKED,
            "tone": GATE_TONE_BLOCKED,
            "label": "停鼓牌未撤·禁止转入下段",
            "message": f"停鼓牌 {code} 未撤：中途停鼓半成品禁止转入下工段正式账",
            "halt_card_code": code,
        }
    code = str((card or {}).get("card_code") or "").strip()
    return {
        "allowed": True,
        "verdict": GATE_VERDICT_PASS,
        "tone": GATE_TONE_PASS,
        "label": "停鼓牌已撤·可办理交接",
        "message": "无未撤停鼓牌，允许下工段正式交接",
        "halt_card_code": code,
    }