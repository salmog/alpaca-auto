"""
DIAGNOSTIC TOOL
===============
Run ONE scenario on ONE ticker and print full diagnostics.

Usage:
  python -m backtest.runner.diagnose --ticker SPY --strategy-id <ID>
  python -m backtest.runner.diagnose --ticker SPY --tag nvda_archetype
  python -m backtest.runner.diagnose --ticker NVDA --tag breakout --limit 3
"""
import argparse
import sys

from backtest.engine.scenario_engine import run_scenario
from backtest.strategies.catalog    import build_catalog


def print_full(symbol, scenario, result):
    print(f"\n{'='*70}")
    print(f"  {scenario.strategy_id}")
    print(f"  {scenario.description}")
    print(f"  on {symbol}")
    print('='*70)

    if 'error' in result:
        print(f"  STATUS: ERROR — {result['error']}")
    else:
        print(f"  STATUS: OK")
        print(f"  Grade        : {result['grade']}  ({result['notes']})")
        print(f"  Trades       : {result['num_trades']}")
        print(f"  Total return : {result['total_return']:+.1f}%")
        print(f"  vs SPY BH    : SPY={result['spy_return']:+.1f}%  alpha={result['alpha']:+.1f}%")
        print(f"  vs Ticker BH : {result['ticker_bh_return']:+.1f}%  alpha={result['alpha_vs_ticker']:+.1f}%")
        print(f"  Sharpe / Sortino : {result['sharpe']:.2f} / {result['sortino']:.2f}")
        print(f"  Max DD       : {result['max_drawdown']:.1f}%")
        print(f"  Win rate     : {result['win_rate']:.1f}%   PF: {result['profit_factor']:.2f}")
        print(f"  Yearly       : {result['yearly_returns']}")

    # Diagnostics
    d = result.get('diagnostics', {})
    print(f"\n  DIAGNOSTICS — why each signal fire became (or didn't become) a trade:")
    print(f"    Signals fired       : {d.get('signal_fires', 0)}")
    print(f"    → trades taken      : {d.get('trades_taken', 0)}")
    print(f"    → overlap open trade: {d.get('overlap', 0)}")
    print(f"    → regime blocked    : {d.get('regime_blocked', 0)}")
    print(f"    → ATR missing       : {d.get('no_atr', 0)}")
    print(f"    → no valid stop     : {d.get('no_stop', 0)}")
    print(f"    → trade invalid     : {d.get('invalid', 0)}")
    print(f"    → position size = 0 : {d.get('no_shares', 0)}")
    print(f"    → portfolio gate    : {d.get('portfolio_blocked', 0)}")
    print(f"    → dynamic exits     : {d.get('dynamic_exits', 0)}")

    # First few trades for visual inspection
    trades = result.get('trades', [])
    if trades:
        print(f"\n  First 5 trades:")
        for t in trades[:5]:
            won = '✓' if t['won'] else '✗'
            print(f"    {won} {t['entry_date'].date()} → {t['exit_date'].date()} "
                  f"({t['hold_bars']}b) | "
                  f"${t['entry_price']:.2f} → ${t['exit_price']:.2f} | "
                  f"R={t['r_multiple']:+.2f}  ${t['pnl_net']:+.0f}  "
                  f"[{t['exit_reason']}]")


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--ticker', required=True, help='Single ticker to test')
    p.add_argument('--strategy-id', default=None,
                   help='Exact strategy_id to run')
    p.add_argument('--tag', default=None,
                   help='Run all scenarios with this tag')
    p.add_argument('--limit', type=int, default=1,
                   help='Cap number of scenarios when using --tag')
    p.add_argument('--start-date', default='2019-01-01')
    args = p.parse_args()

    catalog = build_catalog()

    if args.strategy_id:
        scenarios = [s for s in catalog if s.strategy_id == args.strategy_id]
        if not scenarios:
            print(f"ERROR: no scenario with strategy_id={args.strategy_id}")
            sys.exit(1)
    elif args.tag:
        scenarios = [s for s in catalog if args.tag in s.tags][:args.limit]
        if not scenarios:
            print(f"ERROR: no scenarios with tag={args.tag}")
            sys.exit(1)
    else:
        print("ERROR: pass --strategy-id or --tag")
        sys.exit(1)

    for sc in scenarios:
        result = run_scenario(args.ticker, sc, start_date=args.start_date,
                               save_to_db=False)
        print_full(args.ticker, sc, result)


if __name__ == '__main__':
    main()
