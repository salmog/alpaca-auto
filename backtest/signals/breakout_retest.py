"""
BREAKOUT & RETEST SIGNALS
==========================
Entry signals that distinguish between:
  - BREAKOUT entry: buy on the bar that breaks the level
  - RETEST  entry: wait for pullback to the breakout level, then enter
  - RETEST_LOW_VOL : retest with declining volume = institutional confirmation

Each style is implemented for both directions and across multiple breakout types:
  - 20-day high/low (Donchian)
  - 52-week high/low
  - Prior swing high/low
  - Weekly swing breakout (when called on daily data with weekly context)
"""

import numpy as np
import pandas as pd

# ── Helpers ───────────────────────────────────────────────────────────────────

def _highest(series: pd.Series, n: int) -> pd.Series:
    return series.rolling(n).max()

def _lowest(series: pd.Series, n: int) -> pd.Series:
    return series.rolling(n).min()

def _atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    tr = pd.concat([
        df['high'] - df['low'],
        (df['high'] - df['close'].shift()).abs(),
        (df['low']  - df['close'].shift()).abs(),
    ], axis=1).max(axis=1)
    return tr.ewm(span=period, adjust=False).mean()


# ── Breakout entries (buy on the breakout itself) ─────────────────────────────

def breakout_20d_high(df: pd.DataFrame, lookback: int = 20) -> pd.Series:
    """
    Close > highest close of last N bars — fires ONLY on the first bar of a
    breakout (debounced; previous bar must NOT have been above the level).
    Without debounce, this fires every bar in a strong uptrend = redundant.
    """
    prior_high = _highest(df['close'].shift(1), lookback)
    above = df['close'] > prior_high
    first_bar = above & ~above.shift(1, fill_value=False)
    return first_bar.fillna(False)


def breakout_20d_high_with_volume(df: pd.DataFrame, lookback: int = 20,
                                   vol_mult: float = 1.5) -> pd.Series:
    """First-bar breakout + volume > vol_mult × 20-day avg. Higher conviction."""
    bo  = breakout_20d_high(df, lookback)
    vol = df['volume'] > df['volume'].rolling(20).mean() * vol_mult
    return (bo & vol).fillna(False)


def breakout_52w_high(df: pd.DataFrame) -> pd.Series:
    """52-week high breakout — leadership signal. ~252 trading days."""
    return breakout_20d_high(df, lookback=252)


def breakout_swing_high(df: pd.DataFrame, swing_n: int = 5) -> pd.Series:
    """
    Breakout above the most recent confirmed swing high.
    Swing high = bar where the high is the max of (n bars before, n bars after).
    """
    high = df['high']
    swing = (high == high.rolling(swing_n * 2 + 1, center=True).max())
    swing_high = high.where(swing).ffill()
    return (df['close'] > swing_high.shift(1)).fillna(False)


# Bear breakouts (for short entries) ──────────────────────────────────────────

def breakdown_20d_low(df: pd.DataFrame, lookback: int = 20) -> pd.Series:
    """First-bar breakdown below N-day low (debounced)."""
    prior_low = _lowest(df['close'].shift(1), lookback)
    below = df['close'] < prior_low
    first_bar = below & ~below.shift(1, fill_value=False)
    return first_bar.fillna(False)


def breakdown_20d_low_with_volume(df: pd.DataFrame, lookback: int = 20,
                                   vol_mult: float = 1.5) -> pd.Series:
    bd  = breakdown_20d_low(df, lookback)
    vol = df['volume'] > df['volume'].rolling(20).mean() * vol_mult
    return (bd & vol).fillna(False)


def breakdown_52w_low(df: pd.DataFrame) -> pd.Series:
    return breakdown_20d_low(df, lookback=252)


def breakdown_swing_low(df: pd.DataFrame, swing_n: int = 5) -> pd.Series:
    low = df['low']
    swing = (low == low.rolling(swing_n * 2 + 1, center=True).min())
    swing_low = low.where(swing).ffill()
    return (df['close'] < swing_low.shift(1)).fillna(False)


# ── Retest entries (wait for pullback to the breakout level) ──────────────────

def _identify_breakouts(df: pd.DataFrame, lookback: int) -> pd.Series:
    """Returns a Series of breakout LEVELS (the high that was broken), forward-filled."""
    prior_high = _highest(df['close'].shift(1), lookback)
    bo_event = (df['close'] > prior_high)
    levels = prior_high.where(bo_event).ffill()
    return levels


def _identify_breakdowns(df: pd.DataFrame, lookback: int) -> pd.Series:
    prior_low = _lowest(df['close'].shift(1), lookback)
    bd_event = (df['close'] < prior_low)
    levels = prior_low.where(bd_event).ffill()
    return levels


def retest_20d_breakout(df: pd.DataFrame, lookback: int = 20,
                        max_bars_after: int = 15,
                        proximity_atr: float = 0.5) -> pd.Series:
    """
    After a 20-day high breakout, signal fires when price pulls back to within
    `proximity_atr` × ATR of the breakout level AND closes back above it.
    """
    bo_levels = _identify_breakouts(df, lookback)
    atr       = _atr(df)
    bo_event  = (df['close'].shift(1) > _highest(df['close'].shift(2), lookback))
    bars_since = bo_event.cumsum()
    bars_since = bars_since.where(bo_event).ffill()
    bars_diff  = (bars_since.notna()) & (bars_since.diff().fillna(0) == 0)
    # bars since last breakout
    bo_bar     = pd.Series(np.where(bo_event, np.arange(len(df)), np.nan), index=df.index).ffill()
    bar_idx    = pd.Series(np.arange(len(df)), index=df.index)
    elapsed    = bar_idx - bo_bar

    near_level = (df['low'] <= bo_levels + proximity_atr * atr) & \
                 (df['low'] >= bo_levels - proximity_atr * atr)
    bullish    = df['close'] > df['close'].shift(1)
    above_level = df['close'] > bo_levels

    fires = (
        bo_levels.notna()
        & (elapsed > 0) & (elapsed <= max_bars_after)
        & near_level
        & bullish
        & above_level
    )
    return fires.fillna(False)


