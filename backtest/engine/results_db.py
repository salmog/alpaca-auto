"""
RESULTS DATABASE
================
Saves every backtest result to the database.
Lets you query, filter, and rank strategies after thousands of tests.

Plain English:
  Every time we run a test, the result is stored here permanently.
  You can always come back and ask: "What were the best strategies found?"
"""

import pandas as pd
from datetime import datetime, timezone
from sqlalchemy import create_engine, text

DATABASE_URL = "postgresql://postgres@127.0.0.1:5432/alpaca_data"


def get_engine():
    return create_engine(DATABASE_URL, echo=False)


def create_results_table():
    """
    Create the backtest_results table if it doesn't exist.
    Run this once before any backtesting.
    """
    sql = """
    CREATE TABLE IF NOT EXISTS backtest_results (
        id                SERIAL PRIMARY KEY,
        run_at            TIMESTAMPTZ DEFAULT NOW(),

        -- What was tested
        strategy_id       TEXT NOT NULL,   -- e.g. "RSI_BELOW30_DAILY_STOP_1ATR_EXIT_2RR"
        strategy_desc     TEXT,            -- plain English one-liner
        symbol            TEXT NOT NULL,
        timeframe         TEXT NOT NULL,
        start_date        DATE,
        end_date          DATE,
        period_years      FLOAT,

        -- Signal info
        signal_name       TEXT,
        signal_params     JSONB,
        stop_type         TEXT,
        exit_type         TEXT,

        -- Performance vs SPY
        total_return      FLOAT,          -- strategy total return %
        spy_return        FLOAT,          -- SPY return same period %
        alpha             FLOAT,          -- total_return - spy_return
        annual_return     FLOAT,

        -- Risk metrics
        sharpe            FLOAT,
        sortino           FLOAT,          -- like Sharpe but only penalizes downside
        max_drawdown      FLOAT,
        volatility        FLOAT,
        profit_factor     FLOAT,

        -- Trade stats
        num_trades        INT,
        win_rate          FLOAT,
        avg_win           FLOAT,
        avg_loss          FLOAT,
        avg_hold_bars     FLOAT,
        max_consec_losses INT,            -- longest losing streak
        expectancy        FLOAT,          -- (win_rate × avg_win) - (loss_rate × avg_loss)

        -- Per year results (JSON: {"2019": 12.3, "2020": -5.1, ...})
        yearly_returns    JSONB,
        years_positive    INT,            -- how many years were profitable

        -- Grading
        passed_gates      BOOL,
        grade             TEXT,           -- 'A', 'B', 'C', 'FAIL'
        notes             TEXT
    );

    CREATE INDEX IF NOT EXISTS idx_results_grade     ON backtest_results(grade);
    CREATE INDEX IF NOT EXISTS idx_results_symbol    ON backtest_results(symbol);
    CREATE INDEX IF NOT EXISTS idx_results_strategy  ON backtest_results(strategy_id);
    CREATE INDEX IF NOT EXISTS idx_results_alpha     ON backtest_results(alpha DESC);
    CREATE INDEX IF NOT EXISTS idx_results_sharpe    ON backtest_results(sharpe DESC);
    """
    with get_engine().begin() as conn:
        conn.execute(text(sql))
    print("backtest_results table ready")


def save_result(result: dict):
    """
    Save one backtest result to the database.
    result is a dict with all the fields above.
    """
    import json
    engine = get_engine()

    yearly = result.get('yearly_returns', {})
    if isinstance(yearly, dict):
        yearly_json = json.dumps(yearly)
    else:
        yearly_json = '{}'

    signal_params = result.get('signal_params', {})
    if isinstance(signal_params, dict):
        params_json = json.dumps(signal_params)
    else:
        params_json = '{}'

    sql = text("""
        INSERT INTO backtest_results (
            strategy_id, strategy_desc, symbol, timeframe, start_date, end_date,
            period_years, signal_name, signal_params, stop_type, exit_type,
            total_return, spy_return, alpha, annual_return,
            sharpe, sortino, max_drawdown, volatility, profit_factor,
            num_trades, win_rate, avg_win, avg_loss, avg_hold_bars,
            max_consec_losses, expectancy,
            yearly_returns, years_positive, passed_gates, grade, notes
        ) VALUES (
            :strategy_id, :strategy_desc, :symbol, :timeframe, :start_date, :end_date,
            :period_years, :signal_name, :signal_params, :stop_type, :exit_type,
            :total_return, :spy_return, :alpha, :annual_return,
            :sharpe, :sortino, :max_drawdown, :volatility, :profit_factor,
            :num_trades, :win_rate, :avg_win, :avg_loss, :avg_hold_bars,
            :max_consec_losses, :expectancy,
            :yearly_returns, :years_positive, :passed_gates, :grade, :notes
        )
    """)

    with engine.begin() as conn:
        conn.execute(sql, {
            'strategy_id':   result.get('strategy_id', ''),
            'strategy_desc': result.get('strategy_desc', ''),
            'symbol':        result.get('symbol', ''),
            'timeframe':     result.get('timeframe', ''),
            'start_date':    result.get('start_date'),
            'end_date':      result.get('end_date'),
            'period_years':  result.get('period_years'),
            'signal_name':   result.get('signal_name', ''),
            'signal_params': params_json,
            'stop_type':     result.get('stop_type', ''),
            'exit_type':     result.get('exit_type', ''),
            'total_return':  result.get('total_return'),
            'spy_return':    result.get('spy_return'),
            'alpha':         result.get('alpha'),
            'annual_return': result.get('annual_return'),
            'sharpe':            result.get('sharpe'),
            'sortino':           result.get('sortino'),
            'max_drawdown':      result.get('max_drawdown'),
            'volatility':    result.get('volatility'),
            'profit_factor': result.get('profit_factor'),
            'num_trades':    result.get('num_trades'),
            'win_rate':      result.get('win_rate'),
            'avg_win':       result.get('avg_win'),
            'avg_loss':      result.get('avg_loss'),
            'avg_hold_bars':      result.get('avg_hold_bars'),
            'max_consec_losses': result.get('max_consec_losses'),
            'expectancy':        result.get('expectancy'),
            'yearly_returns':yearly_json,
            'years_positive':result.get('years_positive'),
            'passed_gates':  result.get('passed_gates', False),
            'grade':         result.get('grade', 'FAIL'),
            'notes':         result.get('notes', ''),
        })


