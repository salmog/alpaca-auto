"""
CORRELATION ENGINE — PAIRS TRADING & GROUP ANALYSIS
=====================================================
Finds tickers that move together and detects when they diverge.

Three things this does:
  1. Find groups of tickers that move together (sectors, factor groups)
  2. Find specific PAIRS that are highly correlated and cointegrated
  3. Generate buy/sell signals when a pair diverges beyond normal range

Plain English:
  XLK and QQQ almost always move together.
  When XLK suddenly lags QQQ by 3 standard deviations,
  history says they will converge again → trade the convergence.
"""

import pandas as pd
import numpy as np
from sqlalchemy import create_engine, text
from typing import List, Tuple, Optional

DATABASE_URL = "postgresql://postgres@127.0.0.1:5432/alpaca_data"


def get_engine():
    return create_engine(DATABASE_URL, echo=False)


def load_returns(symbols: list, timeframe: str = '1day',
                  start: str = '2020-01-01') -> pd.DataFrame:
    """Load daily returns for multiple symbols, aligned by date."""
    frames = {}
    with get_engine().connect() as conn:
        for sym in symbols:
            df = pd.read_sql(text(
                "SELECT timestamp, close FROM bars "
                "WHERE symbol=:sym AND timeframe=:tf AND timestamp>=:start "
                "ORDER BY timestamp"
            ), conn, params={'sym': sym, 'tf': timeframe, 'start': start})
            if not df.empty:
                df['timestamp'] = pd.to_datetime(df['timestamp'], utc=True)
                frames[sym] = df.set_index('timestamp')['close']

    prices  = pd.DataFrame(frames).dropna()
    returns = prices.pct_change().dropna()
    return returns, prices


# ── Correlation Matrix ────────────────────────────────────────────────────────

def build_correlation_matrix(symbols: list, timeframe: str = '1day',
                               period_days: int = 252) -> pd.DataFrame:
    """
    INSIGHT: Which tickers move together? Build the full correlation matrix.

    Returns a matrix where each cell = correlation between two tickers.
    1.0 = perfect together, 0.0 = no relationship, -1.0 = opposite.
    Tickers with correlation > 0.85 = potential pairs trading candidates.

    USE: Run this once to map the entire correlation landscape.
    """
    start = pd.Timestamp.now() - pd.Timedelta(days=period_days)
    returns, _ = load_returns(symbols, timeframe,
                               start=start.strftime('%Y-%m-%d'))
    return returns.corr().round(4)


def find_high_correlation_pairs(symbols: list, min_corr: float = 0.85,
                                  timeframe: str = '1day') -> pd.DataFrame:
    """
    INSIGHT: Find all pairs of tickers with correlation above threshold.
    High correlation alone is not enough for pairs trading,
    but it's the first filter.

    Returns DataFrame with pairs sorted by correlation (highest first).
    """
    corr_matrix = build_correlation_matrix(symbols, timeframe)
    pairs = []

    for i, sym1 in enumerate(corr_matrix.columns):
        for j, sym2 in enumerate(corr_matrix.columns):
            if j <= i:
                continue
            corr = corr_matrix.loc[sym1, sym2]
            if corr >= min_corr:
                pairs.append({'symbol_1': sym1, 'symbol_2': sym2,
                               'correlation': corr})

    df = pd.DataFrame(pairs).sort_values('correlation', ascending=False)
    print(f"Found {len(df)} pairs with correlation >= {min_corr}")
    return df


# ── Cointegration Test ────────────────────────────────────────────────────────

