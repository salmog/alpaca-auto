"""
RELATIVE STRENGTH & LEAD-LAG ANALYSIS
======================================
Answers two key questions:
  1. Is this ticker stronger or weaker than SPY/QQQ right now?
  2. Does this ticker consistently move AFTER SPY by N days? (lead-lag)

Why this matters:
  - If XLK always follows SPY by 1 day → buying XLK after SPY moves is an edge
  - If a stock is outperforming SPY → it will likely lead the next rally
  - If a stock is underperforming badly → it may catch up (mean reversion trade)
"""

import pandas as pd
import numpy as np
from sqlalchemy import create_engine, text

DATABASE_URL = "postgresql://postgres@127.0.0.1:5432/alpaca_data"


def get_engine():
    return create_engine(DATABASE_URL, echo=False)


def load_price(symbol: str, timeframe: str = '1day',
                start: str = '2019-01-01') -> pd.Series:
    """Load close prices for a symbol from the database."""
    with get_engine().connect() as conn:
        df = pd.read_sql(text(
            "SELECT timestamp, close FROM bars "
            "WHERE symbol=:sym AND timeframe=:tf AND timestamp>=:start "
            "ORDER BY timestamp"
        ), conn, params={'sym': symbol, 'tf': timeframe, 'start': start})
    df['timestamp'] = pd.to_datetime(df['timestamp'], utc=True)
    return df.set_index('timestamp')['close']


# ── Relative Strength Ratio ───────────────────────────────────────────────────

def rs_ratio(ticker_close: pd.Series, benchmark_close: pd.Series,
              period: int = 20) -> pd.Series:
    """
    INSIGHT: Is this ticker getting stronger or weaker compared to SPY?
    RS Ratio = (ticker / ticker_start) / (SPY / SPY_start)
    Above 1.0 = outperforming SPY. Below 1.0 = underperforming.
    Rising RS = leadership. Falling RS = weakness.

    USE: Find tickers showing relative strength before price breakouts.
    """
    ticker_norm = ticker_close / ticker_close.rolling(period).mean()
    bench_norm  = benchmark_close / benchmark_close.rolling(period).mean()
    return (ticker_norm / bench_norm).fillna(1.0)


def rs_outperforming(ticker_close: pd.Series, benchmark_close: pd.Series,
                      period: int = 20) -> pd.Series:
    """
    INSIGHT: Ticker is OUTPERFORMING the benchmark over N bars — strong relative momentum.
    Signal: True when ticker return over N days > benchmark return over N days.

    TRADING USE: Only buy tickers that are already outperforming SPY.
    Winners keep winning. Relative strength momentum is a proven factor.
    """
    ticker_ret = ticker_close.pct_change(period)
    bench_ret  = benchmark_close.pct_change(period)
    return (ticker_ret > bench_ret).fillna(False)


def rs_divergence_bull(ticker_close: pd.Series, benchmark_close: pd.Series,
                        period: int = 10) -> pd.Series:
    """
    INSIGHT: SPY is going DOWN but this ticker is HOLDING or RISING — unusual strength.
    When the market falls but your ticker doesn't, it signals hidden buying pressure.
    These tickers tend to be the first to rally when the market recovers.

    TRADING USE: Buy the strongest relative performer during market weakness.
    """
    spy_falling = benchmark_close.pct_change(period) < -0.02
    ticker_flat = ticker_close.pct_change(period) > -0.01
    return (spy_falling & ticker_flat).fillna(False)


def rs_divergence_bear(ticker_close: pd.Series, benchmark_close: pd.Series,
                        period: int = 10) -> pd.Series:
    """
    INSIGHT: SPY is going UP but this ticker is FALLING — dangerous weakness.
    When the market rises but your ticker doesn't, it signals hidden selling pressure.
    These tickers tend to fall hard when the market eventually corrects.

    TRADING USE: Avoid or short tickers showing relative weakness in a rising market.
    """
    spy_rising     = benchmark_close.pct_change(period) > 0.02
    ticker_falling = ticker_close.pct_change(period) < -0.01
    return (spy_rising & ticker_falling).fillna(False)


# ── Lead-Lag Analysis ─────────────────────────────────────────────────────────

def detect_lead_lag(ticker_close: pd.Series, benchmark_close: pd.Series,
                     max_lag: int = 5) -> dict:
    """
    INSIGHT: Does this ticker consistently move N days AFTER SPY?
    Tests correlations at different lags to find if a systematic delay exists.

    Returns:
      best_lag:    the lag (in bars) where correlation is highest
      lag_corr:    the correlation at that lag
      zero_corr:   the same-day correlation (baseline)
      has_lag:     True if lagged correlation is significantly higher

    EXAMPLE RESULT:
      {'best_lag': 1, 'lag_corr': 0.91, 'zero_corr': 0.82, 'has_lag': True}
      Means: XLK correlates 0.91 with SPY-yesterday vs 0.82 with SPY-today
      → XLK systematically lags SPY by 1 day → tradeable edge

    HOW TO TRADE: When SPY moves up strongly, buy this ticker next morning.
    """
    ticker_ret = ticker_close.pct_change().dropna()
    bench_ret  = benchmark_close.pct_change().dropna()

    aligned = pd.concat([ticker_ret, bench_ret], axis=1).dropna()
    aligned.columns = ['ticker', 'bench']

    correlations = {}
    for lag in range(0, max_lag + 1):
        if lag == 0:
            corr = aligned['ticker'].corr(aligned['bench'])
        else:
            corr = aligned['ticker'].corr(aligned['bench'].shift(lag))
        correlations[lag] = round(corr, 4)

    best_lag  = max(correlations, key=correlations.get)
    zero_corr = correlations[0]
    lag_corr  = correlations[best_lag]
    has_lag   = (best_lag > 0) and (lag_corr - zero_corr > 0.05)

    return {
        'best_lag':       best_lag,
        'lag_corr':       lag_corr,
        'zero_corr':      zero_corr,
        'has_lag':        has_lag,
        'all_lags':       correlations,
        'edge':           round(lag_corr - zero_corr, 4),
    }


