"""
STRATEGY CATALOG
================
Programmatic registry of all 2,000+ backtesting scenarios.

The catalog is a list of `Scenario` objects. Each represents one complete test
to run against one ticker. The strategy_runner iterates the catalog × tickers.

Categories generated here:
  1. Single-signal trend (long/short)
  2. Single-signal momentum (long/short)
  3. Single-signal volatility/squeeze
  4. Breakout entries: 20-day, 52-week, swing high
  5. Retest entries: same set + retest variants
  6. Multi-TF confluence: weekly + daily, monthly + weekly
  7. Dynamic exits: each entry × multiple lower-TF exit signals
  8. Short-side mirrors of breakout/momentum

Usage:
  from backtest.strategies.catalog import build_catalog
  scenarios = build_catalog()
  print(f"{len(scenarios)} strategies in catalog")
"""

from typing import List

from backtest.engine.scenario_engine import EntryCondition, Scenario

# Entry signals
from backtest.signals.breakout_retest import (
    breakout_20d_high, breakout_20d_high_with_volume, breakout_52w_high,
    breakout_swing_high, breakdown_20d_low, breakdown_20d_low_with_volume,
    breakdown_52w_low, breakdown_swing_low,
    retest_20d_breakout, retest_20d_breakout_low_volume, retest_52w_breakout,
    retest_swing_high_breakout,
    retest_20d_breakdown, retest_20d_breakdown_low_volume,
    support_held_then_retest_low_vol,
)
from backtest.signals.trend import (
    sma_cross_bull, sma_cross_bear, ema_cross_bull, ema_cross_bear,
    golden_cross, death_cross, price_above_sma, price_below_sma,
    sma_stack_bull, sma_stack_bear, higher_highs_higher_lows,
    lower_highs_lower_lows, adx_bull_trend,
)
from backtest.signals.momentum import (
    rsi_oversold, rsi_overbought, rsi_cross_up_from_oversold,
    rsi_cross_down_from_overbought, rsi_bullish_divergence,
    macd_cross_bull, macd_cross_bear, macd_histogram_turns_positive,
    stochastic_cross_bull, momentum_acceleration,
)
from backtest.signals.volatility import (
    bb_lower_touch, bb_upper_touch, bb_breakout_up, bb_breakout_down,
    bb_squeeze_release_up, ttm_squeeze_fire_up, atr_expansion,
)
from backtest.signals.volume import (
    volume_spike, obv_trending_up, obv_bullish_divergence,
    accumulation_pattern, climax_volume,
)
from backtest.signals.support_resistance import (
    near_support, near_resistance, support_retest_bull,
    resistance_retest_bear,
)


# ── Common parameter sets ─────────────────────────────────────────────────────

STOP_ATR_VARIANTS = [
    ('support_atr_1.0', 'support_atr', 1.0),
    ('support_atr_1.5', 'support_atr', 1.5),
    ('atr_only_1.5',    'atr_only',    1.5),
]

# Entry-TF take-profit / trailing exits
TP_VARIANTS = [
    'rr_2_1', 'rr_3_1', 'rr_scale', 'trail_2atr', 'hybrid_2R_20d',
]

# Lower-TF dynamic exits (the user's 1h EMA breakdown idea + variations)
DYN_EXIT_VARIANTS = [
    None,                       # no dynamic exit (use TP only)
    'ema12_break_1h',           # user's example
    'ema26_break_1h',           # slower
    'ema12_or_26_break_1h',     # whichever fires first
    'macd_bear_1h',             # MACD turn negative
    'sma20_break_4h',           # 4h SMA20 break
    'weakness_composite_1h',    # 2 of 3 weakness signals
]


# ── Builder helpers ───────────────────────────────────────────────────────────

def _id(prefix: str, *parts) -> str:
    return prefix + '_' + '_'.join(str(p).upper().replace('.', '') for p in parts)


def _add(out: list, scenario: Scenario):
    out.append(scenario)


# ── Category 1: Single-signal TREND (long-only and short-only) ────────────────

TREND_LONG_SIGNALS = [
    ('sma_cross_bull',        sma_cross_bull),
    ('ema_cross_bull',        ema_cross_bull),
    ('golden_cross',          golden_cross),
    ('price_above_sma200',    price_above_sma),
    ('sma_stack_bull',        sma_stack_bull),
    ('higher_highs_lows',     higher_highs_higher_lows),
    ('adx_bull_trend',        adx_bull_trend),
]

