"""
DYNAMIC EXIT SIGNALS
====================
Exit strategies that monitor a LOWER timeframe than the entry timeframe.

Example: enter on daily, but exit when 1h closes below EMA12 or EMA26.
This is how professional swing traders manage trades — wider entry view,
tighter exit clock.

Each function:
  - Takes lower-TF data (already loaded, aligned to date range)
  - Returns a boolean Series on the lower TF where True = exit signal fires
  - The scenario_engine maps this back to the entry-TF bar via timestamp

NOTE: All these are LONG exits (signal fires = exit a long position).
For shorts, invert the comparison (close above instead of below).
"""

import pandas as pd


def _ema(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(span=period, adjust=False).mean()


def _sma(series: pd.Series, period: int) -> pd.Series:
    return series.rolling(period).mean()


# ── EMA breakdown exits (the user's example) ─────────────────────────────────

def close_below_ema12(df: pd.DataFrame) -> pd.Series:
    """1h close below EMA12. Aggressive exit — fires often."""
    return (df['close'] < _ema(df['close'], 12)).fillna(False)


def close_below_ema26(df: pd.DataFrame) -> pd.Series:
    """1h close below EMA26. Slower exit — gives more room."""
    return (df['close'] < _ema(df['close'], 26)).fillna(False)


def cross_below_ema12(df: pd.DataFrame) -> pd.Series:
    """One-shot exit: bar that crosses below EMA12 (was above prior bar)."""
    e = _ema(df['close'], 12)
    return ((df['close'].shift(1) > e.shift(1)) & (df['close'] < e)).fillna(False)


def cross_below_ema26(df: pd.DataFrame) -> pd.Series:
    e = _ema(df['close'], 26)
    return ((df['close'].shift(1) > e.shift(1)) & (df['close'] < e)).fillna(False)


def close_below_ema12_or_ema26(df: pd.DataFrame) -> pd.Series:
    """Exit if either EMA breaks (whichever is higher = closest stop)."""
    return (close_below_ema12(df) | close_below_ema26(df)).fillna(False)


# ── SMA breakdown exits ──────────────────────────────────────────────────────

def close_below_sma20(df: pd.DataFrame) -> pd.Series:
    return (df['close'] < _sma(df['close'], 20)).fillna(False)


def close_below_sma50(df: pd.DataFrame) -> pd.Series:
    return (df['close'] < _sma(df['close'], 50)).fillna(False)


# ── MACD turn negative ───────────────────────────────────────────────────────

def macd_turn_bearish(df: pd.DataFrame, fast: int = 12, slow: int = 26,
                      signal: int = 9) -> pd.Series:
    macd_line   = _ema(df['close'], fast) - _ema(df['close'], slow)
    signal_line = _ema(macd_line, signal)
    return ((macd_line.shift(1) > signal_line.shift(1))
            & (macd_line < signal_line)).fillna(False)


def macd_histogram_negative(df: pd.DataFrame) -> pd.Series:
    macd_line   = _ema(df['close'], 12) - _ema(df['close'], 26)
    signal_line = _ema(macd_line, 9)
    hist        = macd_line - signal_line
    return ((hist.shift(1) > 0) & (hist < 0)).fillna(False)


# ── RSI weakness ─────────────────────────────────────────────────────────────

def rsi_cross_below_50(df: pd.DataFrame, period: int = 14) -> pd.Series:
    delta = df['close'].diff()
    gain  = delta.where(delta > 0, 0.0).ewm(span=period, adjust=False).mean()
    loss  = (-delta.where(delta < 0, 0.0)).ewm(span=period, adjust=False).mean()
    rs    = gain / loss.replace(0, 1e-10)
    rsi   = 100 - 100 / (1 + rs)
    return ((rsi.shift(1) > 50) & (rsi < 50)).fillna(False)


def rsi_overbought_then_drop(df: pd.DataFrame, period: int = 14,
                              upper: float = 70.0) -> pd.Series:
    """Exit when RSI was overbought and now drops back below the threshold."""
    delta = df['close'].diff()
    gain  = delta.where(delta > 0, 0.0).ewm(span=period, adjust=False).mean()
    loss  = (-delta.where(delta < 0, 0.0)).ewm(span=period, adjust=False).mean()
    rs    = gain / loss.replace(0, 1e-10)
    rsi   = 100 - 100 / (1 + rs)
    was_ob = rsi.rolling(5).max() >= upper
    return (was_ob & (rsi < upper) & (rsi.shift(1) >= upper)).fillna(False)


# ── Multi-condition exits ────────────────────────────────────────────────────

def ema_break_AND_macd_bear(df: pd.DataFrame) -> pd.Series:
    """Strong exit signal: EMA breakdown + MACD turning bearish."""
    return (close_below_ema26(df) & macd_turn_bearish(df)).fillna(False)


def weakness_composite(df: pd.DataFrame) -> pd.Series:
    """Any 2 of 3 weakness signals: EMA26 break, MACD bear, RSI<50."""
    a = close_below_ema26(df).astype(int)
    b = macd_turn_bearish(df).astype(int)
    c = rsi_cross_below_50(df).astype(int)
    return ((a + b + c) >= 2).fillna(False)


# ── Registry for the catalog ─────────────────────────────────────────────────

EXIT_SIGNAL_REGISTRY = {
    'ema12_break_1h':       {'fn': close_below_ema12,        'tf': '1h'},
    'ema26_break_1h':       {'fn': close_below_ema26,        'tf': '1h'},
    'ema12_or_26_break_1h': {'fn': close_below_ema12_or_ema26,'tf': '1h'},
    'ema12_cross_1h':       {'fn': cross_below_ema12,        'tf': '1h'},
    'ema26_cross_1h':       {'fn': cross_below_ema26,        'tf': '1h'},
    'sma20_break_4h':       {'fn': close_below_sma20,        'tf': '4h'},
    'sma50_break_daily':    {'fn': close_below_sma50,        'tf': '1day'},
    'macd_bear_1h':         {'fn': macd_turn_bearish,        'tf': '1h'},
    'macd_bear_4h':         {'fn': macd_turn_bearish,        'tf': '4h'},
    'rsi_below_50_1h':      {'fn': rsi_cross_below_50,       'tf': '1h'},
    'rsi_drop_70_4h':       {'fn': rsi_overbought_then_drop, 'tf': '4h'},
    'ema_AND_macd_1h':      {'fn': ema_break_AND_macd_bear,  'tf': '1h'},
    'weakness_composite_1h':{'fn': weakness_composite,       'tf': '1h'},
}
