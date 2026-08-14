from __future__ import annotations

from collections import Counter
from datetime import datetime
from typing import Any

from src.models import AccountState
from src.paths import EVOLUTION_LOG_PATH, SYSTEM_PARAMS_PATH
from src.persistence import read_json, write_json

BUCKETS = ("fakeout", "noise", "friction_loss", "capital_drag", "unclassified")


def classify_loss(reason: str) -> str:
    text = reason.lower()
    if "liquidity" in text or "extend" in text or "stop_confirmed" in text:
        return "fakeout"
    if "sentiment" in text or "confidence" in text or "neutral" in text:
        return "noise"
    if "friction" in text or "net_rr" in text or "funding" in text:
        return "friction_loss"
    if "hold" in text or "drag" in text:
        return "capital_drag"
    return "unclassified"


def should_run_weekly_review(now: datetime, last_review_utc: str | None) -> bool:
    if now.weekday() != 6:
        return False
    if now.hour < 20:
        return False
    if not last_review_utc:
        return True
    return not last_review_utc.startswith(now.date().isoformat())


def propose_tuning(attribution: dict[str, int], params: dict[str, Any]) -> tuple[dict[str, Any], list[str], str]:
    notes: list[str] = []
    screening = dict(params.get("screening", {}))
    sentiment = dict(params.get("sentiment", {}))
    if attribution.get("friction_loss", 0) >= 2:
        screening["min_24h_volume_usdt"] = max(float(screening.get("min_24h_volume_usdt", 50_000_000)), 80_000_000)
        notes.append("raise 24h volume floor to 80M after friction losses")
    if attribution.get("noise", 0) >= 2:
        sentiment["half_life_hours"] = max(1.0, float(sentiment.get("half_life_hours", 2.0)) * 0.75)
        notes.append("shorten sentiment half-life to cut stale noise")
    if attribution.get("fakeout", 0) >= 2:
        notes.append("require Volume Profile confirmation on breakouts next week")
    if attribution.get("capital_drag", 0) >= 2:
        notes.append("tighten MTF extend-holding rules")
    hypothesis = notes[0] if notes else "no material weekly change; keep current indicator set"
    updated = dict(params)
    updated["screening"] = screening
    updated["sentiment"] = sentiment
    return updated, notes, hypothesis


def maybe_evolve(
    state: AccountState,
    params: dict[str, Any],
    now: datetime,
    force: bool = False,
) -> dict[str, Any]:
    evolution = dict(params.get("evolution", {}))
    last_review = evolution.get("last_review_utc")
    if not force and not should_run_weekly_review(now, last_review):
        return {
            "ran": False,
            "active_strategy_version": params.get("strategy_version", "v3.1.0"),
            "active_indicators": params.get("indicators", {}).get("active", []),
            "last_weekly_tuning_notes": evolution.get("last_weekly_tuning_notes", ""),
        }

    losses = [trade for trade in state.closed_trades if trade.realized_pnl_usdt < 0]
    counts: Counter[str] = Counter()
    for trade in losses:
        bucket = trade.attribution_bucket if trade.attribution_bucket in BUCKETS else classify_loss(trade.reason)
        counts[bucket] += 1
    attribution = {name: int(counts.get(name, 0)) for name in BUCKETS}
    updated, notes, hypothesis = propose_tuning(attribution, params)
    version = str(updated.get("strategy_version", "v3.1.0"))
    if notes:
        parts = version.split(".")
        if parts and parts[-1].isdigit():
            parts[-1] = str(int(parts[-1]) + 1)
            version = ".".join(parts)
        updated["strategy_version"] = version
    stamp = now.replace(microsecond=0).isoformat().replace("+00:00", "Z")
    updated["evolution"] = {
        "last_weekly_tuning_notes": "; ".join(notes) if notes else hypothesis,
        "last_review_utc": stamp,
    }
    write_json(SYSTEM_PARAMS_PATH, updated)

    log = read_json(EVOLUTION_LOG_PATH, default={"entries": []})
    log.setdefault("entries", []).append(
        {
            "reviewed_at": stamp,
            "strategy_version": version,
            "attribution": attribution,
            "hypothesis": hypothesis,
            "deployed_changes": notes,
            "deprecated_indicators": [],
        }
    )
    write_json(EVOLUTION_LOG_PATH, log)
    return {
        "ran": True,
        "active_strategy_version": version,
        "active_indicators": updated.get("indicators", {}).get("active", []),
        "last_weekly_tuning_notes": updated["evolution"]["last_weekly_tuning_notes"],
        "attribution": attribution,
        "params": updated,
    }
