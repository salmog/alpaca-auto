#!/usr/bin/env python3
"""
Data Validation & Quality Checks
=================================
Validates the bars table for:
- Duplicate bars (same symbol, timestamp, timeframe)
- Gaps in time series (missing bars)
- OHLC validation (open <= high, low <= close, etc.)
- Volume anomalies
- Timestamp chronology
"""

import logging
from datetime import datetime, timezone
from collections import defaultdict

import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

# ============================================================================
# CONFIGURATION
# ============================================================================

DATABASE_URL = "postgresql://postgres@127.0.0.1:5432/alpaca_data"

# ============================================================================
# LOGGING SETUP
# ============================================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler("/root/alpaca_ingest/validation.log"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)


# ============================================================================
# VALIDATION FUNCTIONS
# ============================================================================


def get_db_engine():
    """Create database engine."""
    return create_engine(
        DATABASE_URL,
        poolclass=NullPool,
        echo=False,
        connect_args={"connect_timeout": 10},
    )


def check_duplicates(engine) -> dict:
    """Check for duplicate bars (same symbol, timestamp, timeframe)."""
    logger.info("Checking for duplicate bars...")

    try:
        with engine.connect() as conn:
            query = text("""
            SELECT symbol, timestamp, timeframe, COUNT(*) as cnt
            FROM bars
            GROUP BY symbol, timestamp, timeframe
            HAVING COUNT(*) > 1
            ORDER BY cnt DESC;
            """)

            result = conn.execute(query).fetchall()

            if not result:
                logger.info("✓ No duplicates found")
                return {"duplicates_found": 0, "details": []}

            duplicates = []
            for symbol, ts, tf, count in result:
                duplicates.append({"symbol": symbol, "timestamp": ts, "timeframe": tf, "count": count})
                logger.warning(f"  {symbol} @ {ts} ({tf}): {count} copies")

            logger.error(f"✗ Found {len(duplicates)} duplicate groups")
            return {"duplicates_found": len(duplicates), "details": duplicates}

    except Exception as e:
        logger.error(f"Error checking duplicates: {e}", exc_info=True)
        return {"error": str(e)}


def check_ohlc_validity(engine) -> dict:
    """Validate OHLC relationships (open <= high, high >= low >= close, etc.)."""
    logger.info("Validating OHLC relationships...")

    try:
        with engine.connect() as conn:
            query = text("""
            SELECT 
                symbol, timestamp, timeframe,
                open, high, low, close
            FROM bars
            WHERE 
                NOT (high >= open AND high >= low AND high >= close AND low <= open AND low <= close)
                OR high IS NULL OR low IS NULL
            LIMIT 100;
            """)

            result = conn.execute(query).fetchall()

            if not result:
                logger.info("✓ All OHLC values are valid")
                return {"invalid_ohlc_count": 0, "sample": []}

            invalid = []
            for row in result:
                invalid.append({
                    "symbol": row[0],
                    "timestamp": row[1],
                    "timeframe": row[2],
                    "open": row[3],
                    "high": row[4],
                    "low": row[5],
                    "close": row[6],
                })

            logger.error(f"✗ Found {len(invalid)} rows with invalid OHLC")
            return {"invalid_ohlc_count": len(invalid), "sample": invalid}

    except Exception as e:
        logger.error(f"Error checking OHLC: {e}", exc_info=True)
        return {"error": str(e)}


def check_timestamp_chronology(engine) -> dict:
    """Check that timestamps are in chronological order per symbol."""
    logger.info("Checking timestamp chronology per symbol...")

    try:
        with engine.connect() as conn:
            query = text("""
            WITH ordered_bars AS (
                SELECT 
                    symbol, timeframe, timestamp,
                    LAG(timestamp) OVER (PARTITION BY symbol, timeframe ORDER BY timestamp) as prev_timestamp
                FROM bars
                WHERE timestamp IS NOT NULL
            )
            SELECT DISTINCT symbol, timeframe
            FROM ordered_bars
            WHERE prev_timestamp > timestamp
            LIMIT 50;
            """)

            result = conn.execute(query).fetchall()

            if not result:
                logger.info("✓ Timestamps are in correct chronological order")
                return {"chronology_issues": 0, "symbols_affected": []}

            symbols_affected = list(set([row[0] for row in result]))
            logger.error(f"✗ Found {len(symbols_affected)} symbols with out-of-order timestamps")
            for symbol in symbols_affected[:10]:
                logger.error(f"  - {symbol}")

            return {"chronology_issues": len(symbols_affected), "symbols_affected": symbols_affected}

    except Exception as e:
        logger.error(f"Error checking chronology: {e}", exc_info=True)
        return {"error": str(e)}


