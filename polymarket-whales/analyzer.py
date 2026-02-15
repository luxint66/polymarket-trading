#!/usr/bin/env python3
"""
Polymarket Whale Pattern Analyzer
Analyze whale trading patterns and detect betting strategies.
"""

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from collections import defaultdict
import statistics

# Paths
SCRIPT_DIR = Path(__file__).parent.absolute()
OUTPUT_DIR = SCRIPT_DIR / "output"

def load_file(filename):
    """Load JSON data file"""
    filepath = OUTPUT_DIR / filename
    if filepath.exists():
        with open(filepath, 'r') as f:
            return json.load(f)
    return None

def parse_timestamp(ts):
    """Safely parse various timestamp formats"""
    if isinstance(ts, (int, float)):
        return datetime.fromtimestamp(ts, tz=timezone.utc)
    elif isinstance(ts, str):
        # Try ISO format first
        if 'Z' in ts or '+' in ts:
            ts = ts.replace('Z', '+00:00')
        try:
            return datetime.fromisoformat(ts)
        except:
            # Fallback: try common formats
            formats = [
                '%Y-%m-%dT%H:%M:%S.%f',
                '%Y-%m-%dT%H:%M:%S',
                '%Y-%m-%d %H:%M:%S',
                '%Y-%m-%dT%H:%M:%SZ',
                '%Y-%m-%dT%H:%M:%S%z'
            ]
            for fmt in formats:
                try:
                    return datetime.strptime(ts, fmt)
                except:
                    continue
    return None

def analyze_entry_exit_timing(trades_data):
    """Analyze entry and exit timing patterns"""
    print("\n📊 ENTRY/EXIT TIMING ANALYSIS")
    print("=" * 50)
    
    if not trades_data:
        print("No trades data available")
        return {}
    
    results = {}
    
    for wallet, data in trades_data.items():
        username = data.get('username', 'unknown')
        trades = data.get('trades', [])
        
        if not trades:
            continue
        
        # Group trades by market (conditionId)
        market_trades = defaultdict(list)
        for trade in trades:
            condition_id = str(trade.get('conditionId', 'unknown'))
            market_trades[condition_id].append(trade)
        
        hold_times = []
        entry_conditions = []
        exit_conditions = []
        
        for condition_id, trade_list in market_trades.items():
            if len(trade_list) < 2:
                continue
            
            # Sort by timestamp
            sorted_trades = sorted(trade_list, key=lambda t: parse_timestamp(t.get('timestamp', 0)) or datetime.min)
            
            # Calculate hold times between trades
            for i in range(1, len(sorted_trades)):
                t1 = parse_timestamp(sorted_trades[i-1].get('timestamp', 0))
                t2 = parse_timestamp(sorted_trades[i].get('timestamp', 0))
                
                if t1 and t2:
                    hold_hours = (t2 - t1).total_seconds() / 3600
                    hold_times.append(hold_hours)
                
                # Detect entry condition (side + price)
                if i == 1 and t1:
                    entry_conditions.append({
                        'condition_id': condition_id,
                        'side': str(sorted_trades[i-1].get('side', '')),
                        'price': float(sorted_trades[i-1].get('price', 0)),
                        'timestamp': t1
                    })
            
            # Detect exit conditions
            if sorted_trades and len(sorted_trades) > 0:
                last_trade = sorted_trades[-1]
                ts = parse_timestamp(last_trade.get('timestamp', 0))
                if ts:
                    exit_conditions.append({
                        'condition_id': condition_id,
                        'side': str(last_trade.get('side', '')),
                        'price': float(last_trade.get('price', 0)),
                        'timestamp': ts
                    })
        
        results[wallet] = {
            'username': username,
            'total_markets': len(market_trades),
            'avg_hold_time': statistics.mean(hold_times) if hold_times else 0,
            'median_hold_time': statistics.median(hold_times) if hold_times else 0,
            'total_trades': len(trades),
            'entry_conditions': entry_conditions,
            'exit_conditions': exit_conditions
        }
        
        # Print summary for this whale
        if hold_times:
            print(f"\n  🐋 {username}:")
            print(f"     Markets traded: {len(market_trades)}")
            print(f"     Avg hold time: {results[wallet]['avg_hold_time']:.2f} hours")
            print(f"     Median hold time: {results[wallet]['median_hold_time']:.2f} hours")
    
    return results

