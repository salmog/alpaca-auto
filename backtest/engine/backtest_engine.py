"""
BACKTEST ENGINE
===============
Core orchestrator. Takes one (ticker, signal, exit, timeframe) combination
and runs a full historical simulation, wiring every module together.

Flow per bar:
  regime check → signal fires? → stop valid? → portfolio allows?
  → size → slippage → enter → exit loop → slippage → P&L
  → metrics → grade → save to DB
"""

import numpy as np
import pandas as pd
from typing import Callable, Dict, List, Optional, Tuple
from sqlalchemy import create_engine, text

from backtest.signals.regime import (
    Regime, classify_regime, get_regime_position_scale, is_signal_allowed,
)
from backtest.engine.exit_library import EXIT_REGISTRY
from backtest.engine.portfolio_risk import PortfolioRiskManager
from backtest.engine.results_db import save_result
from backtest.engine.slippage import (
    apply_entry_slippage, apply_exit_slippage, apply_stop_slippage,
    calculate_commission, get_model_for_ticker,
)
from backtest.engine.stop_engine import (
    calculate_atr, calculate_position_size, is_trade_valid, place_stop,
)

DATABASE_URL = "postgresql://postgres@127.0.0.1:5432/alpaca_data"


def _db():
    return create_engine(DATABASE_URL, echo=False)


# ── Data loading ──────────────────────────────────────────────────────────────

def load_bars(symbol: str, timeframe: str,
              start_date: str = '2019-01-01',
              end_date: Optional[str] = None) -> pd.DataFrame:
    sql = """
        SELECT timestamp, open, high, low, close, volume
        FROM bars
        WHERE symbol = :sym AND timeframe = :tf
          AND timestamp::date >= :start
    """
    params: Dict = {'sym': symbol, 'tf': timeframe, 'start': start_date}
    if end_date:
        sql += " AND timestamp::date <= :end"
        params['end'] = end_date
    sql += " ORDER BY timestamp"

    with _db().connect() as conn:
        df = pd.read_sql(text(sql), conn, params=params)
    df['timestamp'] = pd.to_datetime(df['timestamp'])
    return df.set_index('timestamp').sort_index()


def _load_vix(start_date: str, end_date: Optional[str]) -> Optional[pd.Series]:
    try:
        df = load_bars('VIX', '1day', start_date, end_date)
        return df['close'] if not df.empty else None
    except Exception:
        return None


# ── Metrics ───────────────────────────────────────────────────────────────────

def _equity_curve(trades: List[Dict], account_start: float) -> pd.Series:
    if not trades:
        return pd.Series([account_start])
    equity = account_start
    pts = []
    for t in trades:
        equity += t['pnl_net']
        pts.append((t['exit_date'], equity))
    dates, vals = zip(*pts)
    return pd.Series(list(vals), index=pd.DatetimeIndex(list(dates)))


def _sharpe(returns: pd.Series, risk_free: float = 0.04) -> float:
    if len(returns) < 2 or returns.std() == 0:
        return 0.0
    excess = returns - risk_free / 252
    return float(excess.mean() / excess.std() * np.sqrt(252))


def _sortino(returns: pd.Series, risk_free: float = 0.04) -> float:
    if len(returns) < 2:
        return 0.0
    excess = returns - risk_free / 252
    down = excess[excess < 0]
    if len(down) == 0 or down.std() == 0:
        return 3.0 if excess.mean() > 0 else 0.0
    return float(excess.mean() / down.std() * np.sqrt(252))


def _max_drawdown(curve: pd.Series) -> float:
    if len(curve) < 2:
        return 0.0
    peak = curve.expanding().max()
    return float(((curve - peak) / peak * 100).min())


def _profit_factor(trades: List[Dict]) -> float:
    wins   = sum(t['pnl_net'] for t in trades if t['pnl_net'] > 0)
    losses = abs(sum(t['pnl_net'] for t in trades if t['pnl_net'] < 0))
    if losses == 0:
        return 999.0 if wins > 0 else 1.0
    return round(wins / losses, 3)