def check_data_gaps(engine, timeframe: str = "1m") -> dict:
    """
    Detect gaps in time series for 1-minute bars.
    Expected: consecutive minutes with no gaps.
    """
    logger.info(f"Checking for data gaps ({timeframe} bars)...")

    try:
        with engine.connect() as conn:
            # Get symbols
            query = text(f"SELECT DISTINCT symbol FROM bars WHERE timeframe = '{timeframe}' LIMIT 20;")
            symbols = [row[0] for row in conn.execute(query).fetchall()]

            gaps_by_symbol = {}

            for symbol in symbols:
                # Get bars for this symbol
                query = text(f"""
                SELECT timestamp 
                FROM bars 
                WHERE symbol = '{symbol}' AND timeframe = '{timeframe}'
                ORDER BY timestamp ASC
                LIMIT 10000;
                """)

                timestamps = [row[0] for row in conn.execute(query).fetchall()]

                if len(timestamps) < 2:
                    continue

                # Check for gaps (expected gap: 1 minute)
                gaps = []
                for i in range(1, len(timestamps)):
                    time_diff = (timestamps[i] - timestamps[i - 1]).total_seconds()
                    if time_diff > 60:  # More than 1 minute
                        gaps.append({
                            "after": timestamps[i - 1],
                            "before": timestamps[i],
                            "gap_minutes": time_diff / 60,
                        })

                if gaps:
                    gaps_by_symbol[symbol] = gaps

            if not gaps_by_symbol:
                logger.info("✓ No significant gaps detected")
                return {"gaps_found": 0, "symbols_with_gaps": []}

            logger.warning(f"✗ Found gaps in {len(gaps_by_symbol)} symbols")
            for symbol, gaps in list(gaps_by_symbol.items())[:5]:
                logger.warning(f"  {symbol}: {len(gaps)} gaps (largest: {max(g['gap_minutes'] for g in gaps):.1f} min)")

            return {
                "gaps_found": sum(len(gaps) for gaps in gaps_by_symbol.values()),
                "symbols_with_gaps": list(gaps_by_symbol.keys()),
                "sample": {list(gaps_by_symbol.keys())[0]: gaps_by_symbol[list(gaps_by_symbol.keys())[0]][:3]}
                if gaps_by_symbol
                else {},
            }

    except Exception as e:
        logger.error(f"Error checking gaps: {e}", exc_info=True)
        return {"error": str(e)}


def check_volume_anomalies(engine) -> dict:
    """Detect unusual volume patterns (zero volume for non-VIX tickers)."""
    logger.info("Checking for volume anomalies...")

    try:
        with engine.connect() as conn:
            query = text("""
            SELECT symbol, COUNT(*) as zero_volume_count, COUNT(*) * 100.0 / (
                SELECT COUNT(*) FROM bars WHERE symbol = b.symbol
            ) as percentage
            FROM bars b
            WHERE volume = 0 AND symbol != 'VIX'
            GROUP BY symbol
            HAVING COUNT(*) > 0
            ORDER BY percentage DESC
            LIMIT 20;
            """)

            result = conn.execute(query).fetchall()

            if not result:
                logger.info("✓ No volume anomalies detected")
                return {"anomalies_found": 0, "details": []}

            anomalies = []
            for symbol, count, percentage in result:
                anomalies.append({"symbol": symbol, "zero_volume_count": count, "percentage": percentage})
                if percentage > 10:
                    logger.warning(f"  {symbol}: {percentage:.1f}% zero-volume bars")

            logger.warning(f"✗ Found {len(anomalies)} symbols with volume anomalies")
            return {"anomalies_found": len(anomalies), "details": anomalies}

    except Exception as e:
        logger.error(f"Error checking volume: {e}", exc_info=True)
        return {"error": str(e)}


