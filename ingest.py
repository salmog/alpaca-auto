#!/usr/bin/env python3
"""
Alpaca Live Ingest Service
===========================
Runs every 5 minutes.
Fetches the latest 1-min bars for ALL tickers in batches of 200 symbols
(8 API calls total for 1,460 symbols), then derives 5min/15min/30min/1h/4h
from the new data and inserts everything.

Daily / weekly / monthly are handled by yf-daily.service (runs at 21:00 UTC).

Rate budget: ~10 API calls per 5-min cycle — well within Alpaca free tier (200/min).
"""

import json
import logging
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import yfinance as yf
from alpaca.data import StockHistoricalDataClient, StockBarsRequest
from alpaca.data.timeframe import TimeFrame
from alpaca.data.enums import DataFeed
from psycopg2.extras import execute_values
from sqlalchemy import create_engine, text
from sqlalchemy.pool import QueuePool

# ── Config ────────────────────────────────────────────────────────────────────
API_KEY    = "PKURH6ZQDRD5ZEYXHD4UOY2XTR"
SECRET_KEY = "43xDELE2h3ZXn55fdqYZ9TaWnGJoMZMvcjusf2Kiz1Hz"
DB_URL     = "postgresql://postgres@127.0.0.1:5432/alpaca_data"

BASE       = Path(__file__).parent
TICKER_CSV = BASE / "full_tickers_list.csv"
LOG_FILE   = BASE / "ingest_service.log"

CYCLE_SECONDS   = 300       # run every 5 minutes
BATCH_SIZE      = 200       # Alpaca max symbols per request
LOOKBACK_MIN    = 60        # fetch last 60 min each cycle (overlap = safe)
RATE_LIMIT_WAIT = 65        # seconds to sleep on 429

DERIVED_TFS = [
    ("5min",  "5min"),
    ("15min", "15min"),
    ("30min", "30min"),
    ("1h",    "1h"),
    ("4h",    "4h"),
]

# ── Logging ───────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s %(message)s",
    handlers=[
        logging.FileHandler(str(LOG_FILE)),
        logging.StreamHandler(sys.stdout),
    ],
)
log = logging.getLogger("ingest")


# ── Database ──────────────────────────────────────────────────────────────────
_engine = None

def get_engine():
    global _engine
    if _engine is None:
        _engine = create_engine(
            DB_URL,
            poolclass=QueuePool,
            pool_size=3,
            max_overflow=5,
            echo=False,
            connect_args={"connect_timeout": 10},
        )
    return _engine


def setup_db():
    """Ensure unique index exists for ON CONFLICT to work."""
    with get_engine().begin() as conn:
        conn.execute(text("""
            CREATE UNIQUE INDEX IF NOT EXISTS bars_uq
            ON bars (timestamp, symbol, timeframe);
        """))
        conn.execute(text("""
            CREATE INDEX IF NOT EXISTS bars_sym_tf_ts
            ON bars (symbol, timeframe, timestamp DESC);
        """))
    log.info("DB indexes verified")


def bulk_insert(df: pd.DataFrame) -> int:
    if df.empty:
        return 0
    cols = ["timestamp", "symbol", "open", "high", "low", "close", "volume", "timeframe"]
    df = df[cols].copy().dropna(subset=["open", "high", "low", "close"])
    if df.empty:
        return 0

    ts = df["timestamp"]
    df["timestamp"] = (
        ts.dt.tz_localize("UTC") if ts.dt.tz is None else ts.dt.tz_convert("UTC")
    )

    sql = """
        INSERT INTO bars (timestamp, symbol, open, high, low, close, volume, timeframe)
        VALUES %s
        ON CONFLICT (timestamp, symbol, timeframe) DO NOTHING
    """
    raw = get_engine().raw_connection()
    try:
        cur = raw.cursor()
        execute_values(cur, sql, list(df.itertuples(index=False, name=None)), page_size=10_000)
        n = cur.rowcount
        cur.close()
        raw.commit()
        return n
    except Exception:
        raw.rollback()
        raise
    finally:
        raw.close()


