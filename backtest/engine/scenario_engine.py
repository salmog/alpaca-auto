"""
SCENARIO ENGINE
===============
Multi-timeframe orchestrator for complex strategies.

Capabilities beyond `backtest_engine.run_backtest`:
  1. Multi-timeframe ENTRY conditions (e.g., weekly trend + daily reversal)
  2. Dynamic EXIT signals on a lower timeframe (e.g., exit when 1h breaks EMA26)
  3. Both LONG and SHORT direction support
  4. Per-trade execution log with full diagnostic trail

Higher-TF entry conditions are projected onto the entry-TF timeline
(forward-fill: a True weekly bar makes all 5 daily bars within it True).

Lower-TF dynamic exits are checked per lower-TF bar; the trade exits on the
entry-TF bar that contains the trigger (close price at trigger time).
"""

from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from backtest.engine.backtest_engine import load_bars, _bh_return
from backtest.engine.exit_library import EXIT_REGISTRY
from backtest.engine.exit_signals  import EXIT_SIGNAL_REGISTRY
from backtest.engine.portfolio_risk import PortfolioRiskManager
from backtest.engine.results_db import save_result
from backtest.engine.slippage import (
    apply_entry_slippage, apply_exit_slippage, apply_stop_slippage,
    calculate_commission, get_model_for_ticker,
)
from backtest.engine.stop_engine import (
    calculate_atr, calculate_position_size, is_trade_valid,
    place_stop, place_short_stop,
)
from backtest.signals.regime import (
    Regime, classify_regime, get_regime_position_scale, is_signal_allowed,
)


# ── Data classes ──────────────────────────────────────────────────────────────

@dataclass
class EntryCondition:
    """One condition in the entry stack. Multiple conditions are AND'd."""
    tf:        str                          # '1day', '1week', '1month', '4h', '1h'
    signal_fn: Callable[[pd.DataFrame], pd.Series]
    name:      str


@dataclass
class Scenario:
    """Complete strategy definition — composable entry + exit + risk."""
    strategy_id:    str
    description:    str
    direction:      str                      # 'long' or 'short'
    entry_tf:       str                      # primary timeframe for trade execution
    entry_conditions: List[EntryCondition]   # all must be True (AND'd)
    signal_type:    str                      # for regime gate (trend/momentum/etc.)

    # Stop
    stop_type:      str = 'support_atr'
    stop_atr_mult:  float = 1.0

    # Take-profit / trailing exit (entry-TF based, from EXIT_REGISTRY)
    exit_type:      str = 'rr_2_1'

    # Optional dynamic exit on a lower TF (from EXIT_SIGNAL_REGISTRY)
    dynamic_exit:   Optional[str] = None

    # Regime gate
    regime_gate:    str = 'standard'         # 'standard', 'loose', 'none'

    # Misc
    tags:           List[str] = field(default_factory=list)


# ── Multi-TF projection ───────────────────────────────────────────────────────

def project_higher_tf_to_entry(higher: pd.Series, entry_index: pd.DatetimeIndex
                                ) -> pd.Series:
    """
    Project a higher-TF boolean series onto the entry TF index.
    Forward-fills True values (a True weekly bar applies to all daily bars
    until the next weekly bar).
    """
    if higher is None or higher.empty:
        return pd.Series(False, index=entry_index)
    aligned = higher.reindex(entry_index, method='ffill').fillna(False)
    return aligned.astype(bool)


# ── Stop placement (long & short aware) ───────────────────────────────────────

def _place_directional_stop(df: pd.DataFrame, idx: int, entry_price: float,
                            direction: str, stop_type: str,
                            atr_mult: float = 1.0) -> Optional[float]:
    if direction == 'long':
        return place_stop(df, idx, entry_price, stop_type, atr_mult=atr_mult)
    else:
        return place_short_stop(df, idx, entry_price, atr_mult=atr_mult)


