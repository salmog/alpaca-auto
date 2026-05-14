"""
SUPPORT & RESISTANCE SIGNALS
=============================
Support = price level where buyers historically step in (floor)
Resistance = price level where sellers historically push back (ceiling)

Key insight: Once broken, support becomes resistance and vice versa.
The RETEST of a broken level is one of the highest probability trades in existence.

Your XLK example lives here: weekly support break → retest → low volume → BUY
"""

import pandas as pd
import numpy as np


def find_swing_lows(df: pd.DataFrame, n: int = 5) -> pd.Series:
    """
    INSIGHT: Identifies price levels where the stock has historically bounced UP.
    A swing low = a bar whose low is lower than the N bars before and after it.
    These levels are where buyers have repeatedly defended the price.
    Returns True on the swing low bar itself.

    TIMEFRAMES: All (weekly swing lows = strongest support)
    SIGNAL TYPE: Support level identifier
    PARAM n: bars on each side — higher N = fewer but more significant levels
    """
    low = df['low']
    is_swing_low = pd.Series(False, index=df.index)
    for i in range(n, len(df) - n):
        window = low.iloc[i-n:i+n+1]
        if low.iloc[i] == window.min():
            is_swing_low.iloc[i] = True
    return is_swing_low


def find_swing_highs(df: pd.DataFrame, n: int = 5) -> pd.Series:
    """
    INSIGHT: Identifies price levels where the stock has historically reversed DOWN.
    A swing high = a bar whose high is higher than the N bars before and after it.
    These are where sellers have repeatedly pushed the price back down.

    TIMEFRAMES: All (weekly swing highs = strongest resistance)
    SIGNAL TYPE: Resistance level identifier
    PARAM n: bars on each side — higher N = fewer but more significant levels
    """
    high = df['high']
    is_swing_high = pd.Series(False, index=df.index)
    for i in range(n, len(df) - n):
        window = high.iloc[i-n:i+n+1]
        if high.iloc[i] == window.max():
            is_swing_high.iloc[i] = True
    return is_swing_high


def near_support(df: pd.DataFrame, n: int = 5,
                  tolerance_atr_mult: float = 0.5) -> pd.Series:
    """
    INSIGHT: Price is currently near a historical support level — potential bounce zone.
    Within 0.5 ATR of a prior swing low = the stock is in a buy zone.
    Combine with oversold indicators or low volume for higher probability.

    TIMEFRAMES: Daily, Weekly
    SIGNAL TYPE: Support proximity filter
    PARAM tolerance_atr_mult: how close to support counts (0.5 ATR = tight, 1.0 = loose)
    """
    atr = df['high'].combine(df['low'], lambda h, l: h - l).ewm(span=14).mean()

    result = pd.Series(False, index=df.index)
    swing_lows = find_swing_lows(df, n)
    support_levels = df['low'][swing_lows].values

    for i in range(len(df)):
        price     = df['close'].iloc[i]
        atr_val   = atr.iloc[i]
        tolerance = atr_val * tolerance_atr_mult
        near      = any(abs(price - lvl) <= tolerance for lvl in support_levels
                        if lvl < df['high'].iloc[i])
        result.iloc[i] = near

    return result


def near_resistance(df: pd.DataFrame, n: int = 5,
                     tolerance_atr_mult: float = 0.5) -> pd.Series:
    """
    INSIGHT: Price is currently near a historical resistance level — potential rejection.
    Within 0.5 ATR of a prior swing high = be cautious about new longs.
    Use as a take-profit zone or to tighten your stop.

    TIMEFRAMES: Daily, Weekly
    SIGNAL TYPE: Resistance proximity warning
    """
    atr = df['high'].combine(df['low'], lambda h, l: h - l).ewm(span=14).mean()

    result = pd.Series(False, index=df.index)
    swing_highs = find_swing_highs(df, n)
    resistance_levels = df['high'][swing_highs].values

    for i in range(len(df)):
        price     = df['close'].iloc[i]
        atr_val   = atr.iloc[i]
        tolerance = atr_val * tolerance_atr_mult
        near      = any(abs(price - lvl) <= tolerance for lvl in resistance_levels
                        if lvl > df['low'].iloc[i])
        result.iloc[i] = near

    return result


def support_break_down(df: pd.DataFrame, n: int = 5,
                        lookback: int = 60) -> pd.Series:
    """
    INSIGHT: Price CLOSES below a key support level — potential breakdown beginning.
    When a level that held multiple times finally breaks on a close, it's significant.
    The more times support held, the bigger the breakdown when it finally fails.

    TIMEFRAMES: Daily, Weekly (weekly close breaks are most significant)
    SIGNAL TYPE: Breakdown confirmation (BEAR)
    NOTE: This is the first part of the retest setup — breakdown then retest
    """
    result = pd.Series(False, index=df.index)
    swing_lows = find_swing_lows(df, n)

    for i in range(lookback, len(df)):
        recent_swing_lows = df['low'][swing_lows].iloc[max(0, i-lookback):i]
        if recent_swing_lows.empty:
            continue
        nearest_support = recent_swing_lows.values[-1]
        prev_above = df['close'].iloc[i-1] >= nearest_support
        now_below  = df['close'].iloc[i] < nearest_support * 0.998
        result.iloc[i] = prev_above and now_below

    return result


