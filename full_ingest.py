#!/usr/bin/env python3
"""
Alpaca Full Historical Data Ingestion
======================================
Fetches 7 years of 1-minute historical data for 2,000+ equities from Alpaca API.
Implements pagination via next_page_token and respects rate limits with backoff.
Ensures all timestamps are UTC-aware before database insertion.
"""

import logging
import math
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Generator, Optional

import pandas as pd
import psycopg2
from psycopg2.extras import execute_values
from alpaca.data import StockHistoricalDataClient, StockBarsRequest, TimeFrame
from alpaca.data.enums import DataFeed
from sqlalchemy import create_engine, text
from sqlalchemy.pool import QueuePool

# ============================================================================
# CONFIGURATION
# ============================================================================

API_KEY = "PKURH6ZQDRD5ZEYXHD4UOY2XTR"
SECRET_KEY = "43xDELE2h3ZXn55fdqYZ9TaWnGJoMZMvcjusf2Kiz1Hz"
BASE_URL = "https://paper-api.alpaca.markets"
DATABASE_URL = "postgresql://postgres@127.0.0.1:5432/alpaca_data"

TIMEFRAME = TimeFrame.Minute
ADJUSTMENT = "split"
LOOKBACK_DAYS = 7 * 365  # ~7 years
BATCH_SIZE = 20           # Symbols per API call (smaller = less RAM per call)
DATE_CHUNK_DAYS = 30      # Fetch one month at a time (avoids OOM on large batches)
RATE_LIMIT_DELAY = 60     # seconds to wait on 429 errors
BATCH_INSERT_SIZE = 10000 # Rows per INSERT batch

# ============================================================================
# LOGGING SETUP
# ============================================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler("/root/alpaca_ingest/full_ingest.log"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)


# ============================================================================
# HELPER FUNCTIONS
# ============================================================================


def load_tickers(csv_path: str) -> list[str]:
    """Load ticker symbols from CSV file."""
    df = pd.read_csv(csv_path)
    tickers = df["Ticker"].tolist()
    logger.info(f"Loaded {len(tickers)} tickers from {csv_path}")
    return tickers


def get_db_engine():
    """Create SQLAlchemy engine with connection pooling."""
    return create_engine(
        DATABASE_URL,
        poolclass=QueuePool,
        pool_size=10,
        max_overflow=20,
        echo=False,
        connect_args={"connect_timeout": 10},
    )


def batch_tickers(tickers: list[str], batch_size: int) -> Generator[list[str], None, None]:
    """Yield batches of tickers."""
    for i in range(0, len(tickers), batch_size):
        yield tickers[i : i + batch_size]


def date_chunks(start: datetime, end: datetime, chunk_days: int) -> Generator[tuple, None, None]:
    """Yield (chunk_start, chunk_end) windows of chunk_days each."""
    cursor = start
    while cursor < end:
        chunk_end = min(cursor + timedelta(days=chunk_days), end)
        yield cursor, chunk_end
        cursor = chunk_end


def fetch_bars_paginated(
    client: StockHistoricalDataClient,
    symbols: list[str],
    start_date: datetime,
    end_date: datetime,
    retry_count: int = 3,
) -> pd.DataFrame:
    """
    Fetch bars for a batch of symbols over a short date window.
    alpaca-py handles pagination internally.
    Retries on 429 with exponential backoff.
    """
    import re
    symbols = list(symbols)
    retry_attempts = 0

    while symbols:
        try:
            request = StockBarsRequest(
                symbol_or_symbols=symbols,
                timeframe=TIMEFRAME,
                start=start_date,
                end=end_date,
                adjustment=ADJUSTMENT,
                feed=DataFeed.IEX,
            )
            bars = client.get_stock_bars(request)
            if bars.df.empty:
                return pd.DataFrame()
            df = bars.df.reset_index()
            logger.info(f"    → {len(df):,} rows across {df['symbol'].nunique()} symbols")
            return df

        except Exception as e:
            s = str(e)
            if "429" in s or "rate limit" in s.lower():
                retry_attempts += 1
                if retry_attempts > retry_count:
                    logger.error("Rate limit retries exhausted.")
                    return pd.DataFrame()
                wait = RATE_LIMIT_DELAY * retry_attempts
                logger.warning(f"Rate limit, sleeping {wait}s (attempt {retry_attempts})")
                time.sleep(wait)
            elif "invalid symbol" in s.lower():
                m = re.search(r'invalid symbol[:\s"]+([A-Z0-9.\-]+)', s, re.IGNORECASE)
                bad = m.group(1).strip() if m else None
                if bad and bad in symbols:
                    logger.warning(f"Removing invalid symbol: {bad}")
                    symbols = [sym for sym in symbols if sym != bad]
                else:
                    return pd.DataFrame()
            else:
                logger.error(f"Fetch error: {s[:120]}", exc_info=True)
                return pd.DataFrame()


def ensure_utc_timestamp(df: pd.DataFrame) -> pd.DataFrame:
    """
    Ensure timestamp column is UTC-aware datetime.
    Alpaca returns timestamps with timezone info already, but force UTC.
    """
    if df.empty:
        return df

    if "timestamp" in df.columns:
        if df["timestamp"].dt.tz is None:
            df["timestamp"] = df["timestamp"].dt.tz_localize("UTC")
        else:
            df["timestamp"] = df["timestamp"].dt.tz_convert("UTC")

    return df


