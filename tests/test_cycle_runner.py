from datetime import datetime, timezone
from pathlib import Path

from src.cycle_runner import run_cycle
from src.market_data import synthetic_book
from src.models import Event
from src.persistence import read_json, write_json


def _books() -> list:
    return [
        synthetic_book("BTCUSDT", 67000.0, 18_000_000_000, seed=11, trend=0.006),
        synthetic_book("ETHUSDT", 3400.0, 9_000_000_000, seed=12, trend=0.005),
        synthetic_book("SOLUSDT", 140.0, 2_400_000_000, seed=13, trend=0.007),
    ]


def _isolate(tmp_path: Path, monkeypatch) -> None:
    import src.control as control
    import src.metrics_ledger as ledger
    import src.meta_evolution as evo
    import src.paths as paths
    import src.cycle_runner as runner

    control_path = tmp_path / "control_signal.json"
    summary_path = tmp_path / "summary.json"
    evo_path = tmp_path / "evolution_log.json"
    reports_4h = tmp_path / "4h"
    readme = tmp_path / "README.md"
    reports_4h.mkdir()
    write_json(
        control_path,
        {"system_status": "RUNNING", "kill_reason": "", "updated_at": "2026-08-14T00:00:00Z"},
    )
    write_json(
        summary_path,
        {
            "updated_at": "2026-08-14T00:00:00Z",
            "cycle_count": 0,
            "initial_capital_usdt": 100.0,
            "current_equity_usdt": 100.0,
            "peak_equity_usdt": 100.0,
            "max_drawdown_pct": 0.0,
            "win_rate": 0.0,
            "payoff_ratio": 0.0,
            "total_friction_usdt": 0.0,
            "halted": False,
            "open_positions": [],
            "closed_trades": [],
        },
    )
    write_json(evo_path, {"entries": []})
    monkeypatch.setattr(paths, "CONTROL_SIGNAL_PATH", control_path)
    monkeypatch.setattr(paths, "SUMMARY_PATH", summary_path)
    monkeypatch.setattr(paths, "EVOLUTION_LOG_PATH", evo_path)
    monkeypatch.setattr(paths, "REPORTS_4H_DIR", reports_4h)
    monkeypatch.setattr(paths, "README_PATH", readme)
    monkeypatch.setattr(control, "CONTROL_SIGNAL_PATH", control_path)
    monkeypatch.setattr(ledger, "SUMMARY_PATH", summary_path)
    monkeypatch.setattr(ledger, "REPORTS_4H_DIR", reports_4h)
    monkeypatch.setattr(ledger, "README_PATH", readme)
    monkeypatch.setattr(evo, "EVOLUTION_LOG_PATH", evo_path)
    monkeypatch.setattr(runner, "SUMMARY_PATH", summary_path)


def test_cycle_outputs_required_keys(tmp_path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    now = datetime(2026, 8, 14, 12, 0, tzinfo=timezone.utc)
    extra = Event(
        event_description="ETF inflow",
        source_type="official",
        source_credibility=0.95,
        impact=1.0,
        sentiment_direction=1.0,
        event_time_utc="2026-08-14T11:00:00Z",
    )
    monkeypatch.setattr("src.sentiment_engine.load_inbox_events", lambda: [extra])
    cycle = run_cycle(books=_books(), now=now)
    for key in (
        "cycle_timestamp",
        "execution_cycle",
        "control_status",
        "account_snapshot",
        "sentiment_engine",
        "screening_engine",
        "tradingview_confidence_eval",
        "exit_verification_matrix",
        "action_decision",
        "meta_evolution",
    ):
        assert key in cycle
    assert cycle["control_status"] == "RUNNING"
    assert cycle["action_decision"]["action"] in {
        "EXECUTE_OPEN",
        "EXECUTE_WAIT",
        "HOLD_POSITION",
        "CLOSE_POSITION",
        "PARTIAL_CLOSE",
        "EXTEND_HOLDING",
    }


def test_pause_blocks_new_entries(tmp_path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    now = datetime(2026, 8, 14, 12, 0, tzinfo=timezone.utc)
    cycle = run_cycle(command="暂停交易", books=_books(), now=now)
    assert cycle["control_status"] == "PAUSED"
    assert cycle["action_decision"]["action"] != "EXECUTE_OPEN"
    assert read_json(tmp_path / "control_signal.json")["system_status"] == "PAUSED"


def test_kill_switch_flattens_and_halts(tmp_path, monkeypatch) -> None:
    _isolate(tmp_path, monkeypatch)
    write_json(
        tmp_path / "summary.json",
        {
            "updated_at": "2026-08-14T00:00:00Z",
            "cycle_count": 1,
            "initial_capital_usdt": 100.0,
            "current_equity_usdt": 100.0,
            "peak_equity_usdt": 100.0,
            "max_drawdown_pct": 0.0,
            "win_rate": 0.0,
            "payoff_ratio": 0.0,
            "total_friction_usdt": 0.0,
            "halted": False,
            "open_positions": [
                {
                    "symbol": "SOLUSDT",
                    "direction": "LONG",
                    "entry_price": 140.0,
                    "stop_loss_price": 136.0,
                    "take_profit_price": 150.0,
                    "quantity": 0.3,
                    "allocated_margin_usdt": 15.0,
                    "leverage": 3.0,
                    "notional_value_usdt": 42.0,
                    "opened_at": "2026-08-14T08:00:00Z",
                    "estimated_friction_usdt": 0.06,
                    "net_risk_reward_ratio": 2.0,
                    "trailing_stop": None,
                    "break_even_armed": False,
                    "last_exit_action": "HOLD_POSITION",
                }
            ],
            "closed_trades": [],
        },
    )
    cycle = run_cycle(command="停止交易", books=_books(), now=datetime(2026, 8, 14, 16, 0, tzinfo=timezone.utc))
    assert cycle["action_decision"]["action"] == "KILL_SWITCH_TRIGGERED"
    summary = read_json(tmp_path / "summary.json")
    assert summary["halted"] is True
    assert summary["open_positions"] == []
    assert summary["closed_trades"]
    assert read_json(tmp_path / "control_signal.json")["system_status"] == "KILL_SWITCH"