def get_best_strategies(grade: str = 'A', min_sharpe: float = 0.8,
                         min_alpha: float = 0.0, limit: int = 50) -> pd.DataFrame:
    """
    Query the best strategies found so far.

    Example:
      get_best_strategies(grade='A', min_sharpe=1.0)
      → shows all Grade A strategies with Sharpe > 1.0, sorted by alpha
    """
    sql = text("""
        SELECT strategy_id, strategy_desc, symbol, timeframe,
               total_return, spy_return, alpha, sharpe,
               max_drawdown, win_rate, profit_factor, num_trades,
               years_positive, grade, start_date, end_date
        FROM backtest_results
        WHERE grade = :grade
          AND sharpe >= :min_sharpe
          AND alpha  >= :min_alpha
        ORDER BY alpha DESC, sharpe DESC
        LIMIT :limit
    """)
    with get_engine().connect() as conn:
        return pd.read_sql(sql, conn, params={
            'grade': grade, 'min_sharpe': min_sharpe,
            'min_alpha': min_alpha, 'limit': limit
        })


def get_strategy_history(strategy_id: str) -> pd.DataFrame:
    """
    Get all test results for a specific strategy across all symbols.
    Use this to see how consistent a strategy is across different tickers.
    """
    sql = text("""
        SELECT symbol, timeframe, total_return, spy_return, alpha,
               sharpe, max_drawdown, win_rate, num_trades, grade,
               yearly_returns, start_date, end_date
        FROM backtest_results
        WHERE strategy_id = :sid
        ORDER BY alpha DESC
    """)
    with get_engine().connect() as conn:
        return pd.read_sql(sql, conn, params={'sid': strategy_id})


def get_signal_ranking() -> pd.DataFrame:
    """
    Rank all signals by their average alpha across all symbols tested.
    Shows which signals consistently produce the best edge.
    """
    sql = text("""
        SELECT signal_name,
               COUNT(*)                    AS tests_run,
               AVG(alpha)                  AS avg_alpha,
               AVG(sharpe)                 AS avg_sharpe,
               AVG(win_rate)               AS avg_win_rate,
               SUM(CASE WHEN grade='A' THEN 1 ELSE 0 END) AS grade_a_count,
               SUM(CASE WHEN passed_gates THEN 1 ELSE 0 END) AS passed_count
        FROM backtest_results
        WHERE signal_name IS NOT NULL
        GROUP BY signal_name
        ORDER BY avg_alpha DESC
    """)
    with get_engine().connect() as conn:
        return pd.read_sql(sql, conn)


def get_symbol_summary(symbol: str) -> pd.DataFrame:
    """
    Show all strategies tested for a specific symbol, ranked by performance.
    Use this to find the best approach for trading a specific ticker.
    """
    sql = text("""
        SELECT strategy_id, strategy_desc, timeframe,
               total_return, spy_return, alpha, sharpe,
               win_rate, num_trades, grade
        FROM backtest_results
        WHERE symbol = :sym
        ORDER BY alpha DESC
        LIMIT 20
    """)
    with get_engine().connect() as conn:
        return pd.read_sql(sql, conn, params={'sym': symbol})


def print_summary():
    """
    Print a quick summary of all tests run so far.
    """
    sql = text("""
        SELECT
            COUNT(*)                                            AS total_tests,
            SUM(CASE WHEN grade='A' THEN 1 ELSE 0 END)        AS grade_a,
            SUM(CASE WHEN grade='B' THEN 1 ELSE 0 END)        AS grade_b,
            SUM(CASE WHEN grade='C' THEN 1 ELSE 0 END)        AS grade_c,
            SUM(CASE WHEN grade='FAIL' THEN 1 ELSE 0 END)     AS grade_fail,
            COUNT(DISTINCT symbol)                              AS symbols_tested,
            COUNT(DISTINCT strategy_id)                         AS strategies_tested,
            MAX(alpha)                                          AS best_alpha,
            MAX(sharpe)                                         AS best_sharpe
        FROM backtest_results
    """)
    with get_engine().connect() as conn:
        row = conn.execute(sql).fetchone()

    print(f"""
{'='*50}
BACKTEST RESULTS SUMMARY
{'='*50}
Total tests run   : {row[0]:,}
Grade A           : {row[1]:,}
Grade B           : {row[2]:,}
Grade C           : {row[3]:,}
FAIL              : {row[4]:,}
Symbols tested    : {row[5]:,}
Strategies tested : {row[6]:,}
Best alpha        : {row[7]:.1f}%
Best Sharpe       : {row[8]:.2f}
{'='*50}
""")
