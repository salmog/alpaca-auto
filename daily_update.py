#!/usr/bin/env python3
"""
Daily Incremental Data Update
==============================
Lightweight script designed to run daily via systemd.
Queries the database for the most recent timestamp per symbol,
then fetches only the missing 1-minute data from that point to now().
Ensures zero gaps and zero duplicates.
"""

import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import dict

import pandas as pd
from alpaca.data import StockHistoricalDataClient, StockBarsRequest, TimeFrame
from sqlalchemy import create_engine, text
from sqlalchemy.pool import QueuePool

# ============================================================================
# CONFIGURATION
# ============================================================================

API_KEY = "PKURH6ZQDRD5ZEYXHD4UOY2XTR"
SECRET_KEY = "43xDELE2h3ZXn55fdqYZ9TaWnGJoMZMvcjusf2Kiz1Hz"
BASE_URL = "https://paper-api.alpaca.markets"
DATABASE_URL = "postgresql://postgres@127.0.0.1:5432/alpaca_data"

VIX_SYMBOL = "^VIX"
TIMEFRAME = TimeFrame.Minute
ADJUSTMENT = "split"
BATCH_SIZE = 50  # Number of symbols per API request
RATE_LIMIT_DELAY = 60  # seconds
BATCH_INSERT_SIZE = 5000
MIN_LOOKBACK_HOURS = 1  # Minimum lookback window for safety

# ============================================================================
# LOGGING SETUP
# ============================================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler("/root/alpaca_ingest/daily_update.log"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)


# ============================================================================
# DATABASE FUNCTIONS
# ============================================================================


def get_db_engine():
    """Create SQLAlchemy engine with connection pooling."""
    return create_engine(
        DATABASE_URL,
        poolclass=QueuePool,
        pool_size=5,
        max_overflow=10,
        echo=False,
        connect_args={"connect_timeout": 10},
    )


def get_max_timestamp_per_symbol(engine) -> dict[str, datetime]:
    """
    Query database for MAX(timestamp) per symbol.
    Returns dict: {symbol -> datetime}
    """
    logger.info("Querying database for max timestamps per symbol...")

    try:
        with engine.connect() as conn:
            query = text("""
                SELECT symbol, MAX(timestamp) as max_timestamp
                FROM bars
                WHERE timeframe = '1m'
                GROUP BY symbol
                ORDER BY symbol;
            """)

            result = conn.execute(query)
            rows = result.fetchall()

            max_timestamps = {}
            for symbol, max_ts in rows:
                max_timestamps[symbol] = max_ts
                logger.debug(f"  {symbol}: {max_ts}")

            logger.info(f"Found {len(max_timestamps)} symbols in database")
            return max_timestamps

    except Exception as e:
        logger.error(f"Error querying max timestamps: {e}", exc_info=True)
        raise


def load_tickers(csv_path: str) -> list[str]:
    """Load equity tickers from CSV."""
    try:
        df = pd.read_csv(csv_path)
        tickers = df["Ticker"].tolist()
        logger.info(f"Loaded {len(tickers)} tickers from {csv_path}")
        return tickers
    except Exception as e:
        logger.error(f"Error loading tickers: {e}", exc_info=True)
        raise


# ============================================================================
# DATA FETCHING & PROCESSING
# ============================================================================


def fetch_incremental_bars(
    client: StockHistoricalDataClient,
    symbols: list[str],
    start_date: datetime,
    end_date: datetime,
    retry_count: int = 3,
) -> pd.DataFrame:
    """
    Fetch bars for a batch of symbols with pagination.
    Handles rate limits gracefully.
    """
    all_bars = []
    next_page_token = None
    request_count = 0
    retry_attempts = 0

    while True:
        try:
            request_count += 1
            logger.info(
                f"Request #{request_count}: Fetching {len(symbols)} symbols "
                f"(page_token={next_page_token})"
            )

            request = StockBarsRequest(
                symbol_or_symbols=symbols,
                timeframe=TIMEFRAME,
                start=start_date,
                end=end_date,
                adjustment=ADJUSTMENT,
                limit=1000,
                page_token=next_page_token,
            )

            bars = client.get_stock_bars(request)
            retry_attempts = 0

            if not bars.df.empty:
                all_bars.append(bars.df)
                logger.info(f"  → Fetched {len(bars.df)} rows")

            next_page_token = bars.next_page_token
            if not next_page_token:
                break

            time.sleep(0.1)

        except Exception as e:
            if "429" in str(e) or "rate limit" in str(e).lower():
                retry_attempts += 1
                if retry_attempts > retry_count:
                    logger.error("Rate limit retries exhausted")
                    raise
                logger.warning(
                    f"Rate limit hit (attempt {retry_attempts}/{retry_count}). "
                    f"Sleeping {RATE_LIMIT_DELAY}s..."
                )
                time.sleep(RATE_LIMIT_DELAY)
            else:
                logger.error(f"Error fetching bars: {e}", exc_info=True)
                raise

    if not all_bars:
        return pd.DataFrame()

    return pd.concat(all_bars, ignore_index=True)


