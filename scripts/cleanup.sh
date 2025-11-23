#!/bin/bash
# Cleanup script untuk SDN Load Balancing Research

echo "======================================"
echo "Cleaning up SDN environment..."
echo "======================================"

# Kill Ryu controller processes
echo ""
echo "Stopping Ryu controllers..."
pkill -f "ryu-manager" && echo "✓ Ryu processes stopped" || echo "  No Ryu processes found"

# Kill iperf3 servers/clients
echo ""
echo "Stopping iperf3 processes..."
sudo pkill -f "iperf3" && echo "✓ iperf3 processes stopped" || echo "  No iperf3 processes found"

# Kill monitoring processes
echo ""
echo "Stopping monitoring processes..."
pkill -f "metrics_collector.py" && echo "✓ Monitoring stopped" || echo "  No monitoring processes found"

# Clean Mininet
echo ""
echo "Cleaning Mininet..."
sudo mn -c
echo "✓ Mininet cleaned"

# Clean up OVS
echo ""
echo "Cleaning Open vSwitch..."
sudo ovs-vsctl --if-exists del-br s1
sudo ovs-vsctl --if-exists del-br s2
sudo ovs-vsctl --if-exists del-br s3
sudo ovs-vsctl --if-exists del-br s4
echo "✓ OVS bridges cleaned"

# Remove temporary files
echo ""
echo "Removing temporary files..."
rm -f weights.json
rm -f *.pyc
rm -rf __pycache__
rm -rf controllers/__pycache__
rm -rf monitoring/__pycache__
echo "✓ Temporary files removed"

# Kill any remaining background jobs
echo ""
echo "Killing background jobs..."
jobs -p | xargs -r kill 2>/dev/null && echo "✓ Background jobs killed" || echo "  No background jobs"

echo ""
echo "======================================"
echo "Cleanup complete!"
echo "======================================"