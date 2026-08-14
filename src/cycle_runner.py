from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from typing import Any

from src.control import apply_user_command, load_control_signal, set_control_status, utc_now_iso
from src.market_data import CandleBook, cycle_label, load_universe
from src.meta_evolution import maybe_evolve
from src.metrics_ledger import refresh_account, write_4h_report, write_readme_dashboard, write_summary
from src.models import AccountState
from src.paper_broker import close_paper_position, flatten_all, open_paper_position
from src.paths import RISK_GUARDRAILS_PATH, SUMMARY_PATH, SYSTEM_PARAMS_PATH, ensure_report_dirs
from src.persistence import read_json, write_json
from src.position_monitor import evaluate_position
from src.screening_funnel import screen_universe
from src.sentiment_engine import evaluate_sentiment, technical_proxy_event
from src.strategy_decision import decide_entry


def _now() -> datetime:
    return datetime.now(timezone.utc)


def load_guardrails() -> dict[str, Any]:
    guardrails = read_json(RISK_GUARDRAILS_PATH)
    if not guardrails.get("immutable", False):
        raise RuntimeError("risk_guardrails.json must be marked immutable")
    if float(guardrails["max_single_trade_risk_pct"]) > 0.02 + 1e-12:
        raise RuntimeError("single-trade risk exceeds 2% hard cap")
    if float(guardrails["hard_account_drawdown_pct"]) > 0.05 + 1e-12:
        raise RuntimeError("account drawdown cap exceeds 5%")
    if str(guardrails.get("execution_mode")) != "PAPER":
        raise RuntimeError("live execution is disabled; only PAPER mode is allowed")
    return guardrails


def rehydrate(guardrails: dict[str, Any]) -> AccountState:
    summary = read_json(SUMMARY_PATH, default={})
    return AccountState.from_summary_dict(summary, float(guardrails["initial_capital_usdt"]))


def _books_by_symbol(books: list[CandleBook]) -> dict[str, CandleBook]:
    return {book.symbol: book for book in books}


def _marks(books: list[CandleBook], state: AccountState) -> dict[str, float]:
    marks = {book.symbol: book.last_price for book in books}
    for position in state.open_positions:
        marks.setdefault(position.symbol, position.entry_price)
    return marks


def _empty_exit_matrix(reason: str) -> dict[str, str]:
    return {
        "price_structure_status": "FLAT",
        "momentum_status": "N/A",
        "volume_vwap_status": "N/A",
        "exit_reasoning": reason,
    }


def _idle_action(action: str, reason: str) -> dict[str, Any]:
    return {
        "action": action,
        "symbol": None,
        "direction": None,
        "entry_price": None,
        "stop_loss_price": None,
        "allocated_margin_usdt": None,
        "leverage": None,
        "notional_value_usdt": None,
        "estimated_friction_usdt": None,
        "net_risk_reward_ratio": None,
        "hard_account_drawdown_stop_usdt": None,
        "reason": reason,
    }


