from __future__ import annotations

from typing import Any

from src.indicators import snapshot
from src.market_data import CandleBook


def _layer_liquidity(book: CandleBook, min_volume: float, intended_notional: float) -> tuple[bool, str]:
    if book.quote_volume < min_volume:
        return False, f"volume_{book.quote_volume:.0f}_below_{min_volume:.0f}"
    depth = min(book.bid_depth_usdt, book.ask_depth_usdt)
    if intended_notional > 0 and depth < intended_notional * 3.0:
        return False, "book_depth_insufficient"
    return True, "ok"


def _layer_volatility(book: CandleBook, params: dict[str, Any]) -> tuple[bool, str, float]:
    snap = snapshot(book.highs, book.lows, book.closes, book.volumes, params.get("indicators", {}))
    lo = float(params.get("screening", {}).get("atr_pct_min", 0.004))
    hi = float(params.get("screening", {}).get("atr_pct_max", 0.08))
    if snap.atr_pct < lo:
        return False, "atr_too_low", snap.atr_pct
    if snap.atr_pct > hi:
        return False, "atr_too_high", snap.atr_pct
    return True, "ok", snap.atr_pct


def _layer_confluence(book: CandleBook, sentiment_direction: float, params: dict[str, Any]) -> tuple[bool, str]:
    snap = snapshot(book.highs, book.lows, book.closes, book.volumes, params.get("indicators", {}))
    ret = 0.0
    if len(book.closes) > 1 and book.closes[-2]:
        ret = (book.closes[-1] - book.closes[-2]) / book.closes[-2]
    flow_aligned = (sentiment_direction >= 0 and ret >= -0.01) or (sentiment_direction <= 0 and ret <= 0.01)
    structure_ok = True
    if sentiment_direction > 0 and snap.supertrend_dir < 0 and snap.rsi_divergence != "BULLISH":
        structure_ok = False
    if sentiment_direction < 0 and snap.supertrend_dir > 0 and snap.rsi_divergence != "BEARISH":
        structure_ok = False
    if not (flow_aligned or structure_ok or abs(book.funding_rate) > 0.00005):
        return False, "no_event_or_flow_confluence"
    return True, "ok"


def screen_universe(
    books: list[CandleBook],
    params: dict[str, Any],
    guardrails: dict[str, Any],
    sentiment_score: float,
    intended_notional: float = 50.0,
) -> dict[str, Any]:
    screening = params.get("screening", {})
    min_volume = float(screening.get("min_24h_volume_usdt", guardrails["min_24h_volume_usdt"]))
    max_candidates = int(screening.get("max_candidates", 3))
    passed: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    for book in books:
        ok1, reason1 = _layer_liquidity(book, min_volume, intended_notional)
        if not ok1:
            rejected.append({"symbol": book.symbol, "layer": 1, "reason": reason1})
            continue
        ok2, reason2, atr_pct = _layer_volatility(book, params)
        if not ok2:
            rejected.append({"symbol": book.symbol, "layer": 2, "reason": reason2})
            continue
        ok3, reason3 = _layer_confluence(book, sentiment_score, params)
        if not ok3:
            rejected.append({"symbol": book.symbol, "layer": 3, "reason": reason3})
            continue
        passed.append(
            {
                "symbol": book.symbol,
                "last_price": book.last_price,
                "quote_volume": book.quote_volume,
                "atr_pct": atr_pct,
                "funding_rate": book.funding_rate,
            }
        )
    passed.sort(key=lambda item: item["quote_volume"], reverse=True)
    top = passed[:max_candidates]
    return {
        "passed_symbols": [item["symbol"] for item in top],
        "candidates": top,
        "rejected": rejected[:20],
    }
