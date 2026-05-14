"""
EXIT LIBRARY
============
Different strategies need different exits.
A short-term momentum trade exits at a fixed profit target.
A long-term mean reversion trade exits when the MA is recovered.

The system tests ALL exit types for each signal and finds which works best.
This is how we discover "hold 3 months works for XLK below SMA200."

Each exit function takes:
  df          — price data
  entry_idx   — bar index where trade was entered
  entry_price — price paid
  stop_price  — where stop is placed
  params      — exit-specific parameters

Returns:
  exit_idx    — bar index where trade exits
  exit_price  — price at exit
  exit_reason — why the trade exited ('target', 'stop', 'time', 'signal', etc.)
"""

import pandas as pd
import numpy as np
from typing import Tuple, Optional
from backtest.engine.stop_engine import calculate_atr


def exit_rr_fixed(df: pd.DataFrame, entry_idx: int, entry_price: float,
                   stop_price: float, target_rr: float = 2.0) -> Tuple:
    """
    EXIT TYPE: Fixed Risk:Reward Target
    Exit when price reaches a fixed multiple of the initial risk.

    BEST FOR: Tactical short-term signals (SMA cross, RSI oversold)
    EXAMPLE: Risk $3, target $6 profit (2:1)

    Plain English: "I will take profit when I've made twice what I risked."
    """
    risk   = entry_price - stop_price
    target = entry_price + (target_rr * risk)

    for i in range(entry_idx + 1, len(df)):
        high  = df['high'].iloc[i]
        low   = df['low'].iloc[i]

        if low <= stop_price:
            return i, stop_price, 'stop_hit'
        if high >= target:
            return i, target, f'target_{target_rr}R'

    last = len(df) - 1
    return last, df['close'].iloc[last], 'end_of_data'


def exit_rr_scale_out(df: pd.DataFrame, entry_idx: int, entry_price: float,
                       stop_price: float,
                       t1_rr: float = 2.0, t1_pct: float = 0.5,
                       t2_rr: float = 3.0, t2_pct: float = 0.3) -> Tuple:
    """
    EXIT TYPE: Scale Out at Multiple Targets
    Take partial profits at T1 (2:1), more at T2 (3:1), trail the rest.

    BEST FOR: Strong trends where you want to lock in some profit
              but also let part of the position run.
    EXAMPLE: Take 50% off at 2:1, 30% at 3:1, trail last 20% with ATR

    Plain English: "Secure partial wins while letting some profit run."
    Returns the weighted average exit price across all partial closes.
    """
    risk    = entry_price - stop_price
    t1      = entry_price + (t1_rr * risk)
    t2      = entry_price + (t2_rr * risk)

    t1_hit  = False
    t2_hit  = False
    exit_prices = []
    exit_weights = []

    atr_series = calculate_atr(df)
    trail_stop = stop_price

    for i in range(entry_idx + 1, len(df)):
        high  = df['high'].iloc[i]
        low   = df['low'].iloc[i]
        close = df['close'].iloc[i]
        atr   = atr_series.iloc[i]

        # Update trailing stop for remaining position
        new_trail = close - (1.5 * atr)
        trail_stop = max(trail_stop, new_trail)

        if low <= trail_stop:
            remaining_pct = 1.0 - sum(exit_weights)
            if remaining_pct > 0:
                exit_prices.append(trail_stop)
                exit_weights.append(remaining_pct)
            break

        if not t1_hit and high >= t1:
            exit_prices.append(t1)
            exit_weights.append(t1_pct)
            t1_hit = True

        if t1_hit and not t2_hit and high >= t2:
            exit_prices.append(t2)
            exit_weights.append(t2_pct)
            t2_hit = True

        if i == len(df) - 1:
            remaining_pct = 1.0 - sum(exit_weights)
            if remaining_pct > 0:
                exit_prices.append(close)
                exit_weights.append(remaining_pct)

    if not exit_prices:
        last = len(df) - 1
        return last, df['close'].iloc[last], 'end_of_data'

    avg_exit = sum(p * w for p, w in zip(exit_prices, exit_weights))
    reason   = 'scale_out_complete'
    return i, round(avg_exit, 4), reason


