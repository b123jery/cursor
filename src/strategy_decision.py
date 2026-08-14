from __future__ import annotations

from typing import Any

from src.indicators import IndicatorSnapshot, snapshot
from src.market_data import CandleBook
from src.risk_position_sizer import SizedOrder, size_position


def evaluate_indicators(book: CandleBook, params: dict[str, Any], direction: str) -> dict[str, Any]:
    snap = snapshot(book.highs, book.lows, book.closes, book.volumes, params.get("indicators", {}))
    notes: list[str] = []
    score = 0.5
    if direction == "LONG":
        if snap.close >= snap.vwap:
            score += 0.12
            notes.append("price above VWAP")
        if snap.close >= snap.poc:
            score += 0.08
            notes.append("price holding above POC")
        if snap.supertrend_dir > 0:
            score += 0.12
            notes.append("Supertrend bullish")
        if snap.rsi_divergence == "BEARISH" or snap.macd_divergence == "BEARISH":
            score -= 0.25
            notes.append("bearish divergence blocks chase")
        if snap.rsi_divergence == "BULLISH":
            score += 0.1
            notes.append("bullish RSI divergence")
        if snap.macd_hist > 0 and snap.macd_hist >= snap.macd_hist_prev:
            score += 0.08
            notes.append("MACD histogram expanding")
    else:
        if snap.close <= snap.vwap:
            score += 0.12
            notes.append("price below VWAP")
        if snap.close <= snap.poc:
            score += 0.08
            notes.append("price below POC")
        if snap.supertrend_dir < 0:
            score += 0.12
            notes.append("Supertrend bearish")
        if snap.rsi_divergence == "BULLISH" or snap.macd_divergence == "BULLISH":
            score -= 0.25
            notes.append("bullish divergence blocks short chase")
        if snap.rsi_divergence == "BEARISH":
            score += 0.1
            notes.append("bearish RSI divergence")
        if snap.macd_hist < 0 and snap.macd_hist <= snap.macd_hist_prev:
            score += 0.08
            notes.append("MACD histogram expanding down")
    if snap.bb_squeeze:
        score -= 0.05
        notes.append("Bollinger squeeze: wait for expansion")
    score = max(0.0, min(1.0, score))
    selected = list(params.get("indicators", {}).get("active", ["VWAP", "Volume_Profile_POC", "Supertrend"]))
    return {
        "selected_indicators": selected,
        "confidence_score": round(score, 4),
        "mtf_perspective": "; ".join(notes) or "insufficient confirmation",
        "snapshot": snap,
    }


def propose_levels(snap: IndicatorSnapshot, direction: str) -> tuple[float, float, float]:
    entry = snap.close
    sl_dist = max(snap.atr * 1.15, entry * 0.008)
    tp_dist = sl_dist * 2.4
    if direction == "LONG":
        return entry, entry - sl_dist, entry + tp_dist
    return entry, entry + sl_dist, entry - tp_dist


def decide_entry(
    *,
    book: CandleBook,
    sentiment: dict[str, Any],
    params: dict[str, Any],
    guardrails: dict[str, Any],
    equity_usdt: float,
) -> dict[str, Any]:
    score = float(sentiment.get("macro_score", 0.0))
    if score > 0:
        direction = "LONG"
    elif score < 0:
        direction = "SHORT"
    else:
        return {
            "action": "EXECUTE_WAIT",
            "reason": "neutral_sentiment",
            "tradingview_confidence_eval": {
                "selected_indicators": params.get("indicators", {}).get("active", []),
                "confidence_score": 0.0,
                "mtf_perspective": "macro score in dead zone",
            },
            "sized": None,
        }

    eval_result = evaluate_indicators(book, params, direction)
    snap: IndicatorSnapshot = eval_result["snapshot"]
    min_conf = float(params.get("indicators", {}).get("min_confidence_score", 0.62))
    if eval_result["confidence_score"] < min_conf:
        return {
            "action": "EXECUTE_WAIT",
            "reason": "indicator_confidence_too_low",
            "direction": direction,
            "tradingview_confidence_eval": {
                "selected_indicators": eval_result["selected_indicators"],
                "confidence_score": eval_result["confidence_score"],
                "mtf_perspective": eval_result["mtf_perspective"],
            },
            "sized": None,
        }

    entry, stop, take = propose_levels(snap, direction)
    sized: SizedOrder = size_position(
        equity_usdt=equity_usdt,
        entry_price=entry,
        stop_loss_price=stop,
        take_profit_price=take,
        direction=direction,
        guardrails=guardrails,
        funding_rate=book.funding_rate,
    )
    if not sized.approved:
        return {
            "action": "EXECUTE_WAIT",
            "reason": sized.reason,
            "direction": direction,
            "tradingview_confidence_eval": {
                "selected_indicators": eval_result["selected_indicators"],
                "confidence_score": eval_result["confidence_score"],
                "mtf_perspective": eval_result["mtf_perspective"],
            },
            "sized": sized,
        }
    return {
        "action": "EXECUTE_OPEN",
        "reason": "confluence_passed",
        "direction": direction,
        "entry_price": entry,
        "stop_loss_price": stop,
        "take_profit_price": take,
        "tradingview_confidence_eval": {
            "selected_indicators": eval_result["selected_indicators"],
            "confidence_score": eval_result["confidence_score"],
            "mtf_perspective": eval_result["mtf_perspective"],
        },
        "sized": sized,
    }