def insert_to_database(
    df: pd.DataFrame, engine, batch_size: int = BATCH_INSERT_SIZE
) -> int:
    """
    Insert bars into database using ON CONFLICT DO NOTHING (safe for re-runs).
    Returns number of rows inserted.
    """
    if df.empty:
        return 0

    df = ensure_utc_timestamp(df)

    required_cols = ["timestamp", "symbol", "open", "high", "low", "close", "volume", "timeframe"]
    df = df[required_cols].dropna(subset=["open", "high", "low", "close"])
    if df.empty:
        return 0

    sql = """
        INSERT INTO bars (timestamp, symbol, open, high, low, close, volume, timeframe)
        VALUES %s
        ON CONFLICT (timestamp, symbol, timeframe) DO NOTHING
    """

    rows_inserted = 0
    raw = engine.raw_connection()
    try:
        cur = raw.cursor()
        # Count rows before and after to get accurate insert count
        cur.execute("SELECT COUNT(*) FROM bars WHERE timeframe = %s", (df["timeframe"].iloc[0],))
        before = cur.fetchone()[0]

        for i in range(0, len(df), batch_size):
            batch  = df.iloc[i : i + batch_size]
            tuples = list(batch.itertuples(index=False, name=None))
            execute_values(cur, sql, tuples, page_size=batch_size)

        cur.execute("SELECT COUNT(*) FROM bars WHERE timeframe = %s", (df["timeframe"].iloc[0],))
        after = cur.fetchone()[0]
        rows_inserted = after - before

        cur.close()
        raw.commit()
        logger.info(f"  Inserted {rows_inserted:,} new rows ({len(df):,} fetched, {len(df)-rows_inserted:,} already existed)")
    except Exception as e:
        raw.rollback()
        logger.error(f"Error inserting to database: {e}")
        raise
    finally:
        raw.close()

    return rows_inserted


# ============================================================================
# MAIN INGESTION LOGIC
# ============================================================================


def main():
    """Main ingestion pipeline."""
    logger.info("=" * 70)
    logger.info("STARTING ALPACA 7-YEAR HISTORICAL DATA INGESTION")
    logger.info("=" * 70)

    start_time = time.time()

    try:
        # Load configuration
        ticker_file = Path(__file__).parent / "full_tickers_list.csv"
        tickers = load_tickers(str(ticker_file))

        # Initialize clients
        client = StockHistoricalDataClient(API_KEY, SECRET_KEY)
        engine = get_db_engine()

        # Calculate date range
        end_date = datetime.now(timezone.utc)
        start_date = end_date - timedelta(days=LOOKBACK_DAYS)
        logger.info(f"Date range: {start_date} to {end_date}")

        # Build all (symbol_batch, chunk_start, chunk_end) combos
        symbol_batches = list(batch_tickers(tickers, BATCH_SIZE))
        chunks         = list(date_chunks(start_date, end_date, DATE_CHUNK_DAYS))
        total_work     = len(symbol_batches) * len(chunks)

        logger.info(
            f"{len(tickers)} tickers → {len(symbol_batches)} symbol batches × "
            f"{len(chunks)} date chunks = {total_work} API calls"
        )

        total_rows_inserted = 0
        failed_batches      = []
        work_done           = 0
        batch_times         = []

        for batch_num, symbol_batch in enumerate(symbol_batches, 1):
            for chunk_num, (chunk_start, chunk_end) in enumerate(chunks, 1):
                work_done  += 1
                pct         = work_done / total_work * 100
                batch_start = time.time()

                if batch_times:
                    avg     = sum(batch_times) / len(batch_times)
                    eta_sec = avg * (total_work - work_done)
                    eta_str = f"{eta_sec/3600:.1f}h" if eta_sec >= 3600 else f"{eta_sec/60:.1f}m"
                else:
                    eta_str = "?"

                logger.info(
                    f"[{work_done}/{total_work}  {pct:.1f}%  ETA:{eta_str}]  "
                    f"Symbols batch {batch_num}/{len(symbol_batches)}  "
                    f"| {chunk_start.date()} → {chunk_end.date()}"
                )

                try:
                    df = fetch_bars_paginated(client, symbol_batch, chunk_start, chunk_end)

                    if not df.empty:
                        df = ensure_utc_timestamp(df)
                        if "timeframe" not in df.columns:
                            df["timeframe"] = "1min"
                        rows = insert_to_database(df, engine)
                        total_rows_inserted += rows

                    batch_times.append(time.time() - batch_start)
                    time.sleep(0.2)  # small pause between calls

                except Exception as e:
                    logger.error(f"Failed [{work_done}]: {e}", exc_info=True)
                    failed_batches.append(work_done)
                    batch_times.append(time.time() - batch_start)
                    continue

        # Summary
        elapsed = time.time() - start_time
        logger.info("\n" + "=" * 70)
        logger.info(f"INGESTION COMPLETE")
        logger.info(f"Total rows inserted: {total_rows_inserted}")
        logger.info(f"Failed batches: {len(failed_batches)} {failed_batches if failed_batches else '(none)'}")
        logger.info(f"Elapsed time: {elapsed:.2f}s ({elapsed/60:.2f}m)")
        logger.info("=" * 70)

    except Exception as e:
        logger.critical(f"FATAL ERROR: {e}", exc_info=True)
        raise


if __name__ == "__main__":
    main()
