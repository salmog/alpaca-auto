#!/usr/bin/env python3
"""
Derive Timeframes from 1min Data
==================================
One-time backfill: reads 1min bars from the DB for every symbol,
resamples to 5min / 15min / 30min / 1h / 4h, and inserts the results.

Run AFTER full_ingest.py finishes.
No API calls — pure local computation.
Safe to re-run: ON CONFLICT DO NOTHING.

Estimated time: 30-90 minutes depending on row count and CPU.
"""

import logging
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import psycopg2
from psycopg2.extras import execute_values
from sqlalchemy import create_engine, text
from sqlalchemy.pool import QueuePool

# ── Config ────────────────────────────────────────────────────────────────────
DATABASE_URL = "postgresql://postgres@127.0.0.1:5432/alpaca_data"
LOG_FILE     = Path("/root/alpaca_ingest/derive_timeframes.log")

DERIVED_TFS = [
    ("5min",  "5min"),
    ("15min", "15min"),
    ("30min", "30min"),
    ("1h",    "1h"),
    ("4h",    "4h"),
]

BATCH_INSERT = 50_000   # rows per INSERT batch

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
        DATABASE_URL,
        poolclass=QueuePool,
        pool_size=3,
        max_overflow=5,
        echo=False,
        connect_args={"connect_timeout": 10},
    )


def get_symbols(engine) -> list[str]:
    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT DISTINCT symbol FROM bars WHERE timeframe = '1min' ORDER BY symbol"
        )).fetchall()
    return [r[0] for r in rows]


def load_1min(engine, symbol: str) -> pd.DataFrame:
    with engine.connect() as conn:
        df = pd.read_sql(
            text("SELECT timestamp, open, high, low, close, volume "
                 "FROM bars WHERE symbol = :sym AND timeframe = '1min' "
                 "ORDER BY timestamp"),
            conn,
            params={"sym": symbol},
        )
    return df


def bulk_insert(df: pd.DataFrame, engine) -> int:
    if df.empty:
        return 0
    cols = ["timestamp", "symbol", "open", "high", "low", "close", "volume", "timeframe"]
    df = df[cols].dropna(subset=["open", "high", "low", "close"])
    if df.empty:
        return 0
    sql = """
        INSERT INTO bars (timestamp, symbol, open, high, low, close, volume, timeframe)
        VALUES %s
        ON CONFLICT (timestamp, symbol, timeframe) DO NOTHING
    """
    raw = engine.raw_connection()
    try:
        cur = raw.cursor()
        for i in range(0, len(df), BATCH_INSERT):
            tuples = list(df.iloc[i:i + BATCH_INSERT].itertuples(index=False, name=None))
            execute_values(cur, sql, tuples, page_size=BATCH_INSERT)
        cur.close()
        raw.commit()
        return len(df)
    except Exception:
        raw.rollback()
        raise
    finally:
        raw.close()


# ── Resample ──────────────────────────────────────────────────────────────────
def derive(df_1min: pd.DataFrame, symbol: str) -> list[pd.DataFrame]:
    df = df_1min.copy()
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df = df.set_index("timestamp").sort_index()

    results = []
    for tf_name, rule in DERIVED_TFS:
        try:
            agg = df.resample(rule, closed="left", label="left").agg(
                open=("open",   "first"),
                high=("high",   "max"),
                low=("low",     "min"),
                close=("close", "last"),
                volume=("volume", "sum"),
            ).dropna(subset=["open"]).reset_index()
            agg["symbol"]    = symbol
            agg["timeframe"] = tf_name
            results.append(agg)
        except Exception as e:
            log.warning(f"{symbol} {tf_name}: resample error — {e}")
    return results


# ── Main ──────────────────────────────────────────────────────────────────────
def main():
    log.info("=" * 70)
    log.info("DERIVE TIMEFRAMES  —  5min / 15min / 30min / 1h / 4h")
    log.info(f"Started: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}")
    log.info("=" * 70)

    engine  = get_engine()
    symbols = get_symbols(engine)
    total   = len(symbols)
    log.info(f"Symbols with 1min data: {total}")

    start_time   = time.time()
    total_rows   = 0
    failed       = []
    symbol_times = []

    for i, symbol in enumerate(symbols, 1):
        t0  = time.time()
        pct = i / total * 100

        if symbol_times:
            avg     = sum(symbol_times) / len(symbol_times)
            eta_sec = avg * (total - i)
            eta_str = f"{eta_sec/3600:.1f}h" if eta_sec >= 3600 else f"{eta_sec/60:.1f}m"
        else:
            eta_str = "?"

        try:
            df_1min = load_1min(engine, symbol)

            if df_1min.empty:
                log.info(f"[{i}/{total}  {pct:.1f}%  ETA:{eta_str}]  {symbol}: no 1min data, skip")
                symbol_times.append(time.time() - t0)
                continue

            derived = derive(df_1min, symbol)
            sym_rows = 0
            tf_summary = []

            for ddf in derived:
                n = bulk_insert(ddf, engine)
                sym_rows  += n
                tf_summary.append(f"{ddf['timeframe'].iloc[0]}:{n:,}")

            total_rows += sym_rows
            log.info(
                f"[{i}/{total}  {pct:.1f}%  ETA:{eta_str}]  {symbol}  "
                f"({len(df_1min):,} 1min rows → {sym_rows:,} derived)  "
                f"[{' | '.join(tf_summary)}]"
            )

        except Exception as e:
            log.error(f"[{i}/{total}] {symbol}: {e}", exc_info=True)
            failed.append(symbol)

        symbol_times.append(time.time() - t0)

    elapsed = time.time() - start_time
    log.info("\n" + "=" * 70)
    log.info("DERIVE COMPLETE")
    log.info(f"Total rows inserted : {total_rows:,}")
    log.info(f"Failed symbols      : {len(failed)}  {failed[:20] if failed else '(none)'}")
    log.info(f"Elapsed             : {elapsed/3600:.2f}h  ({elapsed/60:.1f}m)")
    log.info("=" * 70)


if __name__ == "__main__":
    main()