def _max_consec_losses(trades: List[Dict]) -> int:
    best = streak = 0
    for t in trades:
        streak = streak + 1 if t['pnl_net'] < 0 else 0
        best = max(best, streak)
    return best


def _yearly_returns(trades: List[Dict], account_start: float) -> Dict[str, float]:
    by_year: Dict[str, float] = {}
    for t in trades:
        if t['exit_date'] is None:
            continue
        yr = str(t['exit_date'].year)
        by_year[yr] = by_year.get(yr, 0.0) + t['pnl_net']
    return {y: float(round(v / account_start * 100, 2)) for y, v in sorted(by_year.items())}


def _bh_return(df: pd.DataFrame,
               start: pd.Timestamp, end: pd.Timestamp) -> float:
    """Buy-and-hold total return % between two dates (close-to-close)."""
    if df is None or df.empty:
        return 0.0
    sub = df.loc[start:end, 'close']
    if len(sub) < 2:
        return 0.0
    return float((sub.iloc[-1] - sub.iloc[0]) / sub.iloc[0] * 100)


# ── Grading ───────────────────────────────────────────────────────────────────

def _grade(m: Dict, spy_ret: float) -> Tuple[bool, str, str]:
    """
    Returns (passed_gates, grade, notes).

    Minimum gates: 30+ trades, profit_factor > 1.0, 3+ positive years.
    Grade A path 1: beats SPY + Sharpe > 0.8 + max_dd > -25%
    Grade A path 2: Sortino > 1.2 + max_dd > -15% (safe to leverage)
    Grade B:        profit_factor > 1.3 + Sharpe > 0.5 + max_dd > -30%
    Grade C:        profit_factor > 1.1 + positive return
    """
    n, pf    = m['num_trades'], m['profit_factor']
    sharpe   = m['sharpe']
    sortino  = m['sortino']
    dd       = m['max_drawdown']
    ypos     = m['years_positive']
    ret      = m['total_return']
    notes    = []

    passed = True
    if n < 30:
        passed = False; notes.append(f"only {n} trades (need 30+)")
    if pf <= 1.0:
        passed = False; notes.append(f"profit_factor {pf:.2f} ≤ 1.0")
    if ypos < 3:
        passed = False; notes.append(f"only {ypos} positive years (need 3+)")

    if not passed:
        return False, 'FAIL', '; '.join(notes)

    if n < 100:
        notes.append(f"only {n} trades (prefer 100+)")
    if ypos < 5:
        notes.append(f"{ypos} positive years (prefer 5+)")

    note_str = '; '.join(notes)

    if ret > spy_ret and sharpe > 0.8 and dd > -25:
        return True, 'A', f"beats SPY; {note_str}"
    if sortino > 1.2 and dd > -15:
        return True, 'A', f"high sortino low DD; {note_str}"
    if pf > 1.3 and sharpe > 0.5 and dd > -30:
        return True, 'B', note_str
    if pf > 1.1 and ret > 0:
        return True, 'C', note_str

    return True, 'FAIL', f"passed gates but below Grade C; {note_str}"


# ── Core engine ───────────────────────────────────────────────────────────────

