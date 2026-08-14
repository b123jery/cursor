from __future__ import annotations

import json
import math
import random
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

BINANCE_TICKER = "https://fapi.binance.com/fapi/v1/ticker/24hr"
BINANCE_KLINES = "https://fapi.binance.com/fapi/v1/klines"
BINANCE_DEPTH = "https://fapi.binance.com/fapi/v1/depth"
BINANCE_PREMIUM = "https://fapi.binance.com/fapi/v1/premiumIndex"


@dataclass
class Ticker:
    symbol: str
    last_price: float
    quote_volume: float
    price_change_pct: float


@dataclass
class CandleBook:
    symbol: str
    highs: list[float]
    lows: list[float]
    closes: list[float]
    volumes: list[float]
    last_price: float
    quote_volume: float
    funding_rate: float
    bid_depth_usdt: float
    ask_depth_usdt: float


def _http_get_json(url: str, timeout: float = 8.0) -> Any:
    request = urllib.request.Request(url, headers={"User-Agent": "cursor-quant-agent/3.1"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def fetch_tickers(limit: int = 40) -> list[Ticker]:
    raw = _http_get_json(BINANCE_TICKER)
    tickers: list[Ticker] = []
    for item in raw:
        symbol = str(item.get("symbol", ""))
        if not symbol.endswith("USDT") or symbol.endswith("BUSD"):
            continue
        if any(token in symbol for token in ("USDC", "BTCDOM", "DEFI")):
            continue
        tickers.append(
            Ticker(
                symbol=symbol,
                last_price=float(item["lastPrice"]),
                quote_volume=float(item["quoteVolume"]),
                price_change_pct=float(item.get("priceChangePercent", 0.0)),
            )
        )
    tickers.sort(key=lambda t: t.quote_volume, reverse=True)
    return tickers[:limit]


def fetch_klines(symbol: str, interval: str = "4h", limit: int = 120) -> list[list[Any]]:
    url = f"{BINANCE_KLINES}?symbol={symbol}&interval={interval}&limit={limit}"
    return _http_get_json(url)


def fetch_depth_notional(symbol: str, levels: int = 10) -> tuple[float, float]:
    url = f"{BINANCE_DEPTH}?symbol={symbol}&limit=20"
    raw = _http_get_json(url)
    bids = raw.get("bids", [])[:levels]
    asks = raw.get("asks", [])[:levels]
    bid_notional = sum(float(price) * float(qty) for price, qty in bids)
    ask_notional = sum(float(price) * float(qty) for price, qty in asks)
    return bid_notional, ask_notional


def fetch_funding_rate(symbol: str) -> float:
    url = f"{BINANCE_PREMIUM}?symbol={symbol}"
    raw = _http_get_json(url)
    return float(raw.get("lastFundingRate", 0.0))


def load_market_book(symbol: str, ticker: Ticker | None = None) -> CandleBook:
    klines = fetch_klines(symbol)
    highs = [float(row[2]) for row in klines]
    lows = [float(row[3]) for row in klines]
    closes = [float(row[4]) for row in klines]
    volumes = [float(row[5]) for row in klines]
    try:
        bid_depth, ask_depth = fetch_depth_notional(symbol)
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError):
        bid_depth = ask_depth = ticker.quote_volume * 0.001 if ticker else 0.0
    try:
        funding = fetch_funding_rate(symbol)
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError):
        funding = 0.0
    last_price = ticker.last_price if ticker else closes[-1]
    quote_volume = ticker.quote_volume if ticker else 0.0
    return CandleBook(
        symbol=symbol,
        highs=highs,
        lows=lows,
        closes=closes,
        volumes=volumes,
        last_price=last_price,
        quote_volume=quote_volume,
        funding_rate=funding,
        bid_depth_usdt=bid_depth,
        ask_depth_usdt=ask_depth,
    )


def synthetic_book(
    symbol: str,
    last_price: float,
    quote_volume: float,
    bars: int = 80,
    seed: int = 42,
    trend: float = 0.001,
) -> CandleBook:
    rng = random.Random(seed + sum(ord(ch) for ch in symbol))
    price = last_price * 0.92
    highs: list[float] = []
    lows: list[float] = []
    closes: list[float] = []
    volumes: list[float] = []
    for _ in range(bars):
        shock = rng.gauss(trend, 0.012)
        open_px = price
        close = max(0.01, open_px * (1.0 + shock))
        high = max(open_px, close) * (1.0 + abs(rng.gauss(0.002, 0.002)))
        low = min(open_px, close) * (1.0 - abs(rng.gauss(0.002, 0.002)))
        highs.append(high)
        lows.append(low)
        closes.append(close)
        volumes.append(abs(rng.gauss(1_000_000, 200_000)))
        price = close
    # pin the last close near the advertised last price
    closes[-1] = last_price
    highs[-1] = max(highs[-1], last_price)
    lows[-1] = min(lows[-1], last_price)
    return CandleBook(
        symbol=symbol,
        highs=highs,
        lows=lows,
        closes=closes,
        volumes=volumes,
        last_price=last_price,
        quote_volume=quote_volume,
        funding_rate=0.0001,
        bid_depth_usdt=max(250_000.0, quote_volume * 0.002),
        ask_depth_usdt=max(250_000.0, quote_volume * 0.002),
    )


def load_universe(limit: int = 40) -> tuple[list[CandleBook], str]:
    """Return market books and a source tag: live | synthetic."""
    try:
        tickers = fetch_tickers(limit=limit)
        books = []
        for ticker in tickers[:12]:
            try:
                books.append(load_market_book(ticker.symbol, ticker))
            except (urllib.error.URLError, TimeoutError, ValueError, KeyError):
                books.append(
                    synthetic_book(ticker.symbol, ticker.last_price, ticker.quote_volume)
                )
        if books:
            return books, "live"
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError, json.JSONDecodeError):
        pass
    fallback = [
        ("BTCUSDT", 67000.0, 18_000_000_000),
        ("ETHUSDT", 3400.0, 9_000_000_000),
        ("SOLUSDT", 140.0, 2_400_000_000),
        ("XRPUSDT", 0.62, 1_100_000_000),
        ("BNBUSDT", 580.0, 900_000_000),
    ]
    return [synthetic_book(sym, px, vol, seed=7) for sym, px, vol in fallback], "synthetic"


def current_cycle_anchor(now: datetime | None = None) -> datetime:
    moment = now or datetime.now(timezone.utc)
    hour = (moment.hour // 4) * 4
    return moment.replace(hour=hour, minute=0, second=0, microsecond=0)


def cycle_label(cycle_count: int, now: datetime | None = None) -> str:
    moment = now or datetime.now(timezone.utc)
    day_index = math.floor(cycle_count / 6) + 1
    cycle_in_day = (cycle_count % 6) + 1
    return f"Day {day_index} - Cycle {cycle_in_day} ({moment.strftime('%Y-%m-%d')})"
