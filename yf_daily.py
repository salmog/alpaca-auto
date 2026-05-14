#!/usr/bin/env python3
"""
yFinance Daily / Weekly / Monthly Updater
==========================================
Runs continuously and auto-heals — fetches 1day/1week/1month for every ticker.

Two modes per ticker per timeframe:
  - BOOTSTRAP : ticker has no prior data → fetches full 7-year history
  - INCREMENTAL : ticker has prior data → fetches only new bars since last

Safe to re-run any time. ON CONFLICT DO NOTHING means re-runs are cheap.

Designed to be called:
  - On a timer (every 4-6 hours during the day)
  - On-demand by the data_monitor when staleness is detected
  - Manually for one-off fixes
"""

import logging
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import yfinance as yf
from psycopg2.extras import execute_values
from sqlalchemy import create_engine, text
from sqlalchemy.pool import QueuePool

# ── Config ────────────────────────────────────────────────────────────────────
DATABASE_URL = "postgresql://postgres@127.0.0.1:5432/alpaca_data"
TICKER_CSV   = Path("/root/alpaca_ingest/full_tickers_list.csv")
LOG_FILE     = Path("/root/alpaca_ingest/yf_daily.log")

TIMEFRAMES = [
    ("1d",  "1day"),
    ("1wk", "1week"),
    ("1mo", "1month"),
]

VIX_YF        = "^VIX"
VIX_SYMBOL    = "VIX"
BOOTSTRAP_DAYS = 7 * 365   # 7 years of history when bootstrapping
RETRY_ATTEMPTS = 3
RETRY_DELAY    = 5

# ── Logging ───────────────────────────────────────────────────────────────────
LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s %(message)s",
    handlers=[
        logging.FileHandler(str(LOG_FILE)),
        logging.StreamHandler(sys.stdout),
    ],
)
log = logging.getLogger("yf_daily")


# ── Database ──────────────────────────────────────────────────────────────────
def get_engine():
    return create_engine(
        DATABASE_URL, poolclass=QueuePool, pool_size=5, max_overflow=10,
        echo=False, connect_args={"connect_timeout": 10},
    )


