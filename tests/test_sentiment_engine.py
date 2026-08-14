from datetime import datetime, timezone

from src.models import Event
from src.sentiment_engine import classify_regime, decay_constant, event_weight, evaluate_sentiment


def test_half_life_halves_weight() -> None:
    now = datetime(2026, 8, 14, 4, 0, tzinfo=timezone.utc)
    event = Event(
        event_description="official",
        source_type="official",
        source_credibility=1.0,
        impact=1.0,
        sentiment_direction=1.0,
        event_time_utc="2026-08-14T02:00:00Z",
    )
    weight = event_weight(event, now, half_life_hours=2.0)
    assert abs(weight - 0.5) < 1e-9
    assert abs(decay_constant(2.0) - (0.693147 / 2.0)) < 1e-3


def test_regime_thresholds() -> None:
    assert classify_regime(0.26, 0.25, -0.25) == "BULLISH"
    assert classify_regime(-0.26, 0.25, -0.25) == "BEARISH"
    assert classify_regime(0.0, 0.25, -0.25) == "NEUTRAL"


def test_evaluate_sentiment_uses_injected_events(tmp_path, monkeypatch) -> None:
    inbox = tmp_path / "events.json"
    inbox.write_text('{"events": []}', encoding="utf-8")
    monkeypatch.setattr("src.sentiment_engine.EVENTS_PATH", inbox)
    now = datetime(2026, 8, 14, 12, 0, tzinfo=timezone.utc)
    extra = [
        Event(
            event_description="ETF inflow",
            source_type="official",
            source_credibility=0.95,
            impact=1.0,
            sentiment_direction=1.0,
            event_time_utc="2026-08-14T11:30:00Z",
        )
    ]
    result = evaluate_sentiment({"sentiment": {"half_life_hours": 2.0}}, now, extra_events=extra)
    assert result["macro_score"] > 0.25
    assert result["market_regime"] == "BULLISH"
