"""
FIND BEST — query the backtest_results table

Show the top strategies by alpha, sharpe, or grade.
Filter by ticker, signal_name, exit_type, etc.

Usage:
  python -m backtest.runner.find_best                       # top 20 by alpha
  python -m backtest.runner.find_best --ticker NVDA          # NVDA only
  python -m backtest.runner.find_best --grade A,B            # only A/B grades
  python -m backtest.runner.find_best --sort sharpe          # rank by Sharpe
  python -m backtest.runner.find_best --beats-ticker         # strategy beat ticker B&H
  python -m backtest.runner.find_best --signal breakout      # filter by signal name substring
  python -m backtest.runner.find_best --limit 50
"""
import argparse

from sqlalchemy import create_engine, text

DATABASE_URL = "postgresql://postgres@127.0.0.1:5432/alpaca_data"


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--ticker', default=None)
    p.add_argument('--signal', default=None, help='substring match on signal_name')
    p.add_argument('--strategy', default=None, help='substring match on strategy_id')
    p.add_argument('--grade', default=None, help='comma list e.g. A,B')
    p.add_argument('--sort', default='alpha',
                   choices=['alpha', 'sharpe', 'sortino', 'total_return',
                            'profit_factor', 'win_rate', 'num_trades'])
    p.add_argument('--limit', type=int, default=20)
    p.add_argument('--beats-ticker', action='store_true',
                   help='only show strategies that beat the ticker buy-and-hold')
    p.add_argument('--min-trades', type=int, default=10,
                   help='minimum trades for inclusion (default 10)')
    args = p.parse_args()

    where = ['num_trades >= :min_trades']
    params = {'min_trades': args.min_trades}

    if args.ticker:
        where.append('symbol = :sym'); params['sym'] = args.ticker.upper()
    if args.signal:
        where.append("signal_name ILIKE :sig"); params['sig'] = f'%{args.signal}%'
    if args.strategy:
        where.append("strategy_id ILIKE :sid"); params['sid'] = f'%{args.strategy}%'
    if args.grade:
        grades = [g.strip() for g in args.grade.split(',')]
        where.append("grade = ANY(:grades)"); params['grades'] = grades
    if args.beats_ticker:
        # alpha vs ticker isn't a column — compute via total_return - some benchmark
        # we approximate with: total_return > spy_return (since both are tracked)
        # for true ticker B&H comparison the column would need to be added
        where.append('total_return > spy_return')

    sql = f"""
        SELECT
          symbol, signal_name, exit_type, stop_type, timeframe,
          num_trades, win_rate, profit_factor,
          total_return, spy_return, alpha,
          sharpe, sortino, max_drawdown,
          years_positive, grade,
          strategy_id
        FROM backtest_results
        WHERE {' AND '.join(where)}
        ORDER BY {args.sort} DESC NULLS LAST
        LIMIT :lim
    """
    params['lim'] = args.limit

    engine = create_engine(DATABASE_URL, echo=False)
    with engine.connect() as conn:
        rows = conn.execute(text(sql), params).fetchall()

    if not rows:
        print("No results found.")
        return

    print(f"\n{'='*120}")
    print(f"  Top {args.limit} strategies sorted by {args.sort}"
          + (f' for {args.ticker.upper()}' if args.ticker else '')
          + (f' (grade={args.grade})' if args.grade else ''))
    print(f"{'='*120}")

    # Header
    fmt = "{:<3} {:<6} {:<25} {:<14} {:<14} {:<5} {:>5} {:>6} {:>6} {:>7} {:>7} {:>7} {:>5} {:<4}"
    print(fmt.format(
        '#', 'Sym', 'Signal', 'Exit', 'Stop', 'TF',
        'N', 'Win%', 'PF', 'Ret%', 'Alpha', 'Sharpe', 'DD%', 'G',
    ))
    print('-' * 120)

    for i, r in enumerate(rows, 1):
        print(fmt.format(
            i,
            (r[0] or '')[:6],
            (r[1] or '')[:25],
            (r[2] or '')[:14],
            (r[3] or '')[:14],
            (r[4] or '')[:5],
            r[5] or 0,
            f"{r[6]:.0f}" if r[6] is not None else '-',
            f"{r[7]:.2f}" if r[7] is not None else '-',
            f"{r[8]:+.1f}" if r[8] is not None else '-',
            f"{r[10]:+.1f}" if r[10] is not None else '-',
            f"{r[11]:.2f}" if r[11] is not None else '-',
            f"{r[13]:.0f}" if r[13] is not None else '-',
            r[15] or '-',
        ))


if __name__ == '__main__':
    main()
