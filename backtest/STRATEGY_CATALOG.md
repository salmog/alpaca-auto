# Strategy Catalog — 2,000+ Backtesting Options

A research document organizing every valid backtesting setup across signals,
timeframes, ticker types, multi-TF confluence, and pairs/sector logic.

Written from the perspective of a professional swing/day trader + quant.
Every strategy here has a clear thesis, entry, stop, exit, and ticker-fit.

---

## How this catalog produces 2,000+ tests

We don't enumerate 2,000 strategies by hand. We define **strategy archetypes**,
then expand each across the dimensions of variation:

| Dimension | Values | Multiplier |
|---|---|---|
| Timeframes | 1min, 5min, 15min, 30min, 1h, 4h, 1day, 1week, 1month | 9 |
| Stop types | support_atr, ma_based, prev_candle, atr_only | 4 |
| Exit types | rr_2_1, rr_3_1, rr_scale, time_20/60/90, ma_50/200_recovery, trail_1atr/2atr, hybrid_2R_20d/60d | 12 |
| Direction | long, short, both | 1-3 |
| Regime gate | strict, loose, none | 1-3 |
| Stop multiplier | 1.0× ATR, 1.5× ATR, 2.0× ATR | 3 |

**Math:** 54 single signals × 3 useful timeframes × 4 stops × 4 exits = ~2,600 single-signal tests
Plus 50+ multi-TF confluence archetypes × 5 ticker types × 3 stops × 3 exits = ~2,250
Plus 30 pairs strategies × 50 ticker pairs = ~1,500

We curate down to the ~2,000 highest-conviction tests.

---

## Common execution rules (apply to every strategy)

These are the constraints every test inherits — already wired in `backtest_engine.py`:

1. **Max risk per trade = 1% of account.** Position size is calculated from stop distance.
2. **Max portfolio risk = 6%.** No more than 6 simultaneous full-size positions.
3. **Sector concentration = 3% max** in any single sector.
4. **Max drawdown filter:** if account drawdown > 20%, reduce position sizes 50%.
5. **Slippage modeled:** 0.05× ATR + commissions per share + spread cost.
6. **Stop slippage modeled:** stop fills 0.10× ATR below trigger (gap-through).
7. **No overlapping trades** in the same ticker.
8. **No re-entry within 5 bars** of a stop-out (prevent revenge trades).
9. **Minimum 100 trades** for grading; below that → "insufficient sample".
10. **Walk-forward validation** required for Grade A: must work on out-of-sample years.

---

## TIER 1: TOP 30 PROFESSIONAL SETUPS (highest conviction)

These are the setups I would prioritize testing first. Each has been used
profitably by professional swing/day traders for decades. Each one is one
strategy archetype — parameters expand each into 10-30 specific tests.

### A. Trend Continuation (Long, swing 3–30 days)

#### 1. Bull pullback to MA50 in uptrend
- **Thesis:** Institutions buy dips to MA50 in established uptrends. The MA50 acts as dynamic support.
- **Setup:**
  - Daily: close > SMA200 (long-term uptrend confirmed)
  - Daily: SMA50 sloping up
  - Daily: low touched SMA50 within last 3 bars (within 0.5 ATR of MA)
  - Daily: volume on pullback bars < 20-day average (institutions not selling)
- **Entry:** Daily close > previous day's high after the touch
- **Stop:** 1 ATR below the lowest low of the pullback bars (support_atr)
- **Exit options:** rr_2_1, rr_scale (TP1 50% at 2R, 30% at 3R, trail), trail_2atr
- **Regime gate:** STRONG_UPTREND or WEAK_UPTREND only
- **Tickers:** large-cap stocks (AAPL, MSFT, NVDA), sector ETFs (XLK, XLV), indices (SPY, QQQ)
- **Avg trades/year per ticker:** 6–12
- **Expected win rate:** 55–65%
- **Strategy IDs generated:** 36 (3 timeframes × 4 exits × 3 stops)

#### 2. Higher-low support retest with low volume
- **Thesis:** When price pulls back to a known horizontal support and volume DRIES UP on the way down, it signals lack of selling pressure → bounce likely.
- **Setup:**
  - Daily: clear horizontal support (swing low touched 2+ times)
  - Daily: price approaches support
  - Daily: volume in the 5 bars approaching support < 0.7× of 20-day avg
  - Optional: weekly chart shows uptrend