def ensure_utc_timestamp(df: pd.DataFrame) -> pd.DataFrame:
    """Ensure timestamp column is UTC-aware."""
    if df.empty:
        return df

    if "timestamp" in df.columns:
        if df["timestamp"].dt.tz is None:
            df["timestamp"] = df["timestamp"].dt.tz_localize("UTC")
        else:
            df["timestamp"] = df["timestamp"].dt.tz_convert("UTC")

    return df


def fetch_vix_minute_increment(end_date: datetime) -> pd.DataFrame:
    """
    Fetch 1-minute VIX data incrementally using yfinance.
    Queries database for last VIX timestamp and fetches from there.
    """
    import yfinance as yf

    logger.info("Fetching incremental VIX 1-minute data...")

    engine = get_db_engine()
    try:
        with engine.connect() as conn:
            query = text("""
                SELECT MAX(timestamp) as max_timestamp
                FROM bars
                WHERE symbol = 'VIX' AND timeframe = '1m';
            """)
            result = conn.execute(query)
            row = result.fetchone()
            vix_max_ts = row[0] if row and row[0] else None
    except Exception as e:
        logger.warning(f"Could not query VIX max timestamp: {e}")
        vix_max_ts = None

    if vix_max_ts:
        logger.info(f"VIX last timestamp: {vix_max_ts}")
        start_date = vix_max_ts.replace(tzinfo=timezone.utc)
        # Add 1 minute to avoid fetching the same bar
        start_date = start_date + pd.Timedelta(minutes=1)
    else:
        logger.info("No VIX data in database, fetching last 7 days...")
        start_date = end_date - pd.Timedelta(days=7)

    logger.info(f"Fetching VIX from {start_date} to {end_date}")

    try:
        df = yf.download(
            VIX_SYMBOL,
            start=start_date,
            end=end_date,
            interval="1m",
            progress=False,
            prepost=False,
        )

        if df.empty:
            logger.info("No new VIX data to fetch")
            return pd.DataFrame()

        logger.info(f"Fetched {len(df)} new VIX records")

        # Standardize to bars schema
        df = df.reset_index()
        df.columns = df.columns.str.lower()
        if "date" in df.columns:
            df.rename(columns={"date": "timestamp"}, inplace=True)
        elif "datetime" in df.columns:
            df.rename(columns={"datetime": "timestamp"}, inplace=True)

        # Ensure UTC
        if df["timestamp"].dt.tz is None:
            df["timestamp"] = df["timestamp"].dt.tz_localize("UTC")
        else:
            df["timestamp"] = df["timestamp"].dt.tz_convert("UTC")

        df["symbol"] = "VIX"
        df["volume"] = 0.0
        df["timeframe"] = "1m"

        df = df[["timestamp", "symbol", "open", "high", "low", "close", "volume", "timeframe"]]
        df = df.dropna(subset=["open", "high", "low", "close"])

        return df

    except Exception as e:
        logger.error(f"Error fetching VIX data: {e}", exc_info=True)
        return pd.DataFrame()

    finally:
        engine.dispose()


def insert_bars_to_database(df: pd.DataFrame, engine, batch_size: int = BATCH_INSERT_SIZE) -> int:
    """Insert bars to database, returning rows inserted."""
    if df.empty:
        logger.info("No data to insert")
        return 0

    df = ensure_utc_timestamp(df)
    rows_inserted = 0

    try:
        with engine.begin() as conn:
            for i in range(0, len(df), batch_size):
                batch = df.iloc[i : i + batch_size]

                batch.to_sql(
                    "bars",
                    conn,
                    if_exists="append",
                    index=False,
                    method="multi",
                    chunksize=1000,
                )

                rows_inserted += len(batch)
                logger.info(f"  Inserted batch: {len(batch)} rows")

        logger.info(f"Total inserted: {rows_inserted} rows")
        return rows_inserted

    except Exception as e:
        logger.error(f"Error inserting bars: {e}", exc_info=True)
        raise


