#!/usr/bin/env python3
"""
Data Pipeline Health Monitor
=============================
Always-on watchdog. Runs every 5 minutes.

Checks performed each cycle:
  1. 1min data freshness — should be < 15 min old during US market hours
  2. Daily data freshness — should be < 36h old (yfinance updates ~21:00 UTC)
  3. Critical tickers (SPY/QQQ/VIX/IWM/XLK) have all required timeframes
  4. Total ticker coverage vs CSV
  5. Alpaca-ingest service is alive (recent journal entries)

Self-healing actions:
  - Daily data stale > 6h during day or > 12h overnight → trigger yf_daily.py
  - Missing critical ticker → log CRITICAL alert
  - 1min data stale during market hours → log CRITICAL alert

Output:
  - Continuous log to /root/alpaca_ingest/data_monitor.log
  - Status JSON to /root/alpaca_ingest/health.json (consumed by status.sh)
  - Exit code non-zero only on unrecoverable error
"""

import json
import logging
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine, text

# ── Config ────────────────────────────────────────────────────────────────────
DATABASE_URL = "postgresql://postgres@127.0.0.1:5432/alpaca_data"
TICKER_CSV   = Path("/root/alpaca_ingest/full_tickers_list.csv")
LOG_FILE     = Path("/root/alpaca_ingest/data_monitor.log")
STATUS_FILE  = Path("/root/alpaca_ingest/health.json")

YF_DAILY_SCRIPT = Path("/root/alpaca_ingest/yf_daily.py")
PYTHON_BIN      = Path("/root/alpaca_ingest/venv/bin/python")

CYCLE_SECONDS = 300

# Critical tickers MUST have these timeframes
CRITICAL_TICKERS    = ["SPY", "QQQ", "IWM", "VIX", "XLK", "XLF", "XLE", "XLV"]
REQUIRED_TIMEFRAMES = {"1min", "5min", "15min", "30min", "1h", "4h",
                       "1day", "1week", "1month"}
VIX_TIMEFRAMES      = {"1day", "1week", "1month"}  # VIX has no minute data via Alpaca

# Freshness thresholds
INTRA_DAY_FRESH_MINUTES   = 15      # 1min should be < 15 min old during market
DAILY_FRESH_HOURS_DAYTIME = 6       # daily data during day
DAILY_FRESH_HOURS_OVERNIGHT = 36    # daily data overnight (allows for skipped weekends)

# Market hours (US, in UTC) — approx
MARKET_OPEN_UTC  = (13, 30)   # 9:30 ET
MARKET_CLOSE_UTC = (20, 0)    # 16:00 ET

# Trigger yf_daily.py if daily is stale and last trigger was > 1h ago
YF_TRIGGER_COOLDOWN_SEC = 3600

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
log = logging.getLogger("monitor")


# ── Helpers ───────────────────────────────────────────────────────────────────
def get_engine():
    return create_engine(DATABASE_URL, echo=False)


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def is_market_hours(now: datetime) -> bool:
    if now.weekday() >= 5:  # Sat / Sun
        return False
    open_t  = now.replace(hour=MARKET_OPEN_UTC[0],  minute=MARKET_OPEN_UTC[1],
                          second=0, microsecond=0)
    close_t = now.replace(hour=MARKET_CLOSE_UTC[0], minute=MARKET_CLOSE_UTC[1],
                          second=0, microsecond=0)
    return open_t <= now <= close_t


def required_for(symbol: str) -> set:
    return VIX_TIMEFRAMES if symbol == "VIX" else REQUIRED_TIMEFRAMES


# ── Health checks ─────────────────────────────────────────────────────────────
def check_critical_tickers(engine) -> dict:
    sql = text("""
        SELECT symbol, timeframe,
               MAX(timestamp) AS last_ts,
               COUNT(*)       AS rows
        FROM bars WHERE symbol = ANY(:syms)
        GROUP BY symbol, timeframe
    """)
    with engine.connect() as conn:
        df = pd.read_sql(sql, conn, params={"syms": CRITICAL_TICKERS})

    result = {}
    for sym in CRITICAL_TICKERS:
        sub      = df[df["symbol"] == sym]
        present  = set(sub["timeframe"]) if not sub.empty else set()
        required = required_for(sym)
        missing  = required - present
        per_tf = {row["timeframe"]: {
            "last_ts": row["last_ts"].isoformat() if pd.notna(row["last_ts"]) else None,
            "rows":    int(row["rows"]),
        } for _, row in sub.iterrows()}

        result[sym] = {
            "ok":      len(missing) == 0,
            "missing": sorted(missing),
            "timeframes": per_tf,
        }
    return result


def check_freshness(engine, market_hours: bool) -> dict:
    sql = text("""
        SELECT timeframe, MAX(timestamp) AS last_ts
        FROM bars GROUP BY timeframe
    """)
    with engine.connect() as conn:
        df = pd.read_sql(sql, conn)

    now = now_utc()
    result = {}
    for _, row in df.iterrows():
        tf      = row["timeframe"]
        last_ts = row["last_ts"]
        if pd.isna(last_ts):
            result[tf] = {"last_ts": None, "age_sec": None, "status": "no_data"}
            continue
        if last_ts.tzinfo is None:
            last_ts = last_ts.replace(tzinfo=timezone.utc)
        age_sec = (now - last_ts).total_seconds()

        # Determine status
        if tf == "1min":
            if market_hours:
                status = "ok" if age_sec < INTRA_DAY_FRESH_MINUTES * 60 else "stale"
            else:
                status = "ok"  # off-hours, no new bars expected
        elif tf in ("5min", "15min", "30min", "1h", "4h"):
            if market_hours:
                status = "ok" if age_sec < 30 * 60 else "stale"
            else:
                status = "ok"
        elif tf in ("1day", "1week", "1month"):
            threshold = (DAILY_FRESH_HOURS_DAYTIME if market_hours
                         else DAILY_FRESH_HOURS_OVERNIGHT) * 3600
            status = "ok" if age_sec < threshold else "stale"
        else:
            status = "unknown"

        result[tf] = {
            "last_ts": last_ts.isoformat(),
            "age_sec": int(age_sec),
            "status":  status,
        }
    return result


