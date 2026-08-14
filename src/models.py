from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

ControlStatus = Literal["RUNNING", "PAUSED", "KILL_SWITCH"]
TradeAction = Literal[
    "EXECUTE_OPEN",
    "EXECUTE_WAIT",
    "HOLD_POSITION",
    "CLOSE_POSITION",
    "PARTIAL_CLOSE",
    "EXTEND_HOLDING",
    "KILL_SWITCH_TRIGGERED",
]
Direction = Literal["LONG", "SHORT"]


@dataclass
class Event:
    event_description: str
    source_type: str
    source_credibility: float
    impact: float
    sentiment_direction: float
    event_time_utc: str
    decayed_weight: float = 0.0

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "event_description": self.event_description,
            "source_credibility": self.source_credibility,
            "decayed_weight": round(self.decayed_weight, 6),
            "direction": self.sentiment_direction,
        }


@dataclass
class Position:
    symbol: str
    direction: Direction
    entry_price: float
    stop_loss_price: float
    take_profit_price: float
    quantity: float
    allocated_margin_usdt: float
    leverage: float
    notional_value_usdt: float
    opened_at: str
    estimated_friction_usdt: float
    net_risk_reward_ratio: float
    trailing_stop: float | None = None
    break_even_armed: bool = False
    last_exit_action: str = "HOLD_POSITION"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Position":
        return cls(**data)


@dataclass
class ClosedTrade:
    symbol: str
    direction: Direction
    entry_price: float
    exit_price: float
    quantity: float
    realized_pnl_usdt: float
    fees_usdt: float
    slippage_usdt: float
    funding_usdt: float
    opened_at: str
    closed_at: str
    reason: str
    attribution_bucket: str = "unclassified"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ClosedTrade":
        known = {k: data[k] for k in cls.__dataclass_fields__ if k in data}
        return cls(**known)


@dataclass
class AccountState:
    initial_capital_usdt: float
    current_equity_usdt: float
    peak_equity_usdt: float
    realized_pnl_usdt: float = 0.0
    total_fees_usdt: float = 0.0
    total_slippage_usdt: float = 0.0
    total_funding_usdt: float = 0.0
    cycle_count: int = 0
    halted: bool = False
    open_positions: list[Position] = field(default_factory=list)
    closed_trades: list[ClosedTrade] = field(default_factory=list)
    updated_at: str = ""

    @property
    def max_drawdown_pct(self) -> float:
        if self.peak_equity_usdt <= 0:
            return 0.0
        return max(0.0, (self.peak_equity_usdt - self.current_equity_usdt) / self.peak_equity_usdt)

    @property
    def total_friction_usdt(self) -> float:
        return self.total_fees_usdt + self.total_slippage_usdt + self.total_funding_usdt

    def mark_equity(self, mark_to_market_pnl: float = 0.0) -> None:
        self.current_equity_usdt = self.initial_capital_usdt + self.realized_pnl_usdt + mark_to_market_pnl
        if self.current_equity_usdt > self.peak_equity_usdt:
            self.peak_equity_usdt = self.current_equity_usdt

    def to_summary_dict(self) -> dict[str, Any]:
        wins = [t for t in self.closed_trades if t.realized_pnl_usdt > 0]
        losses = [t for t in self.closed_trades if t.realized_pnl_usdt < 0]
        win_rate = (len(wins) / len(self.closed_trades)) if self.closed_trades else 0.0
        avg_win = sum(t.realized_pnl_usdt for t in wins) / len(wins) if wins else 0.0
        avg_loss = abs(sum(t.realized_pnl_usdt for t in losses) / len(losses)) if losses else 0.0
        payoff = (avg_win / avg_loss) if avg_loss else 0.0
        return {
            "updated_at": self.updated_at,
            "cycle_count": self.cycle_count,
            "initial_capital_usdt": round(self.initial_capital_usdt, 6),
            "current_equity_usdt": round(self.current_equity_usdt, 6),
            "peak_equity_usdt": round(self.peak_equity_usdt, 6),
            "max_drawdown_pct": round(self.max_drawdown_pct * 100.0, 6),
            "win_rate": round(win_rate, 6),
            "payoff_ratio": round(payoff, 6),
            "total_friction_usdt": round(self.total_friction_usdt, 6),
            "halted": self.halted,
            "open_positions": [p.to_dict() for p in self.open_positions],
            "closed_trades": [t.to_dict() for t in self.closed_trades],
        }

    @classmethod
    def from_summary_dict(cls, data: dict[str, Any], initial_capital: float) -> "AccountState":
        if not data:
            return cls(
                initial_capital_usdt=initial_capital,
                current_equity_usdt=initial_capital,
                peak_equity_usdt=initial_capital,
            )
        positions = [Position.from_dict(item) for item in data.get("open_positions", [])]
        trades = [ClosedTrade.from_dict(item) for item in data.get("closed_trades", [])]
        realized = sum(t.realized_pnl_usdt for t in trades)
        state = cls(
            initial_capital_usdt=float(data.get("initial_capital_usdt", initial_capital)),
            current_equity_usdt=float(data.get("current_equity_usdt", initial_capital)),
            peak_equity_usdt=float(data.get("peak_equity_usdt", initial_capital)),
            realized_pnl_usdt=realized,
            total_fees_usdt=sum(t.fees_usdt for t in trades),
            total_slippage_usdt=sum(t.slippage_usdt for t in trades),
            total_funding_usdt=sum(t.funding_usdt for t in trades),
            cycle_count=int(data.get("cycle_count", 0)),
            halted=bool(data.get("halted", False)),
            open_positions=positions,
            closed_trades=trades,
            updated_at=str(data.get("updated_at", "")),
        )
        return state
