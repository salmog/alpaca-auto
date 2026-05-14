"""
STOP ENGINE
===========
Handles all stop loss placement, position sizing, and target calculation.

Key rules:
  - Max risk per trade = 1% of account (never more)
  - Stop must be at a LOGICAL level (support, ATR-based) not a random %
  - If no logical stop exists within 2 ATR → skip the trade
  - Minimum R:R = 2:1 (risk $1 to make $2)

Plain English:
  "I will only take this trade if I know exactly where I'm wrong,
   the distance to that level makes sense, and the potential reward
   is at least twice what I'm risking."
"""

import pandas as pd
import numpy as np
from typing import Optional, Tuple, Dict


# ── ATR Calculation ───────────────────────────────────────────────────────────

def calculate_atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    """
    Calculate Average True Range — the average daily price movement.
    If ATR = $3, the stock typically moves $3 up or down each day.
    Used to place stops at meaningful distances from price.
    """
    tr = pd.concat([
        df['high'] - df['low'],
        (df['high'] - df['close'].shift()).abs(),
        (df['low']  - df['close'].shift()).abs()
    ], axis=1).max(axis=1)
    return tr.ewm(span=period, adjust=False).mean()


# ── Support Level Detection ───────────────────────────────────────────────────

def find_nearest_support(df: pd.DataFrame, current_idx: int,
                          lookback: int = 60, n_swing: int = 5) -> Optional[float]:
    """
    Find the nearest swing low below current price.
    This is where the stop will be anchored — at a price level
    where buyers have historically defended the stock.

    Returns the support price, or None if no clear support found.
    """
    if current_idx < n_swing:
        return None

    start = max(0, current_idx - lookback)
    window = df.iloc[start:current_idx]

    support_levels = []
    for i in range(n_swing, len(window) - n_swing):
        low = window['low'].iloc[i]
        surrounding = window['low'].iloc[i-n_swing:i+n_swing+1]
        if low == surrounding.min():
            support_levels.append(low)

    if not support_levels:
        return None

    current_price = df['close'].iloc[current_idx]
    below_price   = [s for s in support_levels if s < current_price]

    return max(below_price) if below_price else None


def find_nearest_resistance(df: pd.DataFrame, current_idx: int,
                              lookback: int = 60, n_swing: int = 5) -> Optional[float]:
    """
    Find the nearest swing high above current price.
    Used for shorting — places stop above resistance.
    """
    if current_idx < n_swing:
        return None

    start  = max(0, current_idx - lookback)
    window = df.iloc[start:current_idx]

    resistance_levels = []
    for i in range(n_swing, len(window) - n_swing):
        high = window['high'].iloc[i]
        surrounding = window['high'].iloc[i-n_swing:i+n_swing+1]
        if high == surrounding.max():
            resistance_levels.append(high)

    if not resistance_levels:
        return None

    current_price   = df['close'].iloc[current_idx]
    above_price     = [r for r in resistance_levels if r > current_price]

    return min(above_price) if above_price else None


# ── Stop Placement ────────────────────────────────────────────────────────────

def place_stop(df: pd.DataFrame, entry_idx: int, entry_price: float,
               stop_type: str = 'support_atr', atr_mult: float = 1.0,
               atr_period: int = 14) -> Optional[float]:
    """
    Calculate where to place the stop loss for a long trade.

    stop_type options:
      'support_atr'   — nearest support level minus N × ATR (recommended)
      'ma_based'      — below the nearest moving average
      'prev_candle'   — below the previous bar's low minus buffer
      'atr_only'      — entry minus N × ATR (no structural level required)

    Returns the stop price, or None if no valid stop can be placed.

    Example:
      entry_price = $150.00
      nearest_support = $147.00
      ATR = $2.00, atr_mult = 0.5
      stop = $147.00 - (0.5 × $2.00) = $146.00
    """
    atr = calculate_atr(df, atr_period)
    atr_val = atr.iloc[entry_idx]

    if stop_type == 'support_atr':
        support = find_nearest_support(df, entry_idx)
        if support is None:
            return None
        stop = support - (atr_mult * atr_val)

    elif stop_type == 'ma_based':
        sma50 = df['close'].rolling(50).mean().iloc[entry_idx]
        if pd.isna(sma50) or sma50 >= entry_price:
            return None
        stop = sma50 - (atr_mult * atr_val)

    elif stop_type == 'prev_candle':
        if entry_idx < 1:
            return None
        prev_low = df['low'].iloc[entry_idx - 1]
        stop = prev_low - (atr_mult * 0.3 * atr_val)

    elif stop_type == 'atr_only':
        stop = entry_price - (atr_mult * atr_val)

    else:
        return None

    # Validate stop is reasonable
    risk_pct = (entry_price - stop) / entry_price * 100
    if risk_pct > 8.0:   # stop too far — position would be too small
        return None
    if risk_pct < 0.3:   # stop too tight — noise will hit it
        return None
    if stop <= 0:
        return None

    return round(stop, 4)