TREND_SHORT_SIGNALS = [
    ('sma_cross_bear',        sma_cross_bear),
    ('ema_cross_bear',        ema_cross_bear),
    ('death_cross',           death_cross),
    ('sma_stack_bear',        sma_stack_bear),
    ('lower_highs_lows',      lower_highs_lower_lows),
]


def build_trend_strategies() -> List[Scenario]:
    out: List[Scenario] = []
    for tf in ['1day', '1week']:
        for sig_name, sig_fn in TREND_LONG_SIGNALS:
            for stop_id, stop_type, atr_mult in STOP_ATR_VARIANTS:
                for tp in ['rr_2_1', 'rr_3_1', 'trail_2atr']:
                    for dyn in [None, 'ema26_break_1h']:
                        sid = _id('TREND_L', sig_name, tf, stop_id, tp, dyn or 'no_dyn')
                        _add(out, Scenario(
                            strategy_id=sid,
                            description=f"LONG {sig_name} on {tf}, stop={stop_type}({atr_mult}×ATR), tp={tp}, dyn_exit={dyn}",
                            direction='long',
                            entry_tf=tf,
                            entry_conditions=[EntryCondition(tf, sig_fn, sig_name)],
                            signal_type='trend',
                            stop_type=stop_type,
                            stop_atr_mult=atr_mult,
                            exit_type=tp,
                            dynamic_exit=dyn,
                            tags=['single_signal', 'trend', 'long'],
                        ))

        for sig_name, sig_fn in TREND_SHORT_SIGNALS:
            for stop_id, stop_type, atr_mult in STOP_ATR_VARIANTS[:2]:
                for tp in ['rr_2_1', 'rr_3_1']:
                    sid = _id('TREND_S', sig_name, tf, stop_id, tp)
                    _add(out, Scenario(
                        strategy_id=sid,
                        description=f"SHORT {sig_name} on {tf}, stop={stop_type}, tp={tp}",
                        direction='short',
                        entry_tf=tf,
                        entry_conditions=[EntryCondition(tf, sig_fn, sig_name)],
                        signal_type='trend',
                        stop_type=stop_type,
                        stop_atr_mult=atr_mult,
                        exit_type=tp,
                        tags=['single_signal', 'trend', 'short'],
                    ))
    return out


# ── Category 2: Single-signal MOMENTUM ────────────────────────────────────────

MOMENTUM_LONG = [
    ('rsi_cross_up_oversold',   rsi_cross_up_from_oversold),
    ('rsi_bullish_divergence',  rsi_bullish_divergence),
    ('macd_cross_bull',         macd_cross_bull),
    ('macd_hist_pos',           macd_histogram_turns_positive),
    ('stoch_cross_bull',        stochastic_cross_bull),
    ('momentum_accel',          momentum_acceleration),
]

MOMENTUM_SHORT = [
    ('rsi_cross_down_overbought', rsi_cross_down_from_overbought),
    ('macd_cross_bear',           macd_cross_bear),
]


def build_momentum_strategies() -> List[Scenario]:
    out: List[Scenario] = []
    for tf in ['1day', '4h']:
        for sig_name, sig_fn in MOMENTUM_LONG:
            for stop_id, stop_type, atr_mult in STOP_ATR_VARIANTS[:2]:
                for tp in ['rr_2_1', 'rr_3_1', 'time_20', 'hybrid_2R_20d']:
                    for dyn in [None, 'ema12_break_1h', 'macd_bear_1h']:
                        sid = _id('MOM_L', sig_name, tf, stop_id, tp, dyn or 'no_dyn')
                        _add(out, Scenario(
                            strategy_id=sid,
                            description=f"LONG {sig_name} on {tf}, stop={stop_type}, tp={tp}, dyn={dyn}",
                            direction='long',
                            entry_tf=tf,
                            entry_conditions=[EntryCondition(tf, sig_fn, sig_name)],
                            signal_type='momentum',
                            stop_type=stop_type,
                            stop_atr_mult=atr_mult,
                            exit_type=tp,
                            dynamic_exit=dyn,
                            tags=['single_signal', 'momentum', 'long'],
                        ))
        for sig_name, sig_fn in MOMENTUM_SHORT:
            for tp in ['rr_2_1', 'time_20']:
                sid = _id('MOM_S', sig_name, tf, tp)
                _add(out, Scenario(
                    strategy_id=sid,
                    description=f"SHORT {sig_name} on {tf}",
                    direction='short',
                    entry_tf=tf,
                    entry_conditions=[EntryCondition(tf, sig_fn, sig_name)],
                    signal_type='momentum',
                    exit_type=tp,
                    tags=['single_signal', 'momentum', 'short'],
                ))
    return out