# ── Alpaca client ─────────────────────────────────────────────────────────────
_client = None

def get_client() -> StockHistoricalDataClient:
    global _client
    if _client is None:
        _client = StockHistoricalDataClient(API_KEY, SECRET_KEY)
    return _client


def fetch_batch(symbols: list[str], start: datetime, end: datetime) -> pd.DataFrame:
    """Fetch 1min bars for up to 200 symbols in a single API call.
    If Alpaca rejects a symbol as invalid, removes it and retries the batch."""
    import re
    symbols = list(symbols)
    retries = 0

    while symbols:
        try:
            resp = get_client().get_stock_bars(StockBarsRequest(
                symbol_or_symbols=symbols,
                timeframe=TimeFrame.Minute,
                start=start,
                end=end,
                adjustment="split",
                feed=DataFeed.IEX,
            ))
            if resp.df.empty:
                return pd.DataFrame()
            df = resp.df.reset_index()
            df.columns = [c.lower() for c in df.columns]
            return df

        except Exception as e:
            s = str(e)
            if "429" in s or "rate limit" in s.lower():
                retries += 1
                wait = RATE_LIMIT_WAIT * retries
                log.warning(f"Rate limit, sleeping {wait}s (attempt {retries})")
                time.sleep(wait)
                if retries > 5:
                    return pd.DataFrame()
            elif "invalid symbol" in s.lower():
                # Remove the bad symbol and retry the rest of the batch
                m = re.search(r'invalid symbol[:\s"]+([A-Z0-9.\-]+)', s, re.IGNORECASE)
                bad = m.group(1).strip() if m else None
                if bad and bad in symbols:
                    log.warning(f"Removing invalid symbol: {bad}")
                    symbols = [sym for sym in symbols if sym != bad]
                else:
                    log.error(f"Invalid symbol but could not parse which one: {s[:120]}")
                    return pd.DataFrame()
            elif any(x in s for x in ("403", "subscription")):
                log.error(f"Subscription error: {s[:120]}")
                return pd.DataFrame()
            else:
                log.error(f"Fetch error: {s[:120]}")
                return pd.DataFrame()
    return pd.DataFrame()


# ── Derive timeframes ─────────────────────────────────────────────────────────
def derive(df_1min: pd.DataFrame) -> list[pd.DataFrame]:
    """Resample 1min → 5min/15min/30min/1h/4h, preserving symbol column."""
    df = df_1min.copy()
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df = df.set_index("timestamp").sort_index()

    results = []
    for tf_name, rule in DERIVED_TFS:
        try:
            frames = []
            for symbol, group in df.groupby("symbol"):
                agg = (
                    group.drop(columns="symbol")
                    .resample(rule, closed="left", label="left")
                    .agg(open=("open",   "first"),
                         high=("high",   "max"),
                         low=("low",     "min"),
                         close=("close", "last"),
                         volume=("volume","sum"))
                    .dropna(subset=["open"])
                    .reset_index()
                )
                agg["symbol"]    = symbol
                agg["timeframe"] = tf_name
                frames.append(agg)
            if frames:
                results.append(pd.concat(frames, ignore_index=True))
        except Exception as e:
            log.warning(f"derive {tf_name}: {e}")
    return results


