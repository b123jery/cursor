from __future__ import annotations

from src.control import utc_now_iso
from src.models import AccountState, ClosedTrade, Position
from src.risk_position_sizer import SizedOrder


def open_paper_position(
    state: AccountState,
    *,
    symbol: str,
    direction: str,
    entry_price: float,
    stop_loss_price: float,
    take_profit_price: float,
    sized: SizedOrder,
) -> Position:
    position = Position(
        symbol=symbol,
        direction=direction,  # type: ignore[arg-type]
        entry_price=entry_price,
        stop_loss_price=stop_loss_price,
        take_profit_price=take_profit_price,
        quantity=sized.quantity,
        allocated_margin_usdt=sized.allocated_margin_usdt,
        leverage=sized.required_leverage,
        notional_value_usdt=sized.notional_value_usdt,
        opened_at=utc_now_iso(),
        estimated_friction_usdt=sized.estimated_friction_usdt,
        net_risk_reward_ratio=sized.net_risk_reward_ratio,
    )
    state.open_positions.append(position)
    return position


def close_paper_position(
    state: AccountState,
    position: Position,
    exit_price: float,
    reason: str,
    attribution_bucket: str = "unclassified",
    close_fraction: float = 1.0,
) -> ClosedTrade:
    fraction = min(1.0, max(0.0, close_fraction))
    qty = position.quantity * fraction
    sign = 1.0 if position.direction == "LONG" else -1.0
    gross = (exit_price - position.entry_price) * qty * sign
    friction_share = position.estimated_friction_usdt * fraction
    fees = friction_share * 0.6
    slippage = friction_share * 0.3
    funding = friction_share * 0.1
    realized = gross - friction_share
    trade = ClosedTrade(
        symbol=position.symbol,
        direction=position.direction,
        entry_price=position.entry_price,
        exit_price=exit_price,
        quantity=qty,
        realized_pnl_usdt=realized,
        fees_usdt=fees,
        slippage_usdt=slippage,
        funding_usdt=funding,
        opened_at=position.opened_at,
        closed_at=utc_now_iso(),
        reason=reason,
        attribution_bucket=attribution_bucket,
    )
    state.closed_trades.append(trade)
    state.realized_pnl_usdt += realized
    state.total_fees_usdt += fees
    state.total_slippage_usdt += slippage
    state.total_funding_usdt += funding
    if fraction >= 1.0 - 1e-9:
        state.open_positions = [item for item in state.open_positions if item is not position]
    else:
        position.quantity -= qty
        position.notional_value_usdt = position.quantity * position.entry_price
        position.estimated_friction_usdt *= 1.0 - fraction
    return trade


def flatten_all(state: AccountState, marks: dict[str, float], reason: str) -> list[ClosedTrade]:
    closed: list[ClosedTrade] = []
    for position in list(state.open_positions):
        mark = marks.get(position.symbol, position.entry_price)
        closed.append(close_paper_position(state, position, mark, reason, attribution_bucket="kill_switch"))
    return closed