def spy_moved_buy_lagged(spy_close: pd.Series, spy_threshold_pct: float = 1.0,
                          lag_bars: int = 1) -> pd.Series:
    """
    INSIGHT: SPY moved up strongly N days ago — buy the lagging ticker today.
    This is the actionable trading signal from the lead-lag discovery.

    Example usage:
      signal = spy_moved_buy_lagged(spy_close, threshold=1.0, lag=1)
      → True on days when SPY moved up 1%+ yesterday
      → Apply to XLK (if XLK lags SPY by 1 day)
      → Buy XLK when this fires

    PARAM spy_threshold_pct: SPY must have moved at least this much
    PARAM lag_bars: how many bars ago SPY moved (usually 1)
    """
    spy_ret = spy_close.pct_change()
    spy_moved_up = spy_ret >= (spy_threshold_pct / 100)
    return spy_moved_up.shift(lag_bars).fillna(False)


# ── Full Analysis Report ──────────────────────────────────────────────────────

def analyze_ticker(symbol: str, benchmark: str = 'SPY',
                    timeframe: str = '1day') -> dict:
    """
    Complete relative strength analysis for a ticker vs benchmark.
    Returns a summary dict with all key metrics.

    USE THIS to profile any ticker before backtesting it.
    """
    ticker_close = load_price(symbol, timeframe)
    bench_close  = load_price(benchmark, timeframe)

    aligned = pd.concat([ticker_close, bench_close], axis=1).dropna()
    aligned.columns = ['ticker', 'bench']

    ticker_ret = aligned['ticker'].pct_change()
    bench_ret  = aligned['bench'].pct_change()

    total_ticker = (aligned['ticker'].iloc[-1] / aligned['ticker'].iloc[0] - 1) * 100
    total_bench  = (aligned['bench'].iloc[-1] / aligned['bench'].iloc[0] - 1) * 100

    lead_lag = detect_lead_lag(aligned['ticker'], aligned['bench'])

    rs = rs_ratio(aligned['ticker'], aligned['bench'])
    rs_trend = 'outperforming' if rs.iloc[-1] > rs.iloc[-20] else 'underperforming'

    beta = ticker_ret.cov(bench_ret) / bench_ret.var()

    print(f"""
{'='*55}
  RELATIVE STRENGTH ANALYSIS: {symbol} vs {benchmark}
{'='*55}
  Total return ({symbol}): {total_ticker:+.1f}%
  Total return ({benchmark}): {total_bench:+.1f}%
  Alpha:                {total_ticker - total_bench:+.1f}%
  Beta:                 {beta:.2f}

  RS Trend (20d):       {rs_trend}
  Current RS Ratio:     {rs.iloc[-1]:.3f}

  Lead-Lag vs {benchmark}:
    Same-day corr:      {lead_lag['zero_corr']:.3f}
    Best lag:           {lead_lag['best_lag']} bar(s)
    Lag correlation:    {lead_lag['lag_corr']:.3f}
    Has tradeable lag:  {lead_lag['has_lag']}
    Edge:               {lead_lag['edge']:+.3f}
{'='*55}
""")

    return {
        'symbol':         symbol,
        'benchmark':      benchmark,
        'total_return':   total_ticker,
        'bench_return':   total_bench,
        'alpha':          total_ticker - total_bench,
        'beta':           round(beta, 3),
        'rs_trend':       rs_trend,
        'lead_lag':       lead_lag,
    }


def scan_all_lag_relationships(symbols: list, benchmark: str = 'SPY',
                                 timeframe: str = '1day',
                                 min_edge: float = 0.05) -> pd.DataFrame:
    """
    Scan all tickers to find which ones have a consistent lag behind SPY.
    Returns a DataFrame sorted by lag edge (highest edge = most exploitable delay).

    RUN THIS ONCE to discover all tradeable lag relationships in the ticker universe.
    """
    results = []
    bench_close = load_price(benchmark, timeframe)

    for i, sym in enumerate(symbols, 1):
        try:
            ticker_close = load_price(sym, timeframe)
            lag_info     = detect_lead_lag(ticker_close, bench_close)
            if lag_info['has_lag'] and lag_info['edge'] >= min_edge:
                results.append({
                    'symbol':   sym,
                    'best_lag': lag_info['best_lag'],
                    'edge':     lag_info['edge'],
                    'lag_corr': lag_info['lag_corr'],
                    'zero_corr':lag_info['zero_corr'],
                })
            if i % 100 == 0:
                print(f"  Scanned {i}/{len(symbols)}...")
        except Exception:
            pass

    df = pd.DataFrame(results).sort_values('edge', ascending=False)
    print(f"\nFound {len(df)} tickers with tradeable lag vs {benchmark}")
    print(df.head(20).to_string())
    return df
