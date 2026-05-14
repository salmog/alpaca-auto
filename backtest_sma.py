#!/usr/bin/env python3
"""
Backtest — SMA Crossover
=========================
Usage:
  python backtest_sma.py                          # defaults
  python backtest_sma.py AAPL                     # single symbol
  python backtest_sma.py AAPL 2021-01-01          # symbol + start date
  python backtest_sma.py AAPL 2021-01-01 2024-01-01  # symbol + start + end

Benchmarks for every run:
  1. Strategy returns
  2. Buy & Hold the tested ticker for the same period
  3. Buy & Hold SPY for the same period
"""

import sys
import numpy as np
import pandas as pd
from datetime import datetime, timedelta, timezone
from sqlalchemy import create_engine, text

DATABASE_URL = "postgresql://postgres@127.0.0.1:5432/alpaca_data"

# ── Defaults (edit here or pass as CLI args) ──────────────────────────────────
DEFAULT_SYMBOL    = "AAPL"
DEFAULT_TIMEFRAME = "1day"
DEFAULT_YEARS     = 5          # years back from today if no start date given
SMA_FAST          = 20
SMA_SLOW          = 50

# ── CLI args ──────────────────────────────────────────────────────────────────
symbol    = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_SYMBOL
today     = datetime.now(timezone.utc).date()

if len(sys.argv) > 2:
    start_date = pd.Timestamp(sys.argv[2], tz="UTC")
else:
    start_date = pd.Timestamp(today - timedelta(days=DEFAULT_YEARS * 365), tz="UTC")

if len(sys.argv) > 3:
    end_date = pd.Timestamp(sys.argv[3], tz="UTC")
else:
    end_date = pd.Timestamp(today, tz="UTC")


# ── Database ──────────────────────────────────────────────────────────────────
def load(sym: str, timeframe: str = DEFAULT_TIMEFRAME) -> pd.DataFrame:
    engine = create_engine(DATABASE_URL)
    with engine.connect() as conn:
        df = pd.read_sql(text(
            "SELECT timestamp, open, high, low, close, volume "
            "FROM bars WHERE symbol = :sym AND timeframe = :tf "
            "AND timestamp >= :start AND timestamp <= :end "
            "ORDER BY timestamp"
        ), conn, params={
            "sym": sym, "tf": timeframe,
            "start": start_date, "end": end_date,
        })
    if df.empty:
        return df
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    return df.set_index("timestamp")


# ── Metrics ───────────────────────────────────────────────────────────────────
def metrics(returns: pd.Series, label: str, trades: int = 0):
    total    = (1 + returns).prod() - 1
    n_years  = len(returns) / 252
    annual   = (1 + total) ** (1 / n_years) - 1 if n_years > 0 else 0
    vol      = returns.std() * np.sqrt(252)
    sharpe   = annual / vol if vol > 0 else 0
    cum      = (1 + returns).cumprod()
    drawdown = (cum / cum.cummax() - 1).min()

    print(f"\n  [{label}]")
    print(f"    Total return  : {total*100:>+8.1f}%")
    print(f"    Annual return : {annual*100:>+8.1f}%")
    print(f"    Volatility    : {vol*100:>8.1f}%")
    print(f"    Sharpe ratio  : {sharpe:>8.2f}")
    print(f"    Max drawdown  : {drawdown*100:>8.1f}%")
    if trades:
        print(f"    Trades        : {trades:>8}")


# ── Backtest ──────────────────────────────────────────────────────────────────
def run(sym: str):
    print(f"\n{'='*62}")
    print(f"  SMA {SMA_FAST}/{SMA_SLOW} Crossover  |  {sym}  |  {DEFAULT_TIMEFRAME}")
    print(f"  Period: {start_date.date()}  →  {end_date.date()}")
    print(f"{'='*62}")

    # ── Load ticker ───────────────────────────────────────────────────────────
    df = load(sym)
    if df.empty:
        print(f"\n  ERROR: no {DEFAULT_TIMEFRAME} data for {sym} in DB")
        print(f"  Check: SELECT COUNT(*) FROM bars WHERE symbol='{sym}' AND timeframe='{DEFAULT_TIMEFRAME}';")
        return

    print(f"\n  Bars : {len(df):,}  ({df.index[0].date()} → {df.index[-1].date()})")
    print(f"  Price: ${df['close'].iloc[0]:.2f}  →  ${df['close'].iloc[-1]:.2f}")

    # ── Load SPY benchmark ────────────────────────────────────────────────────
    spy = load("SPY") if sym != "SPY" else None

    # ── Strategy signals ──────────────────────────────────────────────────────
    df["sma_fast"] = df["close"].rolling(SMA_FAST).mean()
    df["sma_slow"] = df["close"].rolling(SMA_SLOW).mean()
    df = df.dropna()

    df["signal"]   = (df["sma_fast"] > df["sma_slow"]).astype(int)
    df["position"] = df["signal"].shift(1).fillna(0)
    df["ret"]      = df["close"].pct_change().fillna(0)
    df["strat_ret"]= df["ret"] * df["position"]

    trades = int((df["position"].diff().abs() > 0).sum())

    # ── Results ───────────────────────────────────────────────────────────────
    metrics(df["strat_ret"],  f"Strategy  SMA{SMA_FAST}/{SMA_SLOW}", trades)
    metrics(df["ret"],        f"Buy & Hold {sym}")

    if spy is not None and not spy.empty:
        spy_ret = spy["close"].pct_change().fillna(0)
        # Align to same dates as the ticker
        spy_ret = spy_ret.reindex(df.index, method="ffill").fillna(0)
        metrics(spy_ret, "Buy & Hold SPY")
    else:
        print(f"\n  [Buy & Hold SPY]  — no SPY data available")

    # ── Current state ─────────────────────────────────────────────────────────
    pos = "LONG  (in market)" if df["position"].iloc[-1] == 1 else "FLAT  (out of market)"
    print(f"\n  Current position : {pos}")
    print(f"  Last close       : ${df['close'].iloc[-1]:.2f}")
    print(f"  SMA{SMA_FAST:<2}             : ${df['sma_fast'].iloc[-1]:.2f}")
    print(f"  SMA{SMA_SLOW:<2}             : ${df['sma_slow'].iloc[-1]:.2f}")

    # ── Data quality ──────────────────────────────────────────────────────────
    nulls    = df[["open","high","low","close","volume"]].isnull().sum().sum()
    bad_ohlc = ((df["high"] < df["low"]) | (df["open"] <= 0) | (df["close"] <= 0)).sum()
    print(f"\n  [Data Quality]")
    print(f"    Nulls         : {nulls}")
    print(f"    Bad OHLC      : {bad_ohlc}")
    print(f"{'='*62}\n")


# ── Entry ─────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    run(symbol)
