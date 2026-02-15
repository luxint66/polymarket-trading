#!/usr/bin/env python3
"""
Auto-Trader Module - Automated trading strategies for Discord hedge bot.

Features:
- Configurable trading strategies with flexible exit conditions
- Discord commands for saving/loading/switching strategies
- Real-time position monitoring and automated execution
- Comprehensive data collection for analysis
- Integration with paper trading module

Supported Exit Conditions:
- Hold to market resolution
- Target profit percentage (early exit)
- Target ROI thresholds
- Time-based holding periods
- Combined conditions (AND/OR logic)
"""

import sqlite3
from pathlib import Path
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any, Tuple
from dataclasses import dataclass, asdict, field
import json
import sys
import asyncio

# Add polyclaw to path for order book data
sys.path.insert(0, str(Path(__file__).parent.parent / "skills" / "polyclaw"))

# Database path
DB_PATH = Path(__file__).parent / "db" / "auto_trader.db"


def get_db_connection() -> sqlite3.Connection:
    """Get a connection to the auto-trader database."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """Initialize the auto-trader database schema."""
    conn = get_db_connection()
    cursor = conn.cursor()

    # Strategies table - store trading strategy configurations
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS strategies (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            description TEXT,
            author TEXT,

            -- Strategy configuration (JSON)
            config TEXT NOT NULL,

            -- Exit conditions
            exit_conditions TEXT NOT NULL,

            -- Performance tracking
            total_trades INTEGER DEFAULT 0,
            profitable_trades INTEGER DEFAULT 0,
            total_roi REAL DEFAULT 0,
            avg_holding_time_hours REAL DEFAULT 0,

            -- Timestamps
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            last_used_at TEXT,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # Auto-trades table - track positions opened by auto-trader
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS auto_trades (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            strategy_id INTEGER NOT NULL,

            -- Link to paper trading position
            paper_position_id INTEGER NOT NULL,

            -- Strategy snapshot at time of trade
            strategy_config TEXT NOT NULL,

            -- Exit conditions snapshot
            exit_conditions TEXT NOT NULL,

            -- Trading metadata
            scenario_name TEXT,
            exit_reason TEXT,
            holding_time_hours REAL,

            -- Timestamps
            opened_at TEXT DEFAULT CURRENT_TIMESTAMP,
            closed_at TEXT,

            -- Foreign key
            FOREIGN KEY (strategy_id) REFERENCES strategies(id),
            FOREIGN KEY (paper_position_id) REFERENCES paper_positions(id)
        )
    """)

    # Exit condition types (for reference and validation)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS exit_condition_types (
            id INTEGER PRIMARY KEY,
            name TEXT UNIQUE NOT NULL,
            description TEXT,
            required_params TEXT
        )
    """)

    # Seed exit condition types
    condition_types = [
        (1, 'hold_to_resolution', 'Hold position until market resolves', 'none'),
        (2, 'target_profit_pct', 'Exit when profit reaches X%', 'profit_pct'),
        (3, 'target_roi_threshold', 'Exit when ROI exceeds X%', 'roi_threshold'),
        (4, 'time_based_exit', 'Exit after X hours', 'holding_hours'),
        (5, 'stop_loss', 'Exit if loss exceeds X%', 'loss_threshold'),
        (6, 'trailing_stop', 'Trailing stop at X% below peak', 'trail_pct'),
        (7, 'combined_and', 'Exit when ALL conditions met', 'conditions[]'),
        (8, 'combined_or', 'Exit when ANY condition met', 'conditions[]'),
    ]

    for ct in condition_types:
        cursor.execute("""
            INSERT OR IGNORE INTO exit_condition_types
            (id, name, description, required_params)
            VALUES (?, ?, ?, ?)
        """, ct)

    # Strategy performance snapshots (for time-series analysis)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS performance_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            strategy_id INTEGER NOT NULL,
            timestamp TEXT DEFAULT CURRENT_TIMESTAMP,

            -- Metrics at snapshot time
            cumulative_trades INTEGER DEFAULT 0,
            cumulative_roi REAL DEFAULT 0,
            current_win_rate REAL DEFAULT 0,
            avg_holding_time_hours REAL DEFAULT 0,

            FOREIGN KEY (strategy_id) REFERENCES strategies(id)
        )
    """)

    # Create indexes
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_strategies_name ON strategies(name)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_auto_trades_strategy ON auto_trades(strategy_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_auto_trades_opened ON auto_trades(opened_at)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_performance_strategy ON performance_snapshots(strategy_id)")

    conn.commit()
    conn.close()

    print(f"✅ Auto-trader database initialized at {DB_PATH}")


@dataclass
class ExitCondition:
    """Exit condition configuration."""
    condition_type: str  # e.g., 'target_profit_pct', 'time_based_exit', 'combined_and'
    params: Dict[str, Any]  # Type-specific parameters
    enabled: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'ExitCondition':
        return cls(**data)

    def check(self, current_pnl: float, current_roi: float, holding_hours: float, peak_roi: float = None) -> Tuple[bool, str]:
        """
        Check if exit condition is triggered.

        Args:
            current_pnl: Current P&L in dollars
            current_roi: Current ROI in percentage
            holding_hours: Hours position has been open
            peak_roi: Peak ROI reached (for trailing stops)

        Returns:
            Tuple of (should_exit, reason)
        """
        if not self.enabled:
            return False, "disabled"

        if self.condition_type == 'hold_to_resolution':
            # Never triggers automatically - requires manual intervention or resolution
            return False, "waiting_resolution"

        elif self.condition_type == 'target_profit_pct':
            target_pct = self.params.get('profit_pct', 10.0)
            if current_roi >= target_pct:
                return True, f"profit_target_met: {current_roi:.2f}% >= {target_pct}%"

        elif self.condition_type == 'target_roi_threshold':
            threshold = self.params.get('roi_threshold', 15.0)
            if current_roi >= threshold:
                return True, f"roi_threshold_met: {current_roi:.2f}% >= {threshold}%"

        elif self.condition_type == 'time_based_exit':
            max_hours = self.params.get('holding_hours', 24.0)
            if holding_hours >= max_hours:
                return True, f"time_limit_reached: {holding_hours:.1f}h >= {max_hours}h"

        elif self.condition_type == 'stop_loss':
            max_loss = self.params.get('loss_threshold', -20.0)
            if current_roi <= max_loss:
                return True, f"stop_loss_triggered: {current_roi:.2f}% <= {max_loss}%"

        elif self.condition_type == 'trailing_stop':
            trail_pct = self.params.get('trail_pct', 5.0)
            if peak_roi is not None and (peak_roi - current_roi) >= trail_pct:
                return True, f"trailing_stop: {current_roi:.2f}% down {trail_pct}% from peak {peak_roi:.2f}%"

        elif self.condition_type in ['combined_and', 'combined_or']:
            conditions = [ExitCondition.from_dict(c) for c in self.params.get('conditions', [])]
            results = [c.check(current_pnl, current_roi, holding_hours, peak_roi)[0] for c in conditions]

            if self.condition_type == 'combined_and':
                triggered = all(results)
                if triggered:
                    return True, f"all_conditions_met: {[c.condition_type for c in conditions]}"
            else:  # combined_or
                triggered = any(results)
                if triggered:
                    return True, f"any_condition_met: {[c.condition_type for c in conditions if c.check(current_pnl, current_roi, holding_hours, peak_roi)[0]]}"

        return False, "not_triggered"


@dataclass
class Strategy:
    """Trading strategy configuration."""
    name: str
    description: str
    author: str
    exit_conditions: List[ExitCondition]
    position_sizing: Dict[str, Any]  # e.g., {'confidence': 'medium', 'max_position_pct': 0.10}
    filters: Dict[str, Any]  # e.g., {'min_coverage': 0.95, 'max_tier': 2}

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data['exit_conditions'] = [c.to_dict() for c in self.exit_conditions]
        return data

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'Strategy':
        data['exit_conditions'] = [ExitCondition.from_dict(c) for c in data.get('exit_conditions', [])]
        return cls(**data)


class AutoTrader:
    """Auto-trader engine for automated strategy execution."""

    def __init__(self):
        """Initialize auto-trader."""
        self.conn = get_db_connection()
        self.active_strategy: Optional[Strategy] = None
        self.active_strategy_id: Optional[int] = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.conn.close()

    # =============================================================================
    # Strategy Management
    # =============================================================================

    def save_strategy(self, strategy: Strategy) -> int:
        """
        Save a strategy to the database.

        Args:
            strategy: Strategy object to save

        Returns:
            Strategy ID
        """
        cursor = self.conn.cursor()

        # Check if strategy already exists
        cursor.execute("SELECT id FROM strategies WHERE name = ?", (strategy.name,))
        existing = cursor.fetchone()

        strategy_json = json.dumps(strategy.to_dict())
        conditions_json = json.dumps([c.to_dict() for c in strategy.exit_conditions])

        if existing:
            # Update existing strategy
            cursor.execute("""
                UPDATE strategies
                SET description = ?, config = ?, exit_conditions = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE name = ?
            """, (strategy.description, strategy_json, conditions_json, strategy.name))
            strategy_id = existing[0]
        else:
            # Insert new strategy
            cursor.execute("""
                INSERT INTO strategies (name, description, author, config, exit_conditions)
                VALUES (?, ?, ?, ?, ?)
            """, (strategy.name, strategy.description, strategy.author, strategy_json, conditions_json))
            strategy_id = cursor.lastrowid

        self.conn.commit()
        print(f"✅ Strategy '{strategy.name}' saved (ID: {strategy_id})")

        return strategy_id

    def load_strategy(self, name: str) -> Optional[Strategy]:
        """
        Load a strategy by name.

        Args:
            name: Strategy name

        Returns:
            Strategy object or None if not found
        """
        cursor = self.conn.cursor()
        cursor.execute("SELECT * FROM strategies WHERE name = ?", (name,))
        row = cursor.fetchone()

        if not row:
            return None

        # Update last_used_at
        cursor.execute(
            "UPDATE strategies SET last_used_at = CURRENT_TIMESTAMP WHERE id = ?",
            (row['id'],)
        )
        self.conn.commit()

        self.active_strategy_id = row['id']
        self.active_strategy = Strategy.from_dict(json.loads(row['config']))

        print(f"✅ Strategy '{name}' loaded (ID: {row['id']})")

        return self.active_strategy

    def get_strategy(self, name: str) -> Optional[Strategy]:
        """Get strategy without setting it as active."""
        cursor = self.conn.cursor()
        cursor.execute("SELECT * FROM strategies WHERE name = ?", (name,))
        row = cursor.fetchone()

        if not row:
            return None

        return Strategy.from_dict(json.loads(row['config']))

    def list_strategies(self) -> List[Dict[str, Any]]:
        """List all strategies with performance summary."""
        cursor = self.conn.cursor()
        cursor.execute("""
            SELECT name, description, author, total_trades, profitable_trades,
                   total_roi, avg_holding_time_hours, created_at, last_used_at
            FROM strategies
            ORDER BY last_used_at DESC NULLS LAST
        """)

        strategies = []
        for row in cursor.fetchall():
            strategies.append(dict(row))

        return strategies

    def delete_strategy(self, name: str) -> bool:
        """Delete a strategy by name."""
        cursor = self.conn.cursor()
        cursor.execute("DELETE FROM strategies WHERE name = ?", (name,))

        deleted = cursor.rowcount > 0
        self.conn.commit()

        if deleted:
            print(f"✅ Strategy '{name}' deleted")

        return deleted

    def get_active_strategy(self) -> Optional[Strategy]:
        """Get currently active strategy."""
        return self.active_strategy

    def set_active_strategy(self, strategy: Strategy, strategy_id: int = None):
        """Set active strategy."""
        self.active_strategy = strategy
        if strategy_id:
            self.active_strategy_id = strategy_id
        else:
            # Try to find strategy ID
            cursor = self.conn.cursor()
            cursor.execute("SELECT id FROM strategies WHERE name = ?", (strategy.name,))
            row = cursor.fetchone()
            if row:
                self.active_strategy_id = row[0]

    # =============================================================================
    # Trade Execution
    # =============================================================================

    def record_trade_open(
        self,
        paper_position_id: int,
        scenario_name: str = None
    ) -> int:
        """
        Record that a trade was opened under current strategy.

        Args:
            paper_position_id: Paper trading position ID
            scenario_name: Optional scenario label

        Returns:
            Auto-trade ID
        """
        if not self.active_strategy or not self.active_strategy_id:
            raise ValueError("No active strategy set. Call load_strategy() first.")

        cursor = self.conn.cursor()

        cursor.execute("""
            INSERT INTO auto_trades (
                strategy_id, paper_position_id, strategy_config,
                exit_conditions, scenario_name
            ) VALUES (?, ?, ?, ?, ?)
        """, (
            self.active_strategy_id,
            paper_position_id,
            json.dumps(self.active_strategy.to_dict()),
            json.dumps([c.to_dict() for c in self.active_strategy.exit_conditions]),
            scenario_name
        ))

        self.conn.commit()
        auto_trade_id = cursor.lastrowid

        # Update strategy trade count
        cursor.execute("""
            UPDATE strategies SET total_trades = total_trades + 1 WHERE id = ?
        """, (self.active_strategy_id,))
        self.conn.commit()

        print(f"✅ Auto-trade #{auto_trade_id} recorded for position #{paper_position_id}")

        return auto_trade_id

    def check_exit_conditions(
        self,
        paper_position,
        current_target_price: float,
        current_cover_price: float
    ) -> Tuple[bool, Optional[str]]:
        """
        Check if exit conditions are met for a position.

        Args:
            paper_position: PaperPosition object
            current_target_price: Current target market price
            current_cover_price: Current cover market price

        Returns:
            Tuple of (should_exit, exit_reason)
        """
        if not self.active_strategy:
            return False, None

        # Calculate current P&L and ROI
        target_pnl = (current_target_price - paper_position.target_entry_price) * (paper_position.position_size / 2)
        cover_pnl = (current_cover_price - paper_position.cover_entry_price) * (paper_position.position_size / 2)
        current_pnl = target_pnl + cover_pnl
        current_roi = (current_pnl / paper_position.position_size) * 100

        # Calculate holding time
        opened_at = datetime.fromisoformat(paper_position.opened_at)
        holding_hours = (datetime.utcnow() - opened_at).total_seconds() / 3600

        # Check each exit condition
        for condition in self.active_strategy.exit_conditions:
            should_exit, reason = condition.check(current_pnl, current_roi, holding_hours)
            if should_exit:
                return True, reason

        return False, None

    def record_trade_close(
        self,
        auto_trade_id: int,
        paper_position,
        exit_reason: str
    ):
        """
        Record that a trade was closed and update strategy performance.

        Args:
            auto_trade_id: Auto-trade ID
            paper_position: PaperPosition object
            exit_reason: Reason for closing
        """
        cursor = self.conn.cursor()

        # Calculate holding time
        opened_at = datetime.fromisoformat(paper_position.opened_at)
        closed_at = datetime.fromisoformat(paper_position.closed_at) if paper_position.closed_at else datetime.utcnow()
        holding_hours = (closed_at - opened_at).total_seconds() / 3600

        # Update auto_trades record
        cursor.execute("""
            UPDATE auto_trades
            SET exit_reason = ?, holding_time_hours = ?, closed_at = ?
            WHERE id = ?
        """, (exit_reason, holding_hours, closed_at.isoformat(), auto_trade_id))

        # Get strategy ID for this trade
        cursor.execute("SELECT strategy_id FROM auto_trades WHERE id = ?", (auto_trade_id,))
        strategy_id = cursor.fetchone()[0]

        # Update strategy performance
        if paper_position.result == 'profitable':
            cursor.execute("""
                UPDATE strategies
                SET profitable_trades = profitable_trades + 1,
                    total_roi = total_roi + ?
                WHERE id = ?
            """, (paper_position.roi_real, strategy_id))
        else:
            cursor.execute("""
                UPDATE strategies
                SET total_roi = total_roi + ?
                WHERE id = ?
            """, (paper_position.roi_real, strategy_id))

        # Update average holding time (weighted average)
        cursor.execute("""
            UPDATE strategies
            SET avg_holding_time_hours = (
                (avg_holding_time_hours * (total_trades - 1) + ?) / total_trades
            )
            WHERE id = ?
        """, (holding_hours, strategy_id))

        self.conn.commit()
        print(f"✅ Auto-trade #{auto_trade_id} closed: {exit_reason}")

    # =============================================================================
    # Performance Analysis
    # =============================================================================

    def get_strategy_performance(self, strategy_name: str) -> Optional[Dict[str, Any]]:
        """
        Get performance metrics for a strategy.

        Args:
            strategy_name: Strategy name

        Returns:
            Performance dict or None if not found
        """
        cursor = self.conn.cursor()
        cursor.execute("""
            SELECT * FROM strategies WHERE name = ?
        """, (strategy_name,))

        row = cursor.fetchone()
        if not row:
            return None

        # Get trade details
        cursor.execute("""
            SELECT
                COUNT(*) as total,
                SUM(CASE WHEN exit_reason LIKE '%profit%' OR exit_reason LIKE '%target%' THEN 1 ELSE 0 END) as profitable_exits,
                SUM(CASE WHEN exit_reason LIKE '%loss%' OR exit_reason LIKE '%stop%' THEN 1 ELSE 0 END) as stop_losses,
                AVG(holding_time_hours) as avg_holding_hours
            FROM auto_trades
            WHERE strategy_id = ? AND closed_at IS NOT NULL
        """, (row['id'],))

        trade_stats = cursor.fetchone()

        return {
            'strategy': row['name'],
            'total_trades': row['total_trades'],
            'profitable_trades': row['profitable_trades'],
            'total_roi': row['total_roi'],
            'avg_roi': row['total_roi'] / row['total_trades'] if row['total_trades'] > 0 else 0,
            'win_rate': row['profitable_trades'] / row['total_trades'] if row['total_trades'] > 0 else 0,
            'avg_holding_time_hours': row['avg_holding_time_hours'],
            'trade_stats': dict(trade_stats) if trade_stats else {}
        }

    def get_all_performance(self) -> List[Dict[str, Any]]:
        """Get performance metrics for all strategies."""
        cursor = self.conn.cursor()
        cursor.execute("SELECT name FROM strategies ORDER BY name")

        performances = []
        for row in cursor.fetchall():
            perf = self.get_strategy_performance(row['name'])
            if perf:
                performances.append(perf)

        return performances

    def compare_strategies(self) -> Dict[str, Any]:
        """Compare all strategies side-by-side."""
        performances = self.get_all_performance()

        if not performances:
            return {}

        comparison = {
            'strategies': performances,
            'summary': {
                'best_roi': max(performances, key=lambda x: x['avg_roi']) if performances else None,
                'best_win_rate': max(performances, key=lambda x: x['win_rate']) if performances else None,
                'most_trades': max(performances, key=lambda x: x['total_trades']) if performances else None,
                'fastest_avg_holding': min(performances, key=lambda x: x['avg_holding_time_hours']) if performances else None,
            }
        }

        return comparison

    def get_trade_history(
        self,
        strategy_name: str = None,
        limit: int = 50
    ) -> List[Dict[str, Any]]:
        """
        Get trade history, optionally filtered by strategy.

        Args:
            strategy_name: Optional strategy filter
            limit: Maximum number of trades to return

        Returns:
            List of trade dicts
        """
        cursor = self.conn.cursor()

        # Note: paper_positions is in paper_trading.db, not auto_trader.db
        # We can't join across databases in SQLite, so we query auto_trades only
        if strategy_name:
            cursor.execute("""
                SELECT
                    at.*, s.name as strategy_name
                FROM auto_trades at
                JOIN strategies s ON at.strategy_id = s.id
                WHERE s.name = ?
                ORDER BY at.opened_at DESC
                LIMIT ?
            """, (strategy_name, limit))
        else:
            cursor.execute("""
                SELECT
                    at.*, s.name as strategy_name
                FROM auto_trades at
                JOIN strategies s ON at.strategy_id = s.id
                ORDER BY at.opened_at DESC
                LIMIT ?
            """, (limit,))

        trades = []
        for row in cursor.fetchall():
            trade_dict = dict(row)
            # Add placeholder data for paper position fields
            trade_dict['result'] = None
            trade_dict['roi_real'] = None
            trades.append(trade_dict)

        return trades

    def get_exit_reason_stats(self) -> Dict[str, Any]:
        """Get statistics grouped by exit reason."""
        cursor = self.conn.cursor()
        # Can't join with paper_positions across databases
        cursor.execute("""
            SELECT
                exit_reason,
                COUNT(*) as count,
                AVG(holding_time_hours) as avg_holding_hours
            FROM auto_trades at
            WHERE at.closed_at IS NOT NULL
            GROUP BY exit_reason
            ORDER BY count DESC
        """)

        stats = {}
        for row in cursor.fetchall():
            stats[row['exit_reason']] = {
                'count': row['count'],
                'avg_holding_hours': row['avg_holding_hours'],
                'avg_roi': None  # Can't calculate without paper_positions join
            }

        return stats


# =============================================================================
# Discord Integration Helpers
# =============================================================================

def format_strategy_info(strategy: Strategy) -> str:
    """Format strategy information for Discord display."""
    lines = [
        f"**📋 Strategy: {strategy.name}**",
        f"📝 {strategy.description}",
        f"👤 Author: {strategy.author}\n",
        "**Exit Conditions:**"
    ]

    for i, condition in enumerate(strategy.exit_conditions, 1):
        if not condition.enabled:
            continue

        status_emoji = "✅" if condition.enabled else "⏸️"
        lines.append(f"  {status_emoji} {i}. {condition.condition_type}")
        for key, value in condition.params.items():
            lines.append(f"     • {key}: {value}")

    lines.append(f"\n**Position Sizing:**")
    for key, value in strategy.position_sizing.items():
        lines.append(f"  • {key}: {value}")

    lines.append(f"\n**Filters:**")
    for key, value in strategy.filters.items():
        lines.append(f"  • {key}: {value}")

    return "\n".join(lines)


def format_performance_comparison(comparison: Dict[str, Any]) -> str:
    """Format strategy comparison for Discord display."""
    if not comparison or not comparison.get('strategies'):
        return "No performance data available."

    lines = ["**📊 Strategy Comparison**\n"]

    # Table header
    lines.append("| Strategy | Trades | Win Rate | Avg ROI | Avg Holding |")
    lines.append("|----------|--------|----------|---------|-------------|")

    for perf in comparison['strategies']:
        lines.append(
            f"| {perf['strategy']} | {perf['total_trades']} | "
            f"{perf['win_rate']*100:.1f}% | {perf['avg_roi']:+.2f}% | "
            f"{perf['avg_holding_time_hours']:.1f}h |"
        )

    # Summary
    summary = comparison.get('summary', {})
    if summary.get('best_roi'):
        lines.append(f"\n**🏆 Best ROI:** {summary['best_roi']['strategy']} ({summary['best_roi']['avg_roi']:+.2f}%)")
    if summary.get('best_win_rate'):
        lines.append(f"**🎯 Best Win Rate:** {summary['best_win_rate']['strategy']} ({summary['best_win_rate']['win_rate']*100:.1f}%)")
    if summary.get('most_trades'):
        lines.append(f"**📈 Most Trades:** {summary['most_trades']['strategy']} ({summary['most_trades']['total_trades']})")
    if summary.get('fastest_avg_holding'):
        lines.append(f"**⚡ Fastest Average:** {summary['fastest_avg_holding']['strategy']} ({summary['fastest_avg_holding']['avg_holding_time_hours']:.1f}h)")

    return "\n".join(lines)


# =============================================================================
# Example Strategy Templates
# =============================================================================

def get_predefined_strategies() -> Dict[str, Strategy]:
    """Get predefined strategy templates."""
    return {
        'conservative': Strategy(
            name='conservative',
            description='Low risk, focus on win rate with small but consistent profits',
            author='system',
            exit_conditions=[
                ExitCondition(
                    condition_type='target_profit_pct',
                    params={'profit_pct': 5.0},
                    enabled=True
                ),
                ExitCondition(
                    condition_type='stop_loss',
                    params={'loss_threshold': -10.0},
                    enabled=True
                )
            ],
            position_sizing={
                'confidence': 'low',
                'max_position_pct': 0.05
            },
            filters={
                'min_coverage': 0.98,
                'max_tier': 1
            }
        ),

        'aggressive': Strategy(
            name='aggressive',
            description='Higher risk, target larger gains with more volatility tolerance',
            author='system',
            exit_conditions=[
                ExitCondition(
                    condition_type='target_profit_pct',
                    params={'profit_pct': 25.0},
                    enabled=True
                ),
                ExitCondition(
                    condition_type='trailing_stop',
                    params={'trail_pct': 10.0},
                    enabled=True
                )
            ],
            position_sizing={
                'confidence': 'high',
                'max_position_pct': 0.15
            },
            filters={
                'min_coverage': 0.90,
                'max_tier': 3
            }
        ),

        'balanced': Strategy(
            name='balanced',
            description='Balanced approach with multiple exit targets',
            author='system',
            exit_conditions=[
                ExitCondition(
                    condition_type='combined_or',
                    params={
                        'conditions': [
                            {'condition_type': 'target_profit_pct', 'params': {'profit_pct': 15.0}, 'enabled': True},
                            {'condition_type': 'time_based_exit', 'params': {'holding_hours': 48.0}, 'enabled': True}
                        ]
                    },
                    enabled=True
                ),
                ExitCondition(
                    condition_type='stop_loss',
                    params={'loss_threshold': -15.0},
                    enabled=True
                )
            ],
            position_sizing={
                'confidence': 'medium',
                'max_position_pct': 0.10
            },
            filters={
                'min_coverage': 0.95,
                'max_tier': 2
            }
        ),

        'scalper': Strategy(
            name='scalper',
            description='Quick in-and-out trades targeting small profits',
            author='system',
            exit_conditions=[
                ExitCondition(
                    condition_type='target_profit_pct',
                    params={'profit_pct': 3.0},
                    enabled=True
                ),
                ExitCondition(
                    condition_type='time_based_exit',
                    params={'holding_hours': 6.0},
                    enabled=True
                )
            ],
            position_sizing={
                'confidence': 'medium',
                'max_position_pct': 0.08
            },
            filters={
                'min_coverage': 0.97,
                'max_tier': 1
            }
        ),

        'swing': Strategy(
            name='swing',
            description='Hold for medium-term with profit targets and time limits',
            author='system',
            exit_conditions=[
                ExitCondition(
                    condition_type='combined_and',
                    params={
                        'conditions': [
                            {'condition_type': 'target_profit_pct', 'params': {'profit_pct': 20.0}, 'enabled': True},
                            {'condition_type': 'time_based_exit', 'params': {'holding_hours': 72.0}, 'enabled': True}
                        ]
                    },
                    enabled=True
                )
            ],
            position_sizing={
                'confidence': 'medium',
                'max_position_pct': 0.12
            },
            filters={
                'min_coverage': 0.93,
                'max_tier': 2
            }
        )
    }


def initialize_predefined_strategies():
    """Initialize database with predefined strategies."""
    trader = AutoTrader()
    strategies = get_predefined_strategies()

    for name, strategy in strategies.items():
        try:
            trader.save_strategy(strategy)
            print(f"✅ Initialized predefined strategy: {name}")
        except Exception as e:
            print(f"⚠️  Could not initialize strategy {name}: {e}")


if __name__ == "__main__":
    # Initialize database
    init_db()

    # Initialize predefined strategies
    print("Initializing predefined strategies...")
    initialize_predefined_strategies()

    # Demo usage
    print("\n" + "="*60)
    print("Auto-Trader Demo")
    print("="*60 + "\n")

    with AutoTrader() as trader:
        # List strategies
        strategies = trader.list_strategies()
        print(f"Available strategies: {len(strategies)}")
        for s in strategies:
            print(f"  • {s['name']} - {s['description'][:50]}...")

        # Load a strategy
        trader.load_strategy('balanced')
        print(f"\nActive strategy: {trader.active_strategy.name}")

        # Get performance
        perf = trader.get_strategy_performance('balanced')
        print(f"Strategy performance: {perf}")