def _validate_directional(entry: float, stop: float, atr: float,
                          direction: str) -> Tuple[bool, str]:
    if direction == 'long':
        return is_trade_valid(entry, stop, atr)
    risk_pct = (stop - entry) / entry * 100
    if stop <= entry:
        return False, "stop below entry (short)"
    if risk_pct > 8.0:
        return False, f"stop too far: {risk_pct:.1f}%"
    if risk_pct < 0.3:
        return False, f"stop too tight: {risk_pct:.1f}%"
    if atr > 0 and (stop - entry) > 2.5 * atr:
        return False, "stop > 2.5 ATR away"
    return True, "ok"


# ── Dynamic exit lookup ───────────────────────────────────────────────────────

def _find_dynamic_exit_bar(lower_tf_df: pd.DataFrame,
                            exit_signal: pd.Series,
                            trade_start: pd.Timestamp,
                            trade_end_max: pd.Timestamp,
                            entry_index: pd.DatetimeIndex) -> Optional[int]:
    """
    Search for the first True bar in `exit_signal` between trade_start and
    trade_end_max. Returns the entry-TF bar INDEX where that lower-TF
    timestamp falls (or None if no trigger).
    """
    if lower_tf_df is None or lower_tf_df.empty or exit_signal is None:
        return None

    window = exit_signal[(exit_signal.index > trade_start)
                          & (exit_signal.index <= trade_end_max)]
    triggers = window[window]
    if triggers.empty:
        return None

    trigger_ts = triggers.index[0]
    # Find entry-TF bar that contains/follows this timestamp
    candidates = entry_index[entry_index >= trigger_ts]
    if len(candidates) == 0:
        return None
    target_ts = candidates[0]
    return entry_index.get_loc(target_ts)


# ── Core scenario runner ──────────────────────────────────────────────────────

