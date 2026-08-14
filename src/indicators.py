from __future__ import annotations

from dataclasses import dataclass


@dataclass
class IndicatorSnapshot:
    close: float
    atr: float
    atr_pct: float
    rsi: float
    macd: float
    macd_signal: float
    macd_hist: float
    macd_hist_prev: float
    vwap: float
    poc: float
    supertrend: float
    supertrend_dir: int
    bb_width: float
    bb_squeeze: bool
    rsi_divergence: str
    macd_divergence: str


def _true_ranges(highs: list[float], lows: list[float], closes: list[float]) -> list[float]:
    ranges: list[float] = []
    for idx, (high, low, close) in enumerate(zip(highs, lows, closes)):
        prev_close = closes[idx - 1] if idx else close
        ranges.append(max(high - low, abs(high - prev_close), abs(low - prev_close)))
    return ranges


def atr(highs: list[float], lows: list[float], closes: list[float], period: int = 14) -> float:
    ranges = _true_ranges(highs, lows, closes)
    if not ranges:
        return 0.0
    window = ranges[-period:] if len(ranges) >= period else ranges
    return sum(window) / len(window)


def rsi(closes: list[float], period: int = 14) -> float:
    if len(closes) < 2:
        return 50.0
    gains = 0.0
    losses = 0.0
    start = max(1, len(closes) - period)
    count = 0
    for idx in range(start, len(closes)):
        delta = closes[idx] - closes[idx - 1]
        if delta >= 0:
            gains += delta
        else:
            losses += abs(delta)
        count += 1
    if count == 0:
        return 50.0
    avg_gain = gains / count
    avg_loss = losses / count
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))


def ema(values: list[float], period: int) -> list[float]:
    if not values:
        return []
    k = 2.0 / (period + 1.0)
    out = [values[0]]
    for value in values[1:]:
        out.append(value * k + out[-1] * (1.0 - k))
    return out


def macd(closes: list[float], fast: int = 12, slow: int = 26, signal: int = 9) -> tuple[float, float, float, float]:
    if len(closes) < 3:
        return 0.0, 0.0, 0.0, 0.0
    fast_line = ema(closes, fast)
    slow_line = ema(closes, slow)
    macd_line = [a - b for a, b in zip(fast_line, slow_line)]
    signal_line = ema(macd_line, signal)
    hist = [a - b for a, b in zip(macd_line, signal_line)]
    prev = hist[-2] if len(hist) > 1 else 0.0
    return macd_line[-1], signal_line[-1], hist[-1], prev


def vwap(highs: list[float], lows: list[float], closes: list[float], volumes: list[float]) -> float:
    num = 0.0
    den = 0.0
    for high, low, close, volume in zip(highs, lows, closes, volumes):
        typical = (high + low + close) / 3.0
        num += typical * volume
        den += volume
    return (num / den) if den else closes[-1]


def volume_profile_poc(
    highs: list[float],
    lows: list[float],
    closes: list[float],
    volumes: list[float],
    bins: int = 24,
) -> float:
    if not closes:
        return 0.0
    lo = min(lows)
    hi = max(highs)
    if hi <= lo:
        return closes[-1]
    width = (hi - lo) / bins
    bucket = [0.0] * bins
    for high, low, close, volume in zip(highs, lows, closes, volumes):
        typical = (high + low + close) / 3.0
        idx = min(bins - 1, max(0, int((typical - lo) / width)))
        bucket[idx] += volume
    poc_idx = max(range(bins), key=lambda i: bucket[i])
    return lo + (poc_idx + 0.5) * width


def bollinger(closes: list[float], period: int = 20, num_std: float = 2.0) -> tuple[float, bool]:
    window = closes[-period:] if len(closes) >= period else closes
    if not window:
        return 0.0, False
    mean = sum(window) / len(window)
    var = sum((x - mean) ** 2 for x in window) / len(window)
    std = var**0.5
    width = (2.0 * num_std * std / mean) if mean else 0.0
    hist = []
    step = max(1, period // 2)
    if len(closes) > period + step:
        prev = closes[-(period + step) : -step]
        pmean = sum(prev) / len(prev)
        pvar = sum((x - pmean) ** 2 for x in prev) / len(prev)
        pstd = pvar**0.5
        pwidth = (2.0 * num_std * pstd / pmean) if pmean else width
        hist.append(pwidth)
    squeeze = bool(hist and width < hist[0] * 0.75)
    return width, squeeze


def supertrend(
    highs: list[float],
    lows: list[float],
    closes: list[float],
    period: int = 10,
    multiplier: float = 3.0,
) -> tuple[float, int]:
    if len(closes) < 2:
        return closes[-1] if closes else 0.0, 1
    atr_value = atr(highs, lows, closes, period)
    mid = (highs[-1] + lows[-1]) / 2.0
    upper = mid + multiplier * atr_value
    lower = mid - multiplier * atr_value
    direction = 1 if closes[-1] >= mid else -1
    line = lower if direction == 1 else upper
    return line, direction


def _divergence(prices: list[float], oscillator: list[float]) -> str:
    if len(prices) < 6 or len(oscillator) < 6:
        return "NONE"
    p_recent, p_prev = prices[-1], prices[-4]
    o_recent, o_prev = oscillator[-1], oscillator[-4]
    if p_recent < p_prev and o_recent > o_prev:
        return "BULLISH"
    if p_recent > p_prev and o_recent < o_prev:
        return "BEARISH"
    return "NONE"


def snapshot(
    highs: list[float],
    lows: list[float],
    closes: list[float],
    volumes: list[float],
    params: dict,
) -> IndicatorSnapshot:
    atr_value = atr(highs, lows, closes, int(params.get("atr_period", 14)))
    close = closes[-1]
    macd_line, signal_line, hist, hist_prev = macd(
        closes,
        int(params.get("macd_fast", 12)),
        int(params.get("macd_slow", 26)),
        int(params.get("macd_signal", 9)),
    )
    rsi_series = [rsi(closes[: idx + 1], int(params.get("rsi_period", 14))) for idx in range(len(closes))]
    macd_hist_series = []
    for idx in range(len(closes)):
        _, _, h, _ = macd(closes[: idx + 1])
        macd_hist_series.append(h)
    bb_width, squeeze = bollinger(closes, int(params.get("bb_period", 20)), float(params.get("bb_std", 2.0)))
    st_line, st_dir = supertrend(
        highs,
        lows,
        closes,
        int(params.get("supertrend_period", 10)),
        float(params.get("supertrend_multiplier", 3.0)),
    )
    return IndicatorSnapshot(
        close=close,
        atr=atr_value,
        atr_pct=(atr_value / close) if close else 0.0,
        rsi=rsi_series[-1],
        macd=macd_line,
        macd_signal=signal_line,
        macd_hist=hist,
        macd_hist_prev=hist_prev,
        vwap=vwap(highs, lows, closes, volumes),
        poc=volume_profile_poc(highs, lows, closes, volumes),
        supertrend=st_line,
        supertrend_dir=st_dir,
        bb_width=bb_width,
        bb_squeeze=squeeze,
        rsi_divergence=_divergence(closes, rsi_series),
        macd_divergence=_divergence(closes, macd_hist_series),
    )
