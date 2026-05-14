"""
Quick test panel — runs 6 backtests across different signal/ticker types
to verify the engine produces meaningful results.

Tests:
  1. SMA cross (trend-following) on SPY        — should fire often
  2. SMA cross (trend-following) on QQQ        — tech-heavy, strong trend
  3. RSI oversold (mean-reversion) on TQQQ     — leveraged, more vol → more signals
  4. Bollinger lower touch on QQQ              — mean-reversion in dips
  5. MACD cross on AAPL                        — momentum on a single name
  6. Golden cross on SPY                       — long-term trend signal
"""
from backtest.engine.backtest_engine import run_backtest, print_result
from backtest.signals.trend     import sma_cross_bull, golden_cross
from backtest.signals.momentum  import rsi_oversold, macd_cross_bull
from backtest.signals.volatility import bb_lower_touch

TESTS = [
    {'symbol': 'SPY',  'signal_fn': sma_cross_bull,  'signal_name': 'sma_cross_bull',
     'signal_type': 'trend',          'exit_type': 'rr_2_1'},

    {'symbol': 'QQQ',  'signal_fn': sma_cross_bull,  'signal_name': 'sma_cross_bull',
     'signal_type': 'trend',          'exit_type': 'trail_2atr'},

    {'symbol': 'TQQQ', 'signal_fn': rsi_oversold,    'signal_name': 'rsi_oversold',
     'signal_type': 'mean_reversion', 'exit_type': 'rr_2_1'},

    {'symbol': 'QQQ',  'signal_fn': bb_lower_touch,  'signal_name': 'bb_lower_touch',
     'signal_type': 'mean_reversion', 'exit_type': 'time_20'},

    {'symbol': 'AAPL', 'signal_fn': macd_cross_bull, 'signal_name': 'macd_cross_bull',
     'signal_type': 'momentum',       'exit_type': 'rr_2_1'},

    {'symbol': 'SPY',  'signal_fn': golden_cross,    'signal_name': 'golden_cross',
     'signal_type': 'trend',          'exit_type': 'trail_2atr'},
]

if __name__ == '__main__':
    for i, t in enumerate(TESTS, 1):
        print(f"\n{'#' * 60}")
        print(f"# TEST {i}/{len(TESTS)}: {t['signal_name']} on {t['symbol']}")
        print(f"{'#' * 60}")
        result = run_backtest(timeframe='1day', save_to_db=False, **t)
        print_result(result)
