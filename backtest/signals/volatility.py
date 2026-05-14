"""
VOLATILITY SIGNALS
==================
These signals measure how much price is moving and whether it's compressing or expanding.
Use these to answer: "Is the stock about to make a big move? Is it unusually quiet?"

Key idea: low volatility (squeeze) almost always precedes high volatility (breakout).
Finding stocks in a squeeze before the direction is known = high reward/risk setups.
"""

import pandas as pd
import numpy as np


# ── Helpers ───────────────────────────────────────────────────────────────────

def _atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    tr = pd.concat([
        df['high'] - df['low'],
        (df['high'] - df['close'].shift()).abs(),
        (df['low']  - df['close'].shift()).abs()
    ], axis=1).max(axis=1)
    return tr.ewm(span=period, adjust=False).mean()

def _bollinger(close: pd.Series, period: int = 20, std: float = 2.0):
    mid   = close.rolling(period).mean()
    sigma = close.rolling(period).std()
    upper = mid + std * sigma
    lower = mid - std * sigma
    return upper, mid, lower


# ── Signals ───────────────────────────────────────────────────────────────────

def bb_lower_touch(df: pd.DataFrame, period: int = 20, std: float = 2.0) -> pd.Series:
    """
    INSIGHT: Price touches or crosses the lower Bollinger Band — statistically oversold.
    The lower band is ~2 standard deviations below the average price.
    Price touching here is unusual — statistically it tends to revert back to the mean.
    Best used when the overall trend is UP (mean reversion in an uptrend).

    TIMEFRAMES: Daily, Weekly, Monthly (monthly = most powerful)
    SIGNAL TYPE: Mean reversion buy
    NOTE: Do NOT use in a strong downtrend — price can walk down the band
    """
    upper, mid, lower = _bollinger(df['close'], period, std)
    return (df['close'] <= lower).fillna(False)


def bb_upper_touch(df: pd.DataFrame, period: int = 20, std: float = 2.0) -> pd.Series:
    """
    INSIGHT: Price touches or crosses the upper Bollinger Band — statistically overbought.
    Price is 2 standard deviations above normal. Tends to revert to the mean.
    Use as a take-profit signal or to wait for better entry.

    TIMEFRAMES: Daily, Weekly
    SIGNAL TYPE: Mean reversion exit / short signal
    NOTE: In a strong uptrend, price can ride the upper band — add trend filter
    """
    upper, mid, lower = _bollinger(df['close'], period, std)
    return (df['close'] >= upper).fillna(False)


def bb_breakout_up(df: pd.DataFrame, period: int = 20, std: float = 2.0) -> pd.Series:
    """
    INSIGHT: Price CLOSES above the upper Bollinger Band — momentum breakout confirmed.
    This is the OPPOSITE of the mean reversion signal.
    A close above the band (not just a touch) with volume = strong breakout.
    Use for momentum trades, not mean reversion.

    TIMEFRAMES: Daily, Weekly
    SIGNAL TYPE: Momentum breakout
    BEST WITH: Volume spike confirmation
    """
    upper, mid, lower = _bollinger(df['close'], period, std)
    prev_inside = df['close'].shift(1) <= upper.shift(1)
    now_above   = df['close'] > upper
    return (prev_inside & now_above).fillna(False)


def bb_breakout_down(df: pd.DataFrame, period: int = 20, std: float = 2.0) -> pd.Series:
    """
    INSIGHT: Price CLOSES below the lower Bollinger Band — momentum breakdown confirmed.
    A close below the lower band means sellers are in full control.
    Momentum short signal or exit all longs immediately.

    TIMEFRAMES: Daily, Weekly
    SIGNAL TYPE: Momentum breakdown (BEAR)
    """
    upper, mid, lower = _bollinger(df['close'], period, std)
    prev_inside = df['close'].shift(1) >= lower.shift(1)
    now_below   = df['close'] < lower
    return (prev_inside & now_below).fillna(False)


def bb_squeeze(df: pd.DataFrame, period: int = 20, squeeze_pct: float = 0.05) -> pd.Series:
    """
    INSIGHT: Bollinger Bands are unusually NARROW — volatility compression, big move coming.
    When the bands squeeze to their tightest point in months, a breakout is imminent.
    This signal says "something big is about to happen" — direction unknown yet.
    Combine with a directional signal to know which way to trade the breakout.

    TIMEFRAMES: Daily, Weekly
    SIGNAL TYPE: Pre-breakout setup identifier
    PARAM squeeze_pct: band width as % of price — below this = squeeze active
    HOW TO USE: Wait for this signal, then watch for directional confirmation
    """
    upper, mid, lower = _bollinger(df['close'], period)
    band_width = (upper - lower) / mid
    is_squeeze = band_width <= band_width.rolling(period * 3).quantile(0.2)
    return is_squeeze.fillna(False)


