#!/bin/bash
# Helper script to start iperf3 servers reliably
# Usage: Called from within Mininet hosts

HOST_NUM=$1

if [ -z "$HOST_NUM" ]; then
    echo "Usage: $0 <host_number>"
    exit 1
fi

echo "Starting iperf3 servers on host $HOST_NUM"

# Kill existing servers
killall -9 iperf3 2>/dev/null

# Start servers with proper daemonization
for port_base in 5000 6000 7000; do
    for offset in {1..20}; do
        port=$((port_base + offset))
        
        # Use nohup with proper IO redirection
        nohup iperf3 -s -p $port \
            </dev/null \
            >/tmp/iperf_server_h${HOST_NUM}_p${port}.log \
            2>&1 &
        
        # Disown to prevent hangup
        disown
    done
done

# Wait a bit
sleep 1

# Count running servers
count=$(ps aux | grep "iperf3 -s" | grep -v grep | wc -l)
echo "Started $count iperf3 server processes"

# Test one port
sleep 1
if nc -zv localhost 5001 2>&1 | grep -q "succeeded\|open\|Connected"; then
    echo "✓ Port test passed: 5001 is listening"
    exit 0
else
    echo "✗ Port test failed: 5001 is NOT listening"
    exit 1
fi