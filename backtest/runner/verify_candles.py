"""
CANDLE LOOKUP — for visual comparison against TradingView
==========================================================
You provide: ticker, date, time, timeframe (and your TV timezone).
Tool fetches the candle from the DB and shows OHLCV.
You compare visually to TradingView.

Timezones:
  Database stores everything in UTC.
  TradingView default for US markets is "UTC-4" (= America/New_York during DST).
  Just tell the tool what offset your TV is showing — it converts.

Usage:
  python -m backtest.runner.verify_candles
  (interactive; asks for ticker / date / time / tz / tf)

Or one-shot:
  python -m backtest.runner.verify_candles \
    --ticker NVDA --date 2025-01-15 --time 09:30 --tf 5min --tz -4
"""
import argparse
import sys
from datetime import datetime, timedelta, timezone

import pandas as pd
from sqlalchemy import create_engine, text

DATABASE_URL = "postgresql://postgres@127.0.0.1:5432/alpaca_data"

GREEN  = "\033[32m"
YELLOW = "\033[33m"
CYAN   = "\033[36m"
BOLD   = "\033[1m"
RESET  = "\033[0m"


def prompt(text: str, default: str = None) -> str:
    suffix = f" [{default}]" if default else ""
    val = input(f"  {text}{suffix}: ").strip()
    return val if val else (default or "")


def to_utc(local_dt: datetime, tz_offset_hours: float) -> datetime:
    """Convert a naive local datetime + tz offset → UTC datetime."""
    return (local_dt - timedelta(hours=tz_offset_hours)).replace(tzinfo=timezone.utc)


def fetch_candle(engine, sym: str, tf: str,
                 target_utc: datetime, max_drift_minutes: int = 60):
    """
    Find the candle with timestamp closest to target_utc within a window.
    For daily/weekly/monthly, the window is much wider.
    """
    # Window depends on timeframe
    if tf in ('1min',):                   half = 30 * 60
    elif tf in ('5min',):                 half = 60 * 60
    elif tf in ('15min', '30min', '1h'):  half = 4  * 3600
    elif tf == '4h':                      half = 8  * 3600
    elif tf == '1day':                    half = 36 * 3600
    elif tf == '1week':                   half = 7  * 24 * 3600
    else:                                 half = 30 * 24 * 3600

    lo = target_utc - timedelta(seconds=half)
    hi = target_utc + timedelta(seconds=half)

    sql = text("""
        SELECT timestamp, open, high, low, close, volume
        FROM bars
        WHERE symbol = :sym AND timeframe = :tf
          AND timestamp >= :lo AND timestamp <= :hi
        ORDER BY timestamp
    """)
    with engine.connect() as conn:
        df = pd.read_sql(sql, conn, params={'sym': sym, 'tf': tf, 'lo': lo, 'hi': hi})

    if df.empty:
        return None, None

    df['_diff'] = (pd.to_datetime(df['timestamp']) - target_utc).abs()
    idx = df['_diff'].idxmin()
    drift_sec = df.loc[idx, '_diff'].total_seconds()
    return df.loc[idx].to_dict(), drift_sec


def show_context(engine, sym: str, tf: str, target_utc: datetime,
                 tz_offset: float, n_around: int = 2):
    """Show a few candles before/after for context."""
    if tf in ('1min',):                   span = timedelta(minutes=30)
    elif tf in ('5min',):                 span = timedelta(hours=1)
    elif tf in ('15min', '30min'):        span = timedelta(hours=4)
    elif tf == '1h':                      span = timedelta(hours=12)
    elif tf == '4h':                      span = timedelta(days=2)
    elif tf == '1day':                    span = timedelta(days=10)
    elif tf == '1week':                   span = timedelta(days=60)
    else:                                 span = timedelta(days=180)

    lo = target_utc - span
    hi = target_utc + span
    sql = text("""
        SELECT timestamp, open, high, low, close, volume
        FROM bars
        WHERE symbol = :sym AND timeframe = :tf
          AND timestamp >= :lo AND timestamp <= :hi
        ORDER BY timestamp
    """)
    with engine.connect() as conn:
        df = pd.read_sql(sql, conn, params={'sym': sym, 'tf': tf, 'lo': lo, 'hi': hi})
    if df.empty:
        return

    df['_diff'] = (pd.to_datetime(df['timestamp']) - target_utc).abs()
    center_idx = df['_diff'].idxmin()
    df = df.drop(columns='_diff')
    a = max(0, center_idx - n_around)
    b = min(len(df), center_idx + n_around + 1)
    sub = df.iloc[a:b]

    print(f"\n  {CYAN}Context — {len(sub)} surrounding bars:{RESET}")
    _print_bars(sub, tz_offset, highlight_idx=center_idx - a)