def exit_time_based(df: pd.DataFrame, entry_idx: int, entry_price: float,
                     stop_price: float, n_bars: int = 20) -> Tuple:
    """
    EXIT TYPE: Time-Based Hold
    Hold for exactly N bars then exit, regardless of profit or loss.
    Stop loss is still active throughout.

    BEST FOR: Long-term mean reversion signals (price far below SMA200)
    EXAMPLE: XLK drops 15% below SMA200 → hold 60 bars (~3 months)

    Plain English: "Hold for 3 months unless stopped out first."
    This is how we test "does holding X days always work for this signal?"
    """
    exit_idx = min(entry_idx + n_bars, len(df) - 1)

    for i in range(entry_idx + 1, exit_idx + 1):
        low = df['low'].iloc[i]
        if low <= stop_price:
            return i, stop_price, 'stop_hit'

    return exit_idx, df['close'].iloc[exit_idx], f'time_exit_{n_bars}bars'


def exit_ma_recovery(df: pd.DataFrame, entry_idx: int, entry_price: float,
                      stop_price: float, ma_period: int = 50,
                      max_bars: int = 252) -> Tuple:
    """
    EXIT TYPE: Moving Average Recovery
    Hold until price recovers back above the moving average, or max_bars hit.
    Stop loss is still active.

    BEST FOR: Mean reversion plays where the MA is the natural target
    EXAMPLE: Price dropped below SMA50 → buy → exit when it crosses back above SMA50

    Plain English: "Hold until the stock recovers to normal. Maximum 1 year."
    This finds the natural exit for oversold mean reversion trades.
    """
    ma = df['close'].rolling(ma_period).mean()
    max_exit = min(entry_idx + max_bars, len(df) - 1)

    for i in range(entry_idx + 1, max_exit + 1):
        low   = df['low'].iloc[i]
        close = df['close'].iloc[i]
        ma_val = ma.iloc[i]

        if low <= stop_price:
            return i, stop_price, 'stop_hit'

        if not pd.isna(ma_val) and close > ma_val:
            return i, close, f'ma{ma_period}_recovery'

    return max_exit, df['close'].iloc[max_exit], f'max_bars_{max_bars}'


def exit_trailing_atr(df: pd.DataFrame, entry_idx: int, entry_price: float,
                       stop_price: float, atr_mult: float = 2.0,
                       atr_period: int = 14) -> Tuple:
    """
    EXIT TYPE: Trailing ATR Stop
    Stop moves UP as price rises, always staying N ATR below the highest close.
    Never moves down — only ratchets up as price rises.

    BEST FOR: Strong trends (breakouts, momentum runs)
    EXAMPLE: Price breaks out → trail stop 2 ATR below each new high

    Plain English: "Let the winner run, but tighten the leash as it goes higher."
    """
    atr_series  = calculate_atr(df, atr_period)
    trail_stop  = stop_price
    highest_close = entry_price

    for i in range(entry_idx + 1, len(df)):
        close     = df['close'].iloc[i]
        low       = df['low'].iloc[i]
        atr_val   = atr_series.iloc[i]

        highest_close = max(highest_close, close)
        new_trail     = highest_close - (atr_mult * atr_val)
        trail_stop    = max(trail_stop, new_trail)

        if low <= trail_stop:
            return i, trail_stop, f'trail_stop_{atr_mult}atr'

    last = len(df) - 1
    return last, df['close'].iloc[last], 'end_of_data'


def exit_signal_reversal(df: pd.DataFrame, entry_idx: int, entry_price: float,
                          stop_price: float,
                          signal_series: pd.Series,
                          max_bars: int = 100) -> Tuple:
    """
    EXIT TYPE: Signal Reversal
    Exit when the entry signal reverses direction.
    Stop loss still active.

    BEST FOR: Trend-following strategies
    EXAMPLE: Entered on SMA cross up → exit when SMA crosses down again

    Plain English: "Stay in as long as the reason I entered is still valid."
    """
    max_exit = min(entry_idx + max_bars, len(df) - 1)

    for i in range(entry_idx + 1, max_exit + 1):
        low  = df['low'].iloc[i]
        if low <= stop_price:
            return i, stop_price, 'stop_hit'

        if i < len(signal_series) and signal_series.iloc[i]:
            return i, df['close'].iloc[i], 'signal_reversal'

    return max_exit, df['close'].iloc[max_exit], 'max_bars'