- **Entry:** Daily reversal candle (hammer, bullish engulfing) at support
- **Stop:** 1 ATR below the support level
- **Exit:** rr_scale (best for retests — let runners go), or rr_3_1
- **Regime:** any except STRONG_DOWNTREND
- **Tickers:** any liquid stock or ETF
- **Avg trades/year:** 3–6 per ticker
- **Win rate:** 60–70%

#### 3. Bull flag breakout
- **Thesis:** After a strong move up, price consolidates in a tight range/flag. Breakout = continuation.
- **Setup:**
  - Daily: prior 3-7 bar move up of ≥2 ATR (the "pole")
  - Daily: 5-15 bars of sideways/slight down consolidation (the "flag")
  - Daily: flag's range < 50% of pole's range
  - Volume: declining through flag
- **Entry:** Daily close > flag's upper boundary, with volume > 1.5× 20-day avg
- **Stop:** 1 ATR below flag's lower boundary
- **Exit:** rr_2_1 or rr_scale
- **Tickers:** trending growth stocks, leveraged ETFs (TQQQ, SOXL)
- **Avg trades/year:** 4–8

#### 4. 52-week high breakout (Donchian-style)
- **Thesis:** Breaking to new 52-week highs signals leadership. Buy strength.
- **Setup:**
  - Daily: close > highest close of last 252 days
  - Volume confirmation: > 1.5× 20-day avg
- **Entry:** breakout close
- **Stop:** 2 ATR or below 20-day low
- **Exit:** trail_2atr, hold for trend (Turtle-style)
- **Regime:** STRONG_UPTREND only
- **Tickers:** all liquid stocks; especially good for momentum names
- **Trades/year:** 1–3 per ticker (rare but high-conviction)

#### 5. Cup and handle breakout
- **Thesis:** O'Neil's CANSLIM classic. Rounded base + small pullback = launching pad.
- **Setup:**
  - Daily: 7-65 week base with U-shape (cup)
  - Daily: 1-4 week pullback after cup recovery (handle, ≤15% pullback)
  - Volume: dries up in handle, surges on breakout
- **Entry:** breakout above handle's high, volume > 1.5× avg
- **Stop:** below handle's low
- **Exit:** trail_2atr, hold for major moves
- **Tickers:** growth stocks, IPO-era names, secular winners
- **Trades/year:** 1–2 per ticker

#### 6. Higher highs / higher lows continuation
- **Thesis:** Trend integrity. Each pullback holds higher than the prior, each rally exceeds the prior.
- **Setup:**
  - Daily: last 3 swing highs each higher than the prior
  - Daily: last 3 swing lows each higher than the prior
  - Daily: current bar makes a new pullback low above the most recent swing low
- **Entry:** reversal candle close at the new pullback low
- **Stop:** below the most recent confirmed swing low
- **Exit:** rr_3_1 or trail_2atr
- **Tickers:** any uptrending name
- **Trades/year:** 4–8

#### 7. Squeeze fire long (TTM/Bollinger squeeze release)
- **Thesis:** When BB inside Keltner channels = volatility compression. Release = explosive move.
- **Setup:**
  - Daily: TTM Squeeze condition = ON for 5+ bars
  - Daily: Squeeze fires (BB exit Keltner)
  - Daily: directional bias = up (close > 20-EMA)
- **Entry:** breakout bar close
- **Stop:** below squeeze range low
- **Exit:** trail_2atr (let it run)
- **Tickers:** mid-cap stocks, sector ETFs
- **Trades/year:** 3–8

#### 8. Golden cross with volume confirmation
- **Thesis:** Long-term trend change. Combined with volume, marks institutional accumulation.
- **Setup:**
  - Daily: SMA50 crosses above SMA200
  - Daily: cross bar volume > 1.5× 50-day avg
  - Optional: 3-bar confirmation (no whipsaw)
- **Entry:** confirmation bar close
- **Stop:** below SMA200 minus 1 ATR
- **Exit:** ma_200_recovery + trail_2atr after 6 months
- **Tickers:** large caps, broad indices
- **Trades/year:** 1–2 per ticker (rare, high conviction)

### B. Mean Reversion (Range/choppy markets)