# ── Category 3: BREAKOUT entries (long & short) ───────────────────────────────

BREAKOUT_LONG = [
    ('breakout_20d_high',         breakout_20d_high),
    ('breakout_20d_high_volume',  breakout_20d_high_with_volume),
    ('breakout_52w_high',         breakout_52w_high),
    ('breakout_swing_high',       breakout_swing_high),
]

BREAKDOWN_SHORT = [
    ('breakdown_20d_low',          breakdown_20d_low),
    ('breakdown_20d_low_volume',   breakdown_20d_low_with_volume),
    ('breakdown_52w_low',          breakdown_52w_low),
    ('breakdown_swing_low',        breakdown_swing_low),
]


def build_breakout_strategies() -> List[Scenario]:
    out: List[Scenario] = []
    for tf in ['1day', '1week']:
        for sig_name, sig_fn in BREAKOUT_LONG:
            for stop_id, stop_type, atr_mult in STOP_ATR_VARIANTS:
                for tp in TP_VARIANTS:
                    for dyn in DYN_EXIT_VARIANTS:
                        sid = _id('BO_L', sig_name, tf, stop_id, tp, dyn or 'no_dyn')
                        _add(out, Scenario(
                            strategy_id=sid,
                            description=f"BREAKOUT LONG {sig_name} on {tf}, stop={stop_type}({atr_mult}×ATR), tp={tp}, dyn={dyn}",
                            direction='long',
                            entry_tf=tf,
                            entry_conditions=[EntryCondition(tf, sig_fn, sig_name)],
                            signal_type='breakout',
                            stop_type=stop_type,
                            stop_atr_mult=atr_mult,
                            exit_type=tp,
                            dynamic_exit=dyn,
                            tags=['breakout', 'long', tf],
                        ))
        for sig_name, sig_fn in BREAKDOWN_SHORT:
            for stop_id, stop_type, atr_mult in STOP_ATR_VARIANTS[:2]:
                for tp in ['rr_2_1', 'rr_3_1', 'trail_2atr']:
                    sid = _id('BO_S', sig_name, tf, stop_id, tp)
                    _add(out, Scenario(
                        strategy_id=sid,
                        description=f"BREAKDOWN SHORT {sig_name} on {tf}",
                        direction='short',
                        entry_tf=tf,
                        entry_conditions=[EntryCondition(tf, sig_fn, sig_name)],
                        signal_type='breakout',
                        stop_type=stop_type,
                        stop_atr_mult=atr_mult,
                        exit_type=tp,
                        tags=['breakout', 'short', tf],
                    ))
    return out


# ── Category 4: RETEST entries ────────────────────────────────────────────────

RETEST_LONG = [
    ('retest_20d_breakout',          retest_20d_breakout),
    ('retest_20d_breakout_low_vol',  retest_20d_breakout_low_volume),
    ('retest_52w_breakout',          retest_52w_breakout),
    ('retest_swing_high',            retest_swing_high_breakout),
]

RETEST_SHORT = [
    ('retest_20d_breakdown',          retest_20d_breakdown),
    ('retest_20d_breakdown_low_vol',  retest_20d_breakdown_low_volume),
]


def build_retest_strategies() -> List[Scenario]:
    out: List[Scenario] = []
    for tf in ['1day', '1week']:
        for sig_name, sig_fn in RETEST_LONG:
            for stop_id, stop_type, atr_mult in STOP_ATR_VARIANTS:
                for tp in TP_VARIANTS:
                    for dyn in DYN_EXIT_VARIANTS:
                        sid = _id('RT_L', sig_name, tf, stop_id, tp, dyn or 'no_dyn')
                        _add(out, Scenario(
                            strategy_id=sid,
                            description=f"RETEST LONG {sig_name} on {tf}, stop={stop_type}, tp={tp}, dyn={dyn}",
                            direction='long',
                            entry_tf=tf,
                            entry_conditions=[EntryCondition(tf, sig_fn, sig_name)],
                            signal_type='support_retest',
                            stop_type=stop_type,
                            stop_atr_mult=atr_mult,
                            exit_type=tp,
                            dynamic_exit=dyn,
                            tags=['retest', 'long', tf],
                        ))
        for sig_name, sig_fn in RETEST_SHORT:
            for tp in ['rr_2_1', 'rr_3_1']:
                sid = _id('RT_S', sig_name, tf, tp)
                _add(out, Scenario(
                    strategy_id=sid,
                    description=f"RETEST SHORT {sig_name} on {tf}",
                    direction='short',
                    entry_tf=tf,
                    entry_conditions=[EntryCondition(tf, sig_fn, sig_name)],
                    signal_type='support_retest',
                    exit_type=tp,
                    tags=['retest', 'short', tf],
                ))
    return out


