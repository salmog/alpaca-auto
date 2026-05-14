"""
MARKET REGIME FILTER
====================
The MOST IMPORTANT filter in the entire system.

Before ANY signal fires, we first ask: "What type of market are we in?"
  - TRENDING UP    → use trend-following signals (SMA cross, breakouts)
  - TRENDING DOWN  → use short signals or stay in cash
  - RANGING/CHOPPY → use mean-reversion signals (RSI oversold, BB touch)

A great trend signal in a choppy market will lose money.
A great mean-reversion signal in a trending market will lose money.

The regime filter prevents this by gating which signals are allowed
to fire based on the current market state.

We measure regime on SPY (the broad market) and optionally on the
specific ticker being traded.
"""

import pandas as pd
import numpy as np
from enum import Enum


class Regime(Enum):
    STRONG_UPTREND   = 'strong_uptrend'    # SPY above SMA200, ADX>25, DI+>DI-
    WEAK_UPTREND     = 'weak_uptrend'      # SPY above SMA200 but ADX<25
    RANGING          = 'ranging'            # ADX<20, no clear direction
    WEAK_DOWNTREND   = 'weak_downtrend'    # SPY below SMA200 but ADX<25
    STRONG_DOWNTREND = 'strong_downtrend'  # SPY below SMA200, ADX>25, DI->DI+
    HIGH_VOLATILITY  = 'high_volatility'   # VIX>30 — crisis mode


# ── Which signals are ALLOWED in each regime ──────────────────────────────────

REGIME_SIGNAL_PERMISSIONS = {
    Regime.STRONG_UPTREND: {
        'allowed': ['trend', 'momentum', 'breakout', 'squeeze'],
        'blocked': ['mean_reversion_short'],
        'note':    'Best environment for trend signals. Ride the wave.',
    },
    Regime.WEAK_UPTREND: {
        'allowed': ['trend', 'momentum', 'support_retest', 'squeeze'],
        'blocked': ['mean_reversion_short'],
        'note':    'Uptrend but weak — be pickier. Smaller positions.',
    },
    Regime.RANGING: {
        'allowed': ['mean_reversion', 'support_retest', 'pairs', 'bb_touch'],
        'blocked': ['trend', 'breakout', 'momentum'],
        'note':    'Choppy market. Only mean-reversion and range-bound strategies.',
    },
    Regime.WEAK_DOWNTREND: {
        'allowed': ['mean_reversion', 'support_retest'],
        'blocked': ['trend', 'breakout'],
        'note':    'Downtrend but weak — selective buys at deep support only.',
    },
    Regime.STRONG_DOWNTREND: {
        'allowed': ['mean_reversion_long_term', 'short_signals'],
        'blocked': ['trend', 'breakout', 'momentum'],
        'note':    'Bear market. Cash is king. Only deep oversold or short trades.',
    },
    Regime.HIGH_VOLATILITY: {
        'allowed': ['mean_reversion', 'vix_regime'],
        'blocked': ['trend', 'breakout', 'momentum', 'pairs'],
        'note':    'Crisis mode. Wide stops needed. Reduce position sizes 50%.',
    },
}


# ── Helpers ───────────────────────────────────────────────────────────────────

def _sma(series, period):
    return series.rolling(period).mean()

def _atr(df, period=14):
    tr = pd.concat([
        df['high'] - df['low'],
        (df['high'] - df['close'].shift()).abs(),
        (df['low']  - df['close'].shift()).abs()
    ], axis=1).max(axis=1)
    return tr.ewm(span=period, adjust=False).mean()

def _adx_components(df, period=14):
    """Returns ADX, +DI, -DI."""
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

    return adx, plus_di, minus_di


# ── Core Regime Classifier ────────────────────────────────────────────────────