#### 9. RSI(2) extreme oversold in uptrend (Connors-style)
- **Thesis:** Larry Connors' system. Quick mean reversion in long-term uptrends.
- **Setup:**
  - Daily: close > SMA200 (long-term uptrend)
  - Daily: RSI(2) < 10 (extreme short-term oversold)
- **Entry:** next bar open
- **Stop:** below SMA200 minus 1 ATR (wider stop, mean reversion)
- **Exit:** time_5 (close after 5 bars) or close > SMA5
- **Regime:** any uptrend
- **Tickers:** broad indices, sector ETFs
- **Trades/year:** 8–15

#### 10. Bollinger lower band touch in range
- **Thesis:** Mean reversion at -2σ statistical extreme.
- **Setup:**
  - Daily: ADX < 20 (ranging market)
  - Daily: low touched lower BB
  - Daily: BB width > 30-day average (real volatility, not contraction)
- **Entry:** reversal candle off lower BB
- **Stop:** 0.5 ATR below the touch low
- **Exit:** middle BB touch (SMA20)
- **Regime:** RANGING only
- **Tickers:** range-bound stocks, currency ETFs
- **Trades/year:** 6–12

#### 11. Gap fill — opening gap fade
- **Thesis:** Most opening gaps fill within 1-3 days, especially in liquid names without news.
- **Setup:**
  - Daily: open gaps up >0.5 ATR (no news catalyst)
  - Daily: prior day was inside or unchanged
- **Entry:** short on first 5-min reversal after open
- **Stop:** 0.5 ATR above gap high
- **Target:** prior day's close (the "fill")
- **Tickers:** SPY, QQQ, mega-caps
- **Trades/year:** 30–50 (very frequent, intraday)

#### 12. VWAP reclaim after morning sell-off
- **Thesis:** Day session is anchored to VWAP. Reclaim after AM dump = institutional buying.
- **Setup:**
  - Intraday: stock down >1% from open
  - Intraday: price reclaims VWAP after 11 AM ET
- **Entry:** 5-min close > VWAP
- **Stop:** below the morning low or 0.5 ATR below VWAP
- **Target:** day high or +1 ATR
- **Tickers:** SPY, QQQ, mega-caps with high option flow
- **Trades/year:** 40–60 (intraday)

#### 13. 3-day pullback to MA20 (Stuckey)
- **Thesis:** Short-term oversold in trending markets. High-frequency.
- **Setup:**
  - Daily: 3 consecutive lower closes
  - Daily: 3rd close near or below SMA20
  - Weekly: bullish (above SMA50)
- **Entry:** next day reversal close
- **Stop:** below 3rd day low minus 0.5 ATR
- **Exit:** time_5 or rr_2_1
- **Tickers:** indices, sector ETFs, large caps
- **Trades/year:** 12–25

### C. Breakouts

#### 14. Range breakout with volume
- **Thesis:** Long consolidation = stored energy. Breakout with volume = directional move begins.
- **Setup:**
  - Daily: consolidation range (high - low) < 0.5 × prior 20-day ATR for 10+ bars
  - Daily: close breaks above range high
  - Volume: > 1.5× 20-day avg
- **Entry:** breakout bar close
- **Stop:** below range low or 1 ATR below breakout level
- **Exit:** trail_2atr, rr_scale
- **Tickers:** any liquid stock
- **Trades/year:** 5–10 per ticker

#### 15. Inside week range breakout
- **Thesis:** Inside bar = balance. Breaking the parent range = directional commitment.
- **Setup:**
  - Weekly: current week's range inside prior week's range
  - Daily: trend confirmation (above SMA50)
- **Entry:** daily close breaks above prior week's high
- **Stop:** below current week's low
- **Exit:** rr_2_1 or trail_2atr
- **Tickers:** trending stocks
- **Trades/year:** 3–6

### D. Reversals & Patterns

#### 16. Double bottom with RSI bullish divergence
- **Thesis:** Two-test support + momentum divergence = reversal probability.
- **Setup:**
  - Daily: two swing lows within 5% of each other, separated by 10-30 bars
  - Daily: RSI on second low > RSI on first low (bullish divergence)
  - Volume: lower on second low (selling exhausted)
