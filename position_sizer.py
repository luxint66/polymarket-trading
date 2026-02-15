#!/usr/bin/env python3
"""
Position Sizer - Calculate optimal position sizes based on bankroll and confidence.

Implements Kelly Criterion-inspired position sizing with safety limits.
"""

import math
from typing import Optional, Tuple
from dataclasses import dataclass


@dataclass
class PositionSizing:
    """Container for position sizing results."""
    bankroll: float            # Total available bankroll
    confidence: str            # Confidence level (low/medium/high)
    position_pct: float        # Position size as percentage of bankroll
    position_size: float       # Position size in USD
    max_loss: float            # Maximum possible loss
    risk_reward_ratio: float   # Risk/reward ratio


class PositionSizer:
    """Calculate optimal position sizes for hedge trades."""

    # Position size percentages by confidence level
    CONFIDENCE_PCT = {
        'low': 0.02,      # 2% of bankroll for low confidence
        'medium': 0.05,   # 5% of bankroll for medium confidence
        'high': 0.10      # 10% of bankroll for high confidence
    }

    # Maximum position size regardless of confidence
    MAX_POSITION_PCT = 0.15  # 15% max
    MIN_POSITION_USD = 10.0  # $10 minimum position

    # Default bankroll if none provided
    DEFAULT_BANKROLL = 1000.0  # $1000 default

    def __init__(self, bankroll: Optional[float] = None):
        """
        Initialize position sizer.

        Args:
            bankroll: Total bankroll available for trading
        """
        self.bankroll = bankroll if bankroll is not None else self.DEFAULT_BANKROLL

    def calculate_position_size(
        self,
        confidence: str = 'medium',
        max_loss_pct: float = 0.05,
        coverage: float = 0.95
    ) -> PositionSizing:
        """
        Calculate optimal position size based on confidence and risk.

        Args:
            confidence: Confidence level ('low', 'medium', 'high')
            max_loss_pct: Maximum acceptable loss as percentage (default 5%)
            coverage: Hedge coverage ratio (default 95%)

        Returns:
            PositionSizing object with calculated values
        """
        # Normalize confidence level
        confidence = confidence.lower()
        if confidence not in self.CONFIDENCE_PCT:
            confidence = 'medium'

        # Get base position percentage
        base_pct = self.CONFIDENCE_PCT[confidence]

        # Apply maximum position limit
        position_pct = min(base_pct, self.MAX_POSITION_PCT)

        # Calculate position size in USD
        position_size = self.bankroll * position_pct

        # Ensure minimum position size
        if position_size < self.MIN_POSITION_USD:
            position_size = min(self.MIN_POSITION_USD, self.bankroll)
            position_pct = position_size / self.bankroll

        # Calculate maximum loss (uncovered portion of hedge)
        # If coverage is 95%, max loss is 5% of position value
        max_loss = position_size * (1.0 - coverage)

        # Calculate risk/reward ratio
        # For a hedge, risk is the uncovered portion, reward is the covered portion
        risk_reward_ratio = coverage / (1.0 - coverage) if coverage < 1.0 else float('inf')

        return PositionSizing(
            bankroll=self.bankroll,
            confidence=confidence,
            position_pct=position_pct,
            position_size=position_size,
            max_loss=max_loss,
            risk_reward_ratio=risk_reward_ratio
        )

    def calculate_kelly_position(
        self,
        win_probability: float,
        avg_win: float,
        avg_loss: float,
        fraction: float = 0.25
    ) -> float:
        """
        Calculate position size using Kelly Criterion.

        Kelly Formula: f* = (bp - q) / b
        Where:
        - f* = fraction of bankroll to wager
        - b = odds received on wager (avg_win / avg_loss)
        - p = probability of winning
        - q = probability of losing (1 - p)

        Args:
            win_probability: Probability of winning (0.0 to 1.0)
            avg_win: Average win amount
            avg_loss: Average loss amount
            fraction: Kelly fraction to use (default 0.25 = 25% Kelly)

        Returns:
            Optimal position size as percentage of bankroll
        """
        if win_probability <= 0 or win_probability >= 1:
            return 0.0

        if avg_loss <= 0:
            return 0.0

        # Calculate odds (b)
        odds = avg_win / avg_loss

        # Kelly criterion formula
        kelly_pct = (odds * win_probability - (1 - win_probability)) / odds

        # Apply fraction (half-Kelly, quarter-Kelly, etc.)
        kelly_pct *= fraction

        # Ensure non-negative and capped at max
        kelly_pct = max(0.0, kelly_pct)
        kelly_pct = min(kelly_pct, self.MAX_POSITION_PCT)

        return kelly_pct

    def adjust_for_correlation(
        self,
        base_position_pct: float,
        correlation: float,
        num_positions: int
    ) -> float:
        """
        Adjust position size for portfolio correlation.

        When holding multiple correlated positions, reduce size to manage risk.

        Args:
            base_position_pct: Original position percentage
            correlation: Correlation coefficient (-1.0 to 1.0)
            num_positions: Number of positions in portfolio

        Returns:
            Adjusted position percentage
        """
        if num_positions <= 1:
            return base_position_pct

        # Correlation adjustment factor
        # Higher correlation = more reduction
        correlation_adj = 1.0 - (abs(correlation) * 0.5 * (num_positions - 1) / num_positions)

        # Adjust position size
        adjusted_pct = base_position_pct * correlation_adj

        # Ensure minimum reasonable size
        adjusted_pct = max(adjusted_pct, 0.01)

        return adjusted_pct

    def validate_position_size(
        self,
        position_size: float,
        confidence: str = 'medium'
    ) -> Tuple[bool, str]:
        """
        Validate that a position size is appropriate.

        Args:
            position_size: Position size in USD
            confidence: Confidence level

        Returns:
            Tuple of (is_valid, message)
        """
        if position_size > self.bankroll:
            return False, f"Position size (${position_size:.2f}) exceeds bankroll (${self.bankroll:.2f})"

        position_pct = position_size / self.bankroll

        if position_pct > self.MAX_POSITION_PCT:
            return False, f"Position size ({position_pct*100:.1f}%) exceeds maximum ({self.MAX_POSITION_PCT*100:.1f}%)"

        if position_size < self.MIN_POSITION_USD:
            return False, f"Position size (${position_size:.2f}) below minimum (${self.MIN_POSITION_USD:.2f})"

        # Warn if confidence doesn't match position size
        expected_pct = self.CONFIDENCE_PCT.get(confidence, 0.05)
        if position_pct > expected_pct * 2:
            return False, f"Position size ({position_pct*100:.1f}%) seems high for {confidence} confidence ({expected_pct*100:.1f}%)"

        return True, "Position size validated"