def get_data_summary(engine) -> dict:
    """Get comprehensive summary of data in the database."""
    logger.info("Generating data summary...")

    try:
        with engine.connect() as conn:
            # Overall stats
            overall_query = text("""
            SELECT 
                COUNT(*) as total_rows,
                COUNT(DISTINCT symbol) as unique_symbols,
                MIN(timestamp) as earliest_timestamp,
                MAX(timestamp) as latest_timestamp,
                COUNT(DISTINCT timeframe) as timeframe_count
            FROM bars;
            """)

            overall = conn.execute(overall_query).fetchone()

            # Per-symbol stats
            symbol_query = text("""
            SELECT 
                symbol, 
                COUNT(*) as row_count,
                MIN(timestamp) as first_bar,
                MAX(timestamp) as last_bar,
                COUNT(DISTINCT timeframe) as timeframes
            FROM bars
            GROUP BY symbol
            ORDER BY row_count DESC
            LIMIT 30;
            """)

            symbols = conn.execute(symbol_query).fetchall()

            summary = {
                "total_rows": overall[0],
                "unique_symbols": overall[1],
                "earliest_timestamp": overall[2],
                "latest_timestamp": overall[3],
                "timeframe_count": overall[4],
                "top_symbols": [
                    {
                        "symbol": s[0],
                        "rows": s[1],
                        "first_bar": s[2],
                        "last_bar": s[3],
                        "timeframes": s[4],
                    }
                    for s in symbols
                ],
            }

            logger.info(f"✓ Data Summary:")
            logger.info(f"    Total rows: {summary['total_rows']:,}")
            logger.info(f"    Unique symbols: {summary['unique_symbols']}")
            logger.info(f"    Date range: {summary['earliest_timestamp']} to {summary['latest_timestamp']}")
            logger.info(f"    Timeframe types: {summary['timeframe_count']}")

            return summary

    except Exception as e:
        logger.error(f"Error generating summary: {e}", exc_info=True)
        return {"error": str(e)}


# ============================================================================
# MAIN VALIDATION
# ============================================================================


def main():
    """Main validation pipeline."""
    logger.info("=" * 70)
    logger.info("DATA VALIDATION & QUALITY CHECKS")
    logger.info("=" * 70)

    engine = None

    try:
        engine = get_db_engine()

        # Test connection
        with engine.connect() as conn:
            conn.execute(text("SELECT 1;"))
        logger.info("✓ Database connection successful\n")

        # Run all validations
        results = {
            "duplicates": check_duplicates(engine),
            "ohlc": check_ohlc_validity(engine),
            "chronology": check_timestamp_chronology(engine),
            "gaps": check_data_gaps(engine),
            "volume": check_volume_anomalies(engine),
            "summary": get_data_summary(engine),
        }

        # Summary report
        logger.info("\n" + "=" * 70)
        logger.info("VALIDATION SUMMARY")
        logger.info("=" * 70)

        issues_found = 0
        for check_name, result in results.items():
            if check_name == "summary":
                continue

            if isinstance(result, dict) and "error" in result:
                logger.error(f"{check_name.upper()}: ERROR - {result['error']}")
                issues_found += 1
            else:
                # Extract issue count
                issue_key = None
                if check_name == "duplicates":
                    issue_key = "duplicates_found"
                elif check_name == "ohlc":
                    issue_key = "invalid_ohlc_count"
                elif check_name == "chronology":
                    issue_key = "chronology_issues"
                elif check_name == "gaps":
                    issue_key = "gaps_found"
                elif check_name == "volume":
                    issue_key = "anomalies_found"

                if issue_key and result.get(issue_key, 0) > 0:
                    logger.warning(f"{check_name.upper()}: {result.get(issue_key)} issues")
                    issues_found += result.get(issue_key, 0)
                else:
                    logger.info(f"{check_name.upper()}: ✓ PASS")

        logger.info("=" * 70)
        logger.info(f"Total issues found: {issues_found}")
        logger.info("=" * 70)

        return issues_found == 0

    except Exception as e:
        logger.critical(f"FATAL ERROR: {e}", exc_info=True)
        return False

    finally:
        if engine:
            engine.dispose()


if __name__ == "__main__":
    success = main()
    exit(0 if success else 1)