def check_csv_coverage(engine) -> dict:
    csv_tickers = set(pd.read_csv(TICKER_CSV)["Ticker"].dropna().str.strip().tolist())
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT DISTINCT symbol FROM bars")).fetchall()
    db_symbols = {r[0] for r in rows}
    return {
        "csv_total":    len(csv_tickers),
        "db_total":     len(db_symbols),
        "missing_count":len(csv_tickers - db_symbols),
        "missing_sample": sorted(csv_tickers - db_symbols)[:10],
    }


def check_ingest_service() -> dict:
    """Use journalctl to check the alpaca-ingest service is alive."""
    try:
        out = subprocess.run(
            ["journalctl", "-u", "alpaca-ingest", "--since", "10 minutes ago",
             "--no-pager", "-n", "5"],
            capture_output=True, text=True, timeout=10,
        )
        recent = out.stdout.strip()
        if not recent:
            return {"alive": False, "reason": "no journal entries in last 10 min"}
        return {"alive": True, "last_lines": recent.splitlines()[-3:]}
    except Exception as e:
        return {"alive": None, "reason": f"check failed: {e}"}


# ── Self-healing actions ──────────────────────────────────────────────────────
_last_yf_trigger = 0

def maybe_trigger_yf_daily(freshness: dict, critical: dict) -> bool:
    global _last_yf_trigger

    daily_stale = (freshness.get("1day", {}).get("status") == "stale" or
                   freshness.get("1week", {}).get("status") == "stale" or
                   freshness.get("1month", {}).get("status") == "stale")
    crit_missing = any(not v["ok"] for v in critical.values())

    if not (daily_stale or crit_missing):
        return False

    elapsed = time.time() - _last_yf_trigger
    if elapsed < YF_TRIGGER_COOLDOWN_SEC:
        log.info(f"  ↳ yf_daily on cooldown ({YF_TRIGGER_COOLDOWN_SEC - elapsed:.0f}s remaining)")
        return False

    log.warning(f"SELF-HEAL: triggering yf_daily.py "
                f"(daily_stale={daily_stale}, crit_missing={crit_missing})")
    try:
        subprocess.Popen(
            [str(PYTHON_BIN), str(YF_DAILY_SCRIPT)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        _last_yf_trigger = time.time()
        log.info("  ↳ yf_daily.py launched in background")
        return True
    except Exception as e:
        log.error(f"  ↳ failed to launch yf_daily.py: {e}")
        return False


# ── Aggregate + report ────────────────────────────────────────────────────────
def run_cycle():
    now    = now_utc()
    market = is_market_hours(now)
    engine = get_engine()

    log.info(f"─── Cycle @ {now.strftime('%Y-%m-%d %H:%M:%S UTC')}  "
             f"(market_hours={market}) ───")

    critical   = check_critical_tickers(engine)
    freshness  = check_freshness(engine, market)
    coverage   = check_csv_coverage(engine)
    service    = check_ingest_service()

    issues = []
    for sym, info in critical.items():
        if not info["ok"]:
            issues.append(f"{sym} missing timeframes: {info['missing']}")
    for tf, info in freshness.items():
        if info["status"] == "stale":
            age_h = (info["age_sec"] or 0) / 3600
            issues.append(f"{tf} stale ({age_h:.1f}h old)")
    if coverage["missing_count"] > 0:
        issues.append(f"{coverage['missing_count']} tickers in CSV not in DB")
    if service.get("alive") is False:
        issues.append(f"alpaca-ingest service: {service.get('reason')}")

    overall = "ok" if not issues else "degraded"

    # Log summary
    if issues:
        log.warning(f"STATUS: {overall.upper()} — {len(issues)} issue(s)")
        for i, issue in enumerate(issues, 1):
            log.warning(f"  [{i}] {issue}")
    else:
        log.info(f"STATUS: OK — all checks passed")

    # Self-heal
    healed = maybe_trigger_yf_daily(freshness, critical)

    # Write JSON status
    status = {
        "checked_at":   now.isoformat(),
        "market_hours": market,
        "overall":      overall,
        "issues":       issues,
        "healed_action_triggered": healed,
        "critical_tickers": critical,
        "freshness":    freshness,
        "coverage":     coverage,
        "service":      service,
    }
    STATUS_FILE.write_text(json.dumps(status, indent=2, default=str))


# ── Loop ──────────────────────────────────────────────────────────────────────
def main():
    log.info("=" * 60)
    log.info("DATA MONITOR — ALWAYS-ON WATCHDOG")
    log.info(f"Cycle: every {CYCLE_SECONDS}s")
    log.info("=" * 60)

    while True:
        t0 = time.time()
        try:
            run_cycle()
        except Exception as e:
            log.critical(f"Cycle crashed: {e}", exc_info=True)
        elapsed = time.time() - t0
        sleep   = max(0, CYCLE_SECONDS - elapsed)
        log.info(f"  next cycle in {sleep:.0f}s")
        time.sleep(sleep)


if __name__ == "__main__":
    main()
