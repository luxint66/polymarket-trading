#!/usr/bin/env python3
"""
Cost Calculator - Realistic cost estimation for trading operations.

Calculates gas costs, slippage, fees, and total real costs for:
- Splitting tokens (YES → YES + NO)
- Selling tokens
- Market making/liquidity provision
"""

import math
from typing import Optional, Tuple
from dataclasses import dataclass


@dataclass
class TradingCosts:
    """Container for all trading cost components."""
    gas_split: float           # Gas cost to split tokens
    gas_sell: float             # Gas cost to sell tokens
    slippage: float             # Slippage cost (price impact)
    slippage_pct: float         # Slippage as percentage
    trading_fees: float         # Trading/maker fees
    proxy_cost: float           # Proxy service cost (if applicable)
    total_real_cost: float      # Total cost including all components


class CostCalculator:
    """Calculator for realistic trading costs."""

    # Base gas costs (in USD) on Polygon
    # These are approximate and should be adjusted based on current gas prices
    BASE_GAS_SPLIT = 0.05       # ~0.05 USD to split tokens on Polygon
    BASE_GAS_SELL = 0.03        # ~0.03 USD to sell tokens on Polygon

    # Trading fees
    POLYMAKER_FEE_PCT = 0.0035  # 0.35% maker fee (standard on CLOB)

    # Proxy service costs (if using rotating proxies for execution)
    PROXY_COST_PER_TRADE = 0.10  # ~$0.10 per trade for proxy service

    def __init__(self, gas_price_multiplier: float = 1.0, use_proxy: bool = False):
        """
        Initialize cost calculator.

        Args:
            gas_price_multiplier: Multiplier for base gas costs (e.g., 2.0 for high gas)
            use_proxy: Whether proxy service is used for execution
        """
        self.gas_price_multiplier = gas_price_multiplier
        self.use_proxy = use_proxy

    def calculate_gas_split(self, num_splits: int = 1) -> float:
        """
        Calculate gas cost for splitting tokens.

        Splitting is required when you hold YES tokens and need to create
        a hedge by splitting into YES+NO.

        Args:
            num_splits: Number of split operations

        Returns:
            Gas cost in USD
        """
        gas_cost = self.BASE_GAS_SPLIT * num_splits * self.gas_price_multiplier
        return gas_cost

    def calculate_gas_sell(self, num_sells: int = 2) -> float:
        """
        Calculate gas cost for selling tokens.

        Typically you sell both sides of a hedge (YES and NO).

        Args:
            num_sells: Number of sell operations

        Returns:
            Gas cost in USD
        """
        gas_cost = self.BASE_GAS_SELL * num_sells * self.gas_price_multiplier
        return gas_cost

    def calculate_slippage(
        self,
        order_book: dict,
        side: str,
        amount: float,
        max_slippage_pct: float = 0.05
    ) -> Tuple[float, float]:
        """
        Calculate realistic slippage based on order book depth.

        Simulates walking through the order book to find average execution price.

        Args:
            order_book: Order book data from CLOB (bids/asks)
            side: 'buy' or 'sell'
            amount: Amount to trade
            max_slippage_pct: Maximum acceptable slippage (5% default)

        Returns:
            Tuple of (slippage_cost, slippage_pct)
        """
        if not order_book:
            # Default to max slippage if no order book data
            return amount * max_slippage_pct, max_slippage_pct

        orders = order_book.get('asks' if side == 'buy' else 'bids', [])

        if not orders:
            return amount * max_slippage_pct, max_slippage_pct

        remaining_amount = amount
        total_value = 0.0
        weighted_avg_price = 0.0

        # Walk through order book to fill order
        for order in orders:
            size = float(order.get('size', 0))
            price = float(order.get('price', 0))

            if remaining_amount <= 0:
                break

            # Fill at this price level
            fill_amount = min(remaining_amount, size)
            total_value += fill_amount * price
            remaining_amount -= fill_amount

        # Calculate weighted average price
        if total_value > 0:
            weighted_avg_price = total_value / (amount - remaining_amount)

        # Get mid price for comparison
        best_ask = float(orders[0].get('price', 0))
        best_bid = float(order_book.get('bids', [{}])[0].get('price', 0)) if order_book.get('bids') else 0
        mid_price = (best_ask + best_bid) / 2 if best_bid > 0 else best_ask

        # Calculate slippage as difference from mid price
        if mid_price > 0:
            slippage_pct = abs(weighted_avg_price - mid_price) / mid_price
            slippage_pct = min(slippage_pct, max_slippage_pct)
        else:
            slippage_pct = max_slippage_pct

        # Slippage cost is impact on position value
        slippage_cost = amount * weighted_avg_price * slippage_pct

        return slippage_cost, slippage_pct

    def calculate_trading_fees(self, trade_value: float) -> float:
        """
        Calculate trading fees based on trade value.

        Uses standard maker fee rate from Polymarket CLOB.

        Args:
            trade_value: Total value of trade in USD

        Returns:
            Trading fee in USD
        """
        return trade_value * self.POLYMAKER_FEE_PCT

    def calculate_proxy_cost(self, num_operations: int = 1) -> float:
        """
        Calculate proxy service cost if using rotating proxies.

        Args:
            num_operations: Number of operations requiring proxy

        Returns:
            Proxy cost in USD
        """
        if not self.use_proxy:
            return 0.0
        return self.PROXY_COST_PER_TRADE * num_operations

    def calculate_total_cost(
        self,
        trade_value: float,
        order_book: Optional[dict] = None,
        side: str = 'buy',
        num_splits: int = 1,
        num_sells: int = 2
    ) -> TradingCosts:
        """
        Calculate all trading costs for a hedge position.

        Args:
            trade_value: Total value of position in USD
            order_book: Order book data for slippage calculation
            side: 'buy' or 'sell' for slippage calculation
            num_splits: Number of split operations
            num_sells: Number of sell operations

        Returns:
            TradingCosts object with all cost components
        """
        # Calculate individual cost components
        gas_split = self.calculate_gas_split(num_splits)
        gas_sell = self.calculate_gas_sell(num_sells)
        slippage, slippage_pct = self.calculate_slippage(
            order_book, side, trade_value / 1.0  # Simplified amount calculation
        )
        trading_fees = self.calculate_trading_fees(trade_value)
        proxy_cost = self.calculate_proxy_cost(num_splits + num_sells)

        # Sum all costs
        total_real_cost = gas_split + gas_sell + slippage + trading_fees + proxy_cost

        return TradingCosts(
            gas_split=gas_split,
            gas_sell=gas_sell,
            slippage=slippage,
            slippage_pct=slippage_pct,
            trading_fees=trading_fees,
            proxy_cost=proxy_cost,
            total_real_cost=total_real_cost
        )


