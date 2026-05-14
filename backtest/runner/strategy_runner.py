"""
STRATEGY RUNNER
===============
Executes the strategy catalog against a list of tickers.

Usage:
  # Smoke test: 1 ticker × 5 strategies
  python -m backtest.runner.strategy_runner --tickers SPY --limit 5

  # Top 30 tickers × full catalog (recommended first run)
  python -m backtest.runner.strategy_runner --top30

  # Specific ticker, all strategies
  python -m backtest.runner.strategy_runner --tickers NVDA

  # Filter by tag
  python -m backtest.runner.strategy_runner --tickers SPY,QQQ --tags mtf,high_conviction

Resumable: skips (strategy_id, symbol) combos already in the DB unless --rerun.

Saves all results to backtest_results table. Prints progress + summary.
"""

import argparse
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime
from typing import List, Set, Tuple

import pandas as pd
from sqlalchemy import create_engine, text

from backtest.engine.scenario_engine import Scenario, run_scenario
from backtest.strategies.catalog    import build_catalog


DATABASE_URL = "postgresql://postgres@127.0.0.1:5432/alpaca_data"

# Top 30 tickers — high liquidity, diverse character
TOP_30_TICKERS = [
    # Indices / broad
    'SPY', 'QQQ', 'IWM', 'DIA',
    # Mega-cap tech
    'AAPL', 'MSFT', 'NVDA', 'GOOG', 'META', 'AMZN', 'TSLA',
    # Sector ETFs
    'XLK', 'XLF', 'XLE', 'XLV', 'XLY', 'XLI', 'XLU',
    # Leveraged
    'TQQQ', 'SQQQ', 'SOXL',
    # High-volatility
    'AMD', 'NFLX', 'COIN', 'PLTR',
    # Macro
    'TLT', 'GLD', 'IBB',
    # Pairs subjects
    'JPM', 'BAC',
]


def get_db_engine():
    return create_engine(DATABASE_URL, echo=False)


def already_run(engine) -> Set[Tuple[str, str]]:
    """Returns set of (strategy_id, symbol) already in DB."""
    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT DISTINCT strategy_id, symbol FROM backtest_results"
        )).fetchall()
    return {(r[0], r[1]) for r in rows}


def filter_by_tags(scenarios: List[Scenario], tags: Set[str]) -> List[Scenario]:
    if not tags:
        return scenarios
    return [s for s in scenarios if any(t in tags for t in s.tags)]