def resistance_break_up(df: pd.DataFrame, n: int = 5,
                          lookback: int = 60) -> pd.Series:
    """
    INSIGHT: Price CLOSES above a key resistance level — potential breakout beginning.
    When price finally closes above a level that blocked it multiple times,
    it signals that buying pressure has overwhelmed all sellers at that level.
    The breakout zone becomes the new support.

    TIMEFRAMES: Daily, Weekly
    SIGNAL TYPE: Breakout confirmation
    BEST WITH: Volume spike on the breakout bar
    """
    result = pd.Series(False, index=df.index)
    swing_highs = find_swing_highs(df, n)

    for i in range(lookback, len(df)):
        recent_swing_highs = df['high'][swing_highs].iloc[max(0, i-lookback):i]
        if recent_swing_highs.empty:
            continue
        nearest_resistance = recent_swing_highs.values[-1]
        prev_below = df['close'].iloc[i-1] <= nearest_resistance
        now_above  = df['close'].iloc[i] > nearest_resistance * 1.002
        result.iloc[i] = prev_below and now_above

    return result


def support_retest_bull(df: pd.DataFrame, n: int = 5,
                         retest_window: int = 20,
                         tolerance_atr_mult: float = 1.0) -> pd.Series:
    """
    INSIGHT: Price broke above resistance, pulled back to test it, and it's HOLDING.
    This is YOUR XLK example — the highest probability trade in technical analysis.

    Setup:
      1. Price was below resistance for a long time
      2. Price breaks above resistance (becomes new support)
      3. Price pulls back to test the new support
      4. Support holds → BUY HERE with stop below support

    The retest is your entry. The broken resistance is your stop reference.
    When combined with low volume on the pullback = very high probability.

    TIMEFRAMES: Daily, Weekly (weekly retests = very high probability)
    SIGNAL TYPE: HIGH PROBABILITY — broken resistance retest
    BEST WITH: volume_dry() signal on the retest bars
    """
    atr    = df['high'].combine(df['low'], lambda h, l: h - l).ewm(span=14).mean()
    result = pd.Series(False, index=df.index)
    swing_highs = find_swing_highs(df, n)

    for i in range(retest_window + n, len(df)):
        recent_highs = df['high'][swing_highs].iloc[max(0, i-60):i-retest_window]
        if recent_highs.empty:
            continue
        resistance_level = recent_highs.values[-1]

        broke_above = df['close'].iloc[i-retest_window:i].max() > resistance_level * 1.01

        if not broke_above:
            continue

        current_price = df['close'].iloc[i]
        tolerance     = atr.iloc[i] * tolerance_atr_mult
        at_level      = abs(current_price - resistance_level) <= tolerance
        result.iloc[i] = at_level

    return result


def resistance_retest_bear(df: pd.DataFrame, n: int = 5,
                             retest_window: int = 20,
                             tolerance_atr_mult: float = 1.0) -> pd.Series:
    """
    INSIGHT: Price broke below support, bounced back to test it from below, REJECTED.
    Same as the bull retest but in reverse.

    Setup:
      1. Price was above support for a long time
      2. Price breaks below support (becomes new resistance)
      3. Price bounces back up to test the new resistance
      4. Resistance holds → SHORT HERE with stop above resistance

    TIMEFRAMES: Daily, Weekly
    SIGNAL TYPE: HIGH PROBABILITY — broken support retest (BEAR)
    BEST WITH: volume_dry() on the bounce bars
    """
    atr    = df['high'].combine(df['low'], lambda h, l: h - l).ewm(span=14).mean()
    result = pd.Series(False, index=df.index)
    swing_lows = find_swing_lows(df, n)

    for i in range(retest_window + n, len(df)):
        recent_lows = df['low'][swing_lows].iloc[max(0, i-60):i-retest_window]
        if recent_lows.empty:
            continue
        support_level = recent_lows.values[-1]

        broke_below = df['close'].iloc[i-retest_window:i].min() < support_level * 0.99

        if not broke_below:
            continue

        current_price = df['close'].iloc[i]
        tolerance     = atr.iloc[i] * tolerance_atr_mult
        at_level      = abs(current_price - support_level) <= tolerance
        result.iloc[i] = at_level

    return result


def weekly_support_retest_low_volume(df_daily: pd.DataFrame,
                                      df_weekly: pd.DataFrame) -> pd.Series:
    """
    INSIGHT: Weekly support broke up, daily is retesting that level on LOW volume.
    THIS IS YOUR EXACT XLK EXAMPLE.

    The full setup:
      1. On the weekly chart: price breaks above a key weekly support/resistance
      2. On the daily chart: price pulls back to that weekly level
      3. The pullback has LOW volume (sellers not motivated)
      4. BUY at the retest with stop 1 ATR below the weekly level

    WHY IT WORKS: The weekly support is a strong structural level watched by many.
    Low volume on the retest means sellers are NOT aggressive = support likely holds.

    TIMEFRAMES: Weekly chart for level, Daily chart for entry
    SIGNAL TYPE: HIGHEST PROBABILITY multi-timeframe retest
    """
    avg_daily_vol = df_daily['volume'].rolling(20).mean()
    low_volume    = df_daily['volume'] < avg_daily_vol * 0.6

    weekly_sr     = support_retest_bull(df_weekly, n=3, retest_window=4)
    weekly_signal = weekly_sr.reindex(df_daily.index, method='ffill').fillna(False)

    return (weekly_signal & low_volume).fillna(False)
