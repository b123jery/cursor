from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class SizedOrder:
    approved: bool
    reason: str
    quantity: float
    notional_value_usdt: float
    required_leverage: float
    allocated_margin_usdt: float
    estimated_friction_usdt: float
    net_risk_reward_ratio: float
    max_risk_usdt: float
    take_profit_price: float
    hard_account_drawdown_stop_usdt: float


def _round(value: float) -> float:
    return round(value, 8)


def size_position(
    *,
    equity_usdt: float,
    entry_price: float,
    stop_loss_price: float,
    take_profit_price: float,
    direction: str,
    guardrails: dict[str, Any],
    funding_rate: float = 0.0,
    hold_hours: float = 8.0,
    allocated_margin_usdt: float | None = None,
) -> SizedOrder:
    if entry_price <= 0 or stop_loss_price <= 0 or take_profit_price <= 0:
        return SizedOrder(False, "invalid_prices", 0, 0, 0, 0, 0, 0, 0, take_profit_price, 0)

    if direction == "LONG" and not (stop_loss_price < entry_price < take_profit_price):
        return SizedOrder(False, "invalid_long_geometry", 0, 0, 0, 0, 0, 0, 0, take_profit_price, 0)
    if direction == "SHORT" and not (take_profit_price < entry_price < stop_loss_price):
        return SizedOrder(False, "invalid_short_geometry", 0, 0, 0, 0, 0, 0, 0, take_profit_price, 0)

    risk_pct = float(guardrails["max_single_trade_risk_pct"])
    if risk_pct > 0.02 + 1e-12:
        return SizedOrder(False, "risk_pct_exceeds_hard_cap", 0, 0, 0, 0, 0, 0, 0, take_profit_price, 0)

    max_risk = equity_usdt * risk_pct
    distance = abs(entry_price - stop_loss_price)
    slippage_pct = float(guardrails.get("max_slippage_pct", 0.0005))
    slippage_unit = entry_price * slippage_pct
    if distance + slippage_unit <= 0:
        return SizedOrder(False, "zero_stop_distance", 0, 0, 0, 0, 0, 0, 0, take_profit_price, 0)

    quantity = max_risk / (distance + slippage_unit)
    notional = quantity * entry_price
    margin = allocated_margin_usdt if allocated_margin_usdt is not None else min(equity_usdt * 0.15, max(notional / 5.0, 1.0))
    if margin <= 0:
        return SizedOrder(False, "invalid_margin", 0, 0, 0, 0, 0, 0, 0, take_profit_price, 0)
    leverage = notional / margin

    taker = float(guardrails.get("taker_fee_pct", 0.0004))
    round_trip_fee = notional * taker * 2.0
    slippage_cost = notional * slippage_pct
    funding_intervals = max(0.0, hold_hours / 8.0)
    funding_cost = abs(funding_rate) * notional * funding_intervals
    friction = round_trip_fee + slippage_cost + funding_cost

    gross_target = quantity * abs(take_profit_price - entry_price)
    realized_expected = gross_target - friction
    net_rr = realized_expected / max_risk if max_risk else 0.0
    min_rr = float(guardrails["min_net_risk_reward"])
    hard_dd = equity_usdt * float(guardrails["hard_account_drawdown_pct"])

    if net_rr < min_rr:
        return SizedOrder(
            False,
            f"net_rr_{net_rr:.3f}_below_{min_rr}",
            _round(quantity),
            _round(notional),
            _round(leverage),
            _round(margin),
            _round(friction),
            _round(net_rr),
            _round(max_risk),
            take_profit_price,
            _round(hard_dd),
        )

    return SizedOrder(
        True,
        "approved",
        _round(quantity),
        _round(notional),
        _round(leverage),
        _round(margin),
        _round(friction),
        _round(net_rr),
        _round(max_risk),
        take_profit_price,
        _round(hard_dd),
    )