def _print_bars(df: pd.DataFrame, tz_offset: float, highlight_idx: int = None):
    tz_label = f"UTC{tz_offset:+g}"
    print(f"  {'Time (' + tz_label + ')':<22}  "
          f"{'Open':>10}  {'High':>10}  {'Low':>10}  {'Close':>10}  {'Volume':>14}")
    print('  ' + '-' * 92)
    for i, (_, row) in enumerate(df.iterrows()):
        ts = pd.Timestamp(row['timestamp'])
        if ts.tzinfo is None:
            ts = ts.tz_localize('UTC')
        ts_local = ts.tz_convert('UTC') + pd.Timedelta(hours=tz_offset)
        marker = '→ ' if i == highlight_idx else '  '
        line = (f"  {marker}{ts_local.strftime('%Y-%m-%d %H:%M'):<20}  "
                f"{row['open']:>10.4f}  {row['high']:>10.4f}  "
                f"{row['low']:>10.4f}  {row['close']:>10.4f}  "
                f"{int(row['volume']):>14,}")
        if i == highlight_idx:
            line = f"{BOLD}{line}{RESET}"
        print(line)


def run(ticker: str, date_s: str, time_s: str, tf: str, tz_offset: float):
    try:
        local_dt = datetime.strptime(f"{date_s} {time_s}", '%Y-%m-%d %H:%M')
    except ValueError as e:
        print(f"Bad date/time: {e}")
        sys.exit(1)

    target_utc = to_utc(local_dt, tz_offset)

    engine = create_engine(DATABASE_URL, echo=False)
    candle, drift = fetch_candle(engine, ticker, tf, target_utc)

    tz_label = f"UTC{tz_offset:+g}"

    print(f"\n{'='*78}")
    print(f"  {BOLD}{ticker} / {tf}  candle lookup  (all times in {tz_label}){RESET}")
    print(f"{'='*78}")
    print(f"  You requested : {date_s} {time_s}  ({tz_label})")

    if candle is None:
        print(f"\n  {YELLOW}✗ No candle found in DB near that time.{RESET}")
        print(f"  Possible reasons: market was closed / before data starts / "
              f"ticker has no {tf} data.")
        print('=' * 78)
        return

    db_ts_utc = pd.Timestamp(candle['timestamp'])
    if db_ts_utc.tzinfo is None:
        db_ts_utc = db_ts_utc.tz_localize('UTC')
    db_ts_local = db_ts_utc.tz_convert('UTC') + pd.Timedelta(hours=tz_offset)
    drift_min = drift / 60

    print(f"  DB candle time: {db_ts_local.strftime('%Y-%m-%d %H:%M')} ({tz_label})")
    print(f"  Drift         : {drift_min:.0f} min "
          f"{'(exact)' if drift < 60 else '(closest available bar)'}")
    print()
    print(f"  {BOLD}OHLCV from database:{RESET}")
    print(f"    Open   : {candle['open']:>14.4f}")
    print(f"    High   : {candle['high']:>14.4f}")
    print(f"    Low    : {candle['low']:>14.4f}")
    print(f"    Close  : {candle['close']:>14.4f}")
    print(f"    Volume : {int(candle['volume']):>14,}")

    show_context(engine, ticker, tf, target_utc, tz_offset, n_around=2)

    print(f"\n  {YELLOW}NOTE on volume:{RESET} Alpaca free tier = IEX-only "
          f"(~3% of total US volume).")
    print(f"  TradingView shows full SIP volume (~30× larger). "
          f"OHLC should match, volume won't.")
    print('=' * 78)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--ticker', default=None)
    p.add_argument('--date',   default=None, help='YYYY-MM-DD (in your TV tz)')
    p.add_argument('--time',   default=None, help='HH:MM (in your TV tz)')
    p.add_argument('--tf',     default=None,
                   choices=['1min','5min','15min','30min','1h','4h',
                            '1day','1week','1month'])
    p.add_argument('--tz', type=float, default=None,
                   help='UTC offset of your TradingView (e.g. -4 for EDT, -5 for EST)')
    args = p.parse_args()

    interactive = any(v is None for v in (args.ticker, args.date, args.tf))
    if interactive:
        print(f"\n{BOLD}=== CANDLE LOOKUP — DB → you compare to TradingView ==={RESET}\n")

    ticker = (args.ticker or prompt('Ticker')).upper()
    if not ticker:
        print("Ticker required."); sys.exit(1)

    date_s = args.date or prompt('Date YYYY-MM-DD (date shown in TV)')
    if not date_s:
        print("Date required."); sys.exit(1)

    tf = args.tf or prompt('Timeframe', default='5min')

    needs_time = tf in ('1min', '5min', '15min', '30min', '1h', '4h')
    if needs_time:
        time_s = args.time if args.time is not None else prompt(
            'Time HH:MM (the time shown on the TV candle, in your TV timezone)',
            default='09:30')
        if not time_s: time_s = '09:30'
    else:
        time_s = args.time or '00:00'

    tz_offset = (args.tz if args.tz is not None
                 else float(prompt('Your TradingView UTC offset '
                                    '(e.g. -4 for EDT US, -5 for EST US, 0 for UTC)',
                                    default='-4')))

    run(ticker, date_s, time_s, tf, tz_offset)


if __name__ == '__main__':
    main()