def run_cycle(
    command: str | None = None,
    books: list[CandleBook] | None = None,
    now: datetime | None = None,
    force_weekly: bool = False,
) -> dict[str, Any]:
    ensure_report_dirs()
    moment = now or _now()
    timestamp = moment.replace(microsecond=0).isoformat().replace("+00:00", "Z")
    control = apply_user_command(command) if command else load_control_signal()
    status = control["system_status"]
    guardrails = load_guardrails()
    params = read_json(SYSTEM_PARAMS_PATH)
    state = rehydrate(guardrails)

    if state.halted and status != "RUNNING":
        status = "KILL_SWITCH"

    if books is None:
        books, _source = load_universe(limit=int(params.get("screening", {}).get("universe_limit", 40)))
    index = _books_by_symbol(books)

    extra_events = []
    btc = index.get("BTCUSDT")
    if btc and len(btc.closes) > 1 and btc.closes[-2]:
        extra_events.append(technical_proxy_event((btc.closes[-1] - btc.closes[-2]) / btc.closes[-2], moment))
    sentiment = evaluate_sentiment(params, moment, extra_events=extra_events)

    tv_eval = {
        "selected_indicators": params.get("indicators", {}).get("active", []),
        "confidence_score": 0.0,
        "mtf_perspective": "no new evaluation this cycle",
    }
    exit_matrix = _empty_exit_matrix("no open position")
    action = _idle_action("EXECUTE_WAIT", "default")
    screening = {"passed_symbols": [], "candidates": [], "rejected": []}

    if status == "KILL_SWITCH" or state.halted:
        flatten_all(state, _marks(books, state), "kill_switch")
        state.halted = True
        set_control_status("KILL_SWITCH", reason=control.get("kill_reason") or "kill switch armed")
        action = _idle_action("KILL_SWITCH_TRIGGERED", control.get("kill_reason") or "kill switch")
        exit_matrix = _empty_exit_matrix("all paper positions flattened")
    else:
        for position in list(state.open_positions):
            book = index.get(position.symbol)
            if book is None:
                continue
            verdict = evaluate_position(position, book, params, guardrails, state, sentiment["macro_score"])
            exit_matrix = verdict["exit_verification_matrix"]
            position.stop_loss_price = verdict["new_stop_loss"]
            position.trailing_stop = verdict["new_trailing_stop"]
            position.break_even_armed = verdict["break_even_armed"]
            position.last_exit_action = verdict["action"]
            if verdict["action"] == "CLOSE_POSITION":
                close_paper_position(state, position, verdict["mark_price"], verdict["reason"])
                action = _idle_action("CLOSE_POSITION", verdict["reason"])
                action["symbol"] = position.symbol
                action["direction"] = position.direction
            elif verdict["action"] == "PARTIAL_CLOSE":
                close_paper_position(state, position, verdict["mark_price"], verdict["reason"], close_fraction=0.5)
                action = _idle_action("PARTIAL_CLOSE", verdict["reason"])
                action["symbol"] = position.symbol
                action["direction"] = position.direction
            elif verdict["action"] == "EXTEND_HOLDING":
                action = _idle_action("EXTEND_HOLDING", verdict["reason"])
                action["symbol"] = position.symbol
                action["direction"] = position.direction
            else:
                action = _idle_action("HOLD_POSITION", verdict["reason"])
                action["symbol"] = position.symbol
                action["direction"] = position.direction

        if status == "PAUSED":
            if action["action"] == "EXECUTE_WAIT":
                action = _idle_action("EXECUTE_WAIT", "paused_no_new_entries")
        elif len(state.open_positions) < int(guardrails.get("max_open_positions", 3)):
            screening = screen_universe(books, params, guardrails, sentiment["macro_score"])
            for candidate in screening.get("candidates", []):
                book = index[candidate["symbol"]]
                decision = decide_entry(
                    book=book,
                    sentiment=sentiment,
                    params=params,
                    guardrails=guardrails,
                    equity_usdt=state.current_equity_usdt or state.initial_capital_usdt,
                )
                tv_eval = decision["tradingview_confidence_eval"]
                if decision["action"] != "EXECUTE_OPEN":
                    action = _idle_action("EXECUTE_WAIT", decision["reason"])
                    continue
                sized = decision["sized"]
                open_paper_position(
                    state,
                    symbol=book.symbol,
                    direction=decision["direction"],
                    entry_price=decision["entry_price"],
                    stop_loss_price=decision["stop_loss_price"],
                    take_profit_price=decision["take_profit_price"],
                    sized=sized,
                )
                action = {
                    "action": "EXECUTE_OPEN",
                    "symbol": book.symbol,
                    "direction": decision["direction"],
                    "entry_price": round(decision["entry_price"], 6),
                    "stop_loss_price": round(decision["stop_loss_price"], 6),
                    "allocated_margin_usdt": sized.allocated_margin_usdt,
                    "leverage": sized.required_leverage,
                    "notional_value_usdt": sized.notional_value_usdt,
                    "estimated_friction_usdt": sized.estimated_friction_usdt,
                    "net_risk_reward_ratio": sized.net_risk_reward_ratio,
                    "hard_account_drawdown_stop_usdt": sized.hard_account_drawdown_stop_usdt,
                    "reason": decision["reason"],
                }
                break

    state.cycle_count += 1
    refresh_account(state, _marks(books, state), timestamp)
    evo = maybe_evolve(state, params, moment, force=force_weekly)
    if evo.get("params"):
        params = evo["params"]

    write_json(SYSTEM_PARAMS_PATH, params)
    write_summary(state)

    cycle = {
        "cycle_timestamp": timestamp,
        "execution_cycle": cycle_label(max(state.cycle_count - 1, 0), moment),
        "control_status": "KILL_SWITCH" if state.halted else status,
        "account_snapshot": {
            "initial_capital_usdt": round(state.initial_capital_usdt, 6),
            "current_equity_usdt": round(state.current_equity_usdt, 6),
            "peak_equity_usdt": round(state.peak_equity_usdt, 6),
            "max_drawdown_pct": round(state.max_drawdown_pct * 100.0, 6),
        },
        "sentiment_engine": {
            "macro_score": sentiment["macro_score"],
            "market_regime": sentiment["market_regime"],
            "top_events": sentiment["top_events"],
        },
        "screening_engine": {"passed_symbols": screening.get("passed_symbols", [])},
        "tradingview_confidence_eval": tv_eval,
        "exit_verification_matrix": exit_matrix,
        "action_decision": action,
        "meta_evolution": {
            "active_strategy_version": evo.get("active_strategy_version", params.get("strategy_version")),
            "active_indicators": evo.get("active_indicators", params.get("indicators", {}).get("active", [])),
            "last_weekly_tuning_notes": evo.get(
                "last_weekly_tuning_notes",
                params.get("evolution", {}).get("last_weekly_tuning_notes", ""),
            ),
        },
    }
    write_4h_report(cycle)
    write_readme_dashboard(state, cycle)
    return cycle


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run one 4H paper-trading cycle")
    parser.add_argument("--command", default=None, help="operator command, e.g. 暂停交易 / 停止交易")
    parser.add_argument("--force-weekly", action="store_true")
    args = parser.parse_args(argv)
    cycle = run_cycle(command=args.command, force_weekly=args.force_weekly)
    json.dump(cycle, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