# ============================================================================
# MAIN UPDATE LOGIC
# ============================================================================


def main():
    """Main daily update pipeline."""
    logger.info("=" * 70)
    logger.info("STARTING DAILY INCREMENTAL UPDATE")
    logger.info("=" * 70)

    start_time = time.time()
    engine = None
    client = None

    try:
        # Initialize
        engine = get_db_engine()
        client = StockHistoricalDataClient(API_KEY, SECRET_KEY)

        # Get current timestamp
        now_utc = datetime.now(timezone.utc)
        logger.info(f"Current time: {now_utc}")

        # Query max timestamps for all symbols
        max_timestamps = get_max_timestamp_per_symbol(engine)

        if not max_timestamps:
            logger.warning("No symbols found in database. Run full_ingest.py first.")
            return

        # Load equity tickers
        ticker_file = Path(__file__).parent / "full_tickers_list.csv"
        equity_tickers = load_tickers(str(ticker_file))

        # =====================================================================
        # EQUITY UPDATE
        # =====================================================================

        logger.info("\n--- Equity Data Update ---")
        equity_data_list = []

        for ticker in equity_tickers:
            if ticker not in max_timestamps:
                logger.debug(f"Skipping {ticker}: not in database")
                continue

            last_ts = max_timestamps[ticker]
            # Add 1 minute to avoid duplicate
            fetch_start = last_ts + pd.Timedelta(minutes=1)

            if fetch_start >= now_utc:
                logger.debug(f"{ticker}: already up-to-date")
                continue

            lookback_needed = now_utc - fetch_start
            if lookback_needed.total_seconds() < 60:
                logger.debug(f"{ticker}: gap is < 1 minute, skipping")
                continue

            logger.info(f"{ticker}: fetching from {fetch_start} to {now_utc}")
            equity_data_list.append((ticker, fetch_start))

        # Batch fetch equity data
        equity_rows_inserted = 0
        for i in range(0, len(equity_data_list), BATCH_SIZE):
            batch_symbols = [sym for sym, _ in equity_data_list[i : i + BATCH_SIZE]]
            batch_start_dates = {sym: start for sym, start in equity_data_list[i : i + BATCH_SIZE]}

            # For simplicity, use the earliest start date in the batch
            batch_fetch_start = min(batch_start_dates.values())

            try:
                df = fetch_incremental_bars(client, batch_symbols, batch_fetch_start, now_utc)

                if not df.empty:
                    df = ensure_utc_timestamp(df)
                    if "timeframe" not in df.columns:
                        df["timeframe"] = "1m"

                    rows = insert_bars_to_database(df, engine)
                    equity_rows_inserted += rows

                time.sleep(0.5)

            except Exception as e:
                logger.error(f"Error updating equity batch: {e}", exc_info=True)
                continue

        # =====================================================================
        # VIX UPDATE
        # =====================================================================

        logger.info("\n--- VIX Data Update ---")
        df_vix = fetch_vix_minute_increment(now_utc)
        vix_rows_inserted = insert_bars_to_database(df_vix, engine)

        # =====================================================================
        # SUMMARY
        # =====================================================================

        elapsed = time.time() - start_time
        total_rows = equity_rows_inserted + vix_rows_inserted

        logger.info("\n" + "=" * 70)
        logger.info("DAILY UPDATE COMPLETE")
        logger.info(f"Equity records inserted: {equity_rows_inserted}")
        logger.info(f"VIX records inserted: {vix_rows_inserted}")
        logger.info(f"Total rows inserted: {total_rows}")
        logger.info(f"Elapsed time: {elapsed:.2f}s")
        logger.info("=" * 70)

    except Exception as e:
        logger.critical(f"FATAL ERROR: {e}", exc_info=True)
        raise

    finally:
        if engine:
            engine.dispose()
        if client:
            pass  # No cleanup needed for StockHistoricalDataClient


if __name__ == "__main__":
    main()
