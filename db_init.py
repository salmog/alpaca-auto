#!/usr/bin/env python3
"""
Database Initialization & Schema Validation
=============================================
Connects to TimescaleDB and verifies the 'bars' hypertable exists with correct schema.
Creates the table if it doesn't exist. Validates indexes and permissions.
"""

import logging
from sqlalchemy import create_engine, text, inspect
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
        logging.FileHandler("/root/alpaca_ingest/db_init.log"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)


# ============================================================================
# DATABASE INITIALIZATION
# ============================================================================


def get_db_engine():
    """Create engine with minimal pooling for initialization."""
    return create_engine(
        DATABASE_URL,
        poolclass=NullPool,
        echo=False,
        connect_args={"connect_timeout": 10},
    )


def check_timescaledb_installed(engine) -> bool:
    """Verify TimescaleDB extension is installed."""
    logger.info("Checking TimescaleDB extension...")
    try:
        with engine.connect() as conn:
            result = conn.execute(text("SELECT extname FROM pg_extension WHERE extname='timescaledb';"))
            if result.fetchone():
                logger.info("✓ TimescaleDB extension is installed")
                return True
            else:
                logger.warning("✗ TimescaleDB extension NOT found")
                return False
    except Exception as e:
        logger.error(f"Error checking TimescaleDB: {e}")
        return False


def create_hypertable_if_not_exists(engine) -> bool:
    """Create the bars hypertable if it doesn't exist."""
    logger.info("Checking bars table...")

    try:
        with engine.begin() as conn:
            # Check if table exists
            inspector = inspect(conn)
            tables = inspector.get_table_names()

            if "bars" in tables:
                logger.info("✓ bars table already exists")
                return True

            # Create the hypertable
            logger.info("Creating bars hypertable...")

            create_table_sql = """
            CREATE TABLE IF NOT EXISTS bars (
                timestamp TIMESTAMPTZ NOT NULL,
                symbol TEXT NOT NULL,
                open FLOAT NOT NULL,
                high FLOAT NOT NULL,
                low FLOAT NOT NULL,
                close FLOAT NOT NULL,
                volume FLOAT NOT NULL,
                timeframe TEXT NOT NULL,
                created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
            );
            """

            conn.execute(text(create_table_sql))
            logger.info("✓ Created bars table")

            # Convert to hypertable (idempotent in TimescaleDB)
            hypertable_sql = """
            SELECT create_hypertable(
                'bars',
                by_range('timestamp'),
                if_not_exists => TRUE
            );
            """

            result = conn.execute(text(hypertable_sql))
            logger.info("✓ Hypertable created/verified")

            return True

    except Exception as e:
        logger.error(f"Error creating hypertable: {e}", exc_info=True)
        return False


def create_indexes_if_not_exist(engine) -> bool:
    """Create composite index on (symbol, timestamp DESC) if it doesn't exist."""
    logger.info("Checking indexes...")

    try:
        with engine.begin() as conn:
            # Check existing indexes
            inspector = inspect(conn)
            indexes = inspector.get_indexes("bars")
            index_names = [idx["name"] for idx in indexes]

            if "idx_bars_symbol_timestamp" in index_names:
                logger.info("✓ Composite index (symbol, timestamp DESC) already exists")
                return True

            # Create the index
            logger.info("Creating composite index on (symbol, timestamp DESC)...")

            create_index_sql = """
            CREATE INDEX IF NOT EXISTS idx_bars_symbol_timestamp 
            ON bars (symbol, timestamp DESC);
            """

            conn.execute(text(create_index_sql))
            logger.info("✓ Composite index created")

            return True

    except Exception as e:
        logger.error(f"Error creating indexes: {e}", exc_info=True)
        return False


def verify_schema(engine) -> bool:
    """Verify the bars table has the correct schema."""
    logger.info("Verifying schema...")

    try:
        with engine.connect() as conn:
            inspector = inspect(conn)
            columns = {col["name"]: col["type"] for col in inspector.get_columns("bars")}

            expected_columns = [
                "timestamp",
                "symbol",
                "open",
                "high",
                "low",
                "close",
                "volume",
                "timeframe",
            ]

            missing = set(expected_columns) - set(columns.keys())
            if missing:
                logger.error(f"✗ Missing columns: {missing}")
                return False

            logger.info(f"✓ Schema verified. Columns: {list(columns.keys())}")
            return True

    except Exception as e:
        logger.error(f"Error verifying schema: {e}", exc_info=True)
        return False


def get_table_stats(engine) -> dict:
    """Get row count and timestamp range for the bars table."""
    logger.info("Collecting table statistics...")

    try:
        with engine.connect() as conn:
            query = text("""
            SELECT 
                COUNT(*) as total_rows,
                MIN(timestamp) as earliest_timestamp,
                MAX(timestamp) as latest_timestamp,
                COUNT(DISTINCT symbol) as unique_symbols
            FROM bars;
            """)

            result = conn.execute(query).fetchone()
            stats = {
                "total_rows": result[0],
                "earliest_timestamp": result[1],
                "latest_timestamp": result[2],
                "unique_symbols": result[3],
            }

            logger.info(f"✓ Table statistics:")
            logger.info(f"    Total rows: {stats['total_rows']:,}")
            logger.info(f"    Unique symbols: {stats['unique_symbols']}")
            logger.info(f"    Date range: {stats['earliest_timestamp']} to {stats['latest_timestamp']}")

            return stats

    except Exception as e:
        logger.error(f"Error getting table statistics: {e}", exc_info=True)
        return {}


# ============================================================================
# MAIN INITIALIZATION
# ============================================================================


def main():
    """Main initialization pipeline."""
    logger.info("=" * 70)
    logger.info("DATABASE INITIALIZATION & SCHEMA VALIDATION")
    logger.info("=" * 70)

    engine = None

    try:
        engine = get_db_engine()
        logger.info(f"Connecting to {DATABASE_URL}...")

        # Test connection
        with engine.connect() as conn:
            conn.execute(text("SELECT 1;"))
        logger.info("✓ Database connection successful")

        # Check TimescaleDB
        if not check_timescaledb_installed(engine):
            logger.error("FATAL: TimescaleDB extension is required but not installed")
            return False

        # Create hypertable
        if not create_hypertable_if_not_exists(engine):
            logger.error("FATAL: Could not create hypertable")
            return False

        # Create indexes
        if not create_indexes_if_not_exist(engine):
            logger.error("FATAL: Could not create indexes")
            return False

        # Verify schema
        if not verify_schema(engine):
            logger.error("FATAL: Schema verification failed")
            return False

        # Get stats
        stats = get_table_stats(engine)

        logger.info("\n" + "=" * 70)
        logger.info("INITIALIZATION COMPLETE ✓")
        logger.info("=" * 70)
        logger.info(f"Ready to ingest data. Current table state:")
        logger.info(f"  - Total rows: {stats.get('total_rows', 'N/A'):,}")
        logger.info(f"  - Unique symbols: {stats.get('unique_symbols', 'N/A')}")
        logger.info("=" * 70)

        return True

    except Exception as e:
        logger.critical(f"FATAL ERROR: {e}", exc_info=True)
        return False

    finally:
        if engine:
            engine.dispose()


if __name__ == "__main__":
    success = main()
    exit(0 if success else 1)
