#!/bin/bash
# Persistent iperf3 Server Manager
# This script runs IN THE BACKGROUND and maintains servers

echo "=== Persistent iperf3 Server Manager ==="
echo "Starting persistent monitoring..."

while true; do
    # Check if Mininet is running
    if ip netns list | grep -q "h1\|h2\|h3\|h4"; then
        echo "[$(date '+%H:%M:%S')] Mininet detected, checking servers..."
        
        # For each server host
        for i in 1 2 3 4; do
            # Check if in namespace
            if ip netns list | grep -q "h${i}"; then
                # Count running servers
                count=$(ip netns exec h${i} ps aux | grep "iperf3 -s" | grep -v grep | wc -l)
                
                if [ $count -lt 60 ]; then
                    echo "  h${i}: Only $count servers, restarting..."
                    
                    # Kill all
                    ip netns exec h${i} killall -9 iperf3 2>/dev/null
                    sleep 0.5
                    
                    # Start 60 servers
                    for port in {5001..5020} {6001..6020} {7001..7020}; do
                        ip netns exec h${i} iperf3 -s -D -p $port >/dev/null 2>&1
                    done
                    
                    echo "  h${i}: Restarted 60 servers"
                else
                    echo "  h${i}: OK ($count servers)"
                fi
            fi
        done
    fi
    
    # Check every 5 seconds
    sleep 5
done