# Backtesting Framework — Beginner Guide

## What This System Does

Tests thousands of trading strategies on 7 years of real market data.
Finds which strategies consistently make money — and which only looked good by luck.
Enforces real-world constraints: slippage, fees, risk limits, and market regime.

---

## Directory Map

```
backtest/
├── signals/              ENTRY SIGNALS — when to consider buying or selling
│   ├── trend.py          14 signals: SMA/EMA cross, golden cross, ADX, trend slope
│   ├── momentum.py       12 signals: RSI, MACD, Stochastic, divergences, ROC
│   ├── volatility.py     10 signals: Bollinger Bands, ATR, TTM Squeeze
│   ├── volume.py         10 signals: volume spikes, OBV, accumulation/distribution
│   ├── support_resistance.py  8 signals: swing levels, breakouts, retests
│   └── regime.py         Market regime classifier — gates which signals are allowed
│
├── analysis/             ADVANCED ANALYSIS — relationships between tickers
│   ├── relative_strength.py  RS ratio vs SPY, lead-lag delay detection
│   └── correlation_engine.py Pairs trading, correlation groups, z-score signals
│
├── engine/               THE MACHINE — runs trades and measures results
│   ├── stop_engine.py       ATR-based stop placement, support detection, position sizing
│   ├── exit_library.py      12 exit types with signal→exit matching table
│   ├── portfolio_risk.py    Portfolio-level risk caps (6% total, 3% per sector)
│   ├── slippage.py          Realistic execution costs (slippage, commissions, spread)
│   ├── results_db.py        Saves results to database, queries best strategies
│   └── backtest_engine.py   (NEXT) Core simulation — wires everything together
│
└── runner/               RUN EVERYTHING — automated mass testing
    ├── strategy_runner.py   (NEXT) Runs all signal combinations automatically
    ├── walkforward.py       (NEXT) Year-by-year validation, kills flukes
    └── find_best.py         (NEXT) Shows you the best strategies found
```

---

## How a Trade Flows Through the System

```
1. REGIME CHECK    →  "Market is trending up" (regime.py)
2. SIGNAL fires    →  "XLK RSI dropped below 30" — is this signal allowed in current regime?
3. STOP placed     →  "Stop at nearest support minus 1 ATR" (stop_engine.py)
4. PORTFOLIO CHECK →  "Do I already have too much tech exposure?" (portfolio_risk.py)
5. SIZE calculated →  "Risk max 1% of account, scaled 75% for weak uptrend" (stop_engine.py)
6. SLIPPAGE added  →  "Buy at $185.15 instead of $185.00" (slippage.py)
7. TRADE entered   →  "Buy 250 shares, stop at $181.50, target at $192.00"
8. EXIT triggered  →  "Hit 2:1 target" or "Stopped out" or "Time expired" (exit_library.py)
9. RESULT stored   →  All metrics saved to database (results_db.py)
```

---

## Grading System

A strategy can earn Grade A through TWO paths:

**Path 1 — Outperformance:**
Beats SPY total return AND Sharpe > 0.8 AND max drawdown < 25%

**Path 2 — Risk-adjusted excellence:**
Sortino > 1.2 AND max drawdown < 15% (even if slightly under SPY)
These strategies are safe enough to use with leverage.

| Grade | Meaning |
|-------|---------|
| A | Passes all gates via Path 1 or Path 2 — TRADEABLE |
| B | Passes 5-6 gates — PROMISING, needs refinement |
| C | Passes 3-4 gates — MIXED, needs more filtering |
| FAIL | Fewer than 3 gates — DISCARD |

**Minimum requirements for any grade above FAIL:**
- At least 100 trades (statistical significance)
- Positive in at least 5 of 7 years (consistency)
- Profit factor > 1.5 (winners bigger than losers)

---

## Risk Management Rules

```
Per trade:     Max 1% of account at risk
Per sector:    Max 3% of account in one sector (e.g. tech)
Total:         Max 6% of account at risk across all open positions
Max positions: 20 concurrent trades
Regime scale:  Position sizes reduced in weak or volatile markets
Slippage:      Every entry/exit adjusted for real execution costs
```

---

## Signal Types & When They're Allowed

| Market Regime | Allowed Signals | Blocked Signals |
|---------------|----------------|-----------------|
| Strong uptrend | Trend, momentum, breakout, squeeze | Short signals |
| Weak uptrend | Trend, momentum, support retest | Short signals |
| Ranging/choppy | Mean reversion, BB touch, pairs | Trend, breakout |
| Weak downtrend | Mean reversion, deep support only | Trend, breakout |
| Strong downtrend | Deep oversold only, shorts | Everything else |
| High volatility (VIX>30) | Mean reversion, VIX plays | Trend, momentum, pairs |

---

## Key Metrics Explained

**Sharpe Ratio** — Return divided by total volatility. Higher = better risk-adjusted return.
Above 0.8 is good. Above 1.5 is excellent.

**Sortino Ratio** — Like Sharpe but only counts downside volatility.
A strategy that goes up smoothly but occasionally jumps higher isn't penalized.
More realistic than Sharpe. Above 1.2 is good.

**Profit Factor** — Average win divided by average loss.
2.0 means your winners are twice as big as your losers.
Above 1.5 is the minimum for a viable strategy.

**Expectancy** — Average $ made per trade after accounting for win rate and loss size.
Must be positive. Higher = more profit per trade on average.

**Max Consecutive Losses** — Longest losing streak in the backtest.
If this is 8, you must be prepared to lose 8 times in a row without abandoning the strategy.

**R:R (Risk/Reward)** — How much you target vs how much you risk.
2:1 means for every $1 risked, you target $2. Even a 40% win rate is profitable at 2:1.

---

## How to Run (coming next session)

```bash
cd /root/alpaca_ingest
source venv/bin/activate

# Test one signal on one ticker
python -m backtest.runner.strategy_runner --signal rsi_oversold --ticker AAPL --timeframe 1day

# Test all signals on one ticker
python -m backtest.runner.strategy_runner --ticker XLK --all-signals

# Show best results
python -m backtest.runner.find_best --grade A

# Check current market regime
python -c "from backtest.signals.regime import *; ..."
```