def classify_regime(df: pd.DataFrame, vix_series: pd.Series = None) -> pd.Series:
    """
    Classify market regime for each bar.

    Uses three inputs:
      1. Price vs SMA200 — above or below the long-term trend
      2. ADX — strength of trend (>25 = strong, <20 = ranging)
      3. VIX level (optional) — above 30 = high volatility override

    Returns a Series of Regime enum values, one per bar.

    Usage:
      regime = classify_regime(spy_daily, vix_daily)
      if regime.iloc[-1] == Regime.RANGING:
          # only use mean-reversion signals today
    """
    sma200 = _sma(df['close'], 200)
    adx, plus_di, minus_di = _adx_components(df)

    result = pd.Series(Regime.RANGING, index=df.index)

    above_200 = df['close'] > sma200
    below_200 = df['close'] < sma200
    strong    = adx > 25
    weak      = adx < 20
    bull_di   = plus_di > minus_di
    bear_di   = minus_di > plus_di

    result[above_200 & strong & bull_di] = Regime.STRONG_UPTREND
    result[above_200 & ~strong]          = Regime.WEAK_UPTREND
    result[below_200 & strong & bear_di] = Regime.STRONG_DOWNTREND
    result[below_200 & ~strong]          = Regime.WEAK_DOWNTREND
    result[weak]                         = Regime.RANGING

    if vix_series is not None:
        aligned_vix = vix_series.reindex(df.index, method='ffill')
        result[aligned_vix > 30] = Regime.HIGH_VOLATILITY

    return result


def is_signal_allowed(regime: Regime, signal_type: str) -> bool:
    """
    Check if a signal type is allowed in the current market regime.

    signal_type: one of 'trend', 'momentum', 'mean_reversion', 'breakout',
                 'support_retest', 'squeeze', 'pairs', 'bb_touch',
                 'mean_reversion_long_term', 'short_signals', 'vix_regime'

    Example:
      regime = Regime.RANGING
      is_signal_allowed(regime, 'trend')            → False (blocked!)
      is_signal_allowed(regime, 'mean_reversion')    → True  (allowed)
    """
    permissions = REGIME_SIGNAL_PERMISSIONS.get(regime)
    if permissions is None:
        return True

    if signal_type in permissions.get('blocked', []):
        return False
    if signal_type in permissions.get('allowed', []):
        return True
    return False


def get_regime_position_scale(regime: Regime) -> float:
    """
    How much to scale position size based on current regime.
    In high-risk regimes, reduce position sizes automatically.

    Returns a multiplier: 1.0 = full size, 0.5 = half size, 0.0 = no trades

    Example:
      position_size = base_size * get_regime_position_scale(current_regime)
    """
    scales = {
        Regime.STRONG_UPTREND:   1.0,
        Regime.WEAK_UPTREND:     0.75,
        Regime.RANGING:          0.5,
        Regime.WEAK_DOWNTREND:   0.5,
        Regime.STRONG_DOWNTREND: 0.25,
        Regime.HIGH_VOLATILITY:  0.5,
    }
    return scales.get(regime, 0.5)


def print_current_regime(df: pd.DataFrame, symbol: str = 'SPY',
                          vix_series: pd.Series = None):
    """Print the current market regime for quick terminal check."""
    regime_series = classify_regime(df, vix_series)
    current = regime_series.iloc[-1]
    permissions = REGIME_SIGNAL_PERMISSIONS.get(current, {})

    sma200 = _sma(df['close'], 200).iloc[-1]
    adx, _, _ = _adx_components(df)

    print(f"""
{'='*55}
  MARKET REGIME: {current.value.upper()}
  Based on: {symbol}
{'='*55}
  Price:     ${df['close'].iloc[-1]:.2f}
  SMA200:    ${sma200:.2f}
  ADX:       {adx.iloc[-1]:.1f}
  Position scale: {get_regime_position_scale(current):.0%}

  Allowed signals:  {permissions.get('allowed', [])}
  Blocked signals:  {permissions.get('blocked', [])}
  Note: {permissions.get('note', '')}
{'='*55}
""")
