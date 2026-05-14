#!/usr/bin/env python3
"""
DATA HEALTH CHECK
=================
Audits the alpaca_data DB and reports:
  - Tickers in CSV but missing from DB
  - Tickers in DB but missing required timeframes
  - Critical tickers (SPY, QQQ, VIX) with detailed coverage
  - Date range coverage per timeframe
  - Row counts per timeframe

Required timeframes (most tickers):
  1min, 5min, 15min, 30min, 1h, 4h, 1day, 1week, 1month

VIX is a special case — only requires 1day, 1week, 1month.

Usage:
  python data_health_check.py
  python data_health_check.py --verbose   # list every ticker with gaps
"""

import argparse
import sys
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine, text

DATABASE_URL = "postgresql://postgres@127.0.0.1:5432/alpaca_data"
TICKER_CSV   = Path("/root/alpaca_ingest/full_tickers_list.csv")

REQUIRED_TIMEFRAMES = {
    "1min", "5min", "15min", "30min", "1h", "4h",
    "1day", "1week", "1month",
}

VIX_TIMEFRAMES = {"1day", "1week", "1month"}

CRITICAL_TICKERS = ["SPY", "QQQ", "IWM", "VIX"]


def get_engine():
    return create_engine(DATABASE_URL, echo=False)


def load_csv_tickers() -> set:
    df = pd.read_csv(TICKER_CSV)
    return set(df["Ticker"].dropna().str.strip().tolist())


def load_db_summary(engine) -> pd.DataFrame:
    """Returns a DataFrame: symbol, timeframe, row_count, min_date, max_date."""
    sql = text("""
        SELECT
            symbol,
            timeframe,
            COUNT(*)                       AS rows,
            MIN(timestamp)::date           AS first_date,
            MAX(timestamp)::date           AS last_date
        FROM bars
        GROUP BY symbol, timeframe
        ORDER BY symbol, timeframe
    """)
    with engine.connect() as conn:
        return pd.read_sql(sql, conn)


def required_for(symbol: str) -> set:
    return VIX_TIMEFRAMES if symbol == "VIX" else REQUIRED_TIMEFRAMES


# ── Report sections ───────────────────────────────────────────────────────────

def section(title: str):
    print()
    print("=" * 70)
    print(f"  {title}")
    print("=" * 70)


def report_overview(csv_tickers: set, db_summary: pd.DataFrame):
    section("OVERVIEW")
    db_symbols = set(db_summary["symbol"].unique())
    in_csv     = len(csv_tickers)
    in_db      = len(db_symbols)
    missing    = csv_tickers - db_symbols
    extra      = db_symbols - csv_tickers
    print(f"Tickers in CSV       : {in_csv}")
    print(f"Tickers in DB        : {in_db}")
    print(f"Missing from DB      : {len(missing)}")
    print(f"In DB but not in CSV : {len(extra)}")
    if missing:
        sample = sorted(missing)[:20]
        print(f"  Missing sample     : {sample}{'...' if len(missing) > 20 else ''}")
    if extra:
        sample = sorted(extra)[:20]
        print(f"  Extra sample       : {sample}{'...' if len(extra) > 20 else ''}")


def report_critical(db_summary: pd.DataFrame):
    section("CRITICAL TICKERS  (SPY / QQQ / IWM / VIX)")
    for sym in CRITICAL_TICKERS:
        sub = db_summary[db_summary["symbol"] == sym]
        if sub.empty:
            print(f"\n[{sym}]  ✗ NOT IN DATABASE")
            continue
        present  = set(sub["timeframe"])
        required = required_for(sym)
        missing  = required - present
        ok       = "✓" if not missing else "✗"
        print(f"\n[{sym}]  {ok}  required={sorted(required)}")
        for _, row in sub.iterrows():
            tf = row["timeframe"]
            mark = "✓" if tf in required else " "
            print(f"  {mark} {tf:<7} {row['rows']:>10,} rows   "
                  f"{row['first_date']} → {row['last_date']}")
        if missing:
            print(f"  ✗ MISSING TIMEFRAMES: {sorted(missing)}")


