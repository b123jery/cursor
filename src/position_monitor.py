from __future__ import annotations

from typing import Any

from src.indicators import snapshot
from src.market_data import CandleBook
from src.models import AccountState, Position


def unrealized_pnl(position: Position, mark_price: float) -> float:
    sign = 1.0 if position.direction == "LONG" else -1.0
    return (mark_price - position.entry_price) * position.quantity * sign


def account_drawdown_from_initial(state: AccountState, mark_to_market: float) -> float:
    equity = state.initial_capital_usdt + state.realized_pnl_usdt + mark_to_market
    return (state.initial_capital_usdt - equity) / state.initial_capital_usdt


def evaluate_position(
    position: Position,
    book: CandleBook,
    params: dict[str, Any],
    guardrails: dict[str, Any],
    state: AccountState,
    sentiment_score: float,
) -> dict[str, Any]:
    snap = snapshot(book.highs, book.lows, book.closes, book.volumes, params.get("indicators", {}))
    mark = book.last_price
    pnl = unrealized_pnl(position, mark)
    dd = account_drawdown_from_initial(state, pnl)
    hard_dd = float(guardrails["hard_account_drawdown_pct"])

    price_hit_sl = (
        mark <= position.stop_loss_price if position.direction == "LONG" else mark >= position.stop_loss_price
    )
    price_hit_tp = (
        mark >= position.take_profit_price if position.direction == "LONG" else mark <= position.take_profit_price
    )
    trailing = position.trailing_stop
    price_hit_trail = False
    if trailing is not None:
        price_hit_trail = mark <= trailing if position.direction == "LONG" else mark >= trailing

    structure = "HOLDING_KEY_SUPPORT" if position.direction == "LONG" else "HOLDING_KEY_RESISTANCE"
    if position.direction == "LONG" and mark < snap.poc:
        structure = "LOST_POC"
    if position.direction == "SHORT" and mark > snap.poc:
        structure = "LOST_POC"

    momentum = "NEUTRAL"
    if snap.rsi_divergence == "BULLISH" or snap.macd_divergence == "BULLISH":
        momentum = "BULLISH_DIVERGENCE_CONFIRMED"
    elif snap.rsi_divergence == "BEARISH" or snap.macd_divergence == "BEARISH":
        momentum = "BEARISH_DIVERGENCE_CONFIRMED"
    elif snap.macd_hist > 0:
        momentum = "BULLISH_MOMENTUM"
    elif snap.macd_hist < 0:
        momentum = "BEARISH_MOMENTUM"

    volume_status = "ABOVE_VWAP" if mark >= snap.vwap else "BELOW_VWAP"
    extend_ok = bool(params.get("exits", {}).get("extend_holding_enabled", True))

    action = "HOLD_POSITION"
    reason = "structure intact"

    if dd >= hard_dd:
        action = "CLOSE_POSITION"
        reason = "hard_account_drawdown"
    elif price_hit_trail:
        action = "CLOSE_POSITION"
        reason = "trailing_stop_hit"
    elif price_hit_sl:
        fakeout = extend_ok and (
            (position.direction == "LONG" and momentum == "BULLISH_DIVERGENCE_CONFIRMED")
            or (position.direction == "SHORT" and momentum == "BEARISH_DIVERGENCE_CONFIRMED")
        )
        sentiment_flip = (position.direction == "LONG" and sentiment_score < -0.25) or (
            position.direction == "SHORT" and sentiment_score > 0.25
        )
        structure_broken = structure == "LOST_POC" and (
            (position.direction == "LONG" and snap.supertrend_dir < 0)
            or (position.direction == "SHORT" and snap.supertrend_dir > 0)
        )
        if fakeout and not sentiment_flip and not structure_broken:
            action = "EXTEND_HOLDING"
            reason = "liquidity_hunt_with_divergence"
        else:
            action = "CLOSE_POSITION"
            reason = "stop_confirmed"
    elif price_hit_tp:
        trend_on = (position.direction == "LONG" and snap.supertrend_dir > 0 and mark > snap.vwap) or (
            position.direction == "SHORT" and snap.supertrend_dir < 0 and mark < snap.vwap
        )
        if trend_on:
            action = "HOLD_POSITION"
            reason = "target_hit_but_trend_extension"
        else:
            action = "CLOSE_POSITION"
            reason = "take_profit_confirmed"
    else:
        exhaustion = (position.direction == "LONG" and momentum == "BEARISH_DIVERGENCE_CONFIRMED") or (
            position.direction == "SHORT" and momentum == "BULLISH_DIVERGENCE_CONFIRMED"
        )
        if exhaustion and snap.supertrend_dir * (1 if position.direction == "LONG" else -1) < 0:
            action = "PARTIAL_CLOSE"
            reason = "momentum_exhaustion"

    new_stop = position.stop_loss_price
    break_even_armed = position.break_even_armed
    be_mult = float(params.get("exits", {}).get("break_even_atr_multiple", 1.5))
    favorable = pnl >= be_mult * snap.atr * position.quantity
    if favorable and not break_even_armed:
        fee_buffer = position.estimated_friction_usdt / max(position.quantity, 1e-9)
        if position.direction == "LONG":
            new_stop = max(new_stop, position.entry_price + fee_buffer)
        else:
            new_stop = min(new_stop, position.entry_price - fee_buffer)
        break_even_armed = True
        reason = reason + "|break_even_armed"

    new_trail = position.trailing_stop
    if action == "HOLD_POSITION" and "trend_extension" in reason:
        new_trail = snap.supertrend
        action = "HOLD_POSITION"

    return {
        "action": action,
        "reason": reason,
        "mark_price": mark,
        "unrealized_pnl_usdt": round(pnl, 6),
        "account_drawdown_from_initial": round(dd, 6),
        "new_stop_loss": new_stop,
        "new_trailing_stop": new_trail,
        "break_even_armed": break_even_armed,
        "exit_verification_matrix": {
            "price_structure_status": structure,
            "momentum_status": momentum,
            "volume_vwap_status": volume_status,
            "exit_reasoning": reason,
        },
    }
