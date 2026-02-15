#!/usr/bin/env python3
"""
Polymarket Whales Tracker
Fetches and tracks whale positions, trades, and activity.
"""

import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from collections import defaultdict
import statistics
import requests

# Paths
SCRIPT_DIR = Path(__file__).parent.absolute()
OUTPUT_DIR = SCRIPT_DIR / "output"
WHALES_FILE = OUTPUT_DIR / "whales.json"
CONFIG_PATH = SCRIPT_DIR / "config.json"

def load_config():
    """Load configuration from config.json"""
    if CONFIG_PATH.exists():
        with open(CONFIG_PATH, 'r') as f:
            return json.load(f)
    # Fallback defaults if no config
    return {
        "whales": {
            "topN": 10,
            "volumeThreshold": 50000000,
            "notifyOnLargeTrade": True,
            "largeTradeThreshold": 100000
        },
        "api": {
            "dataApi": "https://data-api.polymarket.com",
            "clobApi": "https://clob.polymarket.com",
            "gammaApi": "https://gamma-api.polymarket.com"
        },
        "monitoring": {
            "intervalMinutes": 5,
            "trackPositions": True,
            "trackTrades": True,
            "trackOrderBook": False
        },
        "output": {
            "directory": "./output",
            "saveDailySummary": True,
            "saveTradeHistory": True
        }
    }

def save_whales(whales):
    """Save whale watchlist to file"""
    OUTPUT_DIR.mkdir(exist_ok=True)
    with open(WHALES_FILE, 'w') as f:
        json.dump(whales, f, indent=2)
    print(f"✓ Saved {len(whales)} whales to watchlist")

def load_whales():
    """Load whale watchlist from file"""
    if WHALES_FILE.exists():
        with open(WHALES_FILE, 'r') as f:
            return json.load(f)
    return []

def fetch_positions(wallet):
    """Fetch current positions for a whale wallet"""
    config = load_config()
    api_url = config['api']['dataApi']
    
    params = {'user': wallet}
    response = requests.get(f"{api_url}/positions", params=params)
    
    if response.status_code == 200:
        return response.json()
    return []

def fetch_trades(wallet, limit=100):
    """Fetch recent trades for a whale wallet"""
    config = load_config()
    api_url = config['api']['dataApi']
    
    params = {'user': wallet, 'limit': limit}
    response = requests.get(f"{api_url}/trades", params=params)
    
    if response.status_code == 200:
        return response.json()
    return []

def track_all_positions():
    """Track positions for all whales"""
    whales = load_whales()
    
    if not whales:
        print("❌ No whales in watchlist. Run 'init' first.")
        return
    
    print(f"🔍 Fetching positions for {len(whales)} whales...")
    
    all_positions = {}
    for whale in whales:
        wallet = whale.get('address')
        username = whale.get('username', 'unknown')
        print(f"  📊 {username} ({wallet[:10]}...)", end='\r')
        
        positions = fetch_positions(wallet)
        all_positions[wallet] = {
            'username': username,
            'positions': positions,
            'fetched_at': datetime.utcnow().isoformat()
        }
    
    # Save snapshot
    date_str = datetime.now().strftime('%Y-%m-%d')
    output_file = OUTPUT_DIR / f"positions_{date_str}.json"
    
    with open(output_file, 'w') as f:
        json.dump(all_positions, f, indent=2)
    
    print(f"\n✓ Saved positions snapshot to {output_file}")
    return all_positions

def track_all_trades():
    """Track recent trades for all whales"""
    whales = load_whales()
    
    if not whales:
        print("❌ No whales in watchlist. Run 'init' first.")
        return
    
    config = load_config()
    limit = 100
    print(f"📈 Fetching last {limit} trades for {len(whales)} whales...")
    
    all_trades = {}
    for whale in whales:
        wallet = whale.get('address')
        username = whale.get('username', 'unknown')
        print(f"  📊 {username} ({wallet[:10]}...)", end='\r')
        
        trades = fetch_trades(wallet, limit)
        all_trades[wallet] = {
            'username': username,
            'trades': trades,
            'fetched_at': datetime.utcnow().isoformat()
        }
    
    # Save trades
    date_str = datetime.now().strftime('%Y-%m-%d')
    output_file = OUTPUT_DIR / f"trades_{date_str}.json"
    
    with open(output_file, 'w') as f:
        json.dump(all_trades, f, indent=2)
    
    print(f"\n✓ Saved trades to {output_file}")
    return all_trades

