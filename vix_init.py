#!/usr/bin/env python3
"""
VIX Historical Data Ingestion (yfinance)
========================================
Fetches 7 years of daily ^VIX data and 7 days of 1-minute ^VIX data.
Cleans and standardizes to bars schema, then appends to database.
All timestamps are localized to UTC before insertion.
"""

import logging
import time
from datetime import datetime, timedelta, timezone

import pandas as pd
import yfinance as yf
from sqlalchemy import create_engine
from sqlalchemy.pool import QueuePool

# ============================================================================
# CONFIGURATION
# ============================================================================

DATABASE_URL = "postgresql://postgres@127.0.0.1:5432/alpaca_data"
VIX_SYMBOL = "^VIX"
DAILY_LOOKBACK_DAYS = 7 * 365  # ~7 years
MINUTE_LOOKBACK_DAYS = 7
BATCH_INSERT_SIZE = 5000

# ============================================================================
# LOGGING SETUP
# ============================================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler("/root/alpaca_ingest/vix_init.log"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)


# ============================================================================
# HELPER FUNCTIONS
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


def fetch_vix_daily(lookback_days: int) -> pd.DataFrame:
    """
    Fetch daily VIX data using yfinance.
    Returns DataFrame with columns matching bars schema.
    """
    logger.info(f"Fetching {lookback_days}-day daily VIX data...")

    end_date = datetime.now(timezone.utc)
    start_date = end_date - timedelta(days=lookback_days)

    try:
        df = yf.download(
            VIX_SYMBOL,
            start=start_date,
            end=end_date,
            interval="1d",
            progress=False,
            prepost=False,
        )

        if df.empty:
            logger.warning("No VIX daily data fetched")
            return pd.DataFrame()

        logger.info(f"Fetched {len(df)} daily VIX records")
        return df

    except Exception as e:
        logger.error(f"Error fetching daily VIX data: {e}", exc_info=True)
        raise


def fetch_vix_minute(lookback_days: int) -> pd.DataFrame:
    """
    Fetch 1-minute VIX data using yfinance.
    Returns DataFrame with columns matching bars schema.
    """
    logger.info(f"Fetching {lookback_days}-day 1-minute VIX data...")

    end_date = datetime.now(timezone.utc)
    start_date = end_date - timedelta(days=lookback_days)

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
            logger.warning("No VIX minute data fetched")
            return pd.DataFrame()

        logger.info(f"Fetched {len(df)} 1-minute VIX records")
        return df

    except Exception as e:
        logger.error(f"Error fetching minute VIX data: {e}", exc_info=True)
        raise


def standardize_vix_dataframe(df: pd.DataFrame, timeframe: str) -> pd.DataFrame:
    """
    Transform yfinance DataFrame to match bars schema.
    
    Expected input columns: Open, High, Low, Close, Volume (case-sensitive from yfinance)
    Output schema: timestamp, symbol, open, high, low, close, volume, timeframe
    """
    if df.empty:
        return pd.DataFrame()

    # Reset index to convert datetime index to column
    df = df.reset_index()

    # Rename columns to lowercase (yfinance returns capitalized)
    df.columns = df.columns.str.lower()

    # Rename 'date' or 'datetime' to 'timestamp'
    if "date" in df.columns:
        df.rename(columns={"date": "timestamp"}, inplace=True)
    elif "datetime" in df.columns:
        df.rename(columns={"datetime": "timestamp"}, inplace=True)

    # Ensure timestamp is UTC-aware
    if df["timestamp"].dt.tz is None:
        df["timestamp"] = df["timestamp"].dt.tz_localize("UTC")
    else:
        df["timestamp"] = df["timestamp"].dt.tz_convert("UTC")

    # Add required columns
    df["symbol"] = "VIX"
    df["volume"] = 0.0  # VIX has no volume; set to 0 per requirements
    df["timeframe"] = timeframe

    # Select and order columns to match schema
    required_columns = ["timestamp", "symbol", "open", "high", "low", "close", "volume", "timeframe"]
    df = df[required_columns]

    # Ensure data types
    df["open"] = df["open"].astype(float)
    df["high"] = df["high"].astype(float)
    df["low"] = df["low"].astype(float)
    df["close"] = df["close"].astype(float)
    df["volume"] = df["volume"].astype(float)

    # Remove any rows with NaN values
    df = df.dropna(subset=["open", "high", "low", "close"])

    logger.info(f"Standardized {len(df)} VIX records ({timeframe} timeframe)")
    return df


def insert_to_database(df: pd.DataFrame, engine, batch_size: int = BATCH_INSERT_SIZE) -> int:
    """
    Insert VIX bars into database.
    Returns number of rows inserted.
    """
    if df.empty:
        logger.warning("No data to insert")
        return 0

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
                logger.info(f"  Inserted batch {i // batch_size + 1}: {len(batch)} rows")

        logger.info(f"Successfully inserted {rows_inserted} total rows")
        return rows_inserted

    except Exception as e:
        logger.error(f"Error inserting VIX data to database: {e}", exc_info=True)
        raise


# ============================================================================
# MAIN INGESTION LOGIC
# ============================================================================


def main():
    """Main VIX ingestion pipeline."""
    logger.info("=" * 70)
    logger.info("STARTING VIX HISTORICAL DATA INGESTION")
    logger.info("=" * 70)

    start_time = time.time()
    engine = None

    try:
        # Initialize database engine
        engine = get_db_engine()
        logger.info("Database connection established")

        # Fetch and process daily VIX data
        logger.info("\n--- Daily VIX Data ---")
        df_daily = fetch_vix_daily(DAILY_LOOKBACK_DAYS)
        df_daily = standardize_vix_dataframe(df_daily, "1d")
        daily_rows = insert_to_database(df_daily, engine)

        # Fetch and process 1-minute VIX data
        logger.info("\n--- 1-Minute VIX Data ---")
        time.sleep(1)  # Small delay between API calls
        df_minute = fetch_vix_minute(MINUTE_LOOKBACK_DAYS)
        df_minute = standardize_vix_dataframe(df_minute, "1m")
        minute_rows = insert_to_database(df_minute, engine)

        # Summary
        elapsed = time.time() - start_time
        total_rows = daily_rows + minute_rows

        logger.info("\n" + "=" * 70)
        logger.info("VIX INGESTION COMPLETE")
        logger.info(f"Daily records: {daily_rows}")
        logger.info(f"Minute records: {minute_rows}")
        logger.info(f"Total rows inserted: {total_rows}")
        logger.info(f"Elapsed time: {elapsed:.2f}s")
        logger.info("=" * 70)

    except Exception as e:
        logger.critical(f"FATAL ERROR: {e}", exc_info=True)
        raise

    finally:
        if engine:
            engine.dispose()


if __name__ == "__main__":
    main()