def run_one(args_tuple):
    """Worker: run one (scenario, symbol) and return summary."""
    scenario, symbol, start_date = args_tuple
    t0 = time.time()
    try:
        result = run_scenario(symbol, scenario, start_date=start_date,
                               save_to_db=True)
        elapsed = time.time() - t0
        if 'error' in result:
            return {
                'strategy_id': scenario.strategy_id,
                'symbol': symbol,
                'status': 'error',
                'error': result['error'],
                'elapsed': elapsed,
            }
        return {
            'strategy_id': scenario.strategy_id,
            'symbol': symbol,
            'status': 'ok',
            'grade': result.get('grade'),
            'num_trades': result.get('num_trades'),
            'total_return': result.get('total_return'),
            'spy_return': result.get('spy_return'),
            'alpha': result.get('alpha'),
            'sharpe': result.get('sharpe'),
            'elapsed': elapsed,
        }
    except Exception as exc:
        return {
            'strategy_id': scenario.strategy_id,
            'symbol': symbol,
            'status': 'crash',
            'error': str(exc)[:200],
            'elapsed': time.time() - t0,
        }


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--tickers', type=str, default=None,
                   help='Comma-separated tickers (default: top30 if --top30 set)')
    p.add_argument('--top30', action='store_true', help='Use top 30 tickers')
    p.add_argument('--tags', type=str, default=None,
                   help='Comma-separated tags to filter scenarios')
    p.add_argument('--limit', type=int, default=None,
                   help='Cap scenarios per ticker (for testing)')
    p.add_argument('--start-date', type=str, default='2019-01-01')
    p.add_argument('--workers', type=int, default=1,
                   help='Parallel workers (default 1, increase for speed)')
    p.add_argument('--rerun', action='store_true',
                   help='Re-run combos already in DB')
    p.add_argument('--dry-run', action='store_true',
                   help='Print plan without executing')
    args = p.parse_args()

    # Resolve ticker list
    if args.top30:
        tickers = TOP_30_TICKERS
    elif args.tickers:
        tickers = [t.strip().upper() for t in args.tickers.split(',') if t.strip()]
    else:
        print("ERROR: must pass --tickers or --top30")
        sys.exit(1)

    # Build scenarios
    scenarios = build_catalog()
    if args.tags:
        tag_set = {t.strip() for t in args.tags.split(',')}
        scenarios = filter_by_tags(scenarios, tag_set)
    if args.limit:
        scenarios = scenarios[:args.limit]

    # Build (scenario, symbol) work list
    engine = get_db_engine()
    done = set() if args.rerun else already_run(engine)

    work = []
    for sc in scenarios:
        for sym in tickers:
            if (sc.strategy_id, sym) in done:
                continue
            work.append((sc, sym, args.start_date))

    total = len(work)
    print(f"\n{'='*70}")
    print(f"STRATEGY RUNNER")
    print(f"{'='*70}")
    print(f"Scenarios in catalog : {len(scenarios)}")
    print(f"Tickers              : {len(tickers)}")
    print(f"Already in DB        : {len(scenarios) * len(tickers) - total}")
    print(f"To run               : {total}")
    print(f"Workers              : {args.workers}")
    print(f"{'='*70}")

    if args.dry_run:
        print("\n[DRY RUN] showing first 10 jobs:")
        for w in work[:10]:
            print(f"  {w[0].strategy_id} × {w[1]}")
        return

    if total == 0:
        print("\nNothing to run. Use --rerun to redo existing.")
        return

    # Execute
    started = time.time()
    summary = {'ok': 0, 'error': 0, 'crash': 0,
               'A': 0, 'B': 0, 'C': 0, 'FAIL': 0}
    bests: List[dict] = []

    if args.workers <= 1:
        for i, w in enumerate(work, 1):
            r = run_one(w)
            _record(r, summary, bests)
            _progress(i, total, started, r)
    else:
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            futures = {pool.submit(run_one, w): w for w in work}
            for i, fut in enumerate(as_completed(futures), 1):
                r = fut.result()
                _record(r, summary, bests)
                _progress(i, total, started, r)

    elapsed = time.time() - started
    print(f"\n{'='*70}")
    print(f"RUNNER COMPLETE — {elapsed/60:.1f} min")
    print(f"{'='*70}")
    print(f"  OK     : {summary['ok']}")
    print(f"  Error  : {summary['error']}")
    print(f"  Crash  : {summary['crash']}")
    print(f"  Grade A: {summary['A']}")
    print(f"  Grade B: {summary['B']}")
    print(f"  Grade C: {summary['C']}")
    print(f"  FAIL   : {summary['FAIL']}")

    if bests:
        bests.sort(key=lambda x: (x.get('alpha') or -999), reverse=True)
        print(f"\nTop 10 by alpha:")
        for b in bests[:10]:
            print(f"  {b['grade']:<4} alpha={b['alpha']:+6.1f}%  "
                  f"sharpe={b['sharpe']:5.2f}  trades={b['num_trades']:>4}  "
                  f"{b['symbol']:<6}  {b['strategy_id']}")


def _record(r, summary, bests):
    summary[r['status']] = summary.get(r['status'], 0) + 1
    if r.get('grade') in summary:
        summary[r['grade']] += 1
    if r['status'] == 'ok' and r.get('grade') in ('A', 'B'):
        bests.append(r)


def _progress(i, total, started, last_result):
    elapsed = time.time() - started
    rate    = i / elapsed if elapsed > 0 else 0
    eta_sec = (total - i) / rate if rate > 0 else 0
    eta_str = f"{eta_sec/3600:.1f}h" if eta_sec > 3600 else f"{eta_sec/60:.1f}m"
    pct = i / total * 100
    summary_line = ""
    if last_result['status'] == 'ok':
        summary_line = (f"{last_result.get('grade','?')} "
                        f"a={last_result.get('alpha',0):+.1f}% "
                        f"trades={last_result.get('num_trades',0)}")
    else:
        summary_line = f"[{last_result['status']}] {last_result.get('error','')[:50]}"
    print(f"[{i}/{total} {pct:5.1f}% ETA:{eta_str}] "
          f"{last_result['symbol']:<6} {last_result['strategy_id'][:50]:<50} → {summary_line}")


if __name__ == '__main__':
    main()