def fetch_leaderboard(top_n=10):
    """Fetch top N traders from Polymarket leaderboard"""
    config = load_config()
    api_url = config['api']['dataApi']
    
    params = {
        'category': 'OVERALL',
        'orderBy': 'VOL',
        'timePeriod': 'ALL',
        'limit': top_n * 2  # Get more to filter by volume threshold
    }
    
    response = requests.get(f"{api_url}/v1/leaderboard", params=params)
    response.raise_for_status()
    
    traders = response.json()
    
    # Filter by volume threshold
    volume_threshold = config['whales'].get('volumeThreshold', 50000000)
    whales = [t for t in traders if t.get('vol', 0) >= volume_threshold]
    
    # Take top N from filtered
    whales = whales[:config['whales'].get('topN', 10)]
    
    return whales

def init_whales():
    """Initialize whale watchlist from leaderboard"""
    config = load_config()
    print(f"🔍 Fetching top {config['whales']['topN']} whales from Polymarket...")
    
    whales = fetch_leaderboard(config['whales']['topN'])
    
    # Convert to internal format
    whale_list = []
    for i, w in enumerate(whales):
        whale_list.append({
            'address': w.get('proxyWallet'),
            'username': w.get('userName'),
            'x_username': w.get('xUsername', ''),
            'volume': w.get('vol', 0),
            'pnl': w.get('pnl', 0),
            'verified': w.get('verifiedBadge', False),
            'added_at': datetime.utcnow().isoformat(),
            'rank': w.get('rank', i + 1)  # API may or may not provide rank
        })
    
    save_whales(whale_list)
    
    print(f"\n🐋 Top {len(whale_list)} Whales:")
    for w in whale_list:
        rank_display = f"#{w.get('rank', '?')}" if 'rank' in w else ""
        print(f"  {rank_display} {w['username']} - Vol: ${w['volume']:,.0f} - PnL: ${w['pnl']:,.0f}")

def add_wallet(wallet):
    """Add a specific wallet to watchlist"""
    whales = load_whales()
    
    # Check if already exists
    for w in whales:
        if w['address'] == wallet:
            print(f"⚠️  Wallet {wallet[:10]}... already in watchlist")
            return
    
    # Fetch user profile
    config = load_config()
    api_url = config['api']['dataApi']
    
    response = requests.get(f"{api_url}/profile", params={'user': wallet})
    
    if response.status_code == 200:
        profile = response.json()
        whales.append({
            'address': wallet,
            'username': profile.get('userName', 'unknown'),
            'x_username': profile.get('xUsername', ''),
            'volume': 0,
            'pnl': 0,
            'verified': profile.get('verifiedBadge', False),
            'added_at': datetime.utcnow().isoformat()
        })
        save_whales(whales)
        print(f"✓ Added {profile.get('userName', 'unknown')} ({wallet[:10]}...) to watchlist")
    else:
        print(f"❌ Could not fetch profile for wallet {wallet[:10]}...")

def remove_wallet(wallet):
    """Remove a wallet from watchlist"""
    whales = load_whales()
    original_count = len(whales)
    
    whales = [w for w in whales if w['address'] != wallet]
    
    if len(whales) == original_count:
        print(f"❌ Wallet {wallet[:10]}... not found in watchlist")
    else:
        save_whales(whales)
        print(f"✓ Removed wallet {wallet[:10]}... from watchlist")

