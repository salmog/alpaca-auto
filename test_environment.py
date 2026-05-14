#!/usr/bin/env python3
"""
Pre-Flight Health Check & Environment Validation
=================================================
Tests all components before running the full ingestion pipeline.
Verifies: Dependencies, Database, API connectivity, and Filesystem.
"""

import logging
import sys
from pathlib import Path
from datetime import datetime, timezone

# ============================================================================
# CONFIGURATION
# ============================================================================

DATABASE_URL = "postgresql://postgres@127.0.0.1:5432/alpaca_data"
API_KEY = "PKURH6ZQDRD5ZEYXHD4UOY2XTR"
    SECRET_KEY = "43xDELE2h3ZXn55fdqYZ9TaWnGJoMZMvcjusf2Kiz1Hz"
    BASE_URL = "https://paper-api.alpaca.markets"

# ============================================================================
# LOGGING SETUP
# ============================================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)


# ============================================================================
# VALIDATION FUNCTIONS
# ============================================================================


def check_python_version() -> bool:
    """Check Python version (3.9+)."""
    logger.info(f"Checking Python version: {sys.version.split()[0]}")
    
    version = sys.version_info
    if version.major >= 3 and version.minor >= 9:
        logger.info("✓ Python version OK (3.9+)")
        return True
    else:
        logger.error(f"✗ Python {version.major}.{version.minor} is too old (need 3.9+)")
        return False


def check_dependencies() -> bool:
    """Check all required packages are installed."""
    logger.info("Checking Python dependencies...")
    
    required_packages = {
        "alpaca": "alpaca-py",
        "pandas": "pandas",
        "sqlalchemy": "sqlalchemy",
        "psycopg2": "psycopg2-binary",
        "yfinance": "yfinance",
    }
    
    missing = []
    for import_name, package_name in required_packages.items():
        try:
            __import__(import_name)
            logger.info(f"  ✓ {package_name}")
        except ImportError:
            logger.error(f"  ✗ {package_name} NOT installed")
            missing.append(package_name)
    
    if missing:
        logger.error(f"Missing packages: {', '.join(missing)}")
        logger.error(f"Install with: pip install {' '.join(missing)}")
        return False
    
    logger.info("✓ All dependencies installed")
    return True


def check_database_connectivity() -> bool:
    """Check PostgreSQL connectivity."""
    logger.info(f"Checking database connectivity: {DATABASE_URL}")
    
    try:
        from sqlalchemy import create_engine, text
        
        engine = create_engine(DATABASE_URL, echo=False, connect_args={"connect_timeout": 5})
        with engine.connect() as conn:
            result = conn.execute(text("SELECT 1;"))
            result.fetchone()
        
        logger.info("✓ Database connection successful")
        return True
    
    except Exception as e:
        logger.error(f"✗ Database connection failed: {e}")
        logger.info("  - Check: Is PostgreSQL running?")
        logger.info("  - Check: Is the database 'alpaca_data' created?")
        logger.info("  - Try: sudo systemctl start postgresql")
        return False


def check_timescaledb_extension() -> bool:
    """Check if TimescaleDB extension is installed."""
    logger.info("Checking TimescaleDB extension...")
    
    try:
        from sqlalchemy import create_engine, text
        
        engine = create_engine(DATABASE_URL, echo=False)
        with engine.connect() as conn:
            result = conn.execute(text(
                "SELECT extname FROM pg_extension WHERE extname = 'timescaledb';"
            ))
            if result.fetchone():
                logger.info("✓ TimescaleDB extension is installed")
                return True
            else:
                logger.error("✗ TimescaleDB extension NOT installed")
                logger.info("  - Try: CREATE EXTENSION IF NOT EXISTS timescaledb CASCADE;")
                return False
    
    except Exception as e:
        logger.error(f"✗ Error checking TimescaleDB: {e}")
        return False


def check_alpaca_api() -> bool:
    """Check Alpaca API connectivity."""
    logger.info("Checking Alpaca API connectivity...")
    
    try:
        from alpaca.data import StockHistoricalDataClient, StockBarsRequest, TimeFrame
        
        client = StockHistoricalDataClient(API_KEY, SECRET_KEY)
        logger.info("✓ Alpaca API client initialized")
        
        # Try a small request
        from datetime import timedelta
        
        now = datetime.now(timezone.utc)
        start = now - timedelta(days=1)
        
        request = StockBarsRequest(
            symbol_or_symbols=["AAPL"],
            timeframe=TimeFrame.Minute,
            start=start,
            end=now,
            limit=1,
        )
        
        bars = client.get_stock_bars(request)
        logger.info(f"✓ Alpaca API test request successful ({len(bars.df)} bars)")
        return True
    
    except Exception as e:
        logger.error(f"✗ Alpaca API test failed: {e}")
        logger.info(f"  - Check: Is API_KEY correct? (current: {API_KEY[:10]}...)")
        logger.info(f"  - Check: Is SECRET_KEY correct?")
        return False


def check_yfinance_api() -> bool:
    """Check yfinance connectivity."""
    logger.info("Checking yfinance connectivity...")
    
    try:
        import yfinance as yf
        from datetime import timedelta
        
        now = datetime.now(timezone.utc)
        start = now - timedelta(days=1)
        
        df = yf.download("^VIX", start=start, end=now, interval="1d", progress=False)
        logger.info(f"✓ yfinance test request successful ({len(df)} records)")
        return True
    
    except Exception as e:
        logger.error(f"✗ yfinance test failed: {e}")
        logger.info("  - This may be a transient network error. Try again later.")
        return False