def place_short_stop(df: pd.DataFrame, entry_idx: int, entry_price: float,
                      atr_mult: float = 1.0, atr_period: int = 14) -> Optional[float]:
    """
    Calculate stop loss for a SHORT trade.
    Stop is placed ABOVE entry, at nearest resistance + ATR buffer.
    """
    atr     = calculate_atr(df, atr_period)
    atr_val = atr.iloc[entry_idx]

    resistance = find_nearest_resistance(df, entry_idx)
    if resistance is None:
        stop = entry_price + (atr_mult * atr_val)
    else:
        stop = resistance + (atr_mult * atr_val * 0.5)

    risk_pct = (stop - entry_price) / entry_price * 100
    if risk_pct > 8.0 or risk_pct < 0.3:
        return None

    return round(stop, 4)


# ── Position Sizing ───────────────────────────────────────────────────────────

def calculate_position_size(account_value: float, entry_price: float,
                              stop_price: float,
                              max_risk_pct: float = 1.0) -> Dict:
    """
    Calculate exactly how many shares to buy so that if stop is hit,
    the loss equals exactly max_risk_pct of the account.

    This is the core of professional risk management.
    No matter how big or small the trade, you ALWAYS risk the same %.

    Example:
      account = $100,000
      max_risk_pct = 1% → max_loss = $1,000
      entry = $150.00, stop = $146.00 → risk per share = $4.00
      shares = $1,000 / $4.00 = 250 shares
      position value = 250 × $150 = $37,500 (37.5% of account)
    """
    if entry_price <= stop_price:
        return {'shares': 0, 'position_value': 0, 'risk_amount': 0,
                'risk_pct': 0, 'stop_distance_pct': 0}

    max_loss       = account_value * (max_risk_pct / 100)
    risk_per_share = entry_price - stop_price
    shares         = max_loss / risk_per_share
    shares         = int(shares)  # whole shares only

    position_value      = shares * entry_price
    actual_risk         = shares * risk_per_share
    stop_distance_pct   = risk_per_share / entry_price * 100

    return {
        'shares':             shares,
        'position_value':     round(position_value, 2),
        'risk_amount':        round(actual_risk, 2),
        'risk_pct':           round(actual_risk / account_value * 100, 3),
        'stop_distance_pct':  round(stop_distance_pct, 2),
    }


# ── Target Calculation ────────────────────────────────────────────────────────

def calculate_targets(entry_price: float, stop_price: float,
                       rr_ratios: list = None) -> Dict:
    """
    Calculate profit targets at multiple risk:reward ratios.

    Default targets:
      T1 = 2:1  — take 50% of position off here
      T2 = 3:1  — take 30% off here
      T3 = 5:1  — trail the remaining 20%

    Example:
      entry = $150.00, stop = $146.00 → risk = $4.00
      T1 (2:1) = $150 + (2 × $4) = $158.00
      T2 (3:1) = $150 + (3 × $4) = $162.00
      T3 (5:1) = $150 + (5 × $4) = $170.00
    """
    if rr_ratios is None:
        rr_ratios = [2.0, 3.0, 5.0]

    risk = entry_price - stop_price
    targets = {}
    for rr in rr_ratios:
        target_price = entry_price + (rr * risk)
        targets[f'T_{rr}x'] = round(target_price, 4)

    targets['risk_per_share'] = round(risk, 4)
    targets['risk_pct']       = round(risk / entry_price * 100, 2)

    return targets


# ── Trade Validity Check ──────────────────────────────────────────────────────

def is_trade_valid(entry_price: float, stop_price: float,
                    atr: float, min_rr: float = 2.0,
                    max_risk_pct: float = 8.0,
                    min_risk_pct: float = 0.3,
                    max_atr_distance: float = 4.0) -> Tuple[bool, str]:
    """
    Final check before taking a trade. Returns (valid, reason).

    Defaults aligned with place_stop (was 3%/2.5 ATR — too strict; rejected
    valid breakouts on indices where support is naturally further away).

    Position sizing already caps account risk at 1%, so a wider stop just
    means a smaller position — that's fine.
    """
    risk_pct = (entry_price - stop_price) / entry_price * 100

    if stop_price >= entry_price:
        return False, "stop above entry"
    if risk_pct > max_risk_pct:
        return False, f"stop too far: {risk_pct:.1f}% > {max_risk_pct}% max"
    if risk_pct < min_risk_pct:
        return False, f"stop too tight: {risk_pct:.1f}% < {min_risk_pct}% min"
    if atr > 0 and (entry_price - stop_price) > max_atr_distance * atr:
        return False, f"stop more than {max_atr_distance} ATR away"

    return True, "ok"
