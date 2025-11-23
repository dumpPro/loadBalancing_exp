#!/bin/bash
# Standalone Traffic Generator for SDN Load Balancing
# Usage: ./generate_traffic.sh [load_level] [duration]

LOAD_LEVEL=${1:-L1}
DURATION=${2:-60}
VIP="10.0.0.100"

echo "======================================"
echo "SDN Traffic Generator"
echo "======================================"
echo "Load Level: $LOAD_LEVEL"
echo "Duration: ${DURATION}s"
echo "VIP: $VIP"
echo "======================================"

# Kill any existing iperf3 processes
echo ""
echo "Cleaning up existing traffic..."
sudo pkill -f iperf3
sleep 2

# Start iperf3 servers on backend hosts (h1-h4)
echo ""
echo "Starting iperf3 servers on h1-h4..."
for i in {1..4}; do
    # Start multiple server instances on different ports
    for port in {5001..5005}; do
        sudo iperf3 -s -D -1 -p $port -B 10.0.0.$i > /dev/null 2>&1 &
    done
    
    # Also for video ports
    for port in {6001..6005}; do
        sudo iperf3 -s -D -1 -p $port -B 10.0.0.$i > /dev/null 2>&1 &
    done
    
    # And file transfer ports
    for port in {7001..7005}; do
        sudo iperf3 -s -D -1 -p $port -B 10.0.0.$i > /dev/null 2>&1 &
    done
    
    echo "  ✓ iperf3 servers started on h$i (10.0.0.$i)"
done

sleep 2

# Test VIP connectivity
echo ""
echo "Testing VIP connectivity..."
ping -c 3 -W 1 $VIP > /dev/null 2>&1
if [ $? -eq 0 ]; then
    echo "  ✓ VIP is reachable"
else
    echo "  ✗ WARNING: VIP is not reachable!"
    echo "    Make sure controller and topology are running"
fi

# Generate traffic based on load level
echo ""
echo "Generating traffic (load: $LOAD_LEVEL)..."

# VoIP Traffic - h5, h6, h7, h8 (UDP, 64K, small packets)
echo "  Starting VoIP traffic..."
for host in {5..8}; do
    for session in {1..2}; do
        port=$((5000 + (host - 5) * 10 + session))
        sudo timeout $DURATION iperf3 -c $VIP -p $port \
            -u -b 64K -l 64 -t $DURATION \
            --bind-dev h${host}-eth0 \
            > /tmp/voip_h${host}_s${session}.log 2>&1 &
        echo "    h$host -> VIP:$port (VoIP)"
    done
done

sleep 1

# Video Traffic - h9, h10, h11 (UDP, 2-4M)
echo "  Starting video traffic..."
for host in {9..11}; do
    for session in {1..2}; do
        port=$((6000 + (host - 9) * 10 + session))
        sudo timeout $DURATION iperf3 -c $VIP -p $port \
            -u -b 2M -t $DURATION \
            --bind-dev h${host}-eth0 \
            > /tmp/video_h${host}_s${session}.log 2>&1 &
        echo "    h$host -> VIP:$port (Video)"
    done
done

sleep 1

# File Transfer - h12, h13 (TCP)
echo "  Starting file transfer traffic..."
for host in {12..13}; do
    for session in {1..2}; do
        port=$((7000 + (host - 12) * 10 + session))
        sudo timeout $DURATION iperf3 -c $VIP -p $port \
            -t $DURATION \
            --bind-dev h${host}-eth0 \
            > /tmp/file_h${host}_s${session}.log 2>&1 &
        echo "    h$host -> VIP:$port (File)"
    done
done

sleep 1

# Web Traffic - h14, h15, h16 (HTTP simulation with periodic requests)
echo "  Starting web traffic..."
for host in {14..16}; do
    (
        count=$((DURATION / 5))  # Request every 5 seconds
        for i in $(seq 1 $count); do
            port=$((7000 + (host - 14) * 10))
            sudo timeout 5 iperf3 -c $VIP -p $port -t 1 \
                --bind-dev h${host}-eth0 \
                > /tmp/web_h${host}_${i}.log 2>&1
            sleep 5
        done
    ) &
    echo "    h$host -> VIP periodic (Web)"
done

echo ""
echo "======================================"
echo "✓ Traffic generation started"
echo "======================================"
echo ""
echo "Monitor traffic with:"
echo "  tail -f /tmp/*perf*.log"
echo "  sudo ovs-ofctl dump-flows s1 -O OpenFlow13"
echo ""
echo "Stop traffic with:"
echo "  sudo pkill -f iperf3"
echo ""

# Show active iperf3 processes
sleep 2
echo "Active traffic flows:"
ps aux | grep "[i]perf3 -c" | wc -l
echo ""

# Monitor progress
echo "Running for ${DURATION}s..."
for i in $(seq 1 $DURATION); do
    sleep 1
    if [ $((i % 10)) -eq 0 ]; then
        active=$(ps aux | grep "[i]perf3 -c" | wc -l)
        echo "  [${i}s] Active flows: $active"
    fi
done

echo ""
echo "======================================"
echo "✓ Traffic generation completed"
echo "======================================"
echo ""
echo "Check results in: /tmp/*perf*.log"