def get_last_timestamps(engine, symbols: list, timeframe: str) -> dict:
    if not symbols:
        return {}
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT symbol, MAX(timestamp)
            FROM bars
            WHERE timeframe = :tf AND symbol = ANY(:syms)
            GROUP BY symbol
        """), {"tf": timeframe, "syms": symbols}).fetchall()
    return {r[0]: r[1] for r in rows}


def bulk_insert(df: pd.DataFrame, engine) -> int:
    if df.empty:
        return 0
    cols = ["timestamp", "symbol", "open", "high", "low", "close", "volume", "timeframe"]
    df = df[cols].dropna(subset=["open", "high", "low", "close"])
    if df.empty:
        return 0
    sql = """
        INSERT INTO bars (timestamp, symbol, open, high, low, close, volume, timeframe)
        VALUES %s ON CONFLICT (timestamp, symbol, timeframe) DO NOTHING
    """
    raw = engine.raw_connection()
    try:
        cur = raw.cursor()
        cur.execute("SELECT COUNT(*) FROM bars WHERE symbol = %s AND timeframe = %s",
                    (df["symbol"].iloc[0], df["timeframe"].iloc[0]))
        before = cur.fetchone()[0]
        execute_values(cur, sql, list(df.itertuples(index=False, name=None)), page_size=5000)
        cur.execute("SELECT COUNT(*) FROM bars WHERE symbol = %s AND timeframe = %s",
                    (df["symbol"].iloc[0], df["timeframe"].iloc[0]))
        after = cur.fetchone()[0]
        cur.close()
        raw.commit()
        return after - before
    except Exception:
        raw.rollback()
        raise
    finally:
        raw.close()


# ── yfinance fetch with retry ─────────────────────────────────────────────────
def fetch_yf(db_symbol: str, yf_symbol: str, interval: str,
             start: str, end: str, db_label: str) -> pd.DataFrame:
    last_err = None
    for attempt in range(1, RETRY_ATTEMPTS + 1):
        try:
            raw = yf.download(
                yf_symbol, start=start, end=end, interval=interval,
                progress=False, auto_adjust=True, actions=False,
            )
            if raw.empty:
                return pd.DataFrame()

            raw = raw.reset_index()
            if isinstance(raw.columns, pd.MultiIndex):
                raw.columns = [str(c[0]).lower() for c in raw.columns]
            else:
                raw.columns = [str(c).lower() for c in raw.columns]

            ts_col = next((c for c in raw.columns if c in ("date", "datetime", "index")), None)
            if ts_col is None:
                return pd.DataFrame()
            raw.rename(columns={ts_col: "timestamp"}, inplace=True)
            raw["timestamp"] = pd.to_datetime(raw["timestamp"])
            if raw["timestamp"].dt.tz is None:
                raw["timestamp"] = raw["timestamp"].dt.tz_localize("UTC")
            else:
                raw["timestamp"] = raw["timestamp"].dt.tz_convert("UTC")

            raw["symbol"]    = db_symbol
            raw["volume"]    = raw.get("volume", 0.0).fillna(0.0)
            raw["timeframe"] = db_label

            return raw[["timestamp", "symbol", "open", "high", "low",
                        "close", "volume", "timeframe"]]
        except Exception as e:
            last_err = e
            if attempt < RETRY_ATTEMPTS:
                time.sleep(RETRY_DELAY * attempt)

    log.warning(f"  {db_symbol} {db_label}: failed after {RETRY_ATTEMPTS} attempts — {last_err}")
    return pd.DataFrame()


# ── Main ──────────────────────────────────────────────────────────────────────
def update_one_timeframe(engine, all_symbols: list, tf_interval: str, tf_label: str,
                         today: datetime, end_str: str) -> dict:
    """Update one timeframe for all symbols. Returns stats dict."""
    log.info(f"\n── {tf_label} ─────────────────────────────────────────────")
    symbol_list = [s[0] for s in all_symbols]
    last_ts_map = get_last_timestamps(engine, symbol_list, tf_label)

    stats = {
        "bootstrapped": 0,    # tickers with no data → full backfill
        "incremented":  0,    # tickers updated with new bars
        "current":      0,    # tickers already up-to-date
        "no_data":      0,    # yfinance returned empty
        "failed":       [],   # exception during insert
        "rows_added":   0,
    }

    bootstrap_start = (today - timedelta(days=BOOTSTRAP_DAYS)).strftime("%Y-%m-%d")

    for i, (db_symbol, yf_symbol) in enumerate(all_symbols, 1):
        last = last_ts_map.get(db_symbol)

        if last is None:
            # BOOTSTRAP — ticker has no data for this timeframe
            mode      = "BOOTSTRAP"
            start_str = bootstrap_start
        else:
            if last.tzinfo is None:
                last = last.replace(tzinfo=timezone.utc)
            if last.date() >= today.date():
                stats["current"] += 1
                continue
            mode      = "INCREMENT"
            start_str = (last + timedelta(days=1)).strftime("%Y-%m-%d")

        df = fetch_yf(db_symbol, yf_symbol, tf_interval, start_str, end_str, tf_label)
        if df.empty:
            stats["no_data"] += 1
            continue

        try:
            n = bulk_insert(df, engine)
            stats["rows_added"] += n
            if mode == "BOOTSTRAP":
                stats["bootstrapped"] += 1
                log.info(f"  [{i}/{len(all_symbols)}] {db_symbol} {tf_label}: BOOTSTRAP +{n}")
            elif n > 0:
                stats["incremented"] += 1
                log.info(f"  [{i}/{len(all_symbols)}] {db_symbol} {tf_label}: +{n}")
            else:
                stats["current"] += 1
        except Exception as e:
            log.error(f"  {db_symbol} {tf_label}: insert failed — {e}")
            stats["failed"].append(f"{db_symbol}/{tf_label}")

    log.info(f"  → {tf_label}: bootstrap={stats['bootstrapped']}  "
             f"increment={stats['incremented']}  current={stats['current']}  "
             f"no_data={stats['no_data']}  failed={len(stats['failed'])}  "
             f"rows={stats['rows_added']:,}")
    return stats


def main():
    log.info("=" * 70)
    log.info(f"YF DAILY UPDATE — {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}")
    log.info("=" * 70)

    tickers_df  = pd.read_csv(TICKER_CSV)
    equity      = tickers_df["Ticker"].dropna().str.strip().tolist()
    all_symbols = [(t, t) for t in equity] + [(VIX_SYMBOL, VIX_YF)]
    log.info(f"Tickers: {len(all_symbols)}  (incl VIX)")

    today    = datetime.now(timezone.utc)
    end_str  = (today + timedelta(days=1)).strftime("%Y-%m-%d")
    engine   = get_engine()
    t0       = time.time()
    summary  = {}

    for tf_interval, tf_label in TIMEFRAMES:
        summary[tf_label] = update_one_timeframe(
            engine, all_symbols, tf_interval, tf_label, today, end_str
        )

    elapsed = time.time() - t0
    log.info("\n" + "=" * 70)
    log.info("YF DAILY UPDATE COMPLETE")
    total_rows = sum(s["rows_added"] for s in summary.values())
    total_boot = sum(s["bootstrapped"] for s in summary.values())
    total_fail = sum(len(s["failed"]) for s in summary.values())
    log.info(f"Total rows added : {total_rows:,}")
    log.info(f"Bootstrapped     : {total_boot} ticker-timeframes")
    log.info(f"Failed inserts   : {total_fail}")
    log.info(f"Elapsed          : {elapsed:.1f}s ({elapsed/60:.1f}m)")
    log.info("=" * 70)

    if total_fail > 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
