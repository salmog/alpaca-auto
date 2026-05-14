#!/usr/bin/env python3
"""
Backfill New Tickers
=====================
Detects tickers in full_tickers_list.csv that have NO data in the DB,
then fetches:
  - 7-year 1min history from Alpaca IEX  (date-chunked, 20 symbols at a time)
  - 7-year daily/weekly/monthly from yfinance

Run once after adding new tickers to the CSV.
Safe to re-run: ON CONFLICT DO NOTHING.
"""

import logging
import math
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import yfinance as yf
from alpaca.data import StockHistoricalDataClient, StockBarsRequest
from alpaca.data.timeframe import TimeFrame
from alpaca.data.enums import DataFeed
from psycopg2.extras import execute_values
from sqlalchemy import create_engine, text
from sqlalchemy.pool import QueuePool

# ── Config ────────────────────────────────────────────────────────────────────
API_KEY      = "PKURH6ZQDRD5ZEYXHD4UOY2XTR"
SECRET_KEY   = "43xDELE2h3ZXn55fdqYZ9TaWnGJoMZMvcjusf2Kiz1Hz"
DATABASE_URL = "postgresql://postgres@127.0.0.1:5432/alpaca_data"
TICKER_CSV   = Path("/root/alpaca_ingest/full_tickers_list.csv")
LOG_FILE     = Path("/root/alpaca_ingest/backfill_new.log")

LOOKBACK_DAYS    = 7 * 365
ALPACA_BATCH     = 20       # symbols per Alpaca call
DATE_CHUNK_DAYS  = 30       # 1 month per chunk — avoids OOM
RATE_LIMIT_WAIT  = 65

YF_TIMEFRAMES = [
    ("1d",  "1day"),
    ("1wk", "1week"),
    ("1mo", "1month"),
]

# ── Logging ───────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s %(message)s",
    handlers=[
        logging.FileHandler(str(LOG_FILE)),
        logging.StreamHandler(),
    ],
)
log = logging.getLogger(__name__)


# ── Database ──────────────────────────────────────────────────────────────────
def get_engine():
    return create_engine(
        DATABASE_URL, poolclass=QueuePool,
        pool_size=3, max_overflow=5, echo=False,
        connect_args={"connect_timeout": 10},
    )


def get_symbols_in_db(engine) -> set:
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT DISTINCT symbol FROM bars")).fetchall()
    return {r[0] for r in rows}


def bulk_insert(df: pd.DataFrame, engine) -> int:
    if df.empty:
        return 0
    cols = ["timestamp", "symbol", "open", "high", "low", "close", "volume", "timeframe"]
    df = df[cols].dropna(subset=["open", "high", "low", "close"])
    if df.empty:
        return 0
    ts = df["timestamp"]
    df["timestamp"] = ts.dt.tz_localize("UTC") if ts.dt.tz is None else ts.dt.tz_convert("UTC")
    sql = """
        INSERT INTO bars (timestamp, symbol, open, high, low, close, volume, timeframe)
        VALUES %s ON CONFLICT (timestamp, symbol, timeframe) DO NOTHING
    """
    raw = engine.raw_connection()
    try:
        cur = raw.cursor()
        cur.execute("SELECT COUNT(*) FROM bars")
        before = cur.fetchone()[0]
        execute_values(cur, sql, list(df.itertuples(index=False, name=None)), page_size=10_000)
        cur.execute("SELECT COUNT(*) FROM bars")
        n = cur.fetchone()[0] - before
        cur.close()
        raw.commit()
        return n
    except Exception:
        raw.rollback()
        raise
    finally:
        raw.close()


# ── Alpaca helpers ────────────────────────────────────────────────────────────
def get_client():
    return StockHistoricalDataClient(API_KEY, SECRET_KEY)


def date_chunks(start, end, days):
    cur = start
    while cur < end:
        yield cur, min(cur + timedelta(days=days), end)
        cur += timedelta(days=days)


def fetch_alpaca(client, symbols, start, end):
    symbols = list(symbols)
    retries = 0
    while symbols:
        try:
            resp = client.get_stock_bars(StockBarsRequest(
                symbol_or_symbols=symbols,
                timeframe=TimeFrame.Minute,
                start=start, end=end,
                adjustment="split",
                feed=DataFeed.IEX,
            ))
            if resp.df.empty:
                return pd.DataFrame()
            df = resp.df.reset_index()
            df.columns = [c.lower() for c in df.columns]
            return df
        except Exception as e:
            s = str(e)
            if "429" in s or "rate limit" in s.lower():
                retries += 1
                wait = RATE_LIMIT_WAIT * retries
                log.warning(f"Rate limit, sleeping {wait}s")
                time.sleep(wait)
                if retries > 5:
                    return pd.DataFrame()
            elif "invalid symbol" in s.lower():
                m = re.search(r'invalid symbol[:\s"]+([A-Z0-9.\-]+)', s, re.IGNORECASE)
                bad = m.group(1).strip() if m else None
                if bad and bad in symbols:
                    log.warning(f"Removing invalid symbol: {bad}")
                    symbols = [t for t in symbols if t != bad]
                else:
                    return pd.DataFrame()
            else:
                log.warning(f"Alpaca error: {s[:100]}")
                return pd.DataFrame()
    return pd.DataFrame()