# ── VIX 1min ─────────────────────────────────────────────────────────────────
def fetch_vix(lookback_minutes: int = 90) -> pd.DataFrame:
    """Fetch VIX 1min from yfinance, return normalised DataFrame."""
    try:
        raw = yf.download(
            "^VIX",
            period="1d",
            interval="1m",
            progress=False,
            auto_adjust=True,
            actions=False,
        )
        if raw.empty:
            return pd.DataFrame()

        raw = raw.reset_index()
        if isinstance(raw.columns, pd.MultiIndex):
            raw.columns = [str(col[0]).lower() for col in raw.columns]
        else:
            raw.columns = [str(c).lower() for c in raw.columns]

        ts_col = next((c for c in raw.columns if c in ("datetime", "date", "index")), None)
        if ts_col is None:
            return pd.DataFrame()
        raw.rename(columns={ts_col: "timestamp"}, inplace=True)

        raw["timestamp"] = pd.to_datetime(raw["timestamp"])
        if raw["timestamp"].dt.tz is None:
            raw["timestamp"] = raw["timestamp"].dt.tz_localize("UTC")
        else:
            raw["timestamp"] = raw["timestamp"].dt.tz_convert("UTC")

        cutoff = datetime.now(timezone.utc) - timedelta(minutes=lookback_minutes)
        raw = raw[raw["timestamp"] >= cutoff]

        raw["symbol"]    = "VIX"
        raw["volume"]    = 0.0
        raw["timeframe"] = "1min"

        return raw[["timestamp", "symbol", "open", "high", "low", "close", "volume", "timeframe"]]
    except Exception as e:
        log.warning(f"VIX fetch error: {e}")
        return pd.DataFrame()


# ── Cycle ─────────────────────────────────────────────────────────────────────
def run_cycle(tickers: list[str]):
    now   = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    start = now - timedelta(minutes=LOOKBACK_MIN)

    total_1min    = 0
    total_derived = 0
    batches       = [tickers[i:i+BATCH_SIZE] for i in range(0, len(tickers), BATCH_SIZE)]

    log.info(f"Cycle start | {now.strftime('%H:%M UTC')} | "
             f"{len(tickers)} tickers | {len(batches)} batches | "
             f"window: last {LOOKBACK_MIN}min")

    for b_num, batch in enumerate(batches, 1):
        df = fetch_batch(batch, start, now)

        if df.empty:
            log.info(f"  Batch {b_num}/{len(batches)}: no data")
            continue

        # ── Insert 1min ───────────────────────────────────────────────────────
        df["timeframe"] = "1min"
        n1 = bulk_insert(df)
        total_1min += n1

        # ── Derive and insert 5min/15min/30min/1h/4h ─────────────────────────
        for ddf in derive(df):
            nd = bulk_insert(ddf)
            total_derived += nd

        log.info(f"  Batch {b_num}/{len(batches)}: "
                 f"{df['symbol'].nunique()} symbols | "
                 f"+{n1} 1min | +{total_derived} derived")

    log.info(f"Cycle done | +{total_1min} 1min rows | +{total_derived} derived rows")

    # ── VIX 1min + derived ────────────────────────────────────────────────────
    vix_df = fetch_vix(lookback_minutes=LOOKBACK_MIN)
    if not vix_df.empty:
        n_vix = bulk_insert(vix_df)
        vix_derived = derive(vix_df)
        n_vix_d = sum(bulk_insert(d) for d in vix_derived)
        log.info(f"VIX | +{n_vix} 1min | +{n_vix_d} derived")


# ── Entry point ───────────────────────────────────────────────────────────────
def main():
    log.info("=" * 60)
    log.info("ALPACA LIVE INGEST SERVICE")
    log.info(f"Cycle: every {CYCLE_SECONDS}s | Batch: {BATCH_SIZE} symbols")
    log.info("=" * 60)

    setup_db()
    tickers = pd.read_csv(TICKER_CSV)["Ticker"].dropna().tolist()
    log.info(f"Loaded {len(tickers)} tickers")

    while True:
        t0 = time.time()
        try:
            run_cycle(tickers)
        except Exception as e:
            log.critical(f"Cycle crashed: {e}", exc_info=True)

        elapsed = time.time() - t0
        sleep   = max(0, CYCLE_SECONDS - elapsed)
        log.info(f"Sleeping {sleep:.0f}s until next cycle...")
        time.sleep(sleep)


if __name__ == "__main__":
    main()
