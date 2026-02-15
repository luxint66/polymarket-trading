# Polymarket Whales Tracker

Track large Polymarket traders ("whales") and reverse-engineer their betting patterns.

## What It Does

- **Identify whales**: Automatically tracks top traders by volume/PnL
- **Monitor positions**: Real-time tracking of whale positions across markets
- **Detect patterns**: Entry/exit timing, market sentiment impact, position sizing
- **Generate alerts**: Notify when whales make significant moves
- **Daily reports**: Summary of whale activity and betting patterns

## Setup

### 1. Configuration

Edit `config.json` to set:

```json
{
  "whales": {
    "topN": 10,                    // Number of top traders to track
    "volumeThreshold": 50000000,      // Min volume to be considered a whale
    "notifyOnLargeTrade": true,        // Alert on large trades
    "largeTradeThreshold": 100000      // USDC threshold for "large" trade alerts
  },
  "monitoring": {
    "intervalMinutes": 5,             // How often to poll for updates
    "trackPositions": true,            // Track current positions
    "trackTrades": true,              // Track trade history
    "trackOrderBook": false            // Track order book changes
  }
}
```

### 2. Whale Watchlist

The `tracker.py` script will automatically fetch the top N traders from Polymarket leaderboard and save them as your watchlist.

## Usage

### Manual Tracking

```bash
# Track all configured whales' current positions
python tracker.py positions

# Get recent trades for all whales
python tracker.py trades

# Analyze betting patterns from collected data
python analyzer.py

# Generate daily summary
python tracker.py summary

# Add specific wallet to watchlist
python tracker.py add-wallet 0xa61ef8773ec2e821962306ca87d4b57e39ff0abd

# Remove wallet from watchlist
python tracker.py remove-wallet 0xa61ef8773ec2e821962306ca87d4b57e39ff0abd
```

### Cron Monitoring

Set up automated monitoring with cron:

```bash
# Every 5 minutes - check for new whale activity
*/5 * * * * cd /home/luxinterior/.openclaw/workspace/polymarket-whales && python tracker.py monitor

# Daily at 8am - generate summary
0 8 * * * cd /home/luxinterior/.openclaw/workspace/polymarket-whales && python tracker.py summary
```

## Output Files

All outputs go to `output/` directory:

- `whales.json` - Current whale watchlist (wallet addresses, usernames, stats)
- `positions_<DATE>.json` - Snapshot of all whale positions
- `trades_<DATE>.json` - Trade history for whales
- `patterns_<DATE>.json` - Detected betting patterns
- `summary_<DATE>.md` - Daily summary report

## Pattern Analysis

The `analyzer.py` script detects:

### Entry/Exit Timing
- Average hold time before selling
- Market conditions when entering/exiting
- Overnight vs intraday trading preferences

### Market Sentiment Impact
- Do whales typically fade moves or ride momentum?
- Impact on prices when whales enter a market
- Order size relative to market depth

### Position Sizing
- Typical bet sizes by market category
- Correlation between position size and conviction
- Kelly criterion sizing analysis

### Cross-Market Correlations
- Do whales bet similarly across related markets?
- Hedging behavior detection
- Category specialization (politics vs crypto vs sports)

## Alerts

Large trade alerts include:

```
🐋 WHALE ALERT: risk-manager entered market
Market: Will Fed decrease interest rates by 50 bps?
Trade: $250,000 on YES at 0.08
Time: 2026-02-14 12:00:00 UTC
```

## API Endpoints Used

- **Data API**: `/v1/leaderboard` - Identify top traders
- **Data API**: `/positions` - Get user positions
- **Data API**: `/trades` - Get trade history
- **Gamma API**: `/markets` - Market metadata for context

## Dependencies

```bash
pip install requests python-dateutil
```

## Notes

- Polymarket's Data API is public (no auth required for read operations)
- CLOB API would be needed for real-time order book tracking
- Rate limits apply - respect `intervalMinutes` setting