def bb_squeeze_release_up(df: pd.DataFrame, period: int = 20) -> pd.Series:
    """
    INSIGHT: Squeeze just ended AND price moved UP — breakout from compression.
    The squeeze has released and price is going higher. Enter the breakout.
    This is one of the cleanest high-reward setups in technical analysis.

    TIMEFRAMES: Daily, Weekly
    SIGNAL TYPE: Breakout from compression — high conviction entry
    """
    upper, mid, lower = _bollinger(df['close'], period)
    band_width = (upper - lower) / mid
    was_squeezed  = band_width.shift(1) <= band_width.shift(1).rolling(period * 3).quantile(0.2)
    expanding_up  = (band_width > band_width.shift(1)) & (df['close'] > mid)
    return (was_squeezed & expanding_up).fillna(False)


def atr_expansion(df: pd.DataFrame, period: int = 14,
                   expansion_mult: float = 1.5) -> pd.Series:
    """
    INSIGHT: ATR is expanding — volatility is INCREASING, a trend may be starting.
    When the average range of each bar expands significantly, big moves often follow.
    Early warning that the quiet period is ending.

    TIMEFRAMES: Daily
    SIGNAL TYPE: Volatility expansion warning / trend start indicator
    PARAM expansion_mult: how much bigger current ATR vs recent average (1.5 = 50% bigger)
    """
    atr     = _atr(df, period)
    avg_atr = atr.rolling(period * 3).mean()
    return (atr >= avg_atr * expansion_mult).fillna(False)


def atr_contraction(df: pd.DataFrame, period: int = 14,
                     contraction_pct: float = 0.6) -> pd.Series:
    """
    INSIGHT: ATR is shrinking — volatility is COMPRESSING, stock is coiling.
    Low ATR relative to history = stock is taking a rest before the next move.
    Like a spring being compressed — the longer and tighter the compression,
    the bigger the eventual breakout.

    TIMEFRAMES: Daily, Weekly
    SIGNAL TYPE: Pre-breakout compression identifier
    PARAM contraction_pct: current ATR as fraction of average (0.6 = 40% below average)
    """
    atr     = _atr(df, period)
    avg_atr = atr.rolling(period * 3).mean()
    return (atr <= avg_atr * contraction_pct).fillna(False)


def ttm_squeeze(df: pd.DataFrame, bb_period: int = 20,
                 kc_period: int = 20, kc_mult: float = 1.5) -> pd.Series:
    """
    INSIGHT: Bollinger Bands are INSIDE Keltner Channels — TTM Squeeze active.
    The TTM Squeeze (by John Carter) is the best squeeze indicator.
    When BB is inside KC, volatility is at extreme compression.
    When BB expands outside KC, the squeeze fires and a big move begins.
    This is a very high probability setup used by professional traders.

    TIMEFRAMES: Daily, Weekly
    SIGNAL TYPE: High-probability pre-breakout setup (TTM Squeeze)
    """
    # Bollinger Bands
    bb_upper, bb_mid, bb_lower = _bollinger(df['close'], bb_period)

    # Keltner Channels
    kc_mid   = df['close'].ewm(span=kc_period, adjust=False).mean()
    atr_val  = _atr(df, kc_period)
    kc_upper = kc_mid + kc_mult * atr_val
    kc_lower = kc_mid - kc_mult * atr_val

    # Squeeze = BB inside KC
    squeeze = (bb_upper < kc_upper) & (bb_lower > kc_lower)
    return squeeze.fillna(False)


def ttm_squeeze_fire_up(df: pd.DataFrame, bb_period: int = 20,
                         kc_mult: float = 1.5) -> pd.Series:
    """
    INSIGHT: TTM Squeeze just FIRED upward — explosive move to the upside beginning.
    The squeeze ended and price is breaking out to the upside.
    This is when you enter the trade — the compression is releasing.

    TIMEFRAMES: Daily, Weekly
    SIGNAL TYPE: Explosive breakout entry signal
    """
    bb_upper, bb_mid, bb_lower = _bollinger(df['close'], bb_period)
    kc_mid   = df['close'].ewm(span=bb_period, adjust=False).mean()
    atr_val  = _atr(df, bb_period)
    kc_upper = kc_mid + kc_mult * atr_val
    kc_lower = kc_mid - kc_mult * atr_val

    was_squeezed  = (bb_upper.shift(1) < kc_upper.shift(1)) & (bb_lower.shift(1) > kc_lower.shift(1))
    now_released  = (bb_upper >= kc_upper) | (bb_lower <= kc_lower)
    moving_up     = df['close'] > bb_mid

    return (was_squeezed & now_released & moving_up).fillna(False)