def run_scenario(
    symbol: str,
    scenario: Scenario,
    start_date: str = '2019-01-01',
    end_date: Optional[str] = None,
    account_value: float = 100_000.0,
    save_to_db: bool = True,
) -> Dict:
    """
    Run a multi-TF scenario backtest.

    Returns a result dict identical in shape to backtest_engine.run_backtest
    but with additional keys: 'direction', 'scenario_id', 'tags'.
    """
    # ── Load data on all needed timeframes ────────────────────────────────────
    needed_tfs = {scenario.entry_tf} | {c.tf for c in scenario.entry_conditions}
    if scenario.dynamic_exit:
        needed_tfs.add(EXIT_SIGNAL_REGISTRY[scenario.dynamic_exit]['tf'])

    data: Dict[str, pd.DataFrame] = {}
    for tf in needed_tfs:
        try:
            data[tf] = load_bars(symbol, tf, start_date, end_date)
        except Exception as exc:
            return {'error': f'failed to load {tf} for {symbol}: {exc}',
                    'strategy_id': scenario.strategy_id, 'symbol': symbol}

    df = data[scenario.entry_tf]
    if len(df) < 250:
        return {'error': f'insufficient {scenario.entry_tf} data ({len(df)} bars)',
                'strategy_id': scenario.strategy_id, 'symbol': symbol}

    # Benchmarks
    spy_df = (df if symbol == 'SPY'
              else load_bars('SPY', scenario.entry_tf, start_date, end_date))
    qqq_df = (df if symbol == 'QQQ'
              else load_bars('QQQ', scenario.entry_tf, start_date, end_date))
    if spy_df.empty:
        return {'error': 'SPY data not available', 'strategy_id': scenario.strategy_id}

    # ── Compute regime on SPY ─────────────────────────────────────────────────
    try:
        from backtest.engine.backtest_engine import _load_vix
        vix_ser     = _load_vix(start_date, end_date)
        spy_aligned = spy_df.reindex(df.index, method='ffill')
        if len(spy_aligned.dropna()) >= 200:
            regime_series = classify_regime(spy_aligned, vix_ser)
        else:
            regime_series = pd.Series(Regime.RANGING, index=df.index)
    except Exception:
        regime_series = pd.Series(Regime.RANGING, index=df.index)

    # ── Compute each entry condition on its TF, project to entry TF ──────────
    entry_signals: List[pd.Series] = []
    for cond in scenario.entry_conditions:
        try:
            raw = cond.signal_fn(data[cond.tf])
        except Exception as exc:
            return {'error': f"condition {cond.name} on {cond.tf} failed: {exc}",
                    'strategy_id': scenario.strategy_id}
        if cond.tf == scenario.entry_tf:
            projected = raw.reindex(df.index).fillna(False).astype(bool)
        else:
            projected = project_higher_tf_to_entry(raw, df.index)
        entry_signals.append(projected)

    if not entry_signals:
        return {'error': 'no entry conditions defined',
                'strategy_id': scenario.strategy_id}

    combined = entry_signals[0]
    for s in entry_signals[1:]:
        combined = combined & s

    # ── Pre-compute dynamic exit signal on its TF ────────────────────────────
    dyn_exit_signal = None
    dyn_exit_df     = None
    if scenario.dynamic_exit:
        cfg = EXIT_SIGNAL_REGISTRY[scenario.dynamic_exit]
        dyn_exit_df = data[cfg['tf']]
        try:
            dyn_exit_signal = cfg['fn'](dyn_exit_df)
        except Exception as exc:
            dyn_exit_signal = pd.Series(False, index=dyn_exit_df.index)

    atr_series = calculate_atr(df)
    slip_model = get_model_for_ticker(symbol)
    exit_cfg   = EXIT_REGISTRY[scenario.exit_type]
    exit_fn    = exit_cfg['fn']
    exit_prms  = exit_cfg['params']

    risk_mgr     = PortfolioRiskManager(account_value=account_value)
    current_acct = account_value
    trades: List[Dict] = []
    last_exit_bar = 0
    WARMUP        = 200
    direction     = scenario.direction

    diag = {'signal_fires': 0, 'overlap': 0, 'regime_blocked': 0,
            'no_atr': 0, 'no_stop': 0, 'invalid': 0, 'no_shares': 0,
            'portfolio_blocked': 0, 'trades_taken': 0,
            'dynamic_exits': 0}

    # ── Trade loop ────────────────────────────────────────────────────────────
    for i in range(WARMUP, len(df)):
        if not combined.iloc[i]:
            continue
        diag['signal_fires'] += 1

        if i < last_exit_bar:
            diag['overlap'] += 1
            continue

        regime = regime_series.iloc[i]
        if scenario.regime_gate == 'standard':
            if not is_signal_allowed(regime, scenario.signal_type):
                diag['regime_blocked'] += 1
                continue

        entry_raw = df['close'].iloc[i]
        atr_val   = atr_series.iloc[i]
        if pd.isna(atr_val) or atr_val <= 0 or pd.isna(entry_raw):
            diag['no_atr'] += 1
            continue

        stop = _place_directional_stop(df, i, entry_raw, direction,
                                        scenario.stop_type, scenario.stop_atr_mult)
        if stop is None:
            diag['no_stop'] += 1
            continue

        valid, _ = _validate_directional(entry_raw, stop, atr_val, direction)
        if not valid:
            diag['invalid'] += 1
            continue

        scale  = (get_regime_position_scale(regime) if scenario.regime_gate == 'standard'
                   else 1.0)
        # For shorts, swap entry/stop in sizing call
        if direction == 'long':
            sizing = calculate_position_size(current_acct, entry_raw, stop,
                                              max_risk_pct=1.0 * scale)
        else:
            sizing = calculate_position_size(current_acct, stop, entry_raw,
                                              max_risk_pct=1.0 * scale)
            sizing['stop_distance_pct'] = -sizing['stop_distance_pct']

        if sizing['shares'] == 0:
            diag['no_shares'] += 1
            continue

        allowed, _ = risk_mgr.can_open_trade(symbol, sizing['risk_pct'])
        if not allowed:
            diag['portfolio_blocked'] += 1
            continue

        # ── Entry execution ───────────────────────────────────────────────────
        if direction == 'long':
            entry_price = apply_entry_slippage(entry_raw, atr_val, slip_model)
        else:
            # short entry: sell at slightly lower than ideal (worse for shorts)
            entry_price = apply_exit_slippage(entry_raw, atr_val, slip_model)
        shares = sizing['shares']

        risk_mgr.open_position(
            symbol=symbol, entry_price=entry_price, stop_price=stop,
            shares=shares, risk_amount=sizing['risk_amount'],
            risk_pct=sizing['risk_pct'], entry_bar=i,
        )

        # ── Determine exit ────────────────────────────────────────────────────
        # Standard exit (entry TF) — for longs, use existing exit fns;
        # for shorts, use a simple manual loop with reversed logic.
        if direction == 'long':
            std_exit_idx, std_exit_raw, std_reason = exit_fn(
                df, i, entry_price, stop, **exit_prms
            )
        else:
            std_exit_idx, std_exit_raw, std_reason = _short_exit_loop(
                df, i, entry_price, stop, scenario.exit_type, exit_prms
            )

        # Dynamic exit (lower TF) — does it fire BEFORE the standard exit?
        final_idx, final_raw, final_reason = std_exit_idx, std_exit_raw, std_reason
        if dyn_exit_signal is not None:
            entry_ts = df.index[i]
            std_exit_ts = df.index[std_exit_idx]
            dyn_idx = _find_dynamic_exit_bar(
                dyn_exit_df, dyn_exit_signal,
                entry_ts, std_exit_ts, df.index,
            )
            if dyn_idx is not None and dyn_idx < std_exit_idx:
                final_idx    = dyn_idx
                final_raw    = df['close'].iloc[dyn_idx]
                final_reason = f'dyn_{scenario.dynamic_exit}'
                diag['dynamic_exits'] += 1

        # Apply slippage on exit
        if 'stop' in final_reason:
            exit_price = apply_stop_slippage(final_raw, atr_val, slip_model)
        else:
            if direction == 'long':
                exit_price = apply_exit_slippage(final_raw, atr_val, slip_model)
            else:
                exit_price = apply_entry_slippage(final_raw, atr_val, slip_model)

        # P&L
        entry_comm = calculate_commission(shares, entry_price, slip_model)
        exit_comm  = calculate_commission(shares, exit_price, slip_model)
        if direction == 'long':
            gross = (exit_price - entry_price) * shares
        else:
            gross = (entry_price - exit_price) * shares
        net    = gross - entry_comm - exit_comm
        r_mult = net / sizing['risk_amount'] if sizing['risk_amount'] > 0 else 0.0

        trades.append({
            'entry_bar':   i,
            'exit_bar':    final_idx,
            'entry_date':  df.index[i],
            'exit_date':   df.index[final_idx],
            'entry_price': round(entry_price, 4),
            'exit_price':  round(exit_price, 4),
            'stop_price':  round(stop, 4),
            'shares':      shares,
            'gross_pnl':   round(gross, 2),
            'pnl_net':     round(net, 2),
            'r_multiple':  round(r_mult, 2),
            'hold_bars':   final_idx - i,
            'exit_reason': final_reason,
            'regime':      regime.value,
            'direction':   direction,
            'won':         net > 0,
        })

        diag['trades_taken'] += 1
        risk_mgr.close_position(symbol)
        current_acct += net
        last_exit_bar = final_idx

    # ── Compute metrics + assemble result ─────────────────────────────────────
    if not trades:
        return {
            'error': 'no trades generated',
            'strategy_id': scenario.strategy_id,
            'symbol': symbol,
            'direction': direction,
            'diagnostics': diag,
        }

    return _build_result(symbol, scenario, trades, df, spy_df, qqq_df,
                         account_value, diag, save_to_db)