def analyze_position_sizing(positions_data):
    """Analyze position sizing patterns"""
    print("\n💰 POSITION SIZING ANALYSIS")
    print("=" * 50)
    
    if not positions_data:
        print("No positions data available")
        return {}
    
    results = {}
    
    for wallet, data in positions_data.items():
        username = data.get('username', 'unknown')
        positions = data.get('positions', [])
        
        if not positions:
            continue
        
        sizes = []
        for p in positions:
            size = float(p.get('size', 0))
            price = float(p.get('curPrice', 0))
            sizes.append(size * price)
        
        results[wallet] = {
            'username': username,
            'total_value': sum(sizes),
            'avg_position_size': statistics.mean(sizes) if sizes else 0,
            'median_position_size': statistics.median(sizes) if sizes else 0,
            'max_position_size': max(sizes) if sizes else 0,
            'min_position_size': min(sizes) if sizes else 0,
            'position_count': len(positions)
        }
        
        # Print summary
        print(f"\n  🐋 {username}:")
        print(f"     Total value: ${results[wallet]['total_value']:,.0f}")
        print(f"     Avg position: ${results[wallet]['avg_position_size']:,.0f}")
        print(f"     Max position: ${results[wallet]['max_position_size']:,.0f}")
        print(f"     Position count: {results[wallet]['position_count']}")
    
    return results

def detect_market_sentiment_impact(trades_data, positions_data):
    """Detect if whales fade moves or ride momentum"""
    print("\n📈 MARKET SENTIMENT ANALYSIS")
    print("=" * 50)
    
    if not trades_data:
        print("No trades data available")
        return {}
    
    results = {}
    
    for wallet in positions_data.keys():
        if wallet not in trades_data:
            continue
        
        username = positions_data[wallet].get('username', 'unknown')
        trades = trades_data[wallet].get('trades', [])
        
        if not trades:
            continue
        
        # Group trades by condition and analyze price movement
        market_analysis = defaultdict(list)
        
        for trade in trades:
            condition_id = str(trade.get('conditionId', 'unknown'))
            market_analysis[condition_id].append({
                'side': str(trade.get('side', '')),
                'price': float(trade.get('price', 0)),
                'timestamp': parse_timestamp(trade.get('timestamp', 0))
            })
        
        # Determine trading style
        buy_after_rise = 0
        buy_after_fall = 0
        sell_into_rise = 0
        sell_into_fall = 0
        
        for condition_id, trade_list in market_analysis.items():
            if len(trade_list) < 2:
                continue
            
            sorted_trades = sorted(trade_list, key=lambda t: t['timestamp'] or datetime.min)
            
            for i in range(len(sorted_trades) - 1):
                current = sorted_trades[i]
                next_trade = sorted_trades[i + 1]
                
                price_change = next_trade['price'] - current['price']
                
                # Analyze patterns
                if current['side'] == 'BUY' and price_change > 0:
                    buy_after_rise += 1
                elif current['side'] == 'BUY' and price_change < 0:
                    buy_after_fall += 1
                elif current['side'] == 'SELL' and price_change > 0:
                    sell_into_rise += 1
                elif current['side'] == 'SELL' and price_change < 0:
                    sell_into_fall += 1
        
        # Determine sentiment
        total = buy_after_rise + buy_after_fall + sell_into_rise + sell_into_fall
        if total == 0:
            sentiment = "insufficient_data"
        elif buy_after_rise > buy_after_fall and sell_into_rise > sell_into_fall:
            sentiment = "momentum_rider"
        elif buy_after_fall > buy_after_rise and sell_into_fall > sell_into_rise:
            sentiment = "mean_reversion"
        elif sell_into_rise > sell_into_fall:
            sentiment = "takes_profits_quickly"
        elif sell_into_fall > sell_into_rise:
            sentiment = "cuts_losses_quickly"
        else:
            sentiment = "mixed"
        
        results[wallet] = {
            'username': username,
            'sentiment': sentiment,
            'buy_after_rise': buy_after_rise,
            'buy_after_fall': buy_after_fall,
            'sell_into_rise': sell_into_rise,
            'sell_into_fall': sell_into_fall
        }
        
        # Print summary
        print(f"\n  🐋 {username}: {sentiment}")
        if sentiment == "momentum_rider":
            print(f"     → Buys after rises, sells into rises (momentum follower)")
        elif sentiment == "mean_reversion":
            print(f"     → Buys after falls, sells into falls (fade moves)")
        elif sentiment == "takes_profits_quickly":
            print(f"     → Sells into strength (quick profit taker)")
        elif sentiment == "cuts_losses_quickly":
            print(f"     → Sells into weakness (stop loss focused)")
        elif sentiment == "mixed":
            print(f"     → Mixed strategy")
    
    return results

