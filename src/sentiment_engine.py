from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any

from src.models import Event
from src.paths import EVENTS_PATH
from src.persistence import read_json

LN2 = math.log(2.0)


def parse_utc(value: str) -> datetime:
    text = value.replace("Z", "+00:00")
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def decay_constant(half_life_hours: float) -> float:
    if half_life_hours <= 0:
        raise ValueError("half_life_hours must be positive")
    return LN2 / half_life_hours


def event_weight(event: Event, now: datetime, half_life_hours: float) -> float:
    age_hours = max(0.0, (now - parse_utc(event.event_time_utc)).total_seconds() / 3600.0)
    lam = decay_constant(half_life_hours)
    return event.source_credibility * event.impact * math.exp(-lam * age_hours)


def classify_regime(score: float, bullish_threshold: float, bearish_threshold: float) -> str:
    if score > bullish_threshold:
        return "BULLISH"
    if score < bearish_threshold:
        return "BEARISH"
    return "NEUTRAL"


def load_inbox_events() -> list[Event]:
    payload = read_json(EVENTS_PATH, default={"events": []})
    events: list[Event] = []
    for item in payload.get("events", []):
        events.append(
            Event(
                event_description=str(item.get("event_description", "")),
                source_type=str(item.get("source_type", "social")),
                source_credibility=float(item.get("source_credibility", 0.2)),
                impact=float(item.get("impact", 0.3)),
                sentiment_direction=float(item.get("sentiment_direction", 0.0)),
                event_time_utc=str(item.get("event_time_utc")),
            )
        )
    return events


def technical_proxy_event(btc_return: float, now: datetime) -> Event:
    direction = 1.0 if btc_return > 0.004 else -1.0 if btc_return < -0.004 else 0.0
    impact = min(1.0, abs(btc_return) * 12.0)
    return Event(
        event_description=f"BTC 4H technical proxy return={btc_return:.4f}",
        source_type="technical_proxy",
        source_credibility=0.4,
        impact=max(0.15, impact),
        sentiment_direction=direction,
        event_time_utc=now.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
    )


def evaluate_sentiment(
    params: dict[str, Any],
    now: datetime,
    extra_events: list[Event] | None = None,
) -> dict[str, Any]:
    cfg = params.get("sentiment", params)
    half_life = float(cfg.get("half_life_hours", 2.0))
    events = load_inbox_events()
    if extra_events:
        events.extend(extra_events)
    weighted: list[Event] = []
    num = 0.0
    den = 0.0
    for event in events:
        weight = event_weight(event, now, half_life)
        event.decayed_weight = weight
        if weight <= 0:
            continue
        weighted.append(event)
        num += weight * event.sentiment_direction
        den += weight
    score = (num / den) if den else 0.0
    score = max(-1.0, min(1.0, score))
    regime = classify_regime(
        score,
        float(cfg.get("bullish_threshold", 0.25)),
        float(cfg.get("bearish_threshold", -0.25)),
    )
    top_events = sorted(weighted, key=lambda e: e.decayed_weight, reverse=True)[:5]
    return {
        "macro_score": round(score, 6),
        "market_regime": regime,
        "top_events": [event.to_public_dict() for event in top_events],
        "event_count": len(weighted),
    }