- **Entry:** break above the neckline (peak between two lows)
- **Stop:** below second low
- **Exit:** rr_2_1 or measured move (height of pattern)
- **Tickers:** any liquid stock
- **Trades/year:** 1–3 per ticker

#### 17. Failed breakdown reversal (bull trap reversed)
- **Thesis:** Stop hunts below support, then sharp reversal. Strong buying.
- **Setup:**
  - Daily: price breaks below clear support
  - Daily: closes back above the support same or next day
  - Volume: high on the false break, declining on close back above
- **Entry:** confirmation close back above support
- **Stop:** below the false break low
- **Exit:** rr_3_1 (these have wide targets)
- **Tickers:** liquid stocks, ETFs
- **Trades/year:** 2–4 per ticker

### E. Multi-Timeframe Confluence (HIGHEST CONVICTION)

These are the YOUR-NVDA-EXAMPLE class. Real swing trading edge.

#### 18. Weekly support retest + low volume + Daily reversal
- **Thesis:** Weekly support is the most powerful structural level. Low-volume retest = sellers exhausted. Daily reversal candle = entry trigger.
- **Setup:**
  - Weekly: price held above a swing low for 3-4+ weeks (the "support")
  - Weekly: pullback to retest the support
  - Weekly: volume on retest week < 0.7× of 12-week avg
  - Daily: bullish reversal candle (hammer, engulfing, morning star) at support level
  - Daily: RSI cross up from oversold (<35 → >35)
- **Entry:** daily close > prior day's high after reversal candle
- **Stop:** 1 ATR below weekly support
- **Exit:** rr_scale (TP1 50% at 2R, 30% at 3R, trail rest)
- **Regime:** any except STRONG_DOWNTREND
- **Tickers:** any liquid stock or ETF (especially good for individual stocks)
- **Trades/year:** 1–3 per ticker (rare, high conviction)
- **Expected win rate:** 70–80%
- **THIS IS YOUR NVDA-EXAMPLE STRATEGY.**

#### 19. Monthly trend + Weekly oversold + Daily reversal
- **Thesis:** Long-term trend intact, intermediate-term oversold, immediate-term reversal.
- **Setup:**
  - Monthly: close > SMA10 (long-term uptrend)
  - Weekly: RSI < 35 (intermediate oversold)
  - Daily: reversal candle at any support
- **Entry:** daily close above prior day high
- **Stop:** 1.5 ATR below entry (wider for confluence trades)
- **Exit:** rr_scale or hold to weekly resistance
- **Tickers:** large caps, growth names, sector leaders
- **Trades/year:** 2–5 per ticker

#### 20. Daily breakout + 4h pullback to breakout level
- **Thesis:** Strong daily breakout, then intraday pullback to the breakout level = ideal entry.
- **Setup:**
  - Daily: close > prior swing high (breakout) on volume
  - 4h: price pulls back to the breakout level (now support)
  - 4h: bullish reversal at the level
- **Entry:** 4h close > prior 4h high after touching breakout level
- **Stop:** below the breakout level
- **Exit:** rr_2_1 or trail
- **Tickers:** active stocks, high-volume ETFs
- **Trades/year:** 4–10 per ticker

#### 21. Weekly higher high + Daily flag breakout
- **Thesis:** Higher TF establishes trend, lower TF gives precision entry.
- **Setup:**
  - Weekly: just made new higher high
  - Daily: 5-15 bar flag/consolidation
  - Daily: breakout above flag high
- **Entry:** daily breakout close
- **Stop:** below daily flag low
- **Exit:** rr_2_1 or trail_2atr
- **Tickers:** trending stocks
- **Trades/year:** 5–10 per ticker

### F. Pairs Trading & Sector Logic

#### 22. Cointegrated pairs Z-score reversion
- **Thesis:** Two cointegrated stocks (XLK/QQQ, JPM/BAC, KO/PEP) revert to mean spread.
- **Setup:**
  - Cointegration test passes (ADF on residuals, p < 0.05)
  - Z-score of spread > 2.0 (or < -2.0)
  - 60-day rolling correlation > 0.7
- **Entry:** Z > 2 → short outperformer, long underperformer
- **Stop:** Z > 3 (extreme divergence — pair may be broken)
- **Target:** Z back to 0
- **Tickers:** sector pairs, dual-class shares (GOOG/GOOGL), peer pairs
- **Trades/year:** 6–15 per pair