def _short_exit_loop(df: pd.DataFrame, entry_idx: int, entry_price: float,
                      stop_price: float, exit_type: str, params: dict
                      ) -> Tuple[int, float, str]:
    """Manual short exit loop (mirror of long exit logic)."""
    risk = stop_price - entry_price

    if exit_type.startswith('rr_'):
        target_rr = params.get('target_rr', 2.0)
        target = entry_price - (target_rr * risk)
        for i in range(entry_idx + 1, len(df)):
            high = df['high'].iloc[i]
            low  = df['low'].iloc[i]
            if high >= stop_price:
                return i, stop_price, 'stop_hit'
            if low <= target:
                return i, target, f'target_{target_rr}R_short'
        last = len(df) - 1
        return last, df['close'].iloc[last], 'end_of_data'

    if exit_type.startswith('time_'):
        n = params.get('n_bars', 20)
        max_idx = min(entry_idx + n, len(df) - 1)
        for i in range(entry_idx + 1, max_idx + 1):
            if df['high'].iloc[i] >= stop_price:
                return i, stop_price, 'stop_hit'
        return max_idx, df['close'].iloc[max_idx], f'time_{n}bars'

    # Default: hold to end
    last = len(df) - 1
    return last, df['close'].iloc[last], 'end_of_data'