# Convenience function for quick calculations
def estimate_hedge_costs(
    position_value: float,
    order_book: Optional[dict] = None,
    gas_multiplier: float = 1.0,
    use_proxy: bool = False
) -> TradingCosts:
    """
    Quick estimate of costs for a hedge position.

    Args:
        position_value: Total position value in USD
        order_book: Order book for slippage calculation
        gas_multiplier: Gas price multiplier
        use_proxy: Whether using proxy service

    Returns:
        TradingCosts object
    """
    calculator = CostCalculator(gas_price_multiplier=gas_multiplier, use_proxy=use_proxy)
    return calculator.calculate_total_cost(
        trade_value=position_value,
        order_book=order_book,
        side='buy',
        num_splits=1,
        num_sells=2
    )


if __name__ == "__main__":
    # Example usage
    print("Cost Calculator Demo\n")

    calculator = CostCalculator()

    # Example 1: Calculate costs for a $100 position
    print("Example 1: $100 position with normal gas")
    costs = calculator.calculate_total_cost(
        trade_value=100.0,
        side='buy',
        num_splits=1,
        num_sells=2
    )
    print(f"  Gas (split): ${costs.gas_split:.4f}")
    print(f"  Gas (sell): ${costs.gas_sell:.4f}")
    print(f"  Slippage: ${costs.slippage:.4f} ({costs.slippage_pct*100:.2f}%)")
    print(f"  Trading fees: ${costs.trading_fees:.4f}")
    print(f"  Proxy cost: ${costs.proxy_cost:.4f}")
    print(f"  Total cost: ${costs.total_real_cost:.4f}\n")

    # Example 2: Calculate costs for a $500 position with high gas
    print("Example 2: $500 position with high gas (2x multiplier)")
    calculator_high_gas = CostCalculator(gas_price_multiplier=2.0)
    costs = calculator_high_gas.calculate_total_cost(
        trade_value=500.0,
        side='buy',
        num_splits=1,
        num_sells=2
    )
    print(f"  Total cost: ${costs.total_real_cost:.4f}\n")

    # Example 3: Using quick estimate function
    print("Example 3: Quick estimate for $200 position")
    costs = estimate_hedge_costs(200.0)
    print(f"  Total cost: ${costs.total_real_cost:.4f}")
    print(f"  Cost as % of position: {(costs.total_real_cost/200)*100:.2f}%")