def exit_hybrid_time_or_rr(df: pd.DataFrame, entry_idx: int, entry_price: float,
                              stop_price: float, target_rr: float = 2.0,
                              n_bars: int = 20) -> Tuple:
    """
    EXIT TYPE: Hybrid — Target OR Time, Whichever Comes First
    Exit at the profit target if hit, otherwise exit after N bars.
    Stop loss always active.

    BEST FOR: Medium-term setups where you want a time limit
    EXAMPLE: Either hit 2:1 target OR exit after 20 days

    Plain English: "If it doesn't work within 20 days, move on."
    Prevents tying up capital in slow-moving positions.
    """
    risk   = entry_price - stop_price
    target = entry_price + (target_rr * risk)
    max_exit = min(entry_idx + n_bars, len(df) - 1)

    for i in range(entry_idx + 1, max_exit + 1):
        high = df['high'].iloc[i]
        low  = df['low'].iloc[i]

        if low <= stop_price:
            return i, stop_price, 'stop_hit'
        if high >= target:
            return i, target, f'target_{target_rr}R'

    return max_exit, df['close'].iloc[max_exit], f'time_exit_{n_bars}bars'


# ── Exit Type Registry ────────────────────────────────────────────────────────
# Maps exit name to function + default params
# Used by strategy_runner to test all exits automatically

EXIT_REGISTRY = {
    'rr_2_1':          {'fn': exit_rr_fixed,         'params': {'target_rr': 2.0}},
    'rr_3_1':          {'fn': exit_rr_fixed,         'params': {'target_rr': 3.0}},
    'rr_scale':        {'fn': exit_rr_scale_out,     'params': {}},
    'time_20':         {'fn': exit_time_based,       'params': {'n_bars': 20}},
    'time_60':         {'fn': exit_time_based,       'params': {'n_bars': 60}},
    'time_90':         {'fn': exit_time_based,       'params': {'n_bars': 90}},
    'ma_50_recovery':  {'fn': exit_ma_recovery,      'params': {'ma_period': 50}},
    'ma_200_recovery': {'fn': exit_ma_recovery,      'params': {'ma_period': 200}},
    'trail_1atr':      {'fn': exit_trailing_atr,     'params': {'atr_mult': 1.0}},
    'trail_2atr':      {'fn': exit_trailing_atr,     'params': {'atr_mult': 2.0}},
    'hybrid_2R_20d':   {'fn': exit_hybrid_time_or_rr,'params': {'target_rr': 2.0, 'n_bars': 20}},
    'hybrid_2R_60d':   {'fn': exit_hybrid_time_or_rr,'params': {'target_rr': 2.0, 'n_bars': 60}},
}


# ── Signal Type → Recommended Exits ──────────────────────────────────────────
# Guides the strategy_runner on which exits to test per signal type

SIGNAL_EXIT_MAP = {
    'trend':           ['rr_2_1', 'rr_3_1', 'trail_1atr', 'trail_2atr', 'rr_scale'],
    'momentum':        ['rr_2_1', 'rr_3_1', 'time_20', 'hybrid_2R_20d'],
    'mean_reversion':  ['time_60', 'time_90', 'ma_50_recovery', 'ma_200_recovery'],
    'breakout':        ['trail_1atr', 'trail_2atr', 'rr_3_1', 'rr_scale'],
    'support_retest':  ['rr_2_1', 'rr_scale', 'trail_1atr'],
    'long_term':       ['time_60', 'time_90', 'ma_200_recovery', 'hybrid_2R_60d'],
    'squeeze':         ['trail_1atr', 'trail_2atr', 'rr_3_1'],
}
