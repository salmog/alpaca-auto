"""
VOLUME SIGNALS
==============
Volume is the fuel behind price moves.
A price move WITH volume = conviction. A price move WITHOUT volume = weak.

Key rules:
  - Breakouts need high volume to be real
  - Retests to support should have LOW volume (no selling pressure)
  - Divergence between price and volume = warning sign
"""

import pandas as pd
import numpy as np


def volume_spike(df: pd.DataFrame, period: int = 20,
                  multiplier: float = 2.0) -> pd.Series:
    """
    INSIGHT: Volume is N times above its average — unusual activity, big players involved.
    When volume spikes 2x or more above normal, institutions are buying or selling.
    Following the direction of a volume spike is a reliable edge.
    The higher the spike, the more significant the move.

    TIMEFRAMES: Daily, Weekly
    SIGNAL TYPE: Institutional activity detector
    PARAM multiplier: 1.5=notable, 2.0=significant, 3.0=extreme
    BEST WITH: Price breakout or support bounce for direction confirmation
    """
    avg_vol = df['volume'].rolling(period).mean()
    return (df['volume'] >= avg_vol * multiplier).fillna(False)


def volume_dry(df: pd.DataFrame, period: int = 20,
                multiplier: float = 0.5) -> pd.Series:
    """
    INSIGHT: Volume is well BELOW average — low conviction move, few sellers present.
    This is critical for retest signals. When price comes back to support
    on low volume, it means nobody wants to sell — support is likely to hold.
    Low volume pullbacks in uptrends are the BEST buying opportunities.

    TIMEFRAMES: Daily, Weekly
    SIGNAL TYPE: Low conviction move filter — excellent for retest confirmation
    PARAM multiplier: 0.5 = volume is half of average
    BEST WITH: Support retest signal (low volume retest = high probability hold)
    """
    avg_vol = df['volume'].rolling(period).mean()
    return (df['volume'] <= avg_vol * multiplier).fillna(False)


def volume_breakout_confirm(df: pd.DataFrame, price_pct: float = 1.0,
                              vol_mult: float = 1.5) -> pd.Series:
    """
    INSIGHT: Price breaks out AND volume confirms — institutional buyers are in.
    A breakout without volume is suspect and often fails.
    A breakout WITH volume means real buying pressure is behind the move.

    TIMEFRAMES: Daily, Weekly
    SIGNAL TYPE: Confirmed breakout (the best kind)
    PARAM price_pct: minimum % price gain on the breakout bar
    PARAM vol_mult: minimum volume vs average on the breakout bar
    """
    avg_vol     = df['volume'].rolling(20).mean()
    price_move  = (df['close'] / df['close'].shift(1) - 1) * 100 >= price_pct
    vol_confirm = df['volume'] >= avg_vol * vol_mult
    return (price_move & vol_confirm).fillna(False)


def obv_trending_up(df: pd.DataFrame, period: int = 20) -> pd.Series:
    """
    INSIGHT: On Balance Volume is trending UP — money is quietly flowing INTO the stock.
    OBV adds volume on up days and subtracts on down days.
    Rising OBV means more shares are being bought than sold — accumulation.
    Smart money often accumulates before price rises — OBV leads price.

    TIMEFRAMES: Daily, Weekly
    SIGNAL TYPE: Smart money accumulation detector
    NOTE: OBV trending up BEFORE price rises = predictive signal
    """
    direction = df['close'].diff().apply(lambda x: 1 if x > 0 else (-1 if x < 0 else 0))
    obv       = (direction * df['volume']).cumsum()
    obv_ma    = obv.rolling(period).mean()
    return (obv > obv_ma).fillna(False)


def obv_bullish_divergence(df: pd.DataFrame, lookback: int = 20) -> pd.Series:
    """
    INSIGHT: Price makes new low but OBV does NOT — institutions are BUYING the dip.
    This is the most powerful volume signal.
    Price looks like it's in trouble (new lows) but smart money is secretly buying.
    This divergence often precedes explosive recoveries.

    TIMEFRAMES: Daily, Weekly
    SIGNAL TYPE: High-conviction reversal — smart money divergence
    """
    direction  = df['close'].diff().apply(lambda x: 1 if x > 0 else (-1 if x < 0 else 0))
    obv        = (direction * df['volume']).cumsum()
    price_ll   = df['close'] < df['close'].rolling(lookback).min().shift(1)
    obv_hl     = obv > obv.rolling(lookback).min().shift(1)
    return (price_ll & obv_hl).fillna(False)


