"""
MOMENTUM SIGNALS
================
These signals measure the speed and strength of price movement.
Use these to answer: "Is buying or selling pressure getting stronger or weaker?"

Key idea: momentum often peaks BEFORE price peaks.
Watching momentum divergences can warn you of reversals before they happen.
"""

import pandas as pd
import numpy as np


# ── Helpers ───────────────────────────────────────────────────────────────────

def _rsi(close: pd.Series, period: int = 14) -> pd.Series:
    delta  = close.diff()
    gain   = delta.clip(lower=0).ewm(span=period, adjust=False).mean()
    loss   = (-delta.clip(upper=0)).ewm(span=period, adjust=False).mean()
    rs     = gain / (loss + 1e-10)
    return 100 - (100 / (1 + rs))

def _macd(close: pd.Series, fast=12, slow=26, signal=9):
    ema_fast   = close.ewm(span=fast, adjust=False).mean()
    ema_slow   = close.ewm(span=slow, adjust=False).mean()
    macd_line  = ema_fast - ema_slow
    signal_line = macd_line.ewm(span=signal, adjust=False).mean()
    histogram  = macd_line - signal_line
    return macd_line, signal_line, histogram


# ── Signals ───────────────────────────────────────────────────────────────────

def rsi_oversold(df: pd.DataFrame, period: int = 14,
                  threshold: float = 30) -> pd.Series:
    """
    INSIGHT: RSI drops below threshold — stock is oversold, potential bounce coming.
    RSI measures how overbought or oversold a stock is on a 0-100 scale.
    Below 30 means sellers have been dominant and a reversal is possible.
    The lower it drops, the more oversold and the higher the rebound potential.

    TIMEFRAMES: Daily (most reliable), Weekly (major reversal signal)
    SIGNAL TYPE: Mean reversion buy
    PARAM threshold: 30 = standard oversold, test 25 and 20 for stronger signals
    """
    rsi = _rsi(df['close'], period)
    return (rsi < threshold).fillna(False)


def rsi_overbought(df: pd.DataFrame, period: int = 14,
                    threshold: float = 70) -> pd.Series:
    """
    INSIGHT: RSI rises above threshold — stock is overbought, potential pullback.
    Above 70 means buyers have pushed price too far too fast.
    Use as an exit signal or to wait for better entry on pullback.

    TIMEFRAMES: Daily, Weekly
    SIGNAL TYPE: Mean reversion exit / short signal
    PARAM threshold: 70 = standard overbought, test 75 and 80 for stronger signals
    """
    rsi = _rsi(df['close'], period)
    return (rsi > threshold).fillna(False)


def rsi_cross_up_from_oversold(df: pd.DataFrame, period: int = 14,
                                 oversold: float = 30) -> pd.Series:
    """
    INSIGHT: RSI was oversold and now crosses back above threshold — momentum recovering.
    Better than just 'RSI below 30' because it waits for confirmation of the turn.
    Reduces early entries into stocks still falling.

    TIMEFRAMES: Daily, Weekly
    SIGNAL TYPE: Mean reversion with confirmation (more reliable than raw oversold)
    """
    rsi      = _rsi(df['close'], period)
    cross_up = (rsi > oversold) & (rsi.shift(1) <= oversold)
    return cross_up.fillna(False)


def rsi_cross_down_from_overbought(df: pd.DataFrame, period: int = 14,
                                     overbought: float = 70) -> pd.Series:
    """
    INSIGHT: RSI was overbought and now crosses back below threshold — momentum fading.
    Better exit or short signal than raw overbought — confirms the turn has started.

    TIMEFRAMES: Daily, Weekly
    SIGNAL TYPE: Exit / short with confirmation (BEAR)
    """
    rsi        = _rsi(df['close'], period)
    cross_down = (rsi < overbought) & (rsi.shift(1) >= overbought)
    return cross_down.fillna(False)


def rsi_bullish_divergence(df: pd.DataFrame, period: int = 14,
                             lookback: int = 20) -> pd.Series:
    """
    INSIGHT: Price makes a new low but RSI makes a HIGHER low — hidden bullish strength.
    This is one of the most powerful signals in technical analysis.
    Even though price is falling, buying momentum is increasing.
    Very reliable reversal signal when found at key support levels.

    TIMEFRAMES: Daily, Weekly (higher timeframe = more reliable)
    SIGNAL TYPE: High-conviction reversal signal
    NOTE: Combine with support level for maximum probability
    """
    rsi        = _rsi(df['close'], period)
    price_ll   = df['close'] < df['close'].rolling(lookback).min().shift(1)
    rsi_hl     = rsi > rsi.rolling(lookback).min().shift(1)
    divergence = price_ll & rsi_hl
    return divergence.fillna(False)


def rsi_bearish_divergence(df: pd.DataFrame, period: int = 14,
                             lookback: int = 20) -> pd.Series:
    """
    INSIGHT: Price makes a new high but RSI makes a LOWER high — hidden bearish weakness.
    Even though price keeps rising, buying momentum is fading.
    Classic warning sign before significant pullbacks or trend reversals.

    TIMEFRAMES: Daily, Weekly
    SIGNAL TYPE: High-conviction reversal warning (BEAR)
    NOTE: Combine with resistance level for maximum probability
    """
    rsi        = _rsi(df['close'], period)
    price_hh   = df['close'] > df['close'].rolling(lookback).max().shift(1)
    rsi_lh     = rsi < rsi.rolling(lookback).max().shift(1)
    divergence = price_hh & rsi_lh
    return divergence.fillna(False)


