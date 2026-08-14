from src.persistence import read_json
from src.paths import RISK_GUARDRAILS_PATH
from src.risk_position_sizer import size_position


def _guardrails() -> dict:
    return read_json(RISK_GUARDRAILS_PATH)


def test_size_from_stop_distance_and_two_percent_cap() -> None:
    sized = size_position(
        equity_usdt=100.0,
        entry_price=100.0,
        stop_loss_price=98.0,
        take_profit_price=106.0,
        direction="LONG",
        guardrails=_guardrails(),
        funding_rate=0.0,
        hold_hours=4.0,
    )
    assert sized.approved
    assert abs(sized.max_risk_usdt - 2.0) < 1e-9
    assert sized.net_risk_reward_ratio >= 1.5
    # quantity * stop distance ≈ max risk after tiny slippage unit
    assert 0.9 < sized.quantity < 1.05


def test_reject_when_net_rr_below_1_5() -> None:
    sized = size_position(
        equity_usdt=100.0,
        entry_price=100.0,
        stop_loss_price=90.0,
        take_profit_price=101.0,
        direction="LONG",
        guardrails=_guardrails(),
        funding_rate=0.01,
        hold_hours=24.0,
    )
    assert not sized.approved
    assert "net_rr" in sized.reason


def test_reject_invalid_long_geometry() -> None:
    sized = size_position(
        equity_usdt=100.0,
        entry_price=100.0,
        stop_loss_price=110.0,
        take_profit_price=120.0,
        direction="LONG",
        guardrails=_guardrails(),
    )
    assert not sized.approved
    assert sized.reason == "invalid_long_geometry"


def test_hard_caps_in_repo_guardrails() -> None:
    guardrails = _guardrails()
    assert guardrails["immutable"] is True
    assert guardrails["max_single_trade_risk_pct"] <= 0.02
    assert guardrails["hard_account_drawdown_pct"] <= 0.05
    assert guardrails["execution_mode"] == "PAPER"