def run_backtest(
    symbol: str,
    signal_fn: Callable[[pd.DataFrame], pd.Series],
    signal_name: str,
    signal_type: str,
    exit_type: str,
    timeframe: str = '1day',
    stop_type: str = 'support_atr',
    start_date: str = '2019-01-01',
    end_date: Optional[str] = None,
    account_value: float = 100_000.0,
    save_to_db: bool = True,
    signal_params: Optional[Dict] = None,
) -> Dict:
    """
    Run one complete backtest for (symbol, signal, exit, timeframe).

    Returns a result dict with all metrics + full trade list.
    Saves to backtest_results DB unless save_to_db=False.
    """
    if signal_params is None:
        signal_params = {}

    if exit_type not in EXIT_REGISTRY:
        return {'error': f'unknown exit_type: {exit_type}'}

    # ── Load data ─────────────────────────────────────────────────────────────
    df = load_bars(symbol, timeframe, start_date, end_date)
    if len(df) < 250:
        return {'error': f'insufficient data: {len(df)} bars for {symbol}/{timeframe}'}

    spy_df = (df if symbol == 'SPY'
              else load_bars('SPY', timeframe, start_date, end_date))
    if spy_df.empty:
        return {'error': 'SPY data not available for regime classification'}

    qqq_df = (df if symbol == 'QQQ'
              else load_bars('QQQ', timeframe, start_date, end_date))

    vix_ser = _load_vix(start_date, end_date)
    spy_aligned = spy_df.reindex(df.index, method='ffill')

    # ── Regime (on SPY) ───────────────────────────────────────────────────────
    if len(spy_aligned.dropna()) >= 200:
        regime_series = classify_regime(spy_aligned, vix_ser)
    else:
        regime_series = pd.Series(Regime.RANGING, index=df.index)

    # ── Signal series ─────────────────────────────────────────────────────────
    try:
        signal_series = signal_fn(df).reindex(df.index).fillna(False)
    except Exception as exc:
        return {'error': f'signal_fn raised: {exc}'}

    # ── Pre-compute ATR + slippage model ──────────────────────────────────────
    atr_series = calculate_atr(df)
    slip_model = get_model_for_ticker(symbol)
    exit_cfg   = EXIT_REGISTRY[exit_type]
    exit_fn    = exit_cfg['fn']
    exit_prms  = exit_cfg['params']

    risk_mgr      = PortfolioRiskManager(account_value=account_value)
    current_acct  = account_value
    trades: List[Dict] = []
    last_exit_bar = 0
    WARMUP        = 200  # bars needed for SMA200 etc.

    # ── Diagnostics: count why each signal got rejected ──────────────────────
    diag = {
        'signal_fires':       0,   # times signal returned True
        'overlap_open_trade': 0,   # already in a trade
        'regime_blocked':     0,   # regime filter rejected
        'no_atr':             0,   # ATR was NaN/0
        'no_stop':            0,   # place_stop returned None
        'trade_invalid':      0,   # is_trade_valid said no
        'no_shares':          0,   # position size was 0
        'portfolio_blocked':  0,   # portfolio risk gate
        'trades_taken':       0,
        'regime_block_breakdown': {},   # {regime_name: count}
        'invalid_reasons':        {},   # {reason: count}
    }

    # ── Trade loop ────────────────────────────────────────────────────────────
    for i in range(WARMUP, len(df)):
        if not signal_series.iloc[i]:
            continue
        diag['signal_fires'] += 1

        if i < last_exit_bar:
            diag['overlap_open_trade'] += 1
            continue

        regime  = regime_series.iloc[i]
        if not is_signal_allowed(regime, signal_type):
            diag['regime_blocked'] += 1
            rname = regime.value
            diag['regime_block_breakdown'][rname] = (
                diag['regime_block_breakdown'].get(rname, 0) + 1
            )
            continue

        entry_raw = df['close'].iloc[i]
        atr_val   = atr_series.iloc[i]
        if pd.isna(atr_val) or atr_val <= 0 or pd.isna(entry_raw):
            diag['no_atr'] += 1
            continue

        stop = place_stop(df, i, entry_raw, stop_type)
        if stop is None:
            diag['no_stop'] += 1
            continue

        valid, reason = is_trade_valid(entry_raw, stop, atr_val)
        if not valid:
            diag['trade_invalid'] += 1
            diag['invalid_reasons'][reason] = diag['invalid_reasons'].get(reason, 0) + 1
            continue

        scale     = get_regime_position_scale(regime)
        sizing    = calculate_position_size(current_acct, entry_raw, stop,
                                            max_risk_pct=1.0 * scale)
        if sizing['shares'] == 0:
            diag['no_shares'] += 1
            continue

        allowed, _ = risk_mgr.can_open_trade(symbol, sizing['risk_pct'])
        if not allowed:
            diag['portfolio_blocked'] += 1
            continue

        diag['trades_taken'] += 1

        entry_price = apply_entry_slippage(entry_raw, atr_val, slip_model)
        shares      = sizing['shares']

        risk_mgr.open_position(
            symbol=symbol, entry_price=entry_price, stop_price=stop,
            shares=shares, risk_amount=sizing['risk_amount'],
            risk_pct=sizing['risk_pct'], entry_bar=i,
        )

        exit_idx, exit_raw, exit_reason = exit_fn(df, i, entry_price, stop, **exit_prms)

        exit_price = (apply_stop_slippage(exit_raw, atr_val, slip_model)
                      if 'stop' in exit_reason
                      else apply_exit_slippage(exit_raw, atr_val, slip_model))

        entry_comm = calculate_commission(shares, entry_price, slip_model)
        exit_comm  = calculate_commission(shares, exit_price, slip_model)
        gross_pnl  = (exit_price - entry_price) * shares
        net_pnl    = gross_pnl - entry_comm - exit_comm
        r_mult     = net_pnl / sizing['risk_amount'] if sizing['risk_amount'] > 0 else 0.0

        trades.append({
            'entry_bar':   i,
            'exit_bar':    exit_idx,
            'entry_date':  df.index[i],
            'exit_date':   df.index[exit_idx],
            'entry_price': round(entry_price, 4),
            'exit_price':  round(exit_price, 4),
            'stop_price':  round(stop, 4),
            'shares':      shares,
            'gross_pnl':   round(gross_pnl, 2),
            'pnl_net':     round(net_pnl, 2),
            'r_multiple':  round(r_mult, 2),
            'hold_bars':   exit_idx - i,
            'exit_reason': exit_reason,
            'regime':      regime.value,
            'won':         net_pnl > 0,
        })

        risk_mgr.close_position(symbol)
        current_acct += net_pnl
        last_exit_bar = exit_idx

    # ── Handle no trades ──────────────────────────────────────────────────────
    if not trades:
        return {
            'error': 'no trades generated',
            'symbol': symbol, 'signal_name': signal_name,
            'exit_type': exit_type, 'timeframe': timeframe,
            'diagnostics': diag,
        }

    # ── Compute metrics ───────────────────────────────────────────────────────
    n       = len(trades)
    wins    = [t for t in trades if t['won']]
    losses  = [t for t in trades if not t['won']]
    wr      = len(wins) / n * 100
    avg_win = float(np.mean([t['pnl_net'] for t in wins])) if wins else 0.0
    avg_los = float(np.mean([t['pnl_net'] for t in losses])) if losses else 0.0

    curve        = _equity_curve(trades, account_value)
    total_ret    = float((curve.iloc[-1] - account_value) / account_value * 100)
    period_start = df.index[WARMUP]
    period_end   = df.index[-1]
    period_yrs   = max((period_end - period_start).days / 365.25, 0.01)
    ann_ret      = ((1 + total_ret / 100) ** (1 / period_yrs) - 1) * 100

    tr_returns   = pd.Series([t['pnl_net'] / account_value for t in trades])
    pf           = _profit_factor(trades)
    yearly       = _yearly_returns(trades, account_value)
    spy_ret      = _bh_return(spy_df, period_start, period_end)
    qqq_ret      = _bh_return(qqq_df, period_start, period_end)
    ticker_bh    = _bh_return(df,     period_start, period_end)

    metrics = {
        'num_trades':        n,
        'win_rate':          round(wr, 2),
        'avg_win':           round(avg_win, 2),
        'avg_loss':          round(avg_los, 2),
        'avg_hold_bars':     round(float(np.mean([t['hold_bars'] for t in trades])), 1),
        'max_consec_losses': _max_consec_losses(trades),
        'expectancy':        round(wr / 100 * avg_win + (1 - wr / 100) * avg_los, 2),
        'profit_factor':     pf,
        'total_return':      round(total_ret, 2),
        'annual_return':     round(ann_ret, 2),
        'spy_return':        round(spy_ret, 2),
        'qqq_return':        round(qqq_ret, 2),
        'ticker_bh_return':  round(ticker_bh, 2),
        'alpha':             round(total_ret - spy_ret, 2),
        'alpha_vs_ticker':   round(total_ret - ticker_bh, 2),
        'sharpe':            round(_sharpe(tr_returns), 3),
        'sortino':           round(_sortino(tr_returns), 3),
        'max_drawdown':      round(_max_drawdown(curve), 2),
        'volatility':        round(float(tr_returns.std() * np.sqrt(252)), 3),
        'years_positive':    sum(1 for v in yearly.values() if v > 0),
        'yearly_returns':    yearly,
    }

    passed, grade, notes = _grade(metrics, spy_ret)

    strategy_id = (f"{signal_name.upper()}_{timeframe.upper()}_"
                   f"{stop_type.upper()}_{exit_type.upper()}")

    result = {
        'strategy_id':   strategy_id,
        'strategy_desc': (f"{signal_name} on {symbol} {timeframe} | "
                          f"stop={stop_type} exit={exit_type}"),
        'symbol':        symbol,
        'timeframe':     timeframe,
        'start_date':    period_start.date(),
        'end_date':      period_end.date(),
        'period_years':  round(period_yrs, 2),
        'signal_name':   signal_name,
        'signal_params': signal_params,
        'stop_type':     stop_type,
        'exit_type':     exit_type,
        'passed_gates':  passed,
        'grade':         grade,
        'notes':         notes,
        'trades':        trades,
        'diagnostics':   diag,
        **metrics,
    }

    if save_to_db:
        try:
            save_result({k: v for k, v in result.items()
                         if k not in ('trades', 'diagnostics')})
        except Exception as exc:
            result['db_error'] = str(exc)

    return result