def macd_cross_bull(df: pd.DataFrame, fast: int = 12, slow: int = 26,
                     signal: int = 9) -> pd.Series:
    """
    INSIGHT: MACD line crosses ABOVE signal line — momentum shifting bullish.
    MACD measures the difference between two moving averages.
    When it crosses above its own average, momentum is accelerating upward.
    One of the most widely watched momentum signals.

    TIMEFRAMES: Daily, Weekly
    SIGNAL TYPE: Tactical momentum entry
    """
    macd_line, signal_line, _ = _macd(df['close'], fast, slow, signal)
    cross = (macd_line > signal_line) & (macd_line.shift(1) <= signal_line.shift(1))
    return cross.fillna(False)


def macd_cross_bear(df: pd.DataFrame, fast: int = 12, slow: int = 26,
                     signal: int = 9) -> pd.Series:
    """
    INSIGHT: MACD line crosses BELOW signal line — momentum shifting bearish.
    Momentum is decelerating. Good exit signal or short entry.

    TIMEFRAMES: Daily, Weekly
    SIGNAL TYPE: Tactical momentum exit / short (BEAR)
    """
    macd_line, signal_line, _ = _macd(df['close'], fast, slow, signal)
    cross = (macd_line < signal_line) & (macd_line.shift(1) >= signal_line.shift(1))
    return cross.fillna(False)


def macd_histogram_turns_positive(df: pd.DataFrame) -> pd.Series:
    """
    INSIGHT: MACD histogram flips from negative to positive — buying pressure building.
    The histogram is the difference between MACD and its signal line.
    When it turns positive, bulls are gaining control of momentum.
    Earlier signal than the MACD cross itself.

    TIMEFRAMES: Daily
    SIGNAL TYPE: Early momentum shift indicator
    """
    _, _, histogram = _macd(df['close'])
    turns_positive = (histogram > 0) & (histogram.shift(1) <= 0)
    return turns_positive.fillna(False)


def macd_histogram_turns_negative(df: pd.DataFrame) -> pd.Series:
    """
    INSIGHT: MACD histogram flips from positive to negative — selling pressure building.
    Bears are gaining control of momentum. Early warning before price drops.

    TIMEFRAMES: Daily
    SIGNAL TYPE: Early momentum exit signal (BEAR)
    """
    _, _, histogram = _macd(df['close'])
    turns_negative = (histogram < 0) & (histogram.shift(1) >= 0)
    return turns_negative.fillna(False)


def stochastic_oversold(df: pd.DataFrame, k_period: int = 14,
                          d_period: int = 3, threshold: float = 20) -> pd.Series:
    """
    INSIGHT: Stochastic oscillator in oversold zone — short-term selling exhausted.
    Stochastic compares closing price to the recent high-low range.
    Below 20 means price closed near its recent low — potential bounce.
    Very effective for short-term swing trades.

    TIMEFRAMES: Daily (swing trades), 1h (intraday)
    SIGNAL TYPE: Short-term mean reversion
    """
    low_min  = df['low'].rolling(k_period).min()
    high_max = df['high'].rolling(k_period).max()
    k        = 100 * (df['close'] - low_min) / (high_max - low_min + 1e-10)
    d        = k.rolling(d_period).mean()
    return (k < threshold) & (d < threshold)


def stochastic_cross_bull(df: pd.DataFrame, k_period: int = 14,
                            d_period: int = 3, oversold: float = 20) -> pd.Series:
    """
    INSIGHT: %K crosses above %D while in oversold zone — stochastic buy signal.
    Better than raw oversold — confirms the short-term momentum has turned up.
    High probability short-term bounce signal, especially at support.

    TIMEFRAMES: Daily, 4h
    SIGNAL TYPE: Short-term reversal with confirmation
    """
    low_min  = df['low'].rolling(k_period).min()
    high_max = df['high'].rolling(k_period).max()
    k        = 100 * (df['close'] - low_min) / (high_max - low_min + 1e-10)
    d        = k.rolling(d_period).mean()
    in_zone  = (k < oversold + 10) & (d < oversold + 10)
    cross_up = (k > d) & (k.shift(1) <= d.shift(1))
    return (in_zone & cross_up).fillna(False)


def rate_of_change_positive(df: pd.DataFrame, period: int = 10,
                              threshold: float = 3.0) -> pd.Series:
    """
    INSIGHT: Price has risen X% over N bars — strong momentum burst detected.
    ROC measures how much price has moved over a fixed lookback period.
    A big positive ROC means buyers are pushing hard — momentum trade.

    TIMEFRAMES: Daily, Weekly
    SIGNAL TYPE: Momentum burst entry
    PARAM threshold: minimum % gain over period to trigger (test 2, 3, 5, 8)
    """
    roc = (df['close'] / df['close'].shift(period) - 1) * 100
    return (roc >= threshold).fillna(False)


def momentum_acceleration(df: pd.DataFrame, period: int = 10) -> pd.Series:
    """
    INSIGHT: Rate of change is increasing — momentum is ACCELERATING upward.
    Not just that price is rising, but that it's rising faster than before.
    This often precedes the strongest part of a move.

    TIMEFRAMES: Daily
    SIGNAL TYPE: Momentum acceleration / trend continuation
    """
    roc = (df['close'] / df['close'].shift(period) - 1) * 100
    accelerating = roc > roc.shift(period)
    return (accelerating & (roc > 0)).fillna(False)