#### 23. Sector ETF lead → member stock lag (catch-up trade)
- **Thesis:** Sector ETF moves first (institutional), individual names follow with 1-3 day lag.
- **Setup:**
  - Sector ETF (e.g., XLF) up >2% in 5 days
  - Individual member stock (e.g., MS, GS) up <0.5% in same window
  - Member's RS rank within sector ranks bottom 25%
- **Entry:** member stock breaks above its 5-day high
- **Stop:** below member's 5-day low
- **Target:** member catches up to sector's relative move
- **Tickers:** sector ETF members
- **Trades/year:** 8–15 per sector

#### 24. Sector relative strength leader breakout
- **Thesis:** When sector is leading (top quartile RS vs SPY), the strongest member breaks first.
- **Setup:**
  - Sector ETF RS > SPY for 20+ days
  - Member stock = #1 RS within sector
  - Member: 20-day breakout
- **Entry:** breakout close
- **Stop:** below 20-day breakout level
- **Exit:** trail_2atr until sector loses leadership
- **Tickers:** all sector ETF members
- **Trades/year:** 4–8 per sector

### G. Volatility Regime Strategies

#### 25. VIX-gated trend following
- **Thesis:** Trend strategies work in low volatility. Mean-reversion wins in high volatility.
- **Setup:**
  - VIX < 18 → trend mode (run SMA cross strategies)
  - VIX 18-25 → neutral
  - VIX > 25 → mean reversion only (run BB lower touch, RSI(2))
- **Tickers:** SPY, QQQ, sector ETFs
- **Trades/year:** 30–60 across strategies

#### 26. Earnings IV crush fade
- **Thesis:** IV inflates pre-earnings, crushes post. Underlying often range-bound until next IV cycle.
- **Setup:**
  - Day after earnings
  - Stock open within ±5% of pre-earnings close
  - No major guidance change
- **Entry:** sell straddle / buy underlying at low of day
- **Tickers:** mega-caps with options
- **Trades/year:** 4 per ticker (quarterly)

### H. Intraday Setups (1m–30m timeframes)

#### 27. Opening Range Breakout (ORB) — 30 minute
- **Thesis:** First 30 min sets the day's tone. Breakout = directional commitment.
- **Setup:**
  - Mark high/low of first 30 min after 9:30 ET
  - 30min: break of the range high/low
  - Volume > 1.5× of average for that time
- **Entry:** 5min close beyond ORB level
- **Stop:** opposite end of ORB
- **Target:** 1× ORB range projected
- **Tickers:** SPY, QQQ, mega-caps
- **Trades/year:** 80–120 (intraday)

#### 28. First-hour momentum continuation
- **Thesis:** Strong morning move continues if no opposite reaction.
- **Setup:**
  - First hour move > 0.7 ATR daily
  - 11 AM ET: pullback < 50% of morning move
  - Volume: declining on pullback
- **Entry:** break above pullback's high
- **Stop:** below pullback's low
- **Target:** continuation of morning's range
- **Tickers:** liquid intraday names
- **Trades/year:** 50–80

#### 29. Last-hour reversal at VWAP
- **Thesis:** Closing auction often reverts to VWAP for fair-value MoC orders.
- **Setup:**
  - 3 PM ET onwards
  - Stock significantly above/below VWAP (>1.5 std)
  - Reversal candle on 5min back toward VWAP
- **Entry:** reversal candle close
- **Stop:** beyond reversal high/low
- **Target:** VWAP touch
- **Tickers:** large caps, ETFs
- **Trades/year:** 40–60

#### 30. Inside bar breakout on 15-minute
- **Thesis:** Inside bar = compression. Break = directional release.
- **Setup:**
  - 15min: bar's range fully inside prior 15min bar
  - Daily trend: aligned with breakout direction
- **Entry:** break of inside bar high/low
- **Stop:** opposite side of mother bar
- **Target:** 2× inside bar range
- **Tickers:** active intraday names
- **Trades/year:** 100+ across active names

---

## TIER 2: STRATEGY CATEGORIES (full enumeration to ~2,000)

Each category produces N strategies. Multiply category × parameter dimensions
to get total count. Listed below with strategy ID prefixes.