def report_timeframe_coverage(db_summary: pd.DataFrame, csv_tickers: set):
    section("TIMEFRAME COVERAGE  (across all tickers)")
    db_symbols = set(db_summary["symbol"].unique()) & csv_tickers
    total = len(db_symbols)
    print(f"Tickers evaluated: {total}")
    print(f"\n{'Timeframe':<10} {'Coverage':<14} {'%':<6} {'First':<12} {'Last':<12} {'Total Rows':>15}")
    print("-" * 70)
    for tf in ["1min", "5min", "15min", "30min", "1h", "4h",
               "1day", "1week", "1month"]:
        sub = db_summary[db_summary["timeframe"] == tf]
        sub = sub[sub["symbol"].isin(db_symbols | {"VIX"})]
        n = len(sub)
        pct = n / total * 100 if total else 0
        first = sub["first_date"].min() if n else "-"
        last  = sub["last_date"].max()  if n else "-"
        rows  = int(sub["rows"].sum())  if n else 0
        print(f"{tf:<10} {n}/{total:<10} {pct:5.1f}% {str(first):<12} {str(last):<12} {rows:>15,}")


def report_gaps(db_summary: pd.DataFrame, csv_tickers: set, verbose: bool):
    section("TICKERS WITH MISSING TIMEFRAMES")
    by_symbol = db_summary.groupby("symbol")["timeframe"].apply(set).to_dict()
    db_symbols = set(by_symbol.keys()) & csv_tickers

    gap_count = 0
    gap_lines = []
    for sym in sorted(db_symbols):
        present  = by_symbol[sym]
        required = required_for(sym)
        missing  = required - present
        if missing:
            gap_count += 1
            gap_lines.append(f"  {sym:<10} missing: {sorted(missing)}")

    print(f"Tickers with at least one missing required timeframe: {gap_count}")
    if not gap_count:
        print("  ✓ All tickers have all required timeframes")
        return

    if verbose:
        for line in gap_lines:
            print(line)
    else:
        for line in gap_lines[:30]:
            print(line)
        if gap_count > 30:
            print(f"  ... and {gap_count - 30} more (run with --verbose to see all)")


def report_freshness(db_summary: pd.DataFrame):
    section("DATA FRESHNESS  (most recent bar per timeframe)")
    today = pd.Timestamp.utcnow().normalize().date()
    print(f"Server UTC date: {today}\n")
    print(f"{'Timeframe':<10} {'Newest bar':<14} {'Days behind':<12} {'Symbols at latest':>20}")
    print("-" * 70)
    for tf in ["1min", "5min", "15min", "30min", "1h", "4h",
               "1day", "1week", "1month"]:
        sub = db_summary[db_summary["timeframe"] == tf]
        if sub.empty:
            print(f"{tf:<10} {'(no data)':<14}")
            continue
        max_date = sub["last_date"].max()
        days_behind = (today - max_date).days
        at_latest = (sub["last_date"] == max_date).sum()
        print(f"{tf:<10} {str(max_date):<14} {days_behind:<12} {at_latest:>20}")


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--verbose", action="store_true",
                        help="show every ticker with missing timeframes")
    args = parser.parse_args()

    if not TICKER_CSV.exists():
        print(f"ERROR: {TICKER_CSV} not found")
        sys.exit(1)

    engine = get_engine()
    print("Loading CSV tickers...")
    csv_tickers = load_csv_tickers()
    print(f"  → {len(csv_tickers)} tickers")

    print("Loading DB summary (this may take a minute)...")
    db_summary = load_db_summary(engine)
    print(f"  → {len(db_summary)} (symbol, timeframe) rows")

    report_overview(csv_tickers, db_summary)
    report_critical(db_summary)
    report_timeframe_coverage(db_summary, csv_tickers)
    report_gaps(db_summary, csv_tickers, args.verbose)
    report_freshness(db_summary)

    print()
    print("=" * 70)
    print("  HEALTH CHECK COMPLETE")
    print("=" * 70)


if __name__ == "__main__":
    main()