# ── yfinance helpers ──────────────────────────────────────────────────────────
def fetch_yf(symbol, interval, start_str, end_str, tf_label):
    try:
        raw = yf.download(symbol, start=start_str, end=end_str,
                          interval=interval, progress=False,
                          auto_adjust=True, actions=False)
        if raw.empty:
            return pd.DataFrame()
        raw = raw.reset_index()
        if isinstance(raw.columns, pd.MultiIndex):
            raw.columns = [str(c[0]).lower() for c in raw.columns]
        else:
            raw.columns = [str(c).lower() for c in raw.columns]
        tc = next((c for c in raw.columns if c in ("date", "datetime", "index")), None)
        if not tc:
            return pd.DataFrame()
        raw.rename(columns={tc: "timestamp"}, inplace=True)
        raw["timestamp"] = pd.to_datetime(raw["timestamp"])
        if raw["timestamp"].dt.tz is None:
            raw["timestamp"] = raw["timestamp"].dt.tz_localize("UTC")
        else:
            raw["timestamp"] = raw["timestamp"].dt.tz_convert("UTC")
        raw["symbol"]    = symbol
        raw["volume"]    = raw.get("volume", 0.0).fillna(0.0)
        raw["timeframe"] = tf_label
        return raw[["timestamp", "symbol", "open", "high", "low", "close", "volume", "timeframe"]]
    except Exception as e:
        log.warning(f"  yfinance {symbol} {tf_label}: {e}")
        return pd.DataFrame()


# ── Main ──────────────────────────────────────────────────────────────────────
def main():
    log.info("=" * 70)
    log.info("BACKFILL NEW TICKERS")
    log.info("=" * 70)

    engine  = get_engine()
    client  = get_client()

    # ── Find tickers with no data in DB ──────────────────────────────────────
    all_tickers = pd.read_csv(TICKER_CSV)["Ticker"].dropna().tolist()
    in_db       = get_symbols_in_db(engine)
    new_tickers = [t for t in all_tickers if t not in in_db]

    log.info(f"Total in CSV    : {len(all_tickers)}")
    log.info(f"Already in DB   : {len(in_db)}")
    log.info(f"Need backfill   : {len(new_tickers)}")
    log.info(f"Tickers         : {new_tickers[:10]}{'...' if len(new_tickers) > 10 else ''}")

    if not new_tickers:
        log.info("Nothing to do — all tickers already have data.")
        return

    now        = datetime.now(timezone.utc)
    end_date   = now
    start_date = now - timedelta(days=LOOKBACK_DAYS)
    end_str    = (now + timedelta(days=1)).strftime("%Y-%m-%d")
    start_str  = (now - timedelta(days=LOOKBACK_DAYS)).strftime("%Y-%m-%d")

    # ═══════════════════════════════════════════════════════════════════════════
    # PHASE 1 — Alpaca 1min (date-chunked)
    # ═══════════════════════════════════════════════════════════════════════════
    log.info("\n" + "─" * 70)
    log.info("PHASE 1: Alpaca 1min history")
    log.info("─" * 70)

    batches    = [new_tickers[i:i+ALPACA_BATCH] for i in range(0, len(new_tickers), ALPACA_BATCH)]
    chunks     = list(date_chunks(start_date, end_date, DATE_CHUNK_DAYS))
    total_work = len(batches) * len(chunks)
    done       = 0
    total_1min = 0
    call_times = []

    log.info(f"{len(new_tickers)} tickers → {len(batches)} batches × {len(chunks)} date chunks = {total_work} API calls")

    for b_num, batch in enumerate(batches, 1):
        for chunk_start, chunk_end in chunks:
            done += 1
            pct  = done / total_work * 100
            t0   = time.time()

            eta_str = "?"
            if call_times:
                avg     = sum(call_times) / len(call_times)
                eta_sec = avg * (total_work - done)
                eta_str = f"{eta_sec/3600:.1f}h" if eta_sec >= 3600 else f"{eta_sec/60:.1f}m"

            log.info(f"[{done}/{total_work}  {pct:.1f}%  ETA:{eta_str}]  "
                     f"batch {b_num}/{len(batches)}  {chunk_start.date()}→{chunk_end.date()}")

            df = fetch_alpaca(client, batch, chunk_start, chunk_end)
            if not df.empty:
                df["timeframe"] = "1min"
                n = bulk_insert(df, engine)
                total_1min += n

            call_times.append(time.time() - t0)
            time.sleep(0.2)

    log.info(f"Phase 1 done — {total_1min:,} new 1min rows inserted")

    # ═══════════════════════════════════════════════════════════════════════════
    # PHASE 2 — yfinance daily/weekly/monthly
    # ═══════════════════════════════════════════════════════════════════════════
    log.info("\n" + "─" * 70)
    log.info("PHASE 2: yfinance daily / weekly / monthly")
    log.info("─" * 70)

    total_yf   = 0
    sym_times  = []

    for i, sym in enumerate(new_tickers, 1):
        t0  = time.time()
        pct = i / len(new_tickers) * 100
        eta_str = "?"
        if sym_times:
            avg     = sum(sym_times) / len(sym_times)
            eta_sec = avg * (len(new_tickers) - i)
            eta_str = f"{eta_sec/60:.1f}m"

        log.info(f"[{i}/{len(new_tickers)}  {pct:.1f}%  ETA:{eta_str}]  {sym}")

        for interval, tf_label in YF_TIMEFRAMES:
            df = fetch_yf(sym, interval, start_str, end_str, tf_label)
            if df.empty:
                continue
            n = bulk_insert(df, engine)
            total_yf += n
            log.info(f"  {tf_label}: +{n:,} rows")

        sym_times.append(time.time() - t0)

    log.info(f"Phase 2 done — {total_yf:,} daily/weekly/monthly rows inserted")

    # ── Summary ───────────────────────────────────────────────────────────────
    log.info("\n" + "=" * 70)
    log.info("BACKFILL COMPLETE")
    log.info(f"New tickers backfilled : {len(new_tickers)}")
    log.info(f"1min rows inserted     : {total_1min:,}")
    log.info(f"Daily/wk/mo inserted   : {total_yf:,}")
    log.info("=" * 70)


if __name__ == "__main__":
    main()
