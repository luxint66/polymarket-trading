#!/usr/bin/env python3
"""
Backtesting Engine - Replay historical market data and simulate strategies.

Core features:
- Simulate paper trades against historical data
- Apply configurable strategies with entry/exit rules
- Calculate realistic costs (slippage, commissions)
- Track equity curve over time
- Support multiple position sizing methods
"""

import sqlite3
from pathlib import Path
from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional, Callable
import json
import random

from backtest_db import (
    get_db_connection, init_db, create_backtest_run,
    record_trade, record_equity_point, update_backtest_run
)
from performance_metrics import PerformanceMetrics, calculate_and_save_metrics


DB_PATH = Path(__file__).parent / "db" / "backtest.db"


class BacktestEngine:
    """
    Core backtesting engine for simulating trading strategies.

    Usage:
        engine = BacktestEngine(
            strategy=my_strategy_fn,
            initial_bankroll=1000.0,
            start_date='2025-01-01',
            end_date='2025-01-31'
        )
        engine.run()
        results = engine.get_results()
    """

    def __init__(
        self,
        strategy: Callable,
        strategy_name: str,
        strategy_config: Dict[str, Any],
        start_date: str,
        end_date: str,
        initial_bankroll: float = 1000.0,
        commission_rate: float = 0.02,
        slippage_percent: float = 0.01,
        position_size_pct: float = 0.05,
        market_filters: Optional[List[str]] = None,
        name: Optional[str] = None,
        description: Optional[str] = None
    ):
        """
        Initialize backtesting engine.

        Args:
            strategy: Strategy function that takes market_data and returns trade signals
            strategy_name: Name of the strategy
            strategy_config: Strategy configuration parameters
            start_date: Backtest start date (ISO format: 'YYYY-MM-DD')
            end_date: Backtest end date (ISO format: 'YYYY-MM-DD')
            initial_bankroll: Starting bankroll
            commission_rate: Commission rate as percentage (e.g., 0.02 for 2%)
            slippage_percent: Slippage as percentage (e.g., 0.01 for 1%)
            position_size_pct: Position size as percentage of bankroll (e.g., 0.05 for 5%)
            market_filters: List of market categories/filters to apply
            name: Optional name for this backtest run
            description: Optional description
        """
        self.strategy = strategy
        self.strategy_name = strategy_name
        self.strategy_config = strategy_config
        self.start_date = start_date
        self.end_date = end_date
        self.initial_bankroll = initial_bankroll
        self.commission_rate = commission_rate
        self.slippage_percent = slippage_percent
        self.position_size_pct = position_size_pct
        self.market_filters = market_filters or []
        self.name = name or f"{strategy_name}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        self.description = description or f"Backtest of {strategy_name} strategy"

        # Runtime state
        self.backtest_run_id: Optional[int] = None
        self.current_bankroll: float = initial_bankroll
        self.trades: List[Dict[str, Any]] = []
        self.equity_curve: List[Dict[str, Any]] = []
        self.open_positions: List[Dict[str, Any]] = []
        self.trade_counter = 0

        # Initialize database
        init_db()

    def _load_historical_data(self) -> List[Dict[str, Any]]:
        """
        Load historical market data for the backtest period.

        In a real implementation, this would fetch data from Polymarket API
        or a historical data repository. For now, we generate synthetic data.
        """
        # For now, generate synthetic market data
        # In production, replace with actual historical data fetching
        synthetic_data = self._generate_synthetic_markets()
        return synthetic_data

    def _generate_synthetic_markets(self) -> List[Dict[str, Any]]:
        """
        Generate synthetic market data for testing.

        Returns a list of market snapshots across the time period.
        """
        markets = []

        # Create synthetic markets
        market_templates = [
            {
                'target_market_id': 'm1',
                'target_question': 'Will Bitcoin reach $100k in 2025?',
                'target_token_id': 't1',
                'cover_market_id': 'm2',
                'cover_question': 'Bitcoin will not reach $100k in 2025',
                'cover_token_id': 't2',
                'target_position': 'yes',
                'cover_position': 'no',
                'relationship': 'direct_inverse',
                'coverage': 0.95,
                'tier': 1
            },
            {
                'target_market_id': 'm3',
                'target_question': 'Will ETH flip BTC market cap in 2025?',
                'target_token_id': 't3',
                'cover_market_id': 'm4',
                'cover_question': 'ETH will not flip BTC in 2025',
                'cover_token_id': 't4',
                'target_position': 'yes',
                'cover_position': 'no',
                'relationship': 'inverse',
                'coverage': 0.92,
                'tier': 2
            },
            {
                'target_market_id': 'm5',
                'target_question': 'Will US regulate crypto in 2025?',
                'target_token_id': 't5',
                'cover_market_id': 'm6',
                'cover_question': 'US will not regulate crypto in 2025',
                'cover_token_id': 't6',
                'target_position': 'yes',
                'cover_position': 'no',
                'relationship': 'direct_inverse',
                'coverage': 0.88,
                'tier': 3
            }
        ]

        # Generate price history
        start_dt = datetime.fromisoformat(self.start_date)
        end_dt = datetime.fromisoformat(self.end_date)
        current_dt = start_dt

        # Generate daily snapshots
        while current_dt <= end_dt:
            for template in market_templates:
                # Generate prices with some randomness
                base_target_price = 0.50 + random.uniform(-0.20, 0.20)
                target_price = max(0.01, min(0.99, base_target_price))

                # Cover price is roughly inverse
                base_cover_price = 1.0 - target_price
                cover_price = max(0.01, min(0.99, base_cover_price + random.uniform(-0.05, 0.05)))

                markets.append({
                    **template,
                    'timestamp': current_dt.isoformat(),
                    'target_price': target_price,
                    'cover_price': cover_price,
                    'spread': abs(target_price + cover_price - 1.0),
                    'volume_24h': random.uniform(1000, 100000),
                    'liquidity_score': random.uniform(0.5, 1.0)
                })

            current_dt += timedelta(days=1)

        return markets

    def _calculate_costs(self, quoted_cost: float) -> Dict[str, float]:
        """Calculate simulated trading costs."""
        # Commission (flat percentage)
        commission = quoted_cost * self.commission_rate

        # Slippage (percentage of position)
        slippage = quoted_cost * self.slippage_percent

        # Gas (fixed small amount)
        gas = random.uniform(0.02, 0.05)  # $0.02-$0.05 per trade

        # Total real cost
        total_real = quoted_cost + commission + slippage + gas

        return {
            'commission': commission,
            'slippage': slippage,
            'gas': gas,
            'total_real': total_real
        }

    def _execute_entry(self, market_data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """
        Execute a trade entry.

        Returns trade data if executed, None otherwise.
        """
        self.trade_counter += 1

        # Calculate position size
        position_size = self.current_bankroll * self.position_size_pct

        # Calculate quoted cost (before fees)
        target_price = market_data['target_price']
        cover_price = market_data['cover_price']
        quoted_cost = position_size

        # Calculate costs
        costs = self._calculate_costs(quoted_cost)

        # Check if we have enough bankroll
        if costs['total_real'] > self.current_bankroll:
            return None  # Not enough capital

        # Execute trade
        trade_data = {
            'market_data': {
                'target_market_id': market_data['target_market_id'],
                'target_question': market_data['target_question'],
                'target_token_id': market_data['target_token_id'],
                'cover_market_id': market_data['cover_market_id'],
                'cover_question': market_data['cover_question'],
                'cover_token_id': market_data['cover_token_id'],
                'target_position': market_data['target_position'],
                'cover_position': market_data['cover_position']
            },
            'entry_data': {
                'entry_date': market_data['timestamp'],
                'target_entry_price': target_price,
                'cover_entry_price': cover_price,
                'position_size': position_size,
                'bankroll_at_entry': self.current_bankroll,
                'quoted_cost': quoted_cost,
                'coverage': market_data['coverage'],
                'tier': market_data['tier'],
                'gas_cost': costs['gas'],
                'slippage_cost': costs['slippage'],
                'commission_cost': costs['commission'],
                'total_real_cost': costs['total_real']
            }
        }

        # Update bankroll
        self.current_bankroll -= costs['total_real']

        # Add to open positions
        position = {
            **trade_data['market_data'],
            **trade_data['entry_data'],
            'trade_number': self.trade_counter
        }
        self.open_positions.append(position)

        return trade_data

    def _execute_exit(self, position: Dict[str, Any], current_data: Dict[str, Any],
                     exit_price_target: float, exit_price_cover: float, exit_reason: str) -> Dict[str, Any]:
        """
        Execute a trade exit.

        Returns exit data with P&L calculations.
        """
        entry_price_target = position['target_entry_price']
        entry_price_cover = position['cover_entry_price']
        position_size = position['position_size']

        # Calculate gross P&L
        # For a hedge: we're long one and short the other
        # Profit = (exit - entry) for each side

        # Target position P&L
        if position['target_position'] == 'yes':
            target_pnl = (exit_price_target - entry_price_target) * (position_size / entry_price_target)
        else:  # no
            target_pnl = (entry_price_target - exit_price_target) * (position_size / entry_price_target)

        # Cover position P&L
        if position['cover_position'] == 'yes':
            cover_pnl = (exit_price_cover - entry_price_cover) * (position_size / entry_price_cover)
        else:  # no
            cover_pnl = (entry_price_cover - exit_price_cover) * (position_size / entry_price_cover)

        # Total gross P&L
        pnl_gross = target_pnl + cover_pnl

        # Real P&L (after costs)
        total_real_cost = position['total_real_cost']
        pnl_real = pnl_gross - total_real_cost

        # Calculate ROI
        roi_gross = pnl_gross / total_real_cost if total_real_cost > 0 else 0.0
        roi_real = pnl_real / total_real_cost if total_real_cost > 0 else 0.0

        # Determine result
        if pnl_real > 0:
            result = 'profitable'
        elif pnl_real < 0:
            result = 'loss'
        else:
            result = 'breakeven'

        # Calculate holding period
        entry_date = datetime.fromisoformat(position['entry_date'])
        exit_date = datetime.fromisoformat(current_data['timestamp'])
        holding_period_hours = (exit_date - entry_date).total_seconds() / 3600

        # Update bankroll
        self.current_bankroll += position_size + pnl_real

        exit_data = {
            'exit_date': current_data['timestamp'],
            'exit_target_price': exit_price_target,
            'exit_cover_price': exit_price_cover,
            'holding_period_hours': holding_period_hours,
            'exit_reason': exit_reason,
            'result': result,
            'pnl_gross': pnl_gross,
            'pnl_real': pnl_real,
            'roi_gross': roi_gross,
            'roi_real': roi_real
        }

        return exit_data

    def _check_exit_conditions(self, position: Dict[str, Any], current_data: Dict[str, Any]) -> Optional[str]:
        """
        Check if exit conditions are met for a position.

        Returns exit reason if conditions met, None otherwise.
        """
        # Get strategy exit conditions
        exit_conditions = self.strategy_config.get('exit_conditions', {})

        target_entry = position['target_entry_price']
        cover_entry = position['cover_entry_price']
        target_current = current_data['target_price']
        cover_current = current_data['cover_price']

        # Profit target
        if 'profit_target_pct' in exit_conditions:
            target_pct = exit_conditions['profit_target_pct']
            current_return = ((target_current - target_entry) / target_entry) * 100
            if current_return >= target_pct:
                return f'profit_target_{target_pct}%'

        # Stop loss
        if 'stop_loss_pct' in exit_conditions:
            stop_pct = exit_conditions['stop_loss_pct']
            current_return = ((target_current - target_entry) / target_entry) * 100
            if current_return <= -stop_pct:
                return f'stop_loss_{stop_pct}%'

        # Time-based exit (max holding period)
        if 'max_holding_days' in exit_conditions:
            max_days = exit_conditions['max_holding_days']
            entry_date = datetime.fromisoformat(position['entry_date'])
            current_date = datetime.fromisoformat(current_data['timestamp'])
            holding_days = (current_date - entry_date).days
            if holding_days >= max_days:
                return f'time_exit_{max_days}d'

        # Resolution (market ended)
        # In real implementation, check if market resolved
        # For synthetic data, randomly resolve markets after some time
        entry_date = datetime.fromisoformat(position['entry_date'])
        current_date = datetime.fromisoformat(current_data['timestamp'])
        if random.random() < 0.05:  # 5% chance per day
            return 'market_resolved'

        return None

    def run(self) -> Dict[str, Any]:
        """
        Run the backtest simulation.

        Returns:
            Dictionary with backtest results and performance metrics
        """
        print(f"🚀 Starting backtest: {self.name}")
        print(f"   Strategy: {self.strategy_name}")
        print(f"   Period: {self.start_date} to {self.end_date}")
        print(f"   Initial Bankroll: ${self.initial_bankroll:.2f}")

        # Create backtest run in database
        self.backtest_run_id = create_backtest_run(
            name=self.name,
            description=self.description,
            strategy=self.strategy_name,
            strategy_config=self.strategy_config,
            start_date=self.start_date,
            end_date=self.end_date,
            market_filters=self.market_filters,
            initial_bankroll=self.initial_bankroll,
            commission_rate=self.commission_rate,
            slippage_percent=self.slippage_percent,
            position_size_pct=self.position_size_pct
        )

        # Load historical data
        print("\n📊 Loading historical market data...")
        market_data = self._load_historical_data()
        print(f"   Loaded {len(market_data)} market snapshots")

        # Sort by timestamp
        market_data.sort(key=lambda x: x['timestamp'])

        # Group by timestamp
        from collections import defaultdict
        data_by_timestamp = defaultdict(list)
        for data in market_data:
            data_by_timestamp[data['timestamp']].append(data)

        # Simulate trading over time
        print("\n🔄 Simulating trades...")
        total_timestamps = len(data_by_timestamp)
        processed = 0

        for timestamp, snapshot_markets in data_by_timestamp.items():
            processed += 1
            if processed % 50 == 0 or processed == total_timestamps:
                print(f"   Processing: {processed}/{total_timestamps} timestamps ({processed/total_timestamps*100:.1f}%)")

            # Step 1: Check exit conditions for open positions
            positions_to_close = []
            for position in self.open_positions:
                # Find current prices for this market
                current_data = next(
                    (m for m in snapshot_markets
                     if m['target_market_id'] == position['target_market_id']),
                    None
                )

                if current_data:
                    exit_reason = self._check_exit_conditions(position, current_data)
                    if exit_reason:
                        positions_to_close.append((position, current_data, exit_reason))

            # Execute exits
            for position, current_data, exit_reason in positions_to_close:
                exit_data = self._execute_exit(
                    position,
                    current_data,
                    current_data['target_price'],
                    current_data['cover_price'],
                    exit_reason
                )

                # Prepare market_data for record_trade
                market_data = {
                    'target_market_id': position['target_market_id'],
                    'target_question': position['target_question'],
                    'target_token_id': position['target_token_id'],
                    'cover_market_id': position['cover_market_id'],
                    'cover_question': position['cover_question'],
                    'cover_token_id': position['cover_token_id'],
                    'target_position': position['target_position'],
                    'cover_position': position['cover_position']
                }

                # Prepare entry_data for record_trade
                entry_data = {
                    'entry_date': position['entry_date'],
                    'target_entry_price': position['target_entry_price'],
                    'cover_entry_price': position['cover_entry_price'],
                    'position_size': position['position_size'],
                    'bankroll_at_entry': position['bankroll_at_entry'],
                    'quoted_cost': position['quoted_cost'],
                    'coverage': position['coverage'],
                    'tier': position['tier'],
                    'gas_cost': position['gas_cost'],
                    'slippage_cost': position['slippage_cost'],
                    'commission_cost': position['commission_cost'],
                    'total_real_cost': position['total_real_cost']
                }

                # Record trade to database
                record_trade(
                    self.backtest_run_id,
                    position['trade_number'],
                    market_data,
                    entry_data,
                    exit_data
                )

                # Remove from open positions
                self.open_positions = [
                    p for p in self.open_positions
                    if p['trade_number'] != position['trade_number']
                ]

                self.trades.append({
                    'market_data': position,
                    'entry_data': position,
                    'exit_data': exit_data
                })

            # Step 2: Check entry conditions (strategy signals)
            # Group by market to avoid duplicate entries
            seen_markets = set()
            for market in snapshot_markets:
                if market['target_market_id'] in seen_markets:
                    continue
                seen_markets.add(market['target_market_id'])

                # Check if we already have a position in this market
                has_position = any(
                    p['target_market_id'] == market['target_market_id']
                    for p in self.open_positions
                )
                if has_position:
                    continue

                # Ask strategy for signal
                try:
                    signal = self.strategy(market, self.strategy_config)

                    if signal and signal.get('action') == 'enter':
                        # Execute entry
                        trade_data = self._execute_entry(market)

                        if trade_data:
                            # Record trade to database
                            trade_id = record_trade(
                                self.backtest_run_id,
                                trade_data['entry_data'].get('trade_number', self.trade_counter),
                                trade_data['market_data'],
                                trade_data['entry_data']
                            )
                            print(f"      ✨ Entered position: {market['target_question'][:50]}...")
                except Exception as e:
                    print(f"      ⚠️  Strategy error for {market['target_market_id']}: {e}")

            # Step 3: Record equity point
            total_exposure = sum(p['position_size'] for p in self.open_positions)
            unrealized_pnl = 0.0  # Simplified - would calculate real-time unrealized P&L

            record_equity_point(
                self.backtest_run_id,
                timestamp,
                equity=self.current_bankroll + total_exposure + unrealized_pnl,
                bankroll=self.current_bankroll,
                open_positions=len(self.open_positions),
                unrealized_pnl=unrealized_pnl
            )

        # Close any remaining positions at end of period
        print(f"\n🏁 Closing {len(self.open_positions)} remaining positions...")
        for position in self.open_positions:
            # Use last known prices
            last_snapshot = data_by_timestamp[list(data_by_timestamp.keys())[-1]]
            current_data = next(
                (m for m in last_snapshot
                 if m['target_market_id'] == position['target_market_id']),
                last_snapshot[0] if last_snapshot else None
            )

            if current_data:
                exit_data = self._execute_exit(
                    position,
                    current_data,
                    current_data['target_price'],
                    current_data['cover_price'],
                    'backtest_end'
                )

                # Prepare market_data for record_trade
                market_data = {
                    'target_market_id': position['target_market_id'],
                    'target_question': position['target_question'],
                    'target_token_id': position['target_token_id'],
                    'cover_market_id': position['cover_market_id'],
                    'cover_question': position['cover_question'],
                    'cover_token_id': position['cover_token_id'],
                    'target_position': position['target_position'],
                    'cover_position': position['cover_position']
                }

                # Prepare entry_data for record_trade
                entry_data = {
                    'entry_date': position['entry_date'],
                    'target_entry_price': position['target_entry_price'],
                    'cover_entry_price': position['cover_entry_price'],
                    'position_size': position['position_size'],
                    'bankroll_at_entry': position['bankroll_at_entry'],
                    'quoted_cost': position['quoted_cost'],
                    'coverage': position['coverage'],
                    'tier': position['tier'],
                    'gas_cost': position['gas_cost'],
                    'slippage_cost': position['slippage_cost'],
                    'commission_cost': position['commission_cost'],
                    'total_real_cost': position['total_real_cost']
                }

                record_trade(
                    self.backtest_run_id,
                    position['trade_number'],
                    market_data,
                    entry_data,
                    exit_data
                )

                self.trades.append({
                    'market_data': position,
                    'entry_data': position,
                    'exit_data': exit_data
                })

        # Update backtest run with completion
        update_backtest_run(self.backtest_run_id, self.current_bankroll, 'completed')

        # Calculate performance metrics
        print("\n📈 Calculating performance metrics...")
        metrics = calculate_and_save_metrics(self.backtest_run_id)

        # Prepare results
        results = {
            'backtest_run_id': self.backtest_run_id,
            'name': self.name,
            'strategy': self.strategy_name,
            'initial_bankroll': self.initial_bankroll,
            'final_bankroll': self.current_bankroll,
            'total_return': (self.current_bankroll - self.initial_bankroll) / self.initial_bankroll,
            'total_trades': len(self.trades),
            'metrics': metrics
        }

        print(f"\n✅ Backtest complete!")
        print(f"   Initial Bankroll: ${self.initial_bankroll:.2f}")
        print(f"   Final Bankroll:   ${self.current_bankroll:.2f}")
        print(f"   Total Return:     {results['total_return']:.2%}")
        print(f"   Total Trades:     {len(self.trades)}")

        return results

    def get_results(self) -> Dict[str, Any]:
        """Get backtest results."""
        return {
            'backtest_run_id': self.backtest_run_id,
            'name': self.name,
            'trades': self.trades,
            'equity_curve': self.equity_curve,
            'current_bankroll': self.current_bankroll
        }

    def print_equity_curve(self):
        """Print the equity curve."""
        print("\n" + "="*60)
        print("EQUITY CURVE")
        print("="*60)

        if not self.equity_curve:
            # Load from database
            conn = get_db_connection()
            cursor = conn.cursor()

            cursor.execute("""
                SELECT * FROM equity_curve
                WHERE backtest_run_id = ?
                ORDER BY timestamp
            """, (self.backtest_run_id,))

            self.equity_curve = [dict(row) for row in cursor.fetchall()]
            conn.close()

        for point in self.equity_curve:
            print(f"  {point['timestamp']}: ${point['equity']:.2f}")

        print("="*60)


if __name__ == "__main__":
    print("Backtesting Engine - Run from run_backtest.py")
