# Polymarket Whales Tracker

Track and analyze betting patterns of top Polymarket traders ("whales").

## Project Structure

```
polymarket-whales/
├── README.md          # This file
├── SKILL.md           # Skill documentation
├── config.json        # Configuration settings
├── tracker.py         # Main data collection script
├── analyzer.py        # Pattern detection & analysis
└── output/            # Tracked data & reports
    ├── whales.json
    ├── positions_YYYY-MM-DD.json
    ├── trades_YYYY-MM-DD.json
    ├── patterns_YYYY-MM-DD.json
    └── summary_YYYY-MM-DD.md
```

## Quick Start

### 1. Initialize Whale Watchlist

```bash
cd polymarket-whales
python tracker.py init
```

This fetches the top 10 traders by volume from Polymarket and saves them as your watchlist.

### 2. Track Current Positions

```bash
python tracker.py positions
```

Fetches and saves current positions for all tracked whales.

### 3. Analyze Patterns

```bash
python analyzer.py analyze
```

Runs full pattern analysis:
- Entry/exit timing
- Position sizing
- Market sentiment impact
- Cross-market correlations

## Commands

### tracker.py

```bash
python tracker.py <command>

Commands:
  init              # Initialize whale watchlist from leaderboard
  positions         # Fetch and track all whale positions
  trades            # Fetch and track all whale trades
  summary           # Generate daily summary report
  monitor           # Start continuous monitoring loop
  add-wallet <addr> # Add wallet to watchlist
  remove-wallet <addr> # Remove wallet from watchlist
```

### analyzer.py

```bash
python analyzer.py <command>

Commands:
  analyze           # Run full pattern analysis
  timing           # Analyze entry/exit timing
  sizing           # Analyze position sizing
  sentiment        # Analyze market sentiment impact
  correlations      # Detect cross-market correlations
```

## Automation with Cron

### Continuous Monitoring

Add to crontab (`crontab -e`):

```cron
# Check for whale activity every 5 minutes
*/5 * * * * cd /home/luxinterior/.openclaw/workspace/polymarket-whales && python tracker.py monitor >> output/monitor.log 2>&1
```

### Daily Reports

```cron
# Generate daily summary at 8am UTC
0 8 * * * cd /home/luxinterior/.openclaw/workspace/polymarket-whales && python tracker.py summary
```

## What You'll Learn

### Entry/Exit Patterns
- Average hold times per whale
- Do they hold overnight or day-trade?
- Market conditions when entering/exiting

### Position Sizing
- Typical bet sizes by market category
- Kelly criterion analysis (sizing based on conviction)
- Max/min position ranges

### Market Sentiment
- Do whales **fade** moves (bet against the trend)?
- Or do they **ride momentum** (bet with the trend)?
- Impact of whale entries on market prices

### Cross-Market Correlations
- Do whales bet similarly on related markets?
- Hedging patterns
- Category specialization (politics vs crypto vs sports)

## Alerts

When monitoring, you'll see alerts like:

```
🐋 WHALE ALERT: risk-manager
Market: Will Fed decrease interest rates by 50 bps?
Trade: $250,000 on YES at 0.08
Time: 2026-02-14 12:00:00 UTC
```

## Configuration

Edit `config.json` to customize:

| Setting | Default | Description |
|---------|----------|-------------|
| `whales.topN` | 10 | Number of top traders to track |
| `whales.volumeThreshold` | 50,000,000 | Min volume to be a whale |
| `whales.largeTradeThreshold` | 100,000 | Alert threshold for large trades |
| `monitoring.intervalMinutes` | 5 | Polling interval for monitoring |

## API Endpoints Used

| API | Endpoint | Purpose |
|------|----------|---------|
| Data API | `/v1/leaderboard` | Identify top traders |
| Data API | `/positions` | Get user positions |
| Data API | `/trades` | Get trade history |
| Data API | `/profile` | Get user profile |

## Output Files

All outputs go to `output/`:

- `whales.json` - Current whale watchlist
- `positions_YYYY-MM-DD.json` - Position snapshots
- `trades_YYYY-MM-DD.json` - Trade history
- `patterns_YYYY-MM-DD.json` - Detected patterns
- `summary_YYYY-MM-DD.md` - Daily markdown report

## Requirements

```bash
pip install requests
```

Or use system Python:
```bash
sudo apt install python3-requests
```

## Next Steps

1. **Initialize**: Run `python tracker.py init` to set up your watchlist
2. **Collect data**: Run `python tracker.py positions` and `python tracker.py trades`
3. **Analyze**: Run `python analyzer.py analyze` to see patterns
4. **Automate**: Set up cron jobs for continuous monitoring

## Notes

- Polymarket's Data API is public — no authentication required
- Rate limits may apply — be mindful of polling frequency
- Historical data is limited — trades endpoint has limits
- For real-time order book tracking, you'd need CLOB API (requires wallet signing)