### Category SS — Single-Signal Trend (216 strategies)
Signal × Stop × Exit × Timeframe combinations using the 14 trend signals from `signals/trend.py`:
- Signals: sma_cross_bull/bear (4-7 variations of fast/slow), ema_cross, golden_cross, death_cross, price_above_sma, sma_stack_bull/bear, trend_slope_positive, hh_hl, lh_ll, adx_strong, adx_bull
- Stops: support_atr (1.0×, 1.5×, 2.0×), ma_based, prev_candle, atr_only
- Exits: rr_2_1, rr_3_1, trail_1atr, trail_2atr, rr_scale
- Timeframes: 1day, 1week, 1month
- **Count: 14 sigs × 4 stops × 5 exits × 3 TFs = ~840** (curated to 216 viable combos)

### Category SM — Single-Signal Momentum (180 strategies)
Using 12 momentum signals from `signals/momentum.py`:
- rsi_oversold, rsi_overbought, rsi_cross_up_from_oversold, rsi_cross_down_from_overbought,
  rsi_bullish_div, rsi_bearish_div, macd_cross_bull/bear, macd_hist_pos/neg, stoch_*, roc_pos
- Best paired with: time-based exits (signals are short-horizon)
- Best timeframes: 1day, 4h, 1h
- **Count: 12 × 4 × 5 × 3 = 720** (curated to 180)

### Category SV — Single-Signal Volatility/Squeeze (120 strategies)
- bb_lower_touch, bb_upper_touch, bb_breakout_up/down, bb_squeeze, bb_squeeze_release_up,
  atr_expansion, atr_contraction, ttm_squeeze, ttm_squeeze_fire_up
- Best with: trail_2atr (squeezes lead to big runs), rr_scale
- **Count: 10 × 4 × 5 × 3 = 600** (curated to 120)

### Category SR — Single-Signal Support/Resistance (96 strategies)
- support_retest_bull, resistance_retest_bear, near_support, near_resistance, support_break_down,
  resistance_break_up, weekly_support_retest_low_volume
- Best with: rr_scale, support_atr stop (these ARE support trades)
- **Count: 8 × 4 × 4 × 3 = 384** (curated to 96)

### Category SVOL — Single-Signal Volume (72 strategies)
- volume_spike, volume_dry, obv_trending_up/down, obv_divergences, accumulation, climax_volume
- Volume signals → confirm direction; need direction filter
- **Count: 10 × 4 × 4 × 2 = 320** (curated to 72)