def test_cointegration(prices_a: pd.Series, prices_b: pd.Series) -> dict:
    """
    INSIGHT: Are these two tickers truly linked long-term (cointegrated)?
    High correlation can be temporary. Cointegration means they share
    a long-term equilibrium — they MUST come back together when they diverge.

    This is the real test for pairs trading suitability.

    Returns:
      is_cointegrated: True if they have a long-term relationship
      beta:            how many shares of B per 1 share of A
      half_life:       how many days the spread takes to mean-revert
    """
    try:
        from statsmodels.regression.linear_model import OLS
        from statsmodels.tsa.stattools import adfuller
        import statsmodels.api as sm

        log_a = np.log(prices_a.dropna())
        log_b = np.log(prices_b.dropna())
        aligned = pd.concat([log_a, log_b], axis=1).dropna()
        aligned.columns = ['a', 'b']

        # Estimate hedge ratio
        model = OLS(aligned['a'], sm.add_constant(aligned['b'])).fit()
        beta  = model.params['b']

        # Calculate spread
        spread = aligned['a'] - beta * aligned['b']

        # ADF test on spread — if stationary, they're cointegrated
        adf_result = adfuller(spread)
        p_value    = adf_result[1]
        is_coint   = p_value < 0.05

        # Half-life of mean reversion
        spread_lag  = spread.shift(1).dropna()
        spread_diff = spread.diff().dropna()
        common_idx  = spread_lag.index.intersection(spread_diff.index)
        hl_model    = OLS(spread_diff.loc[common_idx],
                          sm.add_constant(spread_lag.loc[common_idx])).fit()
        half_life   = max(1, int(-np.log(2) / hl_model.params.iloc[-1]))

        return {
            'is_cointegrated': is_coint,
            'p_value':         round(p_value, 4),
            'beta':            round(beta, 4),
            'half_life_days':  half_life,
            'spread_mean':     round(float(spread.mean()), 4),
            'spread_std':      round(float(spread.std()), 4),
        }
    except Exception as e:
        return {'is_cointegrated': False, 'error': str(e)}


# ── Z-Score Signal ────────────────────────────────────────────────────────────

def calculate_spread_zscore(prices_a: pd.Series, prices_b: pd.Series,
                              beta: float, window: int = 60) -> pd.Series:
    """
    INSIGHT: How many standard deviations is the spread from its normal level?
    Z-score = (current_spread - rolling_mean) / rolling_std

    Trading rules:
      z > +2.0 → A is expensive vs B → short A, long B
      z < -2.0 → A is cheap vs B    → long A, short B
      z → 0    → spread converging  → exit both positions
    """
    spread  = np.log(prices_a) - beta * np.log(prices_b)
    z_score = (spread - spread.rolling(window).mean()) / spread.rolling(window).std()
    return z_score


def pairs_long_a_short_b(prices_a: pd.Series, prices_b: pd.Series,
                           beta: float, z_entry: float = 2.0,
                           window: int = 60) -> pd.Series:
    """
    INSIGHT: A is cheap relative to B by > 2 standard deviations — buy A, sell B.
    History says the spread will converge. Bet on that convergence.

    Returns True on bars where the long-A-short-B signal is active.
    SIGNAL TYPE: Statistical arbitrage — mean reversion pairs trade
    """
    z = calculate_spread_zscore(prices_a, prices_b, beta, window)
    return (z < -z_entry).fillna(False)


def pairs_short_a_long_b(prices_a: pd.Series, prices_b: pd.Series,
                          beta: float, z_entry: float = 2.0,
                          window: int = 60) -> pd.Series:
    """
    INSIGHT: A is expensive relative to B by > 2 standard deviations — sell A, buy B.

    SIGNAL TYPE: Statistical arbitrage — mean reversion pairs trade (reverse)
    """
    z = calculate_spread_zscore(prices_a, prices_b, beta, window)
    return (z > z_entry).fillna(False)


# ── Sector Groups ─────────────────────────────────────────────────────────────

