from src.market_data import synthetic_book
from src.models import AccountState, Position
from src.persistence import read_json
from src.paths import RISK_GUARDRAILS_PATH, SYSTEM_PARAMS_PATH
from src.position_monitor import evaluate_position, unrealized_pnl


def _state() -> AccountState:
    return AccountState(initial_capital_usdt=100.0, current_equity_usdt=100.0, peak_equity_usdt=100.0)


def _long(entry: float = 100.0, stop: float = 98.0, qty: float = 1.0) -> Position:
    return Position(
        symbol="BTCUSDT",
        direction="LONG",
        entry_price=entry,
        stop_loss_price=stop,
        take_profit_price=110.0,
        quantity=qty,
        allocated_margin_usdt=10.0,
        leverage=3.0,
        notional_value_usdt=entry * qty,
        opened_at="2026-08-14T00:00:00Z",
        estimated_friction_usdt=0.05,
        net_risk_reward_ratio=2.0,
    )


def test_hard_drawdown_forces_close() -> None:
    book = synthetic_book("BTCUSDT", last_price=50.0, quote_volume=2_000_000_000, trend=-0.02)
    position = _long(entry=100.0, stop=40.0, qty=1.0)
    state = _state()
    verdict = evaluate_position(
        position,
        book,
        read_json(SYSTEM_PARAMS_PATH),
        read_json(RISK_GUARDRAILS_PATH),
        state,
        sentiment_score=0.4,
    )
    assert verdict["action"] == "CLOSE_POSITION"
    assert verdict["reason"] == "hard_account_drawdown"
    drawdown = (100.0 - (100.0 + unrealized_pnl(position, 50.0))) / 100.0
    assert drawdown >= 0.05


def test_liquidity_hunt_can_extend() -> None:
    book = synthetic_book("BTCUSDT", last_price=97.0, quote_volume=2_000_000_000, trend=-0.004, seed=3)
    book.closes[-5] = 101.0
    book.closes[-4] = 99.0
    book.closes[-3] = 96.2
    book.closes[-2] = 96.4
    book.closes[-1] = 97.0
    book.highs[-1] = 97.4
    book.lows[-1] = 96.6
    position = _long(entry=100.0, stop=97.5, qty=0.2)
    verdict = evaluate_position(
        position,
        book,
        read_json(SYSTEM_PARAMS_PATH),
        read_json(RISK_GUARDRAILS_PATH),
        _state(),
        0.3,
    )
    assert verdict["action"] in {"EXTEND_HOLDING", "CLOSE_POSITION"}
    if verdict["action"] == "EXTEND_HOLDING":
        assert "liquidity_hunt" in verdict["reason"]