def _build_result(symbol, scenario, trades, df, spy_df, qqq_df,
                   account_value, diag, save_to_db):
    """Compute all metrics and assemble result dict (mirrors backtest_engine)."""
    from backtest.engine.backtest_engine import (
        _equity_curve, _max_drawdown, _max_consec_losses,
        _profit_factor, _sharpe, _sortino, _yearly_returns, _grade,
    )
    n        = len(trades)
    wins     = [t for t in trades if t['won']]
    losses   = [t for t in trades if not t['won']]
    wr       = len(wins) / n * 100
    avg_win  = float(np.mean([t['pnl_net'] for t in wins])) if wins else 0.0
    avg_los  = float(np.mean([t['pnl_net'] for t in losses])) if losses else 0.0

    curve        = _equity_curve(trades, account_value)
    total_ret    = float((curve.iloc[-1] - account_value) / account_value * 100)
    period_start = df.index[200]
    period_end   = df.index[-1]
    period_yrs   = max((period_end - period_start).days / 365.25, 0.01)
    ann_ret      = ((1 + total_ret / 100) ** (1 / period_yrs) - 1) * 100

    tr_returns = pd.Series([t['pnl_net'] / account_value for t in trades])
    pf         = _profit_factor(trades)
    yearly     = _yearly_returns(trades, account_value)
    spy_ret    = _bh_return(spy_df, period_start, period_end)
    qqq_ret    = _bh_return(qqq_df, period_start, period_end)
    ticker_bh  = _bh_return(df, period_start, period_end)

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

    result = {
        'strategy_id':   scenario.strategy_id,
        'strategy_desc': scenario.description,
        'symbol':        symbol,
        'timeframe':     scenario.entry_tf,
        'direction':     scenario.direction,
        'tags':          scenario.tags,
        'start_date':    period_start.date(),
        'end_date':      period_end.date(),
        'period_years':  round(period_yrs, 2),
        'signal_name':   ' + '.join(c.name for c in scenario.entry_conditions),
        'signal_params': {'tfs': [c.tf for c in scenario.entry_conditions],
                          'dyn_exit': scenario.dynamic_exit},
        'stop_type':     scenario.stop_type,
        'exit_type':     scenario.exit_type + (
                            f'+{scenario.dynamic_exit}' if scenario.dynamic_exit else ''),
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
                          if k not in ('trades', 'diagnostics', 'tags', 'direction')})
        except Exception as exc:
            result['db_error'] = str(exc)

    return result