# Pre-defined groups based on known relationships
KNOWN_GROUPS = {
    'sp500_products':   ['SPY', 'VOO', 'IVV', 'VTI', 'UPRO', 'SPXL', 'SSO'],
    'nasdaq_tech':      ['QQQ', 'TQQQ', 'XLK', 'VGT', 'SMH', 'SOXL'],
    'small_cap':        ['IWM', 'TNA', 'IJR', 'VB', 'URTY'],
    'tech_sector':      ['XLK', 'VGT', 'IYW', 'TECL', 'QQQ'],
    'financials':       ['XLF', 'FAS', 'VFH', 'IYF'],
    'energy':           ['XLE', 'ERX', 'IYE', 'USO'],
    'gold_metals':      ['GLD', 'IAU', 'GDX', 'GDXJ', 'NUGT'],
    'bonds_long':       ['TLT', 'EDV', 'ZROZ', 'IEF'],
    'ark_funds':        ['ARKK', 'ARKG', 'ARKW', 'ARKF', 'ARKQ'],
    'crypto_adjacent':  ['BITO', 'MSTR', 'MSTX', 'BLOK', 'BITU'],
    'volatility':       ['VXX', 'UVXY', 'SVXY', 'VIXY'],
}


def find_group_anomaly(group_name: str, timeframe: str = '1day',
                        lookback_days: int = 20) -> pd.DataFrame:
    """
    INSIGHT: One ticker in a group is lagging the others — anomaly to trade.
    When everything in a group moves up but one ticker doesn't,
    that laggard usually catches up. Trade the catch-up.

    Example:
      All tech ETFs up 3% this week, but XLK only up 0.5%
      → XLK is the laggard → buy XLK expecting catch-up

    Returns DataFrame showing relative performance of each ticker in the group.
    """
    symbols = KNOWN_GROUPS.get(group_name, [])
    if not symbols:
        print(f"Unknown group: {group_name}. Available: {list(KNOWN_GROUPS.keys())}")
        return pd.DataFrame()

    start = (pd.Timestamp.now() - pd.Timedelta(days=lookback_days + 10)).strftime('%Y-%m-%d')
    _, prices = load_returns(symbols, timeframe, start=start)

    if prices.empty:
        return pd.DataFrame()

    recent = prices.tail(lookback_days)
    perf   = ((recent.iloc[-1] / recent.iloc[0]) - 1) * 100
    perf   = perf.sort_values(ascending=False).rename('return_%')

    group_avg  = perf.mean()
    perf_df    = pd.DataFrame(perf)
    perf_df['vs_group_avg'] = perf_df['return_%'] - group_avg
    perf_df['is_laggard']   = perf_df['vs_group_avg'] < -2.0
    perf_df['is_leader']    = perf_df['vs_group_avg'] > 2.0

    print(f"\nGroup: {group_name} — {lookback_days}d performance")
    print(f"Group average: {group_avg:.1f}%")
    print(perf_df.to_string())

    return perf_df


def scan_all_pairs(timeframe: str = '1day',
                    min_corr: float = 0.85) -> pd.DataFrame:
    """
    Full scan: find all cointegrated pairs across the entire ticker universe.
    Run this overnight — takes time but finds all pairs trading opportunities.

    Results saved to: pairs_candidates.csv
    """
    import itertools

    all_symbols = []
    for group in KNOWN_GROUPS.values():
        all_symbols.extend(group)
    all_symbols = list(set(all_symbols))

    print(f"Testing {len(all_symbols)} symbols for pairs...")
    corr_pairs = find_high_correlation_pairs(all_symbols, min_corr, timeframe)

    results = []
    _, prices = load_returns(all_symbols, timeframe)

    for _, row in corr_pairs.iterrows():
        sym1, sym2 = row['symbol_1'], row['symbol_2']
        if sym1 not in prices.columns or sym2 not in prices.columns:
            continue

        coint = test_cointegration(prices[sym1], prices[sym2])
        if coint.get('is_cointegrated', False):
            results.append({
                'symbol_1':      sym1,
                'symbol_2':      sym2,
                'correlation':   row['correlation'],
                'beta':          coint['beta'],
                'half_life_days':coint['half_life_days'],
                'p_value':       coint['p_value'],
            })

    df = pd.DataFrame(results).sort_values('half_life_days')
    df.to_csv('pairs_candidates.csv', index=False)
    print(f"\nFound {len(df)} cointegrated pairs → saved to pairs_candidates.csv")
    return df
