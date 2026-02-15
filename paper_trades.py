#!/usr/bin/env python3
"""
Paper Trading Engine - Simulates hedge trading execution with realistic costs.

Features:
- Uses cost_calculator for realistic gas, slippage, and fee estimates
- Uses position_sizer for position sizing
- Simulates CLOB order execution with order book data
- Tracks paper positions with database persistence
- Calculates real-time P&L with realistic costs
"""

import sqlite3
from pathlib import Path
from datetime import datetime
from typing import Optional, List, Dict, Any
from dataclasses import dataclass, asdict
import sys

# Add polyclaw to path for CLOB and Gamma clients
sys.path.insert(0, str(Path(__file__).parent.parent / "skills" / "polyclaw"))

from cost_calculator import CostCalculator, TradingCosts
from position_sizer import PositionSizer, PositionSizing


# Database path
DB_PATH = Path(__file__).parent / "db" / "paper_trading.db"


def get_db_connection() -> sqlite3.Connection:
    """Get a connection to the paper trading database."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """Initialize the paper trading database schema."""
    conn = get_db_connection()
    cursor = conn.cursor()

    # Paper positions table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS paper_positions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,

            -- Market identifiers
            target_market_id TEXT NOT NULL,
            target_question TEXT,
            target_token_id TEXT NOT NULL,
            cover_market_id TEXT NOT NULL,
            cover_question TEXT,
            cover_token_id TEXT NOT NULL,

            -- Position details
            target_position TEXT NOT NULL,
            cover_position TEXT NOT NULL,

            -- Entry details
            target_entry_price REAL NOT NULL,
            cover_entry_price REAL NOT NULL,
            quoted_cost REAL NOT NULL,

            -- Hedge quality
            coverage REAL NOT NULL,
            tier INTEGER NOT NULL,
            relationship TEXT NOT NULL,
            relationship_explanation TEXT,

            -- Position sizing
            bankroll REAL NOT NULL,
            position_pct REAL NOT NULL,
            position_size REAL NOT NULL,
            confidence_level TEXT NOT NULL,

            -- COST BREAKDOWN (from cost_calculator)
            gas_split_estimate REAL NOT NULL,
            gas_sell_estimate REAL NOT NULL,
            slippage_estimate REAL NOT NULL,
            slippage_pct REAL NOT NULL,
            trading_fees_estimate REAL NOT NULL,
            proxy_cost_estimate REAL NOT NULL,
            total_real_cost REAL NOT NULL,

            -- Status
            status TEXT DEFAULT 'open',  -- open, closed
            strategy TEXT NOT NULL,      -- 'to_resolution' or 'early_exit'

            -- Exit details
            exit_target_price REAL,
            exit_cover_price REAL,
            exit_date TEXT,
            exit_reason TEXT,

            -- Outcomes
            result TEXT,  -- profitable, loss, breakeven
            pnl_gross REAL,
            pnl_real REAL,
            roi_gross REAL,
            roi_real REAL,

            -- Timestamps
            opened_at TEXT DEFAULT CURRENT_TIMESTAMP,
            closed_at TEXT
        )
    """)

    # Execution log table (tracks simulated executions)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS execution_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            position_id INTEGER NOT NULL,
            operation TEXT NOT NULL,  -- 'open', 'sell_target', 'sell_cover', 'close'
            timestamp TEXT DEFAULT CURRENT_TIMESTAMP,

            -- Execution details
            order_book_fetched INTEGER DEFAULT 0,
            execution_price REAL NOT NULL,
            mid_price REAL,
            spread REAL,

            -- Cost details
            gas_cost REAL,
            slippage_cost REAL,
            slippage_pct REAL,
            fee_cost REAL,
            total_cost REAL,

            -- Status
            status TEXT NOT NULL,  -- 'simulated', 'failed'
            error_message TEXT,

            FOREIGN KEY (position_id) REFERENCES paper_positions(id)
        )
    """)

    # Portfolio snapshot table (tracks portfolio value over time)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS portfolio_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT DEFAULT CURRENT_TIMESTAMP,
            bankroll REAL NOT NULL,
            open_positions INTEGER NOT NULL,
            total_value REAL NOT NULL,
            unrealized_pnl REAL,
            realized_pnl REAL
        )
    """)

    # Create indexes
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_positions_status ON paper_positions(status)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_positions_opened ON paper_positions(opened_at)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_executions_position ON execution_log(position_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_snapshots_timestamp ON portfolio_snapshots(timestamp)")

    conn.commit()
    conn.close()

    print(f"✅ Paper trading database initialized at {DB_PATH}")


@dataclass
class PaperPosition:
    """Paper position dataclass."""
    id: int
    target_market_id: str
    target_question: Optional[str]
    target_token_id: str
    cover_market_id: str
    cover_question: Optional[str]
    cover_token_id: str
    target_position: str
    cover_position: str
    target_entry_price: float
    cover_entry_price: float
    quoted_cost: float
    coverage: float
    tier: int
    relationship: str
    relationship_explanation: Optional[str]
    bankroll: float
    position_pct: float
    position_size: float
    confidence_level: str
    gas_split_estimate: float
    gas_sell_estimate: float
    slippage_estimate: float
    slippage_pct: float
    trading_fees_estimate: float
    proxy_cost_estimate: float
    total_real_cost: float
    status: str = 'open'
    strategy: str = 'to_resolution'
    exit_target_price: Optional[float] = None
    exit_cover_price: Optional[float] = None
    exit_date: Optional[str] = None
    exit_reason: Optional[str] = None
    result: Optional[str] = None
    pnl_gross: Optional[float] = None
    pnl_real: Optional[float] = None
    roi_gross: Optional[float] = None
    roi_real: Optional[float] = None
    opened_at: Optional[str] = None
    closed_at: Optional[str] = None


class PaperTradingEngine:
    """Engine for simulating paper trades with realistic costs."""

    def __init__(self, bankroll: float = 1000.0):
        """
        Initialize paper trading engine.

        Args:
            bankroll: Starting bankroll for paper trading
        """
        self.bankroll = bankroll
        self.conn = get_db_connection()
        self.cost_calculator = CostCalculator(gas_price_multiplier=1.0, use_proxy=False)
        self.position_sizer = PositionSizer(bankroll=bankroll)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.conn.close()

    def fetch_order_book(self, token_id: str) -> Optional[dict]:
        """
        Fetch order book for a token from Polymarket CLOB.

        Args:
            token_id: Token ID to fetch order book for

        Returns:
            Order book dict or None if fetch fails
        """
        try:
            # Import CLOB client
            from lib.clob_client import ClobClientWrapper

            # Create client (using env vars for keys)
            import os
            private_key = os.getenv("PRIVATE_KEY")
            address = os.getenv("ADDRESS")

            if not private_key or not address:
                print("  ⚠️  Missing PRIVATE_KEY or ADDRESS env vars, using mock order book")
                return self._mock_order_book()

            client = ClobClientWrapper(private_key, address)
            order_book = client.client.get_order_book(token_id)

            return order_book

        except Exception as e:
            print(f"  ⚠️  Could not fetch order book: {e}")
            return self._mock_order_book()

    def _mock_order_book(self) -> dict:
        """Create a mock order book for testing when CLOB is unavailable."""
        return {
            'asks': [
                {'price': 0.52, 'size': 100.0},
                {'price': 0.53, 'size': 200.0},
                {'price': 0.54, 'size': 150.0},
            ],
            'bids': [
                {'price': 0.48, 'size': 100.0},
                {'price': 0.47, 'size': 200.0},
                {'price': 0.46, 'size': 150.0},
            ]
        }

    def simulate_execution_price(
        self,
        order_book: dict,
        side: str,
        amount: float
    ) -> tuple[float, float, float]:
        """
        Simulate realistic execution price based on order book.

        Walks through the order book to calculate average fill price.

        Args:
            order_book: Order book data
            side: 'buy' or 'sell'
            amount: Amount to trade

        Returns:
            Tuple of (execution_price, mid_price, spread)
        """
        orders = order_book.get('asks' if side == 'buy' else 'bids', [])

        if not orders:
            # Default to mid price if no order book
            return 0.50, 0.50, 0.02

        remaining = amount
        total_value = 0.0
        total_filled = 0.0

        # Walk through orders
        for order in orders:
            size = float(order.get('size', 0))
            price = float(order.get('price', 0))

            if remaining <= 0:
                break

            fill_amount = min(remaining, size)
            total_value += fill_amount * price
            total_filled += fill_amount
            remaining -= fill_amount

        # Calculate average execution price
        exec_price = total_value / total_filled if total_filled > 0 else float(orders[0]['price'])

        # Calculate mid price and spread
        best_ask = float(order_book.get('asks', [{}])[0].get('price', 0))
        best_bid = float(order_book.get('bids', [{}])[0].get('price', 0))
        mid_price = (best_ask + best_bid) / 2
        spread = best_ask - best_bid

        return exec_price, mid_price, spread

    def open_position(
        self,
        target_market_id: str,
        target_token_id: str,
        target_question: str,
        target_price: float,
        cover_market_id: str,
        cover_token_id: str,
        cover_question: str,
        cover_price: float,
        coverage: float,
        tier: int,
        relationship: str,
        confidence: str = 'medium',
        strategy: str = 'to_resolution'
    ) -> int:
        """
        Open a new paper trading hedge position.

        Args:
            target_market_id: Target market ID
            target_token_id: Target token ID (YES token)
            target_question: Target market question
            target_price: Target entry price
            cover_market_id: Cover market ID
            cover_token_id: Cover token ID (NO token)
            cover_question: Cover market question
            cover_price: Cover entry price
            coverage: Hedge coverage ratio
            tier: Hedge tier
            relationship: Relationship type
            confidence: Confidence level for position sizing
            strategy: Holding strategy ('to_resolution' or 'early_exit')

        Returns:
            Position ID
        """
        print(f"📊 Opening paper position...")
        print(f"  Target: {target_question[:50]}...")
        print(f"  Cover: {cover_question[:50]}...")
        print(f"  Coverage: {coverage*100:.1f}%, Tier: {tier}")

        # 1. Calculate position size
        print(f"  💰 Calculating position size (confidence: {confidence})...")
        sizing = self.position_sizer.calculate_position_size(
            confidence=confidence,
            coverage=coverage
        )
        print(f"     Position: ${sizing.position_size:.2f} ({sizing.position_pct*100:.1f}% of bankroll)")

        # 2. Calculate costs
        print(f"  💸 Estimating trading costs...")
        target_order_book = self.fetch_order_book(target_token_id)
        costs = self.cost_calculator.calculate_total_cost(
            trade_value=sizing.position_size / 2,  # Half for target
            order_book=target_order_book,
            side='buy',
            num_splits=1,
            num_sells=2
        )
        print(f"     Gas split: ${costs.gas_split:.4f}")
        print(f"     Gas sell: ${costs.gas_sell:.4f}")
        print(f"     Slippage: ${costs.slippage:.4f} ({costs.slippage_pct*100:.2f}%)")
        print(f"     Trading fees: ${costs.trading_fees:.4f}")
        print(f"     Total real cost: ${costs.total_real_cost:.4f}")

        # 3. Simulate execution price
        print(f"  🔨 Simulating order execution...")
        exec_price, mid_price, spread = self.simulate_execution_price(
            target_order_book, 'buy', sizing.position_size / 2
        )
        print(f"     Mid price: {mid_price:.4f}, Spread: {spread:.4f}")
        print(f"     Execution price: {exec_price:.4f}")

        # 4. Calculate quoted cost (simplified)
        quoted_cost = sizing.position_size

        # 5. Insert position into database
        cursor = self.conn.cursor()
        cursor.execute("""
            INSERT INTO paper_positions (
                target_market_id, target_question, target_token_id,
                cover_market_id, cover_question, cover_token_id,
                target_position, cover_position,
                target_entry_price, cover_entry_price, quoted_cost,
                coverage, tier, relationship,
                bankroll, position_pct, position_size, confidence_level,
                gas_split_estimate, gas_sell_estimate, slippage_estimate,
                slippage_pct, trading_fees_estimate, proxy_cost_estimate,
                total_real_cost, strategy
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            target_market_id, target_question, target_token_id,
            cover_market_id, cover_question, cover_token_id,
            'yes', 'no',
            target_price, cover_price, quoted_cost,
            coverage, tier, relationship,
            sizing.bankroll, sizing.position_pct, sizing.position_size, confidence,
            costs.gas_split, costs.gas_sell, costs.slippage,
            costs.slippage_pct, costs.trading_fees, costs.proxy_cost,
            costs.total_real_cost, strategy
        ))
        self.conn.commit()

        position_id = cursor.lastrowid

        # 6. Log execution
        cursor.execute("""
            INSERT INTO execution_log (
                position_id, operation, order_book_fetched, execution_price,
                mid_price, spread, gas_cost, slippage_cost, slippage_pct,
                fee_cost, total_cost, status
            ) VALUES (?, 'open', 1, ?, ?, ?, ?, ?, ?, ?, ?, 'simulated')
        """, (
            position_id, exec_price, mid_price, spread,
            costs.gas_split, costs.slippage, costs.slippage_pct,
            costs.trading_fees, costs.total_real_cost
        ))
        self.conn.commit()

        print(f"  ✅ Position #{position_id} opened!")
        print()

        return position_id

    def close_position(
        self,
        position_id: int,
        exit_target_price: float,
        exit_cover_price: float,
        exit_reason: str = 'manual'
    ) -> Optional[PaperPosition]:
        """
        Close a paper trading position.

        Args:
            position_id: Position ID to close
            exit_target_price: Exit price for target position
            exit_cover_price: Exit price for cover position
            exit_reason: Reason for closing

        Returns:
            Closed PaperPosition or None if not found
        """
        print(f"📊 Closing paper position #{position_id}...")

        # Get position
        cursor = self.conn.cursor()
        cursor.execute("SELECT * FROM paper_positions WHERE id = ? AND status = 'open'", (position_id,))
        row = cursor.fetchone()

        if not row:
            print(f"  ❌ Position not found or already closed")
            return None

        position = PaperPosition(**dict(row))

        print(f"  Target entry: {position.target_entry_price:.4f}, exit: {exit_target_price:.4f}")
        print(f"  Cover entry: {position.cover_entry_price:.4f}, exit: {exit_cover_price:.4f}")

        # Calculate P&L
        # Gross P&L = (exit - entry) * position_size
        target_pnl = (exit_target_price - position.target_entry_price) * (position.position_size / 2)
        cover_pnl = (exit_cover_price - position.cover_entry_price) * (position.position_size / 2)
        pnl_gross = target_pnl + cover_pnl

        # Real P&L = Gross - costs
        pnl_real = pnl_gross - position.total_real_cost

        # Calculate ROI
        roi_gross = (pnl_gross / position.position_size) * 100
        roi_real = (pnl_real / position.position_size) * 100

        # Determine result
        if pnl_real > 0:
            result = 'profitable'
        elif pnl_real < 0:
            result = 'loss'
        else:
            result = 'breakeven'

        print(f"  💰 Gross P&L: ${pnl_gross:.2f} ({roi_gross:+.2f}%)")
        print(f"  💸 Real P&L: ${pnl_real:.2f} ({roi_real:+.2f}%) (after costs)")
        print(f"  📊 Result: {result.upper()}")

        # Update position
        now = datetime.utcnow().isoformat()
        cursor.execute("""
            UPDATE paper_positions
            SET status = 'closed',
                exit_target_price = ?,
                exit_cover_price = ?,
                exit_date = ?,
                exit_reason = ?,
                result = ?,
                pnl_gross = ?,
                pnl_real = ?,
                roi_gross = ?,
                roi_real = ?,
                closed_at = ?
            WHERE id = ?
        """, (
            exit_target_price, exit_cover_price, now, exit_reason, result,
            pnl_gross, pnl_real, roi_gross, roi_real, now, position_id
        ))
        self.conn.commit()

        # Log execution
        cursor.execute("""
            INSERT INTO execution_log (
                position_id, operation, execution_price, gas_cost,
                slippage_cost, fee_cost, total_cost, status
            ) VALUES (?, 'close', ?, ?, ?, ?, ?, 'simulated')
        """, (
            position_id, exit_target_price,
            position.gas_sell_estimate, position.slippage_estimate,
            position.trading_fees_estimate, position.total_real_cost
        ))
        self.conn.commit()

        print(f"  ✅ Position #{position_id} closed!")
        print()

        # Return updated position
        cursor.execute("SELECT * FROM paper_positions WHERE id = ?", (position_id,))
        row = cursor.fetchone()
        return PaperPosition(**dict(row))

    def get_open_positions(self) -> List[PaperPosition]:
        """Get all open paper positions."""
        cursor = self.conn.cursor()
        cursor.execute("SELECT * FROM paper_positions WHERE status = 'open' ORDER BY opened_at DESC")
        return [PaperPosition(**dict(row)) for row in cursor.fetchall()]

    def get_closed_positions(self) -> List[PaperPosition]:
        """Get all closed paper positions."""
        cursor = self.conn.cursor()
        cursor.execute("SELECT * FROM paper_positions WHERE status = 'closed' ORDER BY closed_at DESC")
        return [PaperPosition(**dict(row)) for row in cursor.fetchall()]

    def get_portfolio_summary(self) -> Dict[str, Any]:
        """Get portfolio summary statistics."""
        cursor = self.conn.cursor()

        # Count positions
        cursor.execute("SELECT COUNT(*) FROM paper_positions WHERE status = 'open'")
        open_count = cursor.fetchone()[0]

        cursor.execute("SELECT COUNT(*) FROM paper_positions WHERE status = 'closed'")
        closed_count = cursor.fetchone()[0]

        # P&L totals
        cursor.execute("SELECT SUM(pnl_gross) FROM paper_positions WHERE status = 'closed'")
        gross_pnl = cursor.fetchone()[0] or 0.0

        cursor.execute("SELECT SUM(pnl_real) FROM paper_positions WHERE status = 'closed'")
        real_pnl = cursor.fetchone()[0] or 0.0

        # Win rate
        cursor.execute("SELECT COUNT(*) FROM paper_positions WHERE status = 'closed' AND result = 'profitable'")
        wins = cursor.fetchone()[0]
        win_rate = wins / closed_count if closed_count > 0 else 0.0

        # Average ROI
        cursor.execute("SELECT AVG(roi_real) FROM paper_positions WHERE status = 'closed'")
        avg_roi = cursor.fetchone()[0] or 0.0

        # Total costs
        cursor.execute("SELECT SUM(total_real_cost) FROM paper_positions WHERE status = 'closed'")
        total_costs = cursor.fetchone()[0] or 0.0

        return {
            'bankroll': self.bankroll,
            'open_positions': open_count,
            'closed_positions': closed_count,
            'gross_pnl': gross_pnl,
            'real_pnl': real_pnl,
            'win_rate': win_rate,
            'avg_roi': avg_roi,
            'total_costs': total_costs,
            'costs_as_pct_of_pnl': (total_costs / abs(gross_pnl) * 100) if gross_pnl != 0 else 0.0
        }

    def format_portfolio(self) -> str:
        """Format portfolio as a readable string."""
        summary = self.get_portfolio_summary()

        output = []
        output.append("📊 **Paper Trading Portfolio**\n")
        output.append(f"**Bankroll:** ${summary['bankroll']:.2f}")
        output.append(f"**Open Positions:** {summary['open_positions']}")
        output.append(f"**Closed Trades:** {summary['closed_positions']}\n")
        output.append("**Performance:**")
        output.append(f"  Gross P&L: ${summary['gross_pnl']:.2f}")
        output.append(f"  Real P&L: ${summary['real_pnl']:.2f}")
        output.append(f"  Win Rate: {summary['win_rate']*100:.1f}%")
        output.append(f"  Avg ROI: {summary['avg_roi']:+.2f}%")
        output.append(f"  Total Costs: ${summary['total_costs']:.2f}")
        output.append(f"  Costs vs P&L: {summary['costs_as_pct_of_pnl']:.1f}%")

        return "\n".join(output)


if __name__ == "__main__":
    # Initialize database
    init_db()

    # Example usage
    print("Paper Trading Engine Demo\n")

    with PaperTradingEngine(bankroll=1000.0) as engine:
        # Open a test position
        position_id = engine.open_position(
            target_market_id="0x123",
            target_token_id="0xabc",
            target_question="Will Bitcoin reach $100k in 2025?",
            target_price=0.52,
            cover_market_id="0x456",
            cover_token_id="0xdef",
            cover_question="Bitcoin will not reach $100k in 2025",
            cover_price=0.48,
            coverage=0.95,
            tier=1,
            relationship="direct_inverse",
            confidence="medium",
            strategy="to_resolution"
        )

        # Get portfolio
        print(engine.format_portfolio())