def obv_bearish_divergence(df: pd.DataFrame, lookback: int = 20) -> pd.Series:
    """
    INSIGHT: Price makes new high but OBV does NOT — institutions are SELLING into strength.
    Price looks strong (new highs) but smart money is secretly distributing.
    This divergence often precedes significant price drops.

    TIMEFRAMES: Daily, Weekly
    SIGNAL TYPE: Distribution warning — smart money selling into rally (BEAR)
    """
    direction  = df['close'].diff().apply(lambda x: 1 if x > 0 else (-1 if x < 0 else 0))
    obv        = (direction * df['volume']).cumsum()
    price_hh   = df['close'] > df['close'].rolling(lookback).max().shift(1)
    obv_lh     = obv < obv.rolling(lookback).max().shift(1)
    return (price_hh & obv_lh).fillna(False)


def accumulation_pattern(df: pd.DataFrame, period: int = 10) -> pd.Series:
    """
    INSIGHT: Price is stable or rising AND volume is increasing — steady accumulation.
    Someone is consistently buying. Price may not have moved yet but supply
    is being absorbed. Classic institutional accumulation pattern.

    TIMEFRAMES: Daily, Weekly
    SIGNAL TYPE: Early accumulation detector
    NOTE: Best used on tickers with large institutional following
    """
    price_stable  = df['close'].pct_change(period) >= -0.02
    vol_increasing = df['volume'].rolling(5).mean() > df['volume'].rolling(period).mean()
    return (price_stable & vol_increasing).fillna(False)


def distribution_pattern(df: pd.DataFrame, period: int = 10) -> pd.Series:
    """
    INSIGHT: Price is stable or falling AND volume is decreasing — distribution.
    Smart money is selling but doing it slowly to not crash the price.
    Price looks fine on the surface but the stock is being offloaded.

    TIMEFRAMES: Daily, Weekly
    SIGNAL TYPE: Early distribution warning (BEAR)
    """
    price_stable    = df['close'].pct_change(period) <= 0.02
    vol_decreasing  = df['volume'].rolling(5).mean() < df['volume'].rolling(period).mean()
    price_not_rising = df['close'] <= df['close'].rolling(5).mean()
    return (price_stable & vol_decreasing & price_not_rising).fillna(False)


def volume_price_confirmation(df: pd.DataFrame) -> pd.Series:
    """
    INSIGHT: Price goes UP on high volume AND down on low volume — healthy uptrend.
    This is what a healthy trend looks like:
    - Up days have above-average volume (conviction)
    - Down days have below-average volume (weak sellers)
    When this pattern is consistent, the trend is strong and likely to continue.

    TIMEFRAMES: Daily
    SIGNAL TYPE: Trend health confirmation
    """
    avg_vol      = df['volume'].rolling(20).mean()
    up_day       = df['close'] > df['close'].shift(1)
    high_vol_up  = up_day & (df['volume'] > avg_vol)
    low_vol_down = (~up_day) & (df['volume'] < avg_vol)
    score        = (high_vol_up.rolling(10).sum() + low_vol_down.rolling(10).sum()) / 10
    return (score >= 0.6).fillna(False)


def climax_volume(df: pd.DataFrame, period: int = 50,
                   multiplier: float = 3.0) -> pd.Series:
    """
    INSIGHT: Extreme volume spike — potential climax move, exhaustion likely.
    When volume is 3x or more above normal, it often marks an exhaustion point.
    Panic selling or euphoric buying both tend to mark turning points.
    After a climax volume day, expect reversal or at least consolidation.

    TIMEFRAMES: Daily
    SIGNAL TYPE: Exhaustion / potential reversal warning
    NOTE: After huge down volume = potential bottom. After huge up volume = potential top.
    """
    avg_vol = df['volume'].rolling(period).mean()
    return (df['volume'] >= avg_vol * multiplier).fillna(False)
