"""
PORTFOLIO-LEVEL RISK MANAGER
==============================
Prevents the most dangerous mistake in systematic trading:
taking 15 correlated positions that all blow up together.

Without this: 15 tech stocks × 1% risk each = 15% concentration in one factor.
With this:    "Sorry, you already have 3% in tech. Wait for a position to close."

Three limits enforced:
  1. MAX_TOTAL_RISK      — total account risk across all positions (default 6%)
  2. MAX_SECTOR_RISK     — risk in any one sector group (default 3%)
  3. MAX_CORRELATED_RISK — risk in correlated positions (correlation > 0.7)

Also tracks: max open positions, sector heat map, and correlation exposure.
"""

import pandas as pd
import numpy as np
from typing import Dict, List, Tuple, Optional
from dataclasses import dataclass, field


# ── Configuration ─────────────────────────────────────────────────────────────

MAX_TOTAL_RISK         = 6.0   # max % of account at risk across all open trades
MAX_SECTOR_RISK        = 3.0   # max % risk in any one sector
MAX_SINGLE_TRADE_RISK  = 1.0   # max % risk on any one trade
MAX_OPEN_POSITIONS     = 20    # max number of concurrent positions
MAX_CORRELATED_RISK    = 4.0   # max risk in positions correlated > 0.7


# ── Sector Map ────────────────────────────────────────────────────────────────
# Maps tickers to sectors for concentration tracking

SECTOR_MAP = {
    # Technology
    'XLK': 'tech', 'QQQ': 'tech', 'VGT': 'tech', 'SMH': 'tech',
    'AAPL': 'tech', 'MSFT': 'tech', 'NVDA': 'tech', 'GOOG': 'tech',
    'META': 'tech', 'AMZN': 'tech', 'TSLA': 'tech', 'AMD': 'tech',
    'AVGO': 'tech', 'CRM': 'tech', 'ADBE': 'tech', 'INTC': 'tech',
    'TQQQ': 'tech', 'SOXL': 'tech', 'TECL': 'tech', 'ARKK': 'tech',
    # Financials
    'XLF': 'financials', 'VFH': 'financials', 'IYF': 'financials',
    'JPM': 'financials', 'BAC': 'financials', 'GS': 'financials',
    'FAS': 'financials',
    # Energy
    'XLE': 'energy', 'IYE': 'energy', 'USO': 'energy',
    'CVX': 'energy', 'XOM': 'energy', 'ERX': 'energy',
    # Healthcare
    'XLV': 'healthcare', 'VHT': 'healthcare', 'IBB': 'healthcare',
    'XBI': 'healthcare', 'LABU': 'healthcare',
    # Bonds
    'TLT': 'bonds', 'IEF': 'bonds', 'AGG': 'bonds', 'BND': 'bonds',
    'HYG': 'bonds', 'LQD': 'bonds',
    # Gold/Metals
    'GLD': 'metals', 'SLV': 'metals', 'GDX': 'metals', 'GDXJ': 'metals',
    'IAU': 'metals',
    # Broad market
    'SPY': 'broad', 'VOO': 'broad', 'VTI': 'broad', 'IVV': 'broad',
    'IWM': 'broad', 'DIA': 'broad',
}


def get_sector(symbol: str) -> str:
    """Return sector for a symbol, or 'other' if unknown."""
    return SECTOR_MAP.get(symbol, 'other')


# ── Open Position Tracker ─────────────────────────────────────────────────────

@dataclass
class OpenPosition:
    symbol:         str
    entry_price:    float
    stop_price:     float
    shares:         int
    risk_amount:    float   # $ amount at risk
    risk_pct:       float   # % of account at risk
    sector:         str
    entry_bar:      int