def check_file_permissions() -> bool:
    """Check write permissions in working directory."""
    logger.info("Checking file permissions...")
    
    work_dir = Path("/root/alpaca_ingest")
    
    try:
        # Check if working directory exists
        if not work_dir.exists():
            logger.error(f"✗ Working directory not found: {work_dir}")
            return False
        
        # Try to write a test file
        test_file = work_dir / ".permission_test"
        test_file.write_text("test")
        test_file.unlink()
        
        logger.info(f"✓ Write permissions OK in {work_dir}")
        return True
    
    except Exception as e:
        logger.error(f"✗ Permission check failed: {e}")
        logger.info(f"  - Try: sudo chown -R root:root {work_dir}")
        return False


def check_csv_file() -> bool:
    """Check if ticker CSV file exists and is readable."""
    logger.info("Checking ticker CSV file...")
    
    csv_file = Path("/root/alpaca_ingest/full_tickers_list.csv")
    
    try:
        if not csv_file.exists():
            logger.error(f"✗ CSV file not found: {csv_file}")
            return False
        
        import pandas as pd
        df = pd.read_csv(csv_file)
        
        if "Ticker" not in df.columns:
            logger.error(f"✗ CSV file missing 'Ticker' column")
            return False
        
        ticker_count = len(df)
        logger.info(f"✓ CSV file OK ({ticker_count} tickers)")
        return True
    
    except Exception as e:
        logger.error(f"✗ CSV file error: {e}")
        return False


def check_disk_space() -> bool:
    """Check available disk space (need at least 50GB for full ingest)."""
    logger.info("Checking disk space...")
    
    try:
        import shutil
        
        stat = shutil.disk_usage("/root/alpaca_ingest")
        free_gb = stat.free / (1024 ** 3)
        
        if free_gb < 50:
            logger.warning(f"⚠ Low disk space: only {free_gb:.1f} GB free (need ~50 GB)")
            return False
        
        logger.info(f"✓ Disk space OK ({free_gb:.1f} GB free)")
        return True
    
    except Exception as e:
        logger.error(f"✗ Disk space check failed: {e}")
        return False


def check_scripts_exist() -> bool:
    """Check if all required scripts exist."""
    logger.info("Checking required scripts...")
    
    required_scripts = [
        "full_ingest.py",
        "vix_init.py",
        "daily_update.py",
        "db_init.py",
        "validate_data.py",
        "monitor.py",
    ]
    
    work_dir = Path("/root/alpaca_ingest")
    missing = []
    
    for script in required_scripts:
        script_path = work_dir / script
        if script_path.exists():
            logger.info(f"  ✓ {script}")
        else:
            logger.error(f"  ✗ {script} NOT found")
            missing.append(script)
    
    if missing:
        logger.error(f"Missing scripts: {', '.join(missing)}")
        return False
    
    logger.info("✓ All scripts present")
    return True


# ============================================================================
# MAIN PRE-FLIGHT CHECK
# ============================================================================


def main():
    """Run all pre-flight checks."""
    logger.info("=" * 70)
    logger.info("PRE-FLIGHT HEALTH CHECK & ENVIRONMENT VALIDATION")
    logger.info("=" * 70)
    
    checks = [
        ("Python Version", check_python_version),
        ("Python Dependencies", check_dependencies),
        ("File Permissions", check_file_permissions),
        ("Ticker CSV File", check_csv_file),
        ("Disk Space", check_disk_space),
        ("Scripts Exist", check_scripts_exist),
        ("Database Connectivity", check_database_connectivity),
        ("TimescaleDB Extension", check_timescaledb_extension),
        ("Alpaca API", check_alpaca_api),
        ("yfinance API", check_yfinance_api),
    ]
    
    results = {}
    for check_name, check_func in checks:
        logger.info("")
        try:
            result = check_func()
            results[check_name] = result
        except Exception as e:
            logger.error(f"✗ {check_name} check crashed: {e}")
            results[check_name] = False
    
    # Summary
    logger.info("\n" + "=" * 70)
    logger.info("SUMMARY")
    logger.info("=" * 70)
    
    passed = sum(1 for v in results.values() if v)
    total = len(results)
    
    for check_name, result in results.items():
        status = "✓ PASS" if result else "✗ FAIL"
        logger.info(f"{status:8} | {check_name}")
    
    logger.info("=" * 70)
    logger.info(f"Result: {passed}/{total} checks passed")
    logger.info("=" * 70)
    
    if passed == total:
        logger.info("\n✓ ALL CHECKS PASSED - Ready to run full_ingest.py!")
        logger.info("\nNext steps:")
        logger.info("  1. python db_init.py              # Initialize database")
        logger.info("  2. python full_ingest.py          # Load 7-year equity data (4-8 hours)")
        logger.info("  3. python vix_init.py             # Load VIX data (5-15 minutes)")
        logger.info("  4. python validate_data.py        # Validate results")
        logger.info("  5. Deploy systemd timer (see SETUP_GUIDE.md)")
        return True
    else:
        logger.error(f"\n✗ CHECKS FAILED - Fix {total - passed} issue(s) above")
        logger.error("\nRefer to error messages above for troubleshooting steps.")
        return False


if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