def detect_correlations(trades_data):
    """Detect cross-market trading patterns"""
    print("\n🔗 CROSS-MARKET CORRELATIONS")
    print("=" * 50)
    
    if not trades_data:
        print("No trades data available")
        return []
    
    # Collect all condition IDs traded by whales
    whale_conditions = defaultdict(set)
    
    for wallet, data in trades_data.items():
        trades = data.get('trades', [])
        for trade in trades:
            condition_id = str(trade.get('conditionId', 'unknown'))
            whale_conditions[wallet].add(condition_id)
    
    # Find overlapping markets
    wallets = list(trades_data.keys())
    correlations = []
    
    for i in range(len(wallets)):
        for j in range(i + 1, len(wallets)):
            wallet_i = wallets[i]
            wallet_j = wallets[j]
            
            overlap = whale_conditions[wallet_i] & whale_conditions[wallet_j]
            
            if len(overlap) >= 3:  # At least 3 shared markets
                username_i = trades_data[wallet_i].get('username', 'unknown')
                username_j = trades_data[wallet_j].get('username', 'unknown')
                
                correlations.append({
                    'wallets': (wallet_i, wallet_j),
                    'users': (username_i, username_j),
                    'shared_markets': len(overlap),
                    'shared_market_ids': list(overlap)
                })
    
    # Print correlations
    if correlations:
        print(f"\n  Found {len(correlations)} significant correlations:")
        for corr in correlations:
            users = f"{corr['users'][0]} & {corr['users'][1]}"
            print(f"     {users}: {corr['shared_markets']} shared markets")
    else:
        print("  No significant cross-market correlations detected")
    
    return correlations

def generate_pattern_report():
    """Generate comprehensive pattern analysis report"""
    date_str = datetime.now().strftime('%Y-%m-%d')
    
    # Load data
    trades_data = load_file(f"trades_{date_str}.json")
    positions_data = load_file(f"positions_{date_str}.json")
    
    if not trades_data and not positions_data:
        print("❌ No data found. Run tracker.py to collect data first.")
        return
    
    # Run all analyses
    timing_results = analyze_entry_exit_timing(trades_data) if trades_data else {}
    sizing_results = analyze_position_sizing(positions_data) if positions_data else {}
    sentiment_results = detect_market_sentiment_impact(trades_data or {}, positions_data)
    correlations = detect_correlations(trades_data) if trades_data else {}
    
    # Save results
    results = {
        'generated_at': datetime.now(timezone.utc).isoformat(),
        'entry_exit_timing': timing_results,
        'position_sizing': sizing_results,
        'market_sentiment': sentiment_results,
        'cross_market_correlations': correlations
    }
    
    output_file = OUTPUT_DIR / f"patterns_{date_str}.json"
    
    with open(output_file, 'w') as f:
        json.dump(results, f, indent=2)
    
    print(f"\n✓ Pattern analysis saved to {output_file}")

def main():
    """Main entry point"""
    if len(sys.argv) < 2:
        print("""
Polymarket Whale Pattern Analyzer

Commands:
  analyze           - Run full pattern analysis
  timing           - Analyze entry/exit timing
  sizing           - Analyze position sizing
  sentiment        - Analyze market sentiment impact
  correlations      - Detect cross-market correlations
        """)
        return
    
    command = sys.argv[1].lower()
    
    # Load data files
    date_str = datetime.now().strftime('%Y-%m-%d')
    trades_data = load_file(f"trades_{date_str}.json")
    positions_data = load_file(f"positions_{date_str}.json")
    
    if not trades_data and not positions_data:
        print("❌ No data found. Run tracker.py to collect data first.")
        return
    
    if command == 'analyze':
        generate_pattern_report()
    elif command == 'timing':
        analyze_entry_exit_timing(trades_data)
    elif command == 'sizing':
        analyze_position_sizing(positions_data)
    elif command == 'sentiment':
        detect_market_sentiment_impact(trades_data, positions_data)
    elif command == 'correlations':
        detect_correlations(trades_data)
    else:
        print(f"❌ Unknown command: {command}")
        sys.exit(1)

if __name__ == '__main__':
    main()
