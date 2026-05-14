"""Quick sanity check — runs one backtest on SPY with RSI oversold signal."""
from backtest.engine.backtest_engine import run_backtest, print_result
from backtest.signals.momentum import rsi_oversold

result = run_backtest(
    symbol='SPY',
    signal_fn=rsi_oversold,
    signal_name='rsi_oversold',
    signal_type='mean_reversion',
    exit_type='rr_2_1',
    timeframe='1day',
    save_to_db=False,
)
print_result(result)
