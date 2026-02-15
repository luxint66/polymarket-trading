#!/usr/bin/env python3
"""
Performance metrics calculator for backtesting.

Calculates standard trading metrics:
- Win rate, profit factor, avg win/loss
- ROI, Sharpe ratio, Sortino ratio
- Max drawdown, drawdown duration
- Trading frequency and holding periods
"""

import sqlite3
from pathlib import Path
from datetime import datetime
from typing import List, Dict, Any, Optional
import math
from collections import deque
import statistics

DB_PATH = Path(__file__).parent / "db" / "backtest.db"


def get_db_connection() -> sqlite3.Connection:
    """Get a connection to the backtesting database."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


class PerformanceMetrics:
    """Calculate and store performance metrics for a backtest run."""

    def __init__(self, backtest_run_id: int):
        self.backtest_run_id = backtest_run_id
        self.trades: List[Dict[str, Any]] = []
        self.equity_curve: List[Dict[str, Any]] = []
        self._load_data()

    def _load_data(self):
        """Load trades and equity curve from database."""
        conn = get_db_connection()
        cursor = conn.cursor()

        # Load completed trades
        cursor.execute("""
            SELECT * FROM backtest_trades
            WHERE backtest_run_id = ?
              AND result IS NOT NULL
            ORDER BY entry_date
        """, (self.backtest_run_id,))

        self.trades = [dict(row) for row in cursor.fetchall()]

        # Load equity curve
        cursor.execute("""
            SELECT * FROM equity_curve
            WHERE backtest_run_id = ?
            ORDER BY timestamp
        """, (self.backtest_run_id,))

        self.equity_curve = [dict(row) for row in cursor.fetchall()]

        conn.close()

    def calculate_all(self, risk_free_rate: float = 0.02) -> Dict[str, Any]:
        """
        Calculate all performance metrics.

        Args:
            risk_free_rate: Annual risk-free rate (e.g., 0.02 for 2%)

        Returns:
            Dictionary of all calculated metrics
        """
        if not self.trades:
            return {
                'error': 'No completed trades found',
                'total_trades': 0
            }

        metrics = {}

        # Win/Loss metrics
        metrics.update(self._calculate_win_loss_metrics())

        # Return metrics
        metrics.update(self._calculate_return_metrics())

        # Risk metrics
        metrics.update(self._calculate_risk_metrics(risk_free_rate))

        # Trading metrics
        metrics.update(self._calculate_trading_metrics())

        # Exposure metrics
        metrics.update(self._calculate_exposure_metrics())

        # Add risk-free rate
        metrics['risk_free_rate'] = risk_free_rate

        return metrics

    def _calculate_win_loss_metrics(self) -> Dict[str, Any]:
        """Calculate win rate, profit factor, and win/loss statistics."""
        profitable = [t for t in self.trades if t['result'] == 'profitable']
        losing = [t for t in self.trades if t['result'] == 'loss']

        total_trades = len(self.trades)
        profitable_trades = len(profitable)
        losing_trades = len(losing)

        # Win rate
        win_rate = profitable_trades / total_trades if total_trades > 0 else 0.0

        # Gross P&L
        gross_profit = sum(t['pnl_gross'] for t in profitable) if profitable else 0.0
        gross_loss = abs(sum(t['pnl_gross'] for t in losing)) if losing else 0.0

        # Profit factor
        profit_factor = gross_profit / gross_loss if gross_loss > 0 else float('inf') if gross_profit > 0 else 0.0

        # Average win/loss (real P&L)
        avg_win = sum(t['pnl_real'] for t in profitable) / profitable_trades if profitable_trades > 0 else 0.0
        avg_loss = sum(t['pnl_real'] for t in losing) / losing_trades if losing_trades > 0 else 0.0

        # Largest win/loss
        largest_win = max((t['pnl_real'] for t in profitable), default=0.0)
        largest_loss = min((t['pnl_real'] for t in losing), default=0.0)

        # Win/loss streaks
        win_streak_max, loss_streak_max = self._calculate_streaks()

        return {
            'total_trades': total_trades,
            'profitable_trades': profitable_trades,
            'losing_trades': losing_trades,
            'win_rate': win_rate,
            'profit_factor': profit_factor,
            'avg_win': avg_win,
            'avg_loss': avg_loss,
            'largest_win': largest_win,
            'largest_loss': largest_loss,
            'win_streak_max': win_streak_max,
            'loss_streak_max': loss_streak_max
        }

    def _calculate_streaks(self) -> tuple[int, int]:
        """Calculate maximum win and loss streaks."""
        if not self.trades:
            return 0, 0

        max_win_streak = 0
        max_loss_streak = 0
        current_win_streak = 0
        current_loss_streak = 0

        for trade in self.trades:
            if trade['result'] == 'profitable':
                current_win_streak += 1
                current_loss_streak = 0
                max_win_streak = max(max_win_streak, current_win_streak)
            elif trade['result'] == 'loss':
                current_loss_streak += 1
                current_win_streak = 0
                max_loss_streak = max(max_loss_streak, current_loss_streak)
            else:
                # Reset both on breakeven
                current_win_streak = 0
                current_loss_streak = 0

        return max_win_streak, max_loss_streak

    def _calculate_return_metrics(self) -> Dict[str, Any]:
        """Calculate return metrics (total return, annualized, CAGR)."""
        if not self.equity_curve:
            return {
                'total_return': 0.0,
                'annualized_return': 0.0,
                'cagr': 0.0
            }

        initial_equity = self.equity_curve[0]['equity']
        final_equity = self.equity_curve[-1]['equity']

        if initial_equity <= 0:
            return {
                'total_return': 0.0,
                'annualized_return': 0.0,
                'cagr': 0.0
            }

        # Total return
        total_return = (final_equity - initial_equity) / initial_equity

        # Calculate period in years
        start_time = datetime.fromisoformat(self.equity_curve[0]['timestamp'])
        end_time = datetime.fromisoformat(self.equity_curve[-1]['timestamp'])
        period_years = (end_time - start_time).total_seconds() / (365.25 * 24 * 3600)

        if period_years <= 0:
            period_years = 1 / 365.25  # At least one day

        # Annualized return (simple)
        annualized_return = (1 + total_return) ** (1 / period_years) - 1

        # CAGR (same as annualized return for single period)
        cagr = annualized_return

        return {
            'total_return': total_return,
            'annualized_return': annualized_return,
            'cagr': cagr
        }

    def _calculate_risk_metrics(self, risk_free_rate: float) -> Dict[str, Any]:
        """Calculate risk metrics (Sharpe, Sortino, max drawdown)."""
        if not self.equity_curve or len(self.equity_curve) < 2:
            return {
                'sharpe_ratio': 0.0,
                'sortino_ratio': 0.0,
                'max_drawdown': 0.0,
                'max_drawdown_duration_days': 0.0
            }

        # Calculate returns
        equity_values = [point['equity'] for point in self.equity_curve]
        returns = []

        for i in range(1, len(equity_values)):
            if equity_values[i-1] > 0:
                ret = (equity_values[i] - equity_values[i-1]) / equity_values[i-1]
                returns.append(ret)

        if not returns:
            return {
                'sharpe_ratio': 0.0,
                'sortino_ratio': 0.0,
                'max_drawdown': 0.0,
                'max_drawdown_duration_days': 0.0
            }

        # Calculate average return and standard deviation
        avg_return = statistics.mean(returns) if len(returns) > 0 else 0.0

        if len(returns) > 1:
            std_return = statistics.stdev(returns)
        else:
            std_return = 0.0

        # Annualize (assuming daily data points)
        # We need to estimate the data frequency
        start_time = datetime.fromisoformat(self.equity_curve[0]['timestamp'])
        end_time = datetime.fromisoformat(self.equity_curve[-1]['timestamp'])
        period_days = (end_time - start_time).total_seconds() / (24 * 3600)
        periods_per_year = 365.25 / (period_days / len(returns)) if period_days > 0 else 365

        # Sharpe Ratio
        if std_return > 0:
            sharpe_ratio = (avg_return * periods_per_year - risk_free_rate) / (std_return * np.sqrt(periods_per_year))
        else:
            sharpe_ratio = 0.0

        # Sortino Ratio (only considers downside risk)
        negative_returns = [r for r in returns if r < 0]
        if len(negative_returns) > 0:
            if len(negative_returns) > 1:
                downside_deviation = statistics.stdev(negative_returns)
            else:
                downside_deviation = 0.0
            if downside_deviation > 0:
                sortino_ratio = (avg_return * periods_per_year - risk_free_rate) / (downside_deviation * math.sqrt(periods_per_year))
            else:
                sortino_ratio = float('inf') if avg_return > 0 else 0.0
        else:
            sortino_ratio = float('inf') if avg_return > 0 else 0.0

        # Max Drawdown
        max_drawdown, max_drawdown_duration = self._calculate_max_drawdown()

        return {
            'sharpe_ratio': sharpe_ratio,
            'sortino_ratio': sortino_ratio,
            'max_drawdown': max_drawdown,
            'max_drawdown_duration_days': max_drawdown_duration
        }

    def _calculate_max_drawdown(self) -> tuple[float, float]:
        """
        Calculate maximum drawdown and duration.

        Returns:
            (max_drawdown_pct, max_drawdown_duration_days)
        """
        if not self.equity_curve:
            return 0.0, 0.0

        equity = [point['equity'] for point in self.equity_curve]
        timestamps = [datetime.fromisoformat(point['timestamp']) for point in self.equity_curve]

        peak = equity[0]
        max_dd = 0.0
        max_dd_duration = 0.0

        current_dd_start = None
        current_dd_duration = 0.0

        for i, value in enumerate(equity):
            if value > peak:
                peak = value
                current_dd_start = None
            else:
                dd = (peak - value) / peak if peak > 0 else 0.0
                if dd > max_dd:
                    max_dd = dd

                    # Calculate drawdown duration
                    if current_dd_start is None:
                        current_dd_start = timestamps[i]
                    current_dd_duration = (timestamps[i] - current_dd_start).total_seconds() / (24 * 3600)

                    if current_dd_duration > max_dd_duration:
                        max_dd_duration = current_dd_duration
                elif dd <= 0:
                    current_dd_start = None

        return max_dd, max_dd_duration

    def _calculate_trading_metrics(self) -> Dict[str, Any]:
        """Calculate trading frequency and holding period metrics."""
        if not self.trades:
            return {
                'avg_trades_per_month': 0.0,
                'avg_holding_period_hours': 0.0
            }

        # Calculate period in months
        first_trade = datetime.fromisoformat(self.trades[0]['entry_date'])
        last_trade = datetime.fromisoformat(self.trades[-1]['entry_date'])
        period_days = (last_trade - first_trade).total_seconds() / (24 * 3600)
        period_months = period_days / 30.44 if period_days > 0 else 1

        # Avg trades per month
        avg_trades_per_month = len(self.trades) / period_months if period_months > 0 else 0.0

        # Avg holding period (for closed trades)
        closed_trades = [t for t in self.trades if t['holding_period_hours'] is not None]
        if closed_trades:
            avg_holding_period = sum(t['holding_period_hours'] for t in closed_trades) / len(closed_trades)
        else:
            avg_holding_period = 0.0

        return {
            'avg_trades_per_month': avg_trades_per_month,
            'avg_holding_period_hours': avg_holding_period
        }

    def _calculate_exposure_metrics(self) -> Dict[str, Any]:
        """Calculate exposure metrics."""
        if not self.equity_curve:
            return {
                'avg_exposure_pct': 0.0,
                'max_exposure_pct': 0.0
            }

        bankroll_values = [point['bankroll'] for point in self.equity_curve]
        open_positions = [point['open_positions'] for point in self.equity_curve]

        # Simple exposure metric: percentage of bankroll used
        # This is a simplified calculation - real exposure would need position sizes
        exposure_pcts = [
            min(pos * 5, 100)  # Assume 5% per position as default
            for pos in open_positions
        ]

        avg_exposure = sum(exposure_pcts) / len(exposure_pcts) if exposure_pcts else 0.0
        max_exposure = max(exposure_pcts) if exposure_pcts else 0.0

        return {
            'avg_exposure_pct': avg_exposure,
            'max_exposure_pct': max_exposure
        }

    def print_summary(self):
        """Print a formatted summary of performance metrics."""
        metrics = self.calculate_all()

        print("\n" + "="*60)
        print(f"PERFORMANCE METRICS SUMMARY (Backtest Run {self.backtest_run_id})")
        print("="*60)

        if 'error' in metrics:
            print(f"\n❌ {metrics['error']}")
            return

        # Trading Stats
        print("\n📊 TRADING STATISTICS")
        print("-" * 60)
        print(f"  Total Trades:          {metrics['total_trades']}")
        print(f"  Profitable Trades:     {metrics['profitable_trades']}")
        print(f"  Losing Trades:         {metrics['losing_trades']}")
        print(f"  Win Rate:              {metrics['win_rate']:.2%}")
        print(f"  Profit Factor:         {metrics['profit_factor']:.2f}")
        print(f"  Avg Win:               ${metrics['avg_win']:.2f}")
        print(f"  Avg Loss:              ${metrics['avg_loss']:.2f}")
        print(f"  Largest Win:           ${metrics['largest_win']:.2f}")
        print(f"  Largest Loss:          ${metrics['largest_loss']:.2f}")
        print(f"  Max Win Streak:        {metrics['win_streak_max']}")
        print(f"  Max Loss Streak:       {metrics['loss_streak_max']}")

        # Returns
        print("\n💰 RETURN METRICS")
        print("-" * 60)
        print(f"  Total Return:          {metrics['total_return']:.2%}")
        print(f"  Annualized Return:     {metrics['annualized_return']:.2%}")
        print(f"  CAGR:                  {metrics['cagr']:.2%}")

        # Risk
        print("\n⚠️  RISK METRICS")
        print("-" * 60)
        print(f"  Sharpe Ratio:          {metrics['sharpe_ratio']:.2f}")
        print(f"  Sortino Ratio:         {metrics['sortino_ratio']:.2f}")
        print(f"  Max Drawdown:          {metrics['max_drawdown']:.2%}")
        print(f"  Max DD Duration:       {metrics['max_drawdown_duration_days']:.1f} days")

        # Trading Frequency
        print("\n⏱️  TRADING FREQUENCY")
        print("-" * 60)
        print(f"  Avg Trades/Month:      {metrics['avg_trades_per_month']:.1f}")
        print(f"  Avg Holding Period:    {metrics['avg_holding_period_hours']:.1f} hours")

        # Exposure
        print("\n📈 EXPOSURE")
        print("-" * 60)
        print(f"  Avg Exposure:          {metrics['avg_exposure_pct']:.1f}%")
        print(f"  Max Exposure:          {metrics['max_exposure_pct']:.1f}%")

        print("\n" + "="*60 + "\n")


def calculate_and_save_metrics(backtest_run_id: int, risk_free_rate: float = 0.02) -> Dict[str, Any]:
    """
    Calculate metrics for a backtest run and save to database.

    Returns the calculated metrics.
    """
    from backtest_db import save_performance_metrics

    pm = PerformanceMetrics(backtest_run_id)
    metrics = pm.calculate_all(risk_free_rate)

    if 'error' not in metrics:
        save_performance_metrics(backtest_run_id, metrics)

    return metrics


if __name__ == "__main__":
    # Test with a sample backtest run
    print("Testing PerformanceMetrics...")

    # List recent backtest runs
    from backtest_db import list_backtest_runs
    runs = list_backtest_runs(limit=1)

    if runs:
        run_id = runs[0]['id']
        print(f"\nCalculating metrics for backtest run {run_id}...")

        pm = PerformanceMetrics(run_id)
        pm.print_summary()
    else:
        print("\nNo backtest runs found. Create a backtest run first using backtest_db.py")