# ── Category 5: MULTI-TIMEFRAME CONFLUENCE ────────────────────────────────────

def build_mtf_strategies() -> List[Scenario]:
    out: List[Scenario] = []

    # 5.1 Weekly trend + Daily entry
    weekly_contexts = [
        ('weekly_uptrend',   '1week', price_above_sma),
        ('weekly_sma_stack', '1week', sma_stack_bull),
        ('weekly_HHHL',      '1week', higher_highs_higher_lows),
    ]
    daily_entries = [
        ('daily_rsi_x_oversold', '1day', rsi_cross_up_from_oversold),
        ('daily_macd_bull',      '1day', macd_cross_bull),
        ('daily_bb_lower',       '1day', bb_lower_touch),
        ('daily_breakout_20d',   '1day', breakout_20d_high),
        ('daily_retest_20d',     '1day', retest_20d_breakout),
        ('daily_retest_low_vol', '1day', retest_20d_breakout_low_volume),
        ('daily_squeeze_fire',   '1day', ttm_squeeze_fire_up),
    ]

    for ctx_name, ctx_tf, ctx_fn in weekly_contexts:
        for ent_name, ent_tf, ent_fn in daily_entries:
            for tp in ['rr_2_1', 'rr_3_1', 'rr_scale', 'trail_2atr']:
                for dyn in [None, 'ema26_break_1h', 'ema12_or_26_break_1h']:
                    sid = _id('MTF_W_D', ctx_name, ent_name, tp, dyn or 'no_dyn')
                    _add(out, Scenario(
                        strategy_id=sid,
                        description=f"MTF: WEEKLY {ctx_name} + DAILY {ent_name}, tp={tp}, dyn={dyn}",
                        direction='long',
                        entry_tf='1day',
                        entry_conditions=[
                            EntryCondition('1week', ctx_fn, ctx_name),
                            EntryCondition('1day',  ent_fn, ent_name),
                        ],
                        signal_type='trend',  # use trend gate for MTF
                        stop_type='support_atr',
                        stop_atr_mult=1.0,
                        exit_type=tp,
                        dynamic_exit=dyn,
                        tags=['mtf', 'weekly_daily', 'long'],
                    ))

    # 5.2 Monthly trend + Weekly entry
    monthly_contexts = [
        ('monthly_uptrend', '1month', price_above_sma),
    ]
    weekly_entries = [
        ('weekly_breakout',     '1week', breakout_20d_high),
        ('weekly_retest',       '1week', retest_20d_breakout),
        ('weekly_rsi_x',        '1week', rsi_cross_up_from_oversold),
    ]

    for ctx_name, ctx_tf, ctx_fn in monthly_contexts:
        for ent_name, ent_tf, ent_fn in weekly_entries:
            for tp in ['rr_2_1', 'rr_scale', 'trail_2atr']:
                sid = _id('MTF_M_W', ctx_name, ent_name, tp)
                _add(out, Scenario(
                    strategy_id=sid,
                    description=f"MTF: MONTHLY {ctx_name} + WEEKLY {ent_name}, tp={tp}",
                    direction='long',
                    entry_tf='1week',
                    entry_conditions=[
                        EntryCondition('1month', ctx_fn, ctx_name),
                        EntryCondition('1week',  ent_fn, ent_name),
                    ],
                    signal_type='trend',
                    stop_type='support_atr',
                    exit_type=tp,
                    tags=['mtf', 'monthly_weekly', 'long'],
                ))

    # 5.3 The user's NVDA-style: weekly support retest + low volume + daily reversal
    for tp in ['rr_2_1', 'rr_3_1', 'rr_scale']:
        for dyn in [None, 'ema26_break_1h', 'macd_bear_1h']:
            sid = _id('MTF_NVDA', 'wk_support_lowvol', 'daily_rsi_x', tp, dyn or 'no_dyn')
            _add(out, Scenario(
                strategy_id=sid,
                description=f"NVDA-style: weekly support retest + low volume + daily RSI cross up, tp={tp}, dyn={dyn}",
                direction='long',
                entry_tf='1day',
                entry_conditions=[
                    EntryCondition('1week', support_held_then_retest_low_vol, 'wk_support_retest_lowvol'),
                    EntryCondition('1day',  rsi_cross_up_from_oversold,        'daily_rsi_x_oversold'),
                ],
                signal_type='support_retest',
                stop_type='support_atr',
                stop_atr_mult=1.0,
                exit_type=tp,
                dynamic_exit=dyn,
                tags=['mtf', 'high_conviction', 'long', 'nvda_archetype'],
            ))

    return out