# ── Pretty print ──────────────────────────────────────────────────────────────

def print_result(result: Dict) -> None:
    if 'error' in result:
        print(f"\n[ERROR] {result['error']}")
        if 'diagnostics' in result:
            _print_diagnostics(result['diagnostics'])
        return

    icons = {'A': '★★★', 'B': '★★☆', 'C': '★☆☆', 'FAIL': '✗'}
    g = result['grade']
    print(f"""
{'='*60}
{icons.get(g,'?')}  {result['strategy_id']}   [{g}]
{'='*60}
Symbol/TF  : {result['symbol']} / {result['timeframe']} ({result['period_years']:.1f}y)
Signal     : {result['signal_name']}
Stop/Exit  : {result['stop_type']} / {result['exit_type']}

RETURNS
  Strategy  : {result['total_return']:+.1f}%   Annual: {result['annual_return']:+.1f}%
  Ticker BH : {result['ticker_bh_return']:+.1f}%   (alpha vs ticker: {result['alpha_vs_ticker']:+.1f}%)
  SPY BH    : {result['spy_return']:+.1f}%   (alpha vs SPY: {result['alpha']:+.1f}%)
  QQQ BH    : {result['qqq_return']:+.1f}%

RISK
  Sharpe    : {result['sharpe']:.2f}   Sortino: {result['sortino']:.2f}
  Max DD    : {result['max_drawdown']:.1f}%   Vol: {result['volatility']:.3f}

TRADES ({result['num_trades']} total)
  Win rate  : {result['win_rate']:.1f}%   PF: {result['profit_factor']:.2f}
  Avg W/L   : ${result['avg_win']:,.0f} / ${result['avg_loss']:,.0f}
  Expectancy: ${result['expectancy']:,.0f}   Max consec L: {result['max_consec_losses']}
  Avg hold  : {result['avg_hold_bars']:.0f} bars

YEARLY     : {result['yearly_returns']}
  Positive : {result['years_positive']} years

NOTES: {result['notes']}""")

    if 'diagnostics' in result:
        _print_diagnostics(result['diagnostics'])
    print('=' * 60)


def _print_diagnostics(diag: Dict) -> None:
    fired = diag['signal_fires']
    taken = diag['trades_taken']
    print(f"""
DIAGNOSTICS — why signals didn't become trades
  Signals fired         : {fired}
  → trades taken        : {taken}
  → overlap open trade  : {diag['overlap_open_trade']}
  → regime blocked      : {diag['regime_blocked']}   {diag['regime_block_breakdown'] or ''}
  → ATR missing/zero    : {diag['no_atr']}
  → no valid stop found : {diag['no_stop']}
  → trade invalid       : {diag['trade_invalid']}   {diag['invalid_reasons'] or ''}
  → position size = 0   : {diag['no_shares']}
  → portfolio gate      : {diag['portfolio_blocked']}""")