# Convenience function for quick sizing
def calculate_size(
    bankroll: float,
    confidence: str = 'medium',
    coverage: float = 0.95
) -> PositionSizing:
    """
    Quick position size calculation.

    Args:
        bankroll: Total bankroll
        confidence: Confidence level
        coverage: Hedge coverage

    Returns:
        PositionSizing object
    """
    sizer = PositionSizer(bankroll=bankroll)
    return sizer.calculate_position_size(confidence=confidence, coverage=coverage)


if __name__ == "__main__":
    # Example usage
    print("Position Sizer Demo\n")

    sizer = PositionSizer(bankroll=1000.0)

    # Example 1: Medium confidence position
    print("Example 1: Medium confidence, 95% coverage")
    sizing = sizer.calculate_position_size(confidence='medium', coverage=0.95)
    print(f"  Bankroll: ${sizing.bankroll:.2f}")
    print(f"  Confidence: {sizing.confidence}")
    print(f"  Position size: ${sizing.position_size:.2f} ({sizing.position_pct*100:.1f}%)")
    print(f"  Max loss: ${sizing.max_loss:.2f}")
    print(f"  Risk/reward ratio: {sizing.risk_reward_ratio:.2f}\n")

    # Example 2: High confidence position
    print("Example 2: High confidence, 98% coverage")
    sizing = sizer.calculate_position_size(confidence='high', coverage=0.98)
    print(f"  Position size: ${sizing.position_size:.2f} ({sizing.position_pct*100:.1f}%)")
    print(f"  Max loss: ${sizing.max_loss:.2f}\n")

    # Example 3: Kelly criterion
    print("Example 3: Kelly criterion (60% win, 2:1 payoff)")
    kelly_pct = sizer.calculate_kelly_position(
        win_probability=0.60,
        avg_win=2.0,
        avg_loss=1.0,
        fraction=0.25  # Quarter Kelly
    )
    print(f"  Kelly position: {kelly_pct*100:.1f}% of bankroll")
    print(f"  Position size: ${sizer.bankroll * kelly_pct:.2f}\n")

    # Example 4: Quick calculation function
    print("Example 4: Quick calculation for $500 bankroll")
    sizing = calculate_size(500.0, confidence='low', coverage=0.90)
    print(f"  Position size: ${sizing.position_size:.2f} ({sizing.position_pct*100:.1f}%)")
    print(f"  Max loss: ${sizing.max_loss:.2f}")