def retest_20d_breakout_low_volume(df: pd.DataFrame, lookback: int = 20,
                                    max_bars_after: int = 15,
                                    proximity_atr: float = 0.5,
                                    vol_threshold: float = 0.7) -> pd.Series:
    """
    Retest with the additional condition that volume on the pullback bars
    is < vol_threshold × 20-day average. Confirms institutions aren't selling.
    """
    base = retest_20d_breakout(df, lookback, max_bars_after, proximity_atr)
    vol_avg     = df['volume'].rolling(20).mean()
    low_vol_3   = (df['volume'].rolling(3).mean() < vol_avg * vol_threshold)
    return (base & low_vol_3).fillna(False)


def retest_52w_breakout(df: pd.DataFrame) -> pd.Series:
    return retest_20d_breakout(df, lookback=252, max_bars_after=20)


def retest_swing_high_breakout(df: pd.DataFrame, swing_n: int = 5,
                                max_bars_after: int = 10,
                                proximity_atr: float = 0.5) -> pd.Series:
    """Retest of a swing-high breakout (more flexible than fixed lookback)."""
    high = df['high']
    swing = (high == high.rolling(swing_n * 2 + 1, center=True).max())
    swing_high_levels = high.where(swing).ffill()
    bo_event = (df['close'] > swing_high_levels.shift(1)) & \
               (df['close'].shift(1) <= swing_high_levels.shift(1))
    levels = swing_high_levels.where(bo_event).ffill()

    atr = _atr(df)
    bar_idx = pd.Series(np.arange(len(df)), index=df.index)
    bo_bar  = bar_idx.where(bo_event).ffill()
    elapsed = bar_idx - bo_bar

    near_level = (df['low'] <= levels + proximity_atr * atr) & \
                 (df['low'] >= levels - proximity_atr * atr)
    bullish   = df['close'] > df['close'].shift(1)
    above     = df['close'] > levels

    return (levels.notna() & (elapsed > 0) & (elapsed <= max_bars_after)
            & near_level & bullish & above).fillna(False)


# Bear retests ────────────────────────────────────────────────────────────────

def retest_20d_breakdown(df: pd.DataFrame, lookback: int = 20,
                          max_bars_after: int = 15,
                          proximity_atr: float = 0.5) -> pd.Series:
    """Retest of a 20-day low breakdown — for short entries."""
    bd_levels = _identify_breakdowns(df, lookback)
    atr       = _atr(df)
    bd_event  = (df['close'].shift(1) < _lowest(df['close'].shift(2), lookback))
    bar_idx   = pd.Series(np.arange(len(df)), index=df.index)
    bd_bar    = bar_idx.where(bd_event).ffill()
    elapsed   = bar_idx - bd_bar

    near_level = (df['high'] >= bd_levels - proximity_atr * atr) & \
                 (df['high'] <= bd_levels + proximity_atr * atr)
    bearish    = df['close'] < df['close'].shift(1)
    below      = df['close'] < bd_levels

    return (bd_levels.notna() & (elapsed > 0) & (elapsed <= max_bars_after)
            & near_level & bearish & below).fillna(False)


def retest_20d_breakdown_low_volume(df: pd.DataFrame) -> pd.Series:
    base = retest_20d_breakdown(df)
    vol_avg = df['volume'].rolling(20).mean()
    low_vol = (df['volume'].rolling(3).mean() < vol_avg * 0.7)
    return (base & low_vol).fillna(False)


# ── Self-contained weekly support retest (the NVDA archetype) ────────────────

def support_held_then_retest_low_vol(df: pd.DataFrame,
                                       hold_bars: int = 2,
                                       retest_max: int = 12,
                                       proximity_atr: float = 1.0,
                                       vol_threshold: float = 0.85) -> pd.Series:
    """
    Single-TF support retest with low volume (the NVDA archetype).
    Called on weekly data inside the scenario engine.

    Conditions (relaxed defaults so it actually fires):
      - Swing low identified (3 bars before/after)
      - Price held above swing low for ≥ hold_bars (default 2 weeks)
      - Within retest_max bars of the swing low (default 12)
      - Current low within proximity_atr × ATR of swing low
      - 3-bar volume avg < vol_threshold × 20-bar avg (volume drying up)

    Removed: bullish-close requirement (too restrictive, the daily RSI cross
    in the MTF stack already handles entry timing).
    """
    n_swing = 3   # smaller swing window so more lows qualify
    low = df['low']
    swing = (low == low.rolling(n_swing * 2 + 1, center=True).min())
    swing_low_levels = low.where(swing).ffill()

    bar_idx = pd.Series(np.arange(len(df)), index=df.index)
    swing_bar = bar_idx.where(swing).ffill()
    bars_since = bar_idx - swing_bar

    held = bars_since >= hold_bars
    atr = _atr(df)
    near_support = (low <= swing_low_levels + proximity_atr * atr) & \
                   (low >= swing_low_levels - proximity_atr * atr)
    in_window    = bars_since <= retest_max

    vol_avg   = df['volume'].rolling(20).mean()
    low_vol_3 = (df['volume'].rolling(3).mean() < vol_avg * vol_threshold)

    return (held & near_support & in_window & low_vol_3
            & swing_low_levels.notna()).fillna(False)