# ── Category 6: VOLATILITY / SQUEEZE ──────────────────────────────────────────

def build_volatility_strategies() -> List[Scenario]:
    out: List[Scenario] = []
    vol_signals = [
        ('bb_squeeze_release',  bb_squeeze_release_up),
        ('ttm_squeeze_fire',    ttm_squeeze_fire_up),
        ('atr_expansion',       atr_expansion),
        ('bb_lower_touch',      bb_lower_touch),
    ]
    for tf in ['1day', '1week']:
        for sig_name, sig_fn in vol_signals:
            for tp in ['rr_2_1', 'trail_2atr', 'rr_scale']:
                for dyn in [None, 'ema26_break_1h']:
                    sid = _id('VOL', sig_name, tf, tp, dyn or 'no_dyn')
                    _add(out, Scenario(
                        strategy_id=sid,
                        description=f"VOL {sig_name} on {tf}, tp={tp}, dyn={dyn}",
                        direction='long',
                        entry_tf=tf,
                        entry_conditions=[EntryCondition(tf, sig_fn, sig_name)],
                        signal_type='squeeze',
                        stop_type='support_atr',
                        exit_type=tp,
                        dynamic_exit=dyn,
                        tags=['volatility', 'long', tf],
                    ))
    return out


# ── Category 7: VOLUME-CONFIRMED ──────────────────────────────────────────────

def build_volume_strategies() -> List[Scenario]:
    out: List[Scenario] = []
    vol_signals = [
        ('volume_spike',         volume_spike),
        ('obv_trending_up',      obv_trending_up),
        ('obv_bullish_div',      obv_bullish_divergence),
        ('accumulation',         accumulation_pattern),
        ('climax_volume',        climax_volume),
    ]
    for tf in ['1day']:
        for sig_name, sig_fn in vol_signals:
            for tp in ['rr_2_1', 'rr_scale', 'trail_2atr']:
                sid = _id('VOLM', sig_name, tf, tp)
                _add(out, Scenario(
                    strategy_id=sid,
                    description=f"VOLUME {sig_name} on {tf}, tp={tp}",
                    direction='long',
                    entry_tf=tf,
                    entry_conditions=[EntryCondition(tf, sig_fn, sig_name)],
                    signal_type='momentum',
                    stop_type='support_atr',
                    exit_type=tp,
                    tags=['volume', 'long', tf],
                ))
    return out


# ── Master builder ────────────────────────────────────────────────────────────

def build_catalog() -> List[Scenario]:
    catalog: List[Scenario] = []
    catalog.extend(build_trend_strategies())
    catalog.extend(build_momentum_strategies())
    catalog.extend(build_breakout_strategies())
    catalog.extend(build_retest_strategies())
    catalog.extend(build_mtf_strategies())
    catalog.extend(build_volatility_strategies())
    catalog.extend(build_volume_strategies())
    return catalog


def summarize_catalog() -> dict:
    cat = build_catalog()
    by_tag = {}
    for s in cat:
        for t in s.tags:
            by_tag[t] = by_tag.get(t, 0) + 1
    by_tf = {}
    for s in cat:
        by_tf[s.entry_tf] = by_tf.get(s.entry_tf, 0) + 1
    by_dir = {}
    for s in cat:
        by_dir[s.direction] = by_dir.get(s.direction, 0) + 1
    return {
        'total': len(cat),
        'by_tag': dict(sorted(by_tag.items(), key=lambda x: -x[1])),
        'by_timeframe': by_tf,
        'by_direction': by_dir,
    }


if __name__ == '__main__':
    s = summarize_catalog()
    print(f"Total scenarios: {s['total']}")
    print("\nBy tag:")
    for tag, n in s['by_tag'].items():
        print(f"  {tag:<25} {n}")
    print("\nBy timeframe:")
    for tf, n in s['by_timeframe'].items():
        print(f"  {tf:<8} {n}")
    print("\nBy direction:")
    for d, n in s['by_direction'].items():
        print(f"  {d:<8} {n}")
