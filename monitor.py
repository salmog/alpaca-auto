#!/usr/bin/env python3
"""
Monitoring & Health Checks
===========================
Provides health check functions and metrics for:
- Database connectivity and performance
- Recent ingestion activity
- Data freshness (age of newest bar per symbol)
- Error rate tracking
- Alerting mechanism
"""

import logging
from datetime import datetime, timezone, timedelta
from pathlib import Path
import json

from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

# ============================================================================
# CONFIGURATION
# ============================================================================

DATABASE_URL = "postgresql://postgres@127.0.0.1:5432/alpaca_data"
METRICS_DIR = Path("/root/alpaca_ingest/metrics")
LOG_DIR = Path("/root/alpaca_ingest")

# ============================================================================
# LOGGING SETUP
# ============================================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler(LOG_DIR / "monitor.log"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)


# ============================================================================
# HEALTH CHECK FUNCTIONS
# ============================================================================


def get_db_engine():
    """Create database engine."""
    return create_engine(
        DATABASE_URL,
        poolclass=NullPool,
        echo=False,
        connect_args={"connect_timeout": 5},
    )


def check_database_connectivity() -> dict:
    """Check if database is accessible."""
    logger.info("Checking database connectivity...")

    try:
        engine = get_db_engine()
        with engine.connect() as conn:
            result = conn.execute(text("SELECT 1;"))
            result.fetchone()

        logger.info("✓ Database is accessible")
        return {
            "status": "healthy",
            "message": "Database connection successful",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    except Exception as e:
        logger.error(f"✗ Database connectivity failed: {e}")
        return {
            "status": "unhealthy",
            "message": f"Database connection failed: {str(e)}",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    finally:
        engine.dispose()


def check_data_freshness(engine, max_age_hours: int = 24) -> dict:
    """Check if data is recent (within max_age_hours)."""
    logger.info(f"Checking data freshness (max age: {max_age_hours} hours)...")

    try:
        with engine.connect() as conn:
            query = text("""
            SELECT 
                symbol,
                MAX(timestamp) as latest_timestamp
            FROM bars
            WHERE timeframe = '1m'
            GROUP BY symbol
            ORDER BY latest_timestamp ASC;
            """)

            result = conn.execute(query).fetchall()

            now_utc = datetime.now(timezone.utc)
            stale_symbols = []
            fresh_symbols = []

            for symbol, latest_ts in result:
                if latest_ts is None:
                    stale_symbols.append({"symbol": symbol, "last_update": None, "status": "no_data"})
                else:
                    age = now_utc - latest_ts
                    if age.total_seconds() > max_age_hours * 3600:
                        stale_symbols.append({
                            "symbol": symbol,
                            "last_update": latest_ts.isoformat(),
                            "age_hours": age.total_seconds() / 3600,
                            "status": "stale",
                        })
                    else:
                        fresh_symbols.append({
                            "symbol": symbol,
                            "last_update": latest_ts.isoformat(),
                            "age_hours": age.total_seconds() / 3600,
                        })

            status = "healthy" if not stale_symbols else "warning"
            logger.info(f"✓ Fresh symbols: {len(fresh_symbols)}, Stale: {len(stale_symbols)}")

            return {
                "status": status,
                "fresh_count": len(fresh_symbols),
                "stale_count": len(stale_symbols),
                "stale_symbols": stale_symbols[:10],  # Show first 10
                "timestamp": now_utc.isoformat(),
            }

    except Exception as e:
        logger.error(f"Error checking freshness: {e}", exc_info=True)
        return {"status": "error", "message": str(e)}


def check_ingestion_metrics(engine) -> dict:
    """Check ingestion activity over recent time windows."""
    logger.info("Collecting ingestion metrics...")

    try:
        with engine.connect() as conn:
            now_utc = datetime.now(timezone.utc)

            metrics = {
                "1_hour": 0,
                "6_hours": 0,
                "24_hours": 0,
            }

            for window_name, hours in [("1_hour", 1), ("6_hours", 6), ("24_hours", 24)]:
                cutoff = now_utc - timedelta(hours=hours)
                query = text(f"""
                SELECT COUNT(*) FROM bars 
                WHERE timestamp >= '{cutoff.isoformat()}';
                """)

                count = conn.execute(query).fetchone()[0]
                metrics[window_name] = count

            logger.info(f"✓ Ingestion metrics:")
            logger.info(f"    1 hour: {metrics['1_hour']:,} rows")
            logger.info(f"    6 hours: {metrics['6_hours']:,} rows")
            logger.info(f"    24 hours: {metrics['24_hours']:,} rows")

            return {
                "status": "healthy" if metrics["24_hours"] > 0 else "warning",
                "metrics": metrics,
                "timestamp": now_utc.isoformat(),
            }

    except Exception as e:
        logger.error(f"Error collecting metrics: {e}", exc_info=True)
        return {"status": "error", "message": str(e)}


def check_log_errors(log_file: Path, minutes: int = 60) -> dict:
    """Scan recent log file for errors."""
    logger.info(f"Checking log file for errors in past {minutes} minutes...")

    try:
        if not log_file.exists():
            logger.warning(f"Log file not found: {log_file}")
            return {"status": "warning", "message": f"Log file not found: {log_file}"}

        cutoff_time = datetime.now(timezone.utc) - timedelta(minutes=minutes)
        errors = []
        warnings = []

        with open(log_file, "r") as f:
            for line in f:
                if "ERROR" in line or "FATAL" in line:
                    errors.append(line.strip())
                elif "WARNING" in line:
                    warnings.append(line.strip())

        # Keep only recent entries
        recent_errors = errors[-20:]  # Last 20 errors
        recent_warnings = warnings[-20:]

        status = "healthy"
        if recent_errors:
            status = "warning"
        if "FATAL" in " ".join(recent_errors):
            status = "unhealthy"

        logger.info(f"✓ Log analysis: {len(recent_errors)} errors, {len(recent_warnings)} warnings")

        return {
            "status": status,
            "error_count": len(recent_errors),
            "warning_count": len(recent_warnings),
            "recent_errors": recent_errors[-5:],  # Last 5
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    except Exception as e:
        logger.error(f"Error checking logs: {e}", exc_info=True)
        return {"status": "error", "message": str(e)}


def save_metrics_snapshot(metrics: dict):
    """Save metrics snapshot to JSON file for monitoring systems."""
    METRICS_DIR.mkdir(exist_ok=True)

    try:
        snapshot_file = METRICS_DIR / "health_check.json"
        with open(snapshot_file, "w") as f:
            json.dump(metrics, f, indent=2, default=str)

        logger.info(f"✓ Metrics snapshot saved to {snapshot_file}")

    except Exception as e:
        logger.error(f"Error saving metrics: {e}", exc_info=True)


# ============================================================================
# MAIN MONITORING
# ============================================================================


def main():
    """Main health check pipeline."""
    logger.info("=" * 70)
    logger.info("HEALTH CHECK & MONITORING")
    logger.info("=" * 70)

    engine = None

    try:
        # Check database connectivity
        connectivity = check_database_connectivity()

        if connectivity["status"] != "healthy":
            logger.critical("Database is not accessible. Aborting health checks.")
            save_metrics_snapshot(connectivity)
            return False

        # Initialize engine for other checks
        engine = get_db_engine()

        # Run health checks
        checks = {
            "connectivity": connectivity,
            "data_freshness": check_data_freshness(engine, max_age_hours=24),
            "ingestion_metrics": check_ingestion_metrics(engine),
            "log_errors": check_log_errors(LOG_DIR / "daily_update.log", minutes=60),
        }

        # Overall status
        overall_status = "healthy"
        for check_name, result in checks.items():
            status = result.get("status", "unknown")
            if status == "unhealthy":
                overall_status = "unhealthy"
            elif status == "error" and overall_status != "unhealthy":
                overall_status = "warning"
            elif status == "warning" and overall_status == "healthy":
                overall_status = "warning"

        # Summary report
        logger.info("\n" + "=" * 70)
        logger.info(f"OVERALL STATUS: {overall_status.upper()}")
        logger.info("=" * 70)

        for check_name, result in checks.items():
            status = result.get("status", "unknown").upper()
            logger.info(f"{check_name.replace('_', ' ').title()}: {status}")

        # Save metrics for external monitoring
        all_results = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "overall_status": overall_status,
            "checks": checks,
        }
        save_metrics_snapshot(all_results)

        logger.info("=" * 70)

        return overall_status == "healthy"

    except Exception as e:
        logger.critical(f"FATAL ERROR: {e}", exc_info=True)
        return False

    finally:
        if engine:
            engine.dispose()


if __name__ == "__main__":
    success = main()
    exit(0 if success else 1)