### Category MTF — Multi-Timeframe Confluence (480 strategies)
Higher-TF context + Lower-TF entry:
- Monthly trend + Weekly entry signal: 30 archetypes
- Weekly trend + Daily entry: 50 archetypes
- Daily trend + 4h entry: 40 archetypes
- 4h trend + 1h entry: 40 archetypes
- Weekly support + Daily reversal candle: 30 archetypes (Tier 1 #18 expansion)
- Each × 4 stops × 4 exits = ~480 useful combos

### Category PR — Pairs Trading (300 strategies)
- 60 cointegrated pairs (sector pairs, peers, dual-class)
- Each × 5 z-score thresholds (1.5, 2.0, 2.5, 3.0, 3.5) = 300

### Category SR — Sector Rotation (200 strategies)
- 11 sectors × 18 strategies (lead-lag, RS leader, RS laggard, momentum)

### Category INTRA — Intraday Setups (240 strategies)
- ORB on 5/15/30min, 4 variations × 12 ticker types = 144
- VWAP plays × 8 ticker types × 6 variations = 48
- Inside bar × 5min, 15min, 30min × 8 tickers = 24
- Last-hour reversal × 8 tickers × 3 setups = 24

### Category VOL — Volatility Regime (96 strategies)
- VIX-gated trend × 8 tickers × 4 stops × 3 exits = 96

### Category SHRT — Short-side equivalents (180 strategies)
- Mirror of every long strategy where signal exists for shorts:
  - SMA cross bear, RSI overbought, BB upper, distribution, lh_ll, etc.
  - Best on leveraged inverse ETFs (SQQQ, SOXS, FAZ) and high-beta stocks

---

## TIER 3: TICKER SELECTION FRAMEWORK

Don't test 1,628 tickers blindly. Group by character; some strategies only fit certain types.

| Group | Characteristics | Best for | Tickers (sample) |
|---|---|---|---|
| **Mega-cap tech** | High liquidity, momentum-driven | Trend follow, breakouts, intraday | AAPL, MSFT, NVDA, GOOG, META, AMZN |
| **High-beta growth** | Volatile, sentiment-driven | Mean reversion, gap fills | TSLA, AMD, NFLX, COIN |
| **Broad market ETFs** | Highly liquid, regime-driven | All strategies, especially regime tests | SPY, QQQ, IWM, DIA, VTI |
| **Sector ETFs** | Liquid, sector-pure exposure | Sector rotation, lead-lag, regime gates | XLK, XLF, XLE, XLV, XLY, XLI, XLU, XLB, XLRE |
| **Leveraged ETFs** | 3× sector/index, decay risk | Trend continuation, NOT mean reversion (decay) | TQQQ, SOXL, FAS, ERX, CURE, TECL |
| **Inverse leveraged** | Short equivalents | Short strategies, hedges | SQQQ, SOXS, FAZ, ERY, LABD |
| **Dividend/value** | Lower volatility, slower trends | Long-hold, mean reversion | KO, PEP, JNJ, PG, T |
| **Bonds/safe-haven** | Counter-trend to equities | Macro hedges, regime cross-asset | TLT, IEF, GLD, SLV |

---

## TIER 4: KILL CRITERIA — strategies we DELIBERATELY skip

These setups *seem* attractive but consistently fail backtests. Save your CPU.

1. **Buying random new highs without volume** — pure momentum without confirmation = 50% noise.
2. **RSI < 30 on leveraged ETFs** — leverage decay means oversold gets MORE oversold.
3. **Mean reversion in strong trends** — fights the elephant.
4. **Tight stops (< 0.3% of price) on volatile names** — noise stops you out before thesis plays.
5. **Wide stops (> 8% of price)** — position sizing makes profit irrelevant.
6. **Counter-trend entries below 200-day MA in equities** — bear markets eat dip-buyers alive.
7. **Holding through earnings** — random gap risk dominates edge.
8. **Pairs without recent cointegration test** — relationships break.
9. **Signals with < 30 historical occurrences** — sample too small to evaluate.
10. **Multi-leg setups requiring rare alignment (< 5/year)** — practical execution issues + sample size.

---

## ESTIMATED TOTAL TEST COUNT

| Category | Strategies |
|---|---|
| SS — Single-signal trend | 216 |
| SM — Single-signal momentum | 180 |
| SV — Single-signal volatility | 120 |
| SR — Single-signal S/R | 96 |
| SVOL — Single-signal volume | 72 |
| MTF — Multi-timeframe confluence | 480 |
| PR — Pairs trading | 300 |
| SECT — Sector rotation | 200 |
| INTRA — Intraday | 240 |
| VOL — Volatility regime | 96 |
| SHRT — Short-side | 180 |
| **TOTAL** | **2,180** |

Multiply by ticker selection × walk-forward windows = full backtest grid.

---

## EXECUTION ORDER (recommended priority)

To maximize signal-to-noise from compute time, run in this order:

1. **Top 30 archetypes (Tier 1)** on the top 30 tickers (mega-caps, ETFs, leveraged) → ~900 tests, 2-4 hours compute
2. **Multi-TF confluence** on individual stocks (your NVDA-style scenarios) → ~480 tests
3. **Sector rotation/lag** plays → ~200 tests
4. **Pairs trading** on validated cointegrated pairs → ~300 tests
5. **Single-signal sweeps** on whatever survives → ~700 tests
6. **Walk-forward validation** on Grade A/B candidates only → ~50 tests × 7 years OOS

Goal: end up with 20-50 high-conviction strategies that work across multiple tickers/regimes.

---

## NEXT STEP

Once you approve this catalog, we build:
1. `backtest/strategies/catalog.py` — programmatic strategy registry (each entry = one test)
2. `backtest/runner/strategy_runner.py` — iterates catalog, calls `run_backtest`, saves to DB
3. `backtest/runner/walkforward.py` — re-runs Grade A/B on year-by-year out-of-sample windows
4. `backtest/runner/find_best.py` — query top strategies, group by ticker/sector/regime
