#!/bin/bash
# Quick Test Script - Run complete test with proper Mininet integration

set -e

echo "======================================"
echo "SDN Load Balancing Quick Test"
echo "======================================"

VIP="10.0.0.100"
DURATION=60

# Check if controller is running
if ! pgrep -f "ryu-manager" > /dev/null; then
    echo "✗ Controller is not running!"
    echo "  Start in another terminal:"
    echo "  source ~/ryu39/bin/activate"
    echo "  ryu-manager controllers/wrr_controller.py"
    exit 1
fi

echo "✓ Controller is running"

# Check if Mininet is already running
if pgrep -f "mininet" > /dev/null; then
    echo ""
    echo "⚠ Mininet is already running"
    read -p "Stop and restart? (y/n) " -n 1 -r
    echo
    if [[ $REPLY =~ ^[Yy]$ ]]; then
        echo "Cleaning up..."
        sudo mn -c
        sudo pkill -f mininet
        sleep 2
    else
        echo "Using existing Mininet instance"
    fi
fi

echo ""
echo "======================================"
echo "Running Integrated Test"
echo "======================================"

# Run the Python test script
sudo python3 scripts/test_traffic_mininet.py

echo ""
echo "======================================"
echo "Test Complete"
echo "======================================"
echo ""
echo "Check results:"
echo "  tail -20 /tmp/voip_h5.log"
echo "  tail -20 /tmp/video_h9.log"
echo "  tail -20 /tmp/file_h12.log"
echo ""
echo "Check load balancing:"
echo "  grep 'selected_server' logs/controller/*.log | tail -20"