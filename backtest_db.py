#!/usr/bin/env python3
"""
Database module for backtesting framework.

Stores:
- Backtest runs (metadata, configuration)
- Backtest trades (simulated positions)
- Performance metrics (win rate, ROI, Sharpe, etc.)
- Historical market data snapshots
"""

import sqlite3
from pathlib import Path
from datetime import datetime
from typing import Optional, Dict, Any, List
import json

# Database path
DB_PATH = Path(__file__).parent / "db" / "backtest.db"


def get_db_connection() -> sqlite3.Connection:
    """Get a connection to the backtesting database."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """Initialize the backtesting database schema."""
    conn = get_db_connection()
    cursor = conn.cursor()

    # Backtest runs table - stores metadata about each backtest
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS backtest_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            description TEXT,

            -- Configuration
            strategy TEXT NOT NULL,
            strategy_config TEXT NOT NULL,  -- JSON config
            start_date TEXT NOT NULL,
            end_date TEXT NOT NULL,
            market_filters TEXT,  -- JSON array of filters

            -- Simulation parameters
            initial_bankroll REAL NOT NULL,
            commission_rate REAL DEFAULT 0.02,  -- 2% default
            slippage_model TEXT DEFAULT 'percent',
            slippage_percent REAL DEFAULT 0.01,  -- 1% default
            position_sizing TEXT DEFAULT 'fixed_percent',
            position_size_pct REAL DEFAULT 0.05,  -- 5% of bankroll

            -- Status
            status TEXT DEFAULT 'pending',  -- pending, running, completed, error
            error_message TEXT,

            -- Timestamps
            started_at TEXT,
            completed_at TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,

            -- Summary stats (filled after completion)
            total_trades INTEGER DEFAULT 0,
            profitable_trades INTEGER DEFAULT 0,
            losing_trades INTEGER DEFAULT 0,
            win_rate REAL DEFAULT 0.0,
            total_return REAL DEFAULT 0.0,
            final_bankroll REAL
        )
    """)

    # Backtest trades table - stores each simulated trade
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS backtest_trades (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            backtest_run_id INTEGER NOT NULL,
            trade_number INTEGER NOT NULL,

            -- Market details
            target_market_id TEXT NOT NULL,
            target_question TEXT,
            target_token_id TEXT NOT NULL,
            cover_market_id TEXT NOT NULL,
            cover_question TEXT,
            cover_token_id TEXT NOT NULL,

            -- Position details
            target_position TEXT NOT NULL,
            cover_position TEXT NOT NULL,

            -- Entry
            entry_date TEXT NOT NULL,
            target_entry_price REAL NOT NULL,
            cover_entry_price REAL NOT NULL,
            position_size REAL NOT NULL,
            bankroll_at_entry REAL NOT NULL,
            quoted_cost REAL NOT NULL,
            coverage REAL NOT NULL,
            tier INTEGER NOT NULL,

            -- Simulated costs
            gas_cost REAL DEFAULT 0.0,
            slippage_cost REAL DEFAULT 0.0,
            commission_cost REAL DEFAULT 0.0,
            total_real_cost REAL DEFAULT 0.0,

            -- Exit
            exit_date TEXT,
            exit_target_price REAL,
            exit_cover_price REAL,
            holding_period_hours REAL,
            exit_reason TEXT,

            -- Results
            result TEXT,  -- profitable, loss, breakeven, pending
            pnl_gross REAL,
            pnl_real REAL,
            roi_gross REAL,
            roi_real REAL,

            FOREIGN KEY (backtest_run_id) REFERENCES backtest_runs(id)
        )
    """)

    # Performance metrics table - detailed metrics per backtest
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS performance_metrics (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            backtest_run_id INTEGER NOT NULL UNIQUE,

            -- Win/Loss metrics
            win_rate REAL,
            profit_factor REAL,  -- gross_profit / gross_loss
            avg_win REAL,
            avg_loss REAL,
            largest_win REAL,
            largest_loss REAL,

            -- Return metrics
            total_return REAL,
            annualized_return REAL,
            cagr REAL,  -- Compound Annual Growth Rate

            -- Risk metrics
            sharpe_ratio REAL,
            sortino_ratio REAL,
            max_drawdown REAL,
            max_drawdown_duration_days REAL,

            -- Trading metrics
            total_trades INTEGER,
            avg_trades_per_month REAL,
            avg_holding_period_hours REAL,
            win_streak_max INTEGER,
            loss_streak_max INTEGER,

            -- Exposure metrics
            avg_exposure_pct REAL,
            max_exposure_pct REAL,

            -- Additional info
            risk_free_rate REAL DEFAULT 0.0,
            calculated_at TEXT DEFAULT CURRENT_TIMESTAMP,

            FOREIGN KEY (backtest_run_id) REFERENCES backtest_runs(id)
        )
    """)

    # Equity curve table - for charting equity over time
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS equity_curve (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            backtest_run_id INTEGER NOT NULL,
            timestamp TEXT NOT NULL,
            equity REAL NOT NULL,
            bankroll REAL NOT NULL,
            open_positions INTEGER DEFAULT 0,
            unrealized_pnl REAL DEFAULT 0.0,
            FOREIGN KEY (backtest_run_id) REFERENCES backtest_runs(id)
        )
    """)

    # Historical market data table - snapshots of market conditions
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS market_data_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            market_id TEXT NOT NULL,
            timestamp TEXT NOT NULL,
            question TEXT,
            token_id TEXT,
            best_buy_price REAL,
            best_sell_price REAL,
            mid_price REAL,
            spread REAL,
            volume_24h REAL,
            liquidity_score REAL,
            UNIQUE(market_id, timestamp)
        )
    """)

    # Create indexes for performance
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_backtest_trades_run ON backtest_trades(backtest_run_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_backtest_trades_entry_date ON backtest_trades(entry_date)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_equity_curve_run ON equity_curve(backtest_run_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_market_data_market ON market_data_snapshots(market_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_market_data_timestamp ON market_data_snapshots(timestamp)")

    conn.commit()
    conn.close()


def create_backtest_run(
    name: str,
    description: str,
    strategy: str,
    strategy_config: Dict[str, Any],
    start_date: str,
    end_date: str,
    market_filters: List[str],
    initial_bankroll: float = 1000.0,
    commission_rate: float = 0.02,
    slippage_percent: float = 0.01,
    position_size_pct: float = 0.05,
) -> int:
    """
    Create a new backtest run.

    Returns the backtest run ID.
    """
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("""
        INSERT INTO backtest_runs (
            name, description, strategy, strategy_config,
            start_date, end_date, market_filters,
            initial_bankroll, commission_rate, slippage_percent, position_size_pct,
            status, started_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        name, description, strategy,
        json.dumps(strategy_config),
        start_date, end_date, json.dumps(market_filters),
        initial_bankroll, commission_rate, slippage_percent, position_size_pct,
        'running', datetime.utcnow().isoformat()
    ))

    run_id = cursor.lastrowid
    conn.commit()
    conn.close()

    return run_id


def record_trade(
    backtest_run_id: int,
    trade_number: int,
    market_data: Dict[str, Any],
    entry_data: Dict[str, Any],
    exit_data: Optional[Dict[str, Any]] = None
) -> int:
    """
    Record a backtest trade.

    Returns the trade ID.
    """
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("""
        INSERT INTO backtest_trades (
            backtest_run_id, trade_number,
            target_market_id, target_question, target_token_id,
            cover_market_id, cover_question, cover_token_id,
            target_position, cover_position,
            entry_date, target_entry_price, cover_entry_price,
            position_size, bankroll_at_entry, quoted_cost, coverage, tier,
            gas_cost, slippage_cost, commission_cost, total_real_cost,
            exit_date, exit_target_price, exit_cover_price,
            holding_period_hours, exit_reason,
            result, pnl_gross, pnl_real, roi_gross, roi_real
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        backtest_run_id, trade_number,
        market_data.get('target_market_id'),
        market_data.get('target_question'),
        market_data.get('target_token_id'),
        market_data.get('cover_market_id'),
        market_data.get('cover_question'),
        market_data.get('cover_token_id'),
        market_data.get('target_position'),
        market_data.get('cover_position'),
        entry_data.get('entry_date'),
        entry_data.get('target_entry_price'),
        entry_data.get('cover_entry_price'),
        entry_data.get('position_size'),
        entry_data.get('bankroll_at_entry'),
        entry_data.get('quoted_cost'),
        entry_data.get('coverage'),
        entry_data.get('tier'),
        entry_data.get('gas_cost', 0.0),
        entry_data.get('slippage_cost', 0.0),
        entry_data.get('commission_cost', 0.0),
        entry_data.get('total_real_cost', 0.0),
        exit_data.get('exit_date') if exit_data else None,
        exit_data.get('exit_target_price') if exit_data else None,
        exit_data.get('exit_cover_price') if exit_data else None,
        exit_data.get('holding_period_hours') if exit_data else None,
        exit_data.get('exit_reason') if exit_data else None,
        exit_data.get('result') if exit_data else None,
        exit_data.get('pnl_gross') if exit_data else None,
        exit_data.get('pnl_real') if exit_data else None,
        exit_data.get('roi_gross') if exit_data else None,
        exit_data.get('roi_real') if exit_data else None,
    ))

    trade_id = cursor.lastrowid
    conn.commit()
    conn.close()

    return trade_id


def record_equity_point(
    backtest_run_id: int,
    timestamp: str,
    equity: float,
    bankroll: float,
    open_positions: int = 0,
    unrealized_pnl: float = 0.0
):
    """Record an equity curve point."""
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("""
        INSERT INTO equity_curve (
            backtest_run_id, timestamp, equity, bankroll,
            open_positions, unrealized_pnl
        ) VALUES (?, ?, ?, ?, ?, ?)
    """, (backtest_run_id, timestamp, equity, bankroll, open_positions, unrealized_pnl))

    conn.commit()
    conn.close()


def update_backtest_run(
    backtest_run_id: int,
    final_bankroll: float,
    status: str = 'completed',
    error_message: Optional[str] = None
):
    """Update backtest run with completion details."""
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("""
        UPDATE backtest_runs
        SET final_bankroll = ?,
            status = ?,
            error_message = ?,
            completed_at = ?
        WHERE id = ?
    """, (final_bankroll, status, error_message, datetime.utcnow().isoformat(), backtest_run_id))

    conn.commit()
    conn.close()


def save_performance_metrics(
    backtest_run_id: int,
    metrics: Dict[str, Any]
):
    """Save calculated performance metrics."""
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("""
        INSERT OR REPLACE INTO performance_metrics (
            backtest_run_id,
            win_rate, profit_factor, avg_win, avg_loss,
            largest_win, largest_loss,
            total_return, annualized_return, cagr,
            sharpe_ratio, sortino_ratio,
            max_drawdown, max_drawdown_duration_days,
            total_trades, avg_trades_per_month, avg_holding_period_hours,
            win_streak_max, loss_streak_max,
            avg_exposure_pct, max_exposure_pct,
            risk_free_rate
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        backtest_run_id,
        metrics.get('win_rate'),
        metrics.get('profit_factor'),
        metrics.get('avg_win'),
        metrics.get('avg_loss'),
        metrics.get('largest_win'),
        metrics.get('largest_loss'),
        metrics.get('total_return'),
        metrics.get('annualized_return'),
        metrics.get('cagr'),
        metrics.get('sharpe_ratio'),
        metrics.get('sortino_ratio'),
        metrics.get('max_drawdown'),
        metrics.get('max_drawdown_duration_days'),
        metrics.get('total_trades'),
        metrics.get('avg_trades_per_month'),
        metrics.get('avg_holding_period_hours'),
        metrics.get('win_streak_max'),
        metrics.get('loss_streak_max'),
        metrics.get('avg_exposure_pct'),
        metrics.get('max_exposure_pct'),
        metrics.get('risk_free_rate', 0.0)
    ))

    conn.commit()
    conn.close()


def get_backtest_run(backtest_run_id: int) -> Optional[Dict[str, Any]]:
    """Get backtest run details."""
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT * FROM backtest_runs WHERE id = ?", (backtest_run_id,))
    row = cursor.fetchone()

    conn.close()

    if row:
        return dict(row)
    return None


def list_backtest_runs(limit: int = 20) -> List[Dict[str, Any]]:
    """List recent backtest runs."""
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT id, name, status, strategy, start_date, end_date,
               initial_bankroll, final_bankroll, total_trades,
               win_rate, total_return, created_at
        FROM backtest_runs
        ORDER BY created_at DESC
        LIMIT ?
    """, (limit,))

    rows = cursor.fetchall()
    conn.close()

    return [dict(row) for row in rows]


if __name__ == "__main__":
    # Initialize database
    print("Initializing backtest database...")
    init_db()
    print(f"Database initialized at: {DB_PATH}")

    # Test creating a backtest run
    print("\nTest: Creating backtest run...")
    run_id = create_backtest_run(
        name="Test Run",
        description="Testing backtest framework",
        strategy="simple_hedge",
        strategy_config={"min_coverage": 0.90},
        start_date="2025-01-01",
        end_date="2025-01-31",
        market_filters=["politics", "crypto"],
        initial_bankroll=1000.0
    )
    print(f"Created backtest run with ID: {run_id}")

    # List runs
    print("\nRecent backtest runs:")
    runs = list_backtest_runs()
    for run in runs:
        print(f"  - {run['name']} (ID: {run['id']}): {run['status']}")

    print("\n✅ Database setup complete!")