def generate_summary():
    """Generate daily summary of whale activity"""
    whales = load_whales()
    positions = track_all_positions()
    
    date_str = datetime.now().strftime('%Y-%m-%d')
    output_file = OUTPUT_DIR / f"summary_{date_str}.md"
    
    # Calculate stats
    total_volume = sum(w.get('volume', 0) for w in whales)
    total_pnl = sum(w.get('pnl', 0) for w in whales)
    total_positions = sum(len(p.get('positions', [])) for p in positions.values())
    
    # Generate markdown report
    report = f"""# Polymarket Whale Report - {date_str}

## Watchlist Summary

- **Total Whales Tracked**: {len(whales)}
- **Total Volume**: ${total_volume:,.0f}
- **Total PnL**: ${total_pnl:,.0f}
- **Active Positions**: {total_positions}

## Top Whales

| Rank | User | Volume | PnL | Verified |
|-------|-------|--------|------|----------|
"""
    
    for i, w in enumerate(whales, 1):
        verified = "✅" if w['verified'] else "❌"
        report += f"| {i} | {w['username']} | ${w['volume']:,.0f} | ${w['pnl']:,.0f} | {verified} |\n"
    
    report += f"""
## Position Summary

| Whale | Markets | Total Value |
|-------|---------|-------------|
"""
    
    for wallet, data in positions.items():
        username = data['username']
        pos_list = data['positions']
        total_value = sum(p.get('size', 0) * p.get('curPrice', 0) for p in pos_list)
        markets = len(pos_list)
        
        report += f"| {username} | {markets} | ${total_value:,.0f} |\n"
    
    with open(output_file, 'w') as f:
        f.write(report)
    
    print(f"✓ Generated summary report: {output_file}")

def monitor_loop():
    """Continuous monitoring loop for detecting whale activity"""
    config = load_config()
    interval = config['monitoring'].get('intervalMinutes', 5)
    
    print(f"🔄 Starting whale monitoring (checking every {interval} minutes)...")
    print("Press Ctrl+C to stop\n")
    
    last_positions = {}
    
    try:
        while True:
            whales = load_whales()
            
            for whale in whales:
                wallet = whale['address']
                username = whale['username']
                
                # Fetch current positions
                positions = fetch_positions(wallet)
                
                # Compare with last snapshot to detect changes
                if wallet in last_positions:
                    old_positions = last_positions[wallet]
                    
                    # Detect new large trades
                    for new_pos in positions:
                        old_match = next((p for p in old_positions if p.get('conditionId') == new_pos.get('conditionId')), None)
                        
                        if old_match:
                            size_change = abs(new_pos.get('size', 0) - old_match.get('size', 0))
                            if size_change > config['whales'].get('largeTradeThreshold', 100000):
                                print(f"\n🐋 WHALE ALERT: {username}")
                                print(f"   Trade detected: ${size_change:,.0f} in {new_pos.get('conditionId', 'unknown')}")
                                print(f"   Time: {datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S')}")
                
                last_positions[wallet] = positions
            
            # Wait for next interval
            print(f"Next check in {interval} minutes...    ", end='\r')
            import time
            time.sleep(interval * 60)
            
    except KeyboardInterrupt:
        print("\n\n⏹️  Monitoring stopped")

def main():
    """Main entry point"""
    if len(sys.argv) < 2:
        print("""
Polymarket Whale Tracker

Commands:
  init              - Initialize whale watchlist from leaderboard
  positions         - Fetch and track all whale positions
  trades            - Fetch and track all whale trades
  summary           - Generate daily summary report
  monitor           - Start continuous monitoring loop
  add-wallet <addr> - Add wallet to watchlist
  remove-wallet <addr> - Remove wallet from watchlist
        """)
        return
    
    command = sys.argv[1].lower()
    
    if command == 'init':
        init_whales()
    elif command == 'positions':
        track_all_positions()
    elif command == 'trades':
        track_all_trades()
    elif command == 'summary':
        generate_summary()
    elif command == 'monitor':
        monitor_loop()
    elif command == 'add-wallet' and len(sys.argv) > 2:
        add_wallet(sys.argv[2])
    elif command == 'remove-wallet' and len(sys.argv) > 2:
        remove_wallet(sys.argv[2])
    else:
        print(f"❌ Unknown command: {command}")
        sys.exit(1)

if __name__ == '__main__':
    main()
