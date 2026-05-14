"""
SLIPPAGE & FEES MODEL
======================
A strategy that looks great on paper can die in live trading due to:
  1. Slippage — you don't get the exact price you wanted
  2. Commissions — broker fees on every trade
  3. Spread — the gap between bid and ask prices

This module applies realistic costs to every trade in the backtest.
Without this, results are fantasy. With this, results are tradeable.

Default model:
  Entry slippage:  0.05 × ATR added to buy price (you buy slightly higher)
  Exit slippage:   0.05 × ATR subtracted from sell price (you sell slightly lower)
  Commission:      $0.005 per share (typical for Alpaca/IBKR)
  Spread impact:   0.02% of trade value (liquid stocks like SPY, AAPL)
"""

import pandas as pd
import numpy as np
from dataclasses import dataclass


@dataclass
class SlippageModel:
    """
    Configure realistic execution costs.

    Presets:
      LIQUID   — SPY, QQQ, AAPL etc. (tight spreads)
      NORMAL   — most large/mid cap stocks
      ILLIQUID — small caps, low volume ETFs (wide spreads)
    """
    atr_slippage_pct:  float = 0.05    # % of ATR added/subtracted
    commission_per_share: float = 0.005 # $ per share
    spread_pct:        float = 0.02     # % of price for bid/ask spread
    min_commission:    float = 1.00     # minimum $ commission per trade


# ── Presets ───────────────────────────────────────────────────────────────────

LIQUID_MODEL = SlippageModel(
    atr_slippage_pct=0.03,
    commission_per_share=0.005,
    spread_pct=0.01,
)

NORMAL_MODEL = SlippageModel(
    atr_slippage_pct=0.05,
    commission_per_share=0.005,
    spread_pct=0.02,
)

ILLIQUID_MODEL = SlippageModel(
    atr_slippage_pct=0.10,
    commission_per_share=0.005,
    spread_pct=0.05,
)

# High-volume ETFs and mega-caps use LIQUID
# Most stocks use NORMAL
# Low-volume stocks use ILLIQUID

LIQUID_TICKERS = {
    'SPY', 'QQQ', 'IWM', 'DIA', 'VOO', 'VTI', 'IVV',
    'AAPL', 'MSFT', 'AMZN', 'GOOG', 'META', 'NVDA', 'TSLA',
    'TLT', 'GLD', 'XLK', 'XLF', 'XLE', 'XLV',
    'TQQQ', 'SQQQ', 'UPRO', 'SPXL',
}


def get_model_for_ticker(symbol: str) -> SlippageModel:
    """Return the appropriate slippage model for a ticker."""
    if symbol in LIQUID_TICKERS:
        return LIQUID_MODEL
    return NORMAL_MODEL


# ── Apply Slippage ────────────────────────────────────────────────────────────

def apply_entry_slippage(price: float, atr: float,
                           model: SlippageModel = None) -> float:
    """
    Adjust entry price upward to simulate real execution.
    You almost always buy slightly above the signal price.

    Example:
      Signal price: $150.00
      ATR: $3.00
      Slippage: $150.00 + (0.05 × $3.00) = $150.15
    """
    if model is None:
        model = NORMAL_MODEL
    slippage = atr * model.atr_slippage_pct
    spread   = price * (model.spread_pct / 100)
    return round(price + slippage + spread / 2, 4)


def apply_exit_slippage(price: float, atr: float,
                          model: SlippageModel = None) -> float:
    """
    Adjust exit price downward to simulate real execution.
    You almost always sell slightly below the signal price.
    """
    if model is None:
        model = NORMAL_MODEL
    slippage = atr * model.atr_slippage_pct
    spread   = price * (model.spread_pct / 100)
    return round(price - slippage - spread / 2, 4)


def apply_stop_slippage(stop_price: float, atr: float,
                          model: SlippageModel = None) -> float:
    """
    When your stop is hit, you usually get filled BELOW the stop price.
    Fast-moving markets can gap through your stop level.

    This is why stops at support minus 1 ATR are better than tight stops —
    tight stops get hit by slippage more often.
    """
    if model is None:
        model = NORMAL_MODEL
    gap = atr * model.atr_slippage_pct * 2
    return round(stop_price - gap, 4)


def calculate_commission(shares: int, price: float,
                          model: SlippageModel = None) -> float:
    """
    Calculate total commission for a trade (entry OR exit).
    Minimum commission applies (e.g. $1.00 even for 1 share).
    """
    if model is None:
        model = NORMAL_MODEL
    commission = max(shares * model.commission_per_share, model.min_commission)
    return round(commission, 2)


def calculate_total_trade_cost(entry_price: float, exit_price: float,
                                 shares: int, atr: float,
                                 model: SlippageModel = None) -> dict:
    """
    Calculate the full cost impact of a round-trip trade.
    Shows exactly how much slippage and fees eat into your profit.

    Example output:
      {'entry_actual': 150.15, 'exit_actual': 159.85,
       'entry_commission': 1.25, 'exit_commission': 1.25,
       'total_cost': 3.50, 'cost_pct': 0.23%}
    """
    if model is None:
        model = NORMAL_MODEL

    entry_actual  = apply_entry_slippage(entry_price, atr, model)
    exit_actual   = apply_exit_slippage(exit_price, atr, model)
    entry_comm    = calculate_commission(shares, entry_price, model)
    exit_comm     = calculate_commission(shares, exit_price, model)

    ideal_pnl    = (exit_price - entry_price) * shares
    actual_pnl   = (exit_actual - entry_actual) * shares - entry_comm - exit_comm
    total_cost   = ideal_pnl - actual_pnl
    position_val = entry_price * shares
    cost_pct     = total_cost / position_val * 100 if position_val > 0 else 0

    return {
        'entry_ideal':     entry_price,
        'entry_actual':    entry_actual,
        'exit_ideal':      exit_price,
        'exit_actual':     exit_actual,
        'entry_commission':entry_comm,
        'exit_commission': exit_comm,
        'ideal_pnl':       round(ideal_pnl, 2),
        'actual_pnl':      round(actual_pnl, 2),
        'total_cost':      round(total_cost, 2),
        'cost_pct':        round(cost_pct, 3),
    }
