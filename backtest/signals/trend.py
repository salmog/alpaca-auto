"""
TREND SIGNALS
=============
These signals identify the direction and strength of a price trend.
Use these to answer: "Is the stock in an uptrend or downtrend right now?"

Each function:
  - Takes a DataFrame with columns: open, high, low, close, volume
  - Returns a boolean Series: True = signal active on that bar
  - True usually means BUY signal (unless noted as BEAR signal)
"""

import pandas as pd
import numpy as np


# ── Helpers ───────────────────────────────────────────────────────────────────

def sma(series: pd.Series, period: int) -> pd.Series:
    return series.rolling(period).mean()

def ema(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(span=period, adjust=False).mean()


# ── Signals ───────────────────────────────────────────────────────────────────

def sma_cross_bull(df: pd.DataFrame, fast: int = 20, slow: int = 50) -> pd.Series:
    """
    INSIGHT: Fast SMA crosses ABOVE slow SMA — short-term momentum turning bullish.
    The fast average just caught up to and passed the slow average.
    Classic signal that a new uptrend may be starting.

    TIMEFRAMES: Daily, Weekly
    SIGNAL TYPE: Tactical trend-following
    EXAMPLE: SMA20 crosses above SMA50 on daily chart
    """
    fast_ma = sma(df['close'], fast)
    slow_ma = sma(df['close'], slow)
    cross_up = (fast_ma > slow_ma) & (fast_ma.shift(1) <= slow_ma.shift(1))
    return cross_up.fillna(False)


def sma_cross_bear(df: pd.DataFrame, fast: int = 20, slow: int = 50) -> pd.Series:
    """
    INSIGHT: Fast SMA crosses BELOW slow SMA — short-term momentum turning bearish.
    The fast average dropped below the slow average.
    Signal that a downtrend may be starting. Use as exit or short signal.

    TIMEFRAMES: Daily, Weekly
    SIGNAL TYPE: Tactical trend-following (BEAR)
    """
    fast_ma = sma(df['close'], fast)
    slow_ma = sma(df['close'], slow)
    cross_down = (fast_ma < slow_ma) & (fast_ma.shift(1) >= slow_ma.shift(1))
    return cross_down.fillna(False)


def ema_cross_bull(df: pd.DataFrame, fast: int = 12, slow: int = 26) -> pd.Series:
    """
    INSIGHT: Fast EMA crosses ABOVE slow EMA — same as SMA cross but reacts faster.
    EMA gives more weight to recent prices so it catches turns earlier.
    More false signals than SMA but enters trades sooner.

    TIMEFRAMES: Daily, Weekly
    SIGNAL TYPE: Tactical trend-following (faster than SMA version)
    """
    fast_ma = ema(df['close'], fast)
    slow_ma = ema(df['close'], slow)
    cross_up = (fast_ma > slow_ma) & (fast_ma.shift(1) <= slow_ma.shift(1))
    return cross_up.fillna(False)


def ema_cross_bear(df: pd.DataFrame, fast: int = 12, slow: int = 26) -> pd.Series:
    """
    INSIGHT: Fast EMA crosses BELOW slow EMA — momentum turning bearish quickly.
    Earlier warning than SMA cross but more false signals.

    TIMEFRAMES: Daily, Weekly
    SIGNAL TYPE: Tactical trend-following (BEAR, faster)
    """
    fast_ma = ema(df['close'], fast)
    slow_ma = ema(df['close'], slow)
    cross_down = (fast_ma < slow_ma) & (fast_ma.shift(1) >= slow_ma.shift(1))
    return cross_down.fillna(False)


def golden_cross(df: pd.DataFrame) -> pd.Series:
    """
    INSIGHT: SMA50 crosses ABOVE SMA200 — major long-term bull signal.
    When the 50-day average crosses above the 200-day average, it historically
    marks the start of a significant uptrend. Watched by millions of investors.

    TIMEFRAMES: Daily (the classic), Weekly for extra confirmation
    SIGNAL TYPE: Strategic long-term trend
    NOTE: Rare signal — maybe 2-4 times per decade per ticker
    """
    sma50  = sma(df['close'], 50)
    sma200 = sma(df['close'], 200)
    cross  = (sma50 > sma200) & (sma50.shift(1) <= sma200.shift(1))
    return cross.fillna(False)


def death_cross(df: pd.DataFrame) -> pd.Series:
    """
    INSIGHT: SMA50 crosses BELOW SMA200 — major long-term bear warning.
    Opposite of the Golden Cross. Historically precedes significant downturns.
    Use as an exit signal or to avoid long trades.

    TIMEFRAMES: Daily
    SIGNAL TYPE: Strategic long-term trend (BEAR)
    NOTE: Rare but significant — often marks start of bear market
    """
    sma50  = sma(df['close'], 50)
    sma200 = sma(df['close'], 200)
    cross  = (sma50 < sma200) & (sma50.shift(1) >= sma200.shift(1))
    return cross.fillna(False)


def price_above_sma(df: pd.DataFrame, period: int = 200) -> pd.Series:
    """
    INSIGHT: Price is trading ABOVE the SMA — stock is in an uptrend.
    Simple but powerful filter. Only take long trades when price > SMA200.
    Keeps you on the right side of the long-term trend.

    TIMEFRAMES: Daily (SMA200), Weekly (SMA50)
    SIGNAL TYPE: Trend filter (use with other signals)
    COMMON USE: "Only buy when price > SMA200" as a filter layer
    """
    return (df['close'] > sma(df['close'], period)).fillna(False)


def price_below_sma(df: pd.DataFrame, period: int = 200) -> pd.Series:
    """
    INSIGHT: Price is trading BELOW the SMA — stock is in a downtrend.
    Use as a filter to avoid longs, or as a mean-reversion entry signal
    when combined with oversold indicators.

    TIMEFRAMES: Daily (SMA200 most significant)
    SIGNAL TYPE: Trend filter or mean-reversion trigger
    SPECIAL CASE: Price far below SMA200 = potential major buying opportunity
    """
    return (df['close'] < sma(df['close'], period)).fillna(False)


def price_pct_below_sma(df: pd.DataFrame, period: int = 200,
                         min_pct: float = 10.0) -> pd.Series:
    """
    INSIGHT: Price is X% or more BELOW the SMA — deeply oversold vs trend.
    When a stock drops 10%+ below its 200-day average, it has historically
    been a high-probability long-term buying opportunity (mean reversion).
    This is your XLK example — check how far below SMA200 is a good entry.

    TIMEFRAMES: Daily (long-term), Weekly (very long-term)
    SIGNAL TYPE: Mean reversion — strategic long-term buy
    EXAMPLE: XLK drops 15% below SMA200 → historically strong buy signal
    PARAM min_pct: minimum % below SMA to trigger (test 5, 10, 15, 20)
    """
    ma = sma(df['close'], period)
    pct_below = (ma - df['close']) / ma * 100
    return (pct_below >= min_pct).fillna(False)


def sma_stack_bull(df: pd.DataFrame) -> pd.Series:
    """
    INSIGHT: All major SMAs perfectly aligned upward — strongest possible uptrend.
    SMA20 > SMA50 > SMA100 > SMA200 means every timeframe is in agreement.
    This is the ideal environment to hold long positions.

    TIMEFRAMES: Daily
    SIGNAL TYPE: Trend confirmation / position-hold filter
    USE: Only hold or add to positions when stack is aligned
    """
    sma20  = sma(df['close'], 20)
    sma50  = sma(df['close'], 50)
    sma100 = sma(df['close'], 100)
    sma200 = sma(df['close'], 200)
    return (sma20 > sma50) & (sma50 > sma100) & (sma100 > sma200)


def sma_stack_bear(df: pd.DataFrame) -> pd.Series:
    """
    INSIGHT: All major SMAs perfectly aligned downward — strongest possible downtrend.
    SMA20 < SMA50 < SMA100 < SMA200 means every timeframe confirms the downtrend.
    Avoid all long positions. Consider shorts.

    TIMEFRAMES: Daily
    SIGNAL TYPE: Trend filter (BEAR — avoid longs)
    """
    sma20  = sma(df['close'], 20)
    sma50  = sma(df['close'], 50)
    sma100 = sma(df['close'], 100)
    sma200 = sma(df['close'], 200)
    return (sma20 < sma50) & (sma50 < sma100) & (sma100 < sma200)


def trend_slope_positive(df: pd.DataFrame, period: int = 20,
                          min_slope_pct: float = 0.1) -> pd.Series:
    """
    INSIGHT: The SMA is pointing UP at a meaningful angle — trend is accelerating.
    A flat SMA means the trend is weak. A rising SMA means buyers are in control.
    Tests whether the trend has real velocity, not just direction.

    TIMEFRAMES: Daily, Weekly
    SIGNAL TYPE: Trend quality filter
    PARAM min_slope_pct: minimum % change in SMA per bar to qualify
    """
    ma = sma(df['close'], period)
    slope = (ma - ma.shift(5)) / ma.shift(5) * 100
    return (slope >= min_slope_pct).fillna(False)


def higher_highs_higher_lows(df: pd.DataFrame, n: int = 3) -> pd.Series:
    """
    INSIGHT: Price making higher highs AND higher lows — classic uptrend structure.
    This is the fundamental definition of an uptrend: each peak and trough
    is higher than the previous one. Most reliable trend confirmation.

    TIMEFRAMES: Daily, Weekly
    SIGNAL TYPE: Trend structure confirmation
    PARAM n: number of recent bars to check for HH/HL pattern
    """
    highs = df['high'].rolling(n).max()
    lows  = df['low'].rolling(n).min()
    hh    = highs > highs.shift(n)
    hl    = lows > lows.shift(n)
    return (hh & hl).fillna(False)


def lower_highs_lower_lows(df: pd.DataFrame, n: int = 3) -> pd.Series:
    """
    INSIGHT: Price making lower highs AND lower lows — classic downtrend structure.
    Each rally fails lower and each pullback goes lower. Pure downtrend.
    Use to confirm bearish signals or avoid long entries.

    TIMEFRAMES: Daily, Weekly
    SIGNAL TYPE: Downtrend confirmation (BEAR)
    """
    highs = df['high'].rolling(n).max()
    lows  = df['low'].rolling(n).min()
    lh    = highs < highs.shift(n)
    ll    = lows < lows.shift(n)
    return (lh & ll).fillna(False)


def adx_strong_trend(df: pd.DataFrame, period: int = 14,
                      threshold: float = 25) -> pd.Series:
    """
    INSIGHT: ADX above threshold — a STRONG trend is present (direction doesn't matter).
    ADX measures trend strength, not direction. Above 25 = strong trend.
    Combine with SMA direction to know if trend is up or down.
    ADX below 20 = choppy, avoid trend-following signals.

    TIMEFRAMES: Daily
    SIGNAL TYPE: Trend strength filter (use with directional signals)
    PARAM threshold: 20=weak trend present, 25=strong, 40=very strong
    """
    high = df['high']
    low  = df['low']
    close = df['close']

    plus_dm  = high.diff().clip(lower=0)
    minus_dm = (-low.diff()).clip(lower=0)
    plus_dm[plus_dm < (-low.diff()).clip(lower=0)]  = 0
    minus_dm[minus_dm < high.diff().clip(lower=0)] = 0

    tr = pd.concat([
        high - low,
        (high - close.shift()).abs(),
        (low  - close.shift()).abs()
    ], axis=1).max(axis=1)

    atr_val   = tr.ewm(span=period, adjust=False).mean()
    plus_di   = 100 * plus_dm.ewm(span=period, adjust=False).mean() / atr_val
    minus_di  = 100 * minus_dm.ewm(span=period, adjust=False).mean() / atr_val
    dx        = (100 * (plus_di - minus_di).abs() / (plus_di + minus_di + 1e-10))
    adx       = dx.ewm(span=period, adjust=False).mean()

    return (adx >= threshold).fillna(False)


def adx_bull_trend(df: pd.DataFrame, period: int = 14,
                    threshold: float = 25) -> pd.Series:
    """
    INSIGHT: ADX shows strong trend AND direction is UP — confirmed strong uptrend.
    Combines ADX strength with DI+ > DI- to confirm the trend is bullish.
    Best filter for trend-following entries — avoids choppy markets.

    TIMEFRAMES: Daily
    SIGNAL TYPE: Confirmed uptrend filter
    """
    high  = df['high']
    low   = df['low']
    close = df['close']

    plus_dm  = high.diff().clip(lower=0)
    minus_dm = (-low.diff()).clip(lower=0)

    tr = pd.concat([
        high - low,
        (high - close.shift()).abs(),
        (low  - close.shift()).abs()
    ], axis=1).max(axis=1)

    atr_val  = tr.ewm(span=period, adjust=False).mean()
    plus_di  = 100 * plus_dm.ewm(span=period, adjust=False).mean() / atr_val
    minus_di = 100 * minus_dm.ewm(span=period, adjust=False).mean() / atr_val
    dx       = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di + 1e-10)
    adx      = dx.ewm(span=period, adjust=False).mean()

    return ((adx >= threshold) & (plus_di > minus_di)).fillna(False)