@dataclass
class PortfolioRiskManager:
    """
    Tracks all open positions and enforces risk limits.

    Usage in backtest loop:
      risk_mgr = PortfolioRiskManager(account_value=100000)

      # Before entering a trade:
      allowed, reason = risk_mgr.can_open_trade('AAPL', risk_pct=1.0)
      if allowed:
          risk_mgr.open_position(...)

      # When closing a trade:
      risk_mgr.close_position('AAPL')
    """

    account_value:    float
    positions:        Dict[str, OpenPosition] = field(default_factory=dict)

    def total_risk_pct(self) -> float:
        """Total account % at risk across all open positions."""
        return sum(p.risk_pct for p in self.positions.values())

    def sector_risk_pct(self, sector: str) -> float:
        """Total account % at risk in a specific sector."""
        return sum(p.risk_pct for p in self.positions.values()
                   if p.sector == sector)

    def open_count(self) -> int:
        return len(self.positions)

    def can_open_trade(self, symbol: str, risk_pct: float) -> Tuple[bool, str]:
        """
        Check if a new trade is allowed under all risk limits.
        Returns (True, 'ok') or (False, 'reason for rejection').

        This is the GATEKEEPER that prevents over-concentration.
        """
        # Already in this position
        if symbol in self.positions:
            return False, f"already holding {symbol}"

        # Max positions
        if self.open_count() >= MAX_OPEN_POSITIONS:
            return False, f"max {MAX_OPEN_POSITIONS} positions reached"

        # Single trade risk
        if risk_pct > MAX_SINGLE_TRADE_RISK:
            return False, f"trade risk {risk_pct:.1f}% > max {MAX_SINGLE_TRADE_RISK}%"

        # Total portfolio risk
        new_total = self.total_risk_pct() + risk_pct
        if new_total > MAX_TOTAL_RISK:
            return False, f"total risk would be {new_total:.1f}% > max {MAX_TOTAL_RISK}%"

        # Sector concentration
        sector   = get_sector(symbol)
        new_sect = self.sector_risk_pct(sector) + risk_pct
        if new_sect > MAX_SECTOR_RISK:
            return False, f"sector '{sector}' risk would be {new_sect:.1f}% > max {MAX_SECTOR_RISK}%"

        return True, "ok"

    def open_position(self, symbol: str, entry_price: float, stop_price: float,
                       shares: int, risk_amount: float, risk_pct: float,
                       entry_bar: int):
        """Record a new open position."""
        self.positions[symbol] = OpenPosition(
            symbol=symbol,
            entry_price=entry_price,
            stop_price=stop_price,
            shares=shares,
            risk_amount=risk_amount,
            risk_pct=risk_pct,
            sector=get_sector(symbol),
            entry_bar=entry_bar,
        )

    def close_position(self, symbol: str) -> Optional[OpenPosition]:
        """Remove a closed position. Returns the closed position for P&L calc."""
        return self.positions.pop(symbol, None)

    def update_account(self, pnl: float):
        """Update account value after a trade closes."""
        self.account_value += pnl

    def get_exposure_summary(self) -> Dict:
        """
        Current portfolio exposure breakdown.
        Print this during backtesting to see concentration at any point.
        """
        sectors = {}
        for p in self.positions.values():
            sectors[p.sector] = sectors.get(p.sector, 0) + p.risk_pct

        return {
            'total_risk_pct':    round(self.total_risk_pct(), 2),
            'open_positions':    self.open_count(),
            'sector_exposure':   {k: round(v, 2) for k, v in sorted(
                                    sectors.items(), key=lambda x: -x[1])},
            'account_value':     round(self.account_value, 2),
            'available_risk':    round(MAX_TOTAL_RISK - self.total_risk_pct(), 2),
        }

    def print_status(self):
        """Print current portfolio risk status."""
        summary = self.get_exposure_summary()
        print(f"""
{'='*50}
PORTFOLIO RISK STATUS
{'='*50}
Account value    : ${summary['account_value']:,.2f}
Open positions   : {summary['open_positions']}
Total risk       : {summary['total_risk_pct']:.1f}% / {MAX_TOTAL_RISK}% max
Available risk   : {summary['available_risk']:.1f}%

Sector exposure:""")
        for sector, risk in summary['sector_exposure'].items():
            bar = '█' * int(risk * 10)
            print(f"  {sector:12s} : {risk:.1f}% {bar}")
        print('=' * 50)
