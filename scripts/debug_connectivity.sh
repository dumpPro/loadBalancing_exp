#!/bin/bash
# Debug Script untuk SDN Load Balancing
# Memeriksa connectivity dan status semua komponen

echo "======================================"
echo "SDN Load Balancing Debug Tool"
echo "======================================"

VIP="10.0.0.100"

# 1. Check Controller
echo ""
echo "1. CONTROLLER STATUS"
echo "--------------------------------------"
if pgrep -f "ryu-manager" > /dev/null; then
    PID=$(pgrep -f "ryu-manager")
    echo "  ✓ Controller is running (PID: $PID)"
    echo "  Port 6653 status:"
    sudo netstat -tulpn | grep 6653 || echo "    ✗ Not listening on 6653"
else
    echo "  ✗ Controller NOT running"
    echo "    Start with: source ~/ryu39/bin/activate && ryu-manager controllers/wrr_controller.py"
fi

# 2. Check Mininet
echo ""
echo "2. MININET TOPOLOGY"
echo "--------------------------------------"
if pgrep -f "mininet" > /dev/null; then
    echo "  ✓ Mininet is running"
    
    # Check switches
    echo ""
    echo "  Switches connected to controller:"
    sudo ovs-vsctl show 2>/dev/null | grep "Bridge\|Controller" | head -6
    
    # Count switches
    SWITCH_COUNT=$(sudo ovs-vsctl list-br 2>/dev/null | wc -l)
    echo ""
    echo "  Total switches: $SWITCH_COUNT/20"
    
else
    echo "  ✗ Mininet NOT running"
    echo "    Start with: sudo mn --custom topology/fattree_k4.py --topo fattree_k4 --controller remote"
fi

# 3. Check Hosts
echo ""
echo "3. HOST CONNECTIVITY"
echo "--------------------------------------"

# Test server hosts (h1-h4)
echo "  Backend Servers (h1-h4):"
for i in {1..4}; do
    ping -c 1 -W 1 10.0.0.$i > /dev/null 2>&1
    if [ $? -eq 0 ]; then
        echo "    ✓ h$i (10.0.0.$i) - reachable"
    else
        echo "    ✗ h$i (10.0.0.$i) - NOT reachable"
    fi
done

echo ""
echo "  Client Hosts (h5-h16):"
for i in {5..16}; do
    ping -c 1 -W 1 10.0.0.$i > /dev/null 2>&1
    if [ $? -eq 0 ]; then
        echo "    ✓ h$i (10.0.0.$i)"
    else
        echo "    ✗ h$i (10.0.0.$i)"
    fi
done

# 4. Check VIP
echo ""
echo "4. VIRTUAL IP (VIP)"
echo "--------------------------------------"
ping -c 3 -W 1 $VIP > /dev/null 2>&1
if [ $? -eq 0 ]; then
    echo "  ✓ VIP ($VIP) is reachable"
    
    # Test from different client
    echo ""
    echo "  Testing VIP from h5:"
    sudo ip netns exec h5 ping -c 2 $VIP 2>/dev/null || \
    ping -c 2 -I h5-eth0 $VIP 2>/dev/null || \
    echo "    (Unable to test from h5 namespace)"
else
    echo "  ✗ VIP ($VIP) is NOT reachable"
    echo ""
    echo "  Troubleshooting steps:"
    echo "    1. Check if controller is running"
    echo "    2. Check flow tables: sudo ovs-ofctl dump-flows s13 -O OpenFlow13"
    echo "    3. Check ARP: arp -a | grep $VIP"
fi

# 5. Check Flow Tables
echo ""
echo "5. OPENFLOW FLOW TABLES"
echo "--------------------------------------"

# Sample switch (s13 - edge switch for h1-h2)
echo "  Edge Switch s13 (h1-h2):"
FLOWS=$(sudo ovs-ofctl dump-flows s13 -O OpenFlow13 2>/dev/null | grep -v "OFPST_FLOW" | wc -l)
if [ $FLOWS -gt 0 ]; then
    echo "    ✓ $FLOWS flows installed"
    echo ""
    echo "    Sample flows:"
    sudo ovs-ofctl dump-flows s13 -O OpenFlow13 2>/dev/null | grep -v "OFPST_FLOW" | head -3 | sed 's/^/      /'
else
    echo "    ✗ No flows installed"
fi

# Core switch
echo ""
echo "  Core Switch s1:"
FLOWS=$(sudo ovs-ofctl dump-flows s1 -O OpenFlow13 2>/dev/null | grep -v "OFPST_FLOW" | wc -l)
echo "    Flows: $FLOWS"

# 6. Check iperf3
echo ""
echo "6. IPERF3 SERVERS"
echo "--------------------------------------"
IPERF_SERVERS=$(ps aux | grep "[i]perf3 -s" | wc -l)
if [ $IPERF_SERVERS -gt 0 ]; then
    echo "  ✓ $IPERF_SERVERS iperf3 servers running"
    echo ""
    echo "  Server details:"
    ps aux | grep "[i]perf3 -s" | awk '{print "    Port " $13 " on " $15}' | head -5
else
    echo "  ✗ No iperf3 servers running"
    echo "    Start servers on h1-h4"
fi

# 7. Check Traffic
echo ""
echo "7. ACTIVE TRAFFIC"
echo "--------------------------------------"
IPERF_CLIENTS=$(ps aux | grep "[i]perf3 -c" | wc -l)
if [ $IPERF_CLIENTS -gt 0 ]; then
    echo "  ✓ $IPERF_CLIENTS active traffic flows"
else
    echo "  ℹ No active traffic"
    echo "    Generate with: ./traffic/generate_traffic.sh L1 60"
fi

# 8. Network Interface Stats
echo ""
echo "8. NETWORK STATISTICS"
echo "--------------------------------------"

# OVS statistics
echo "  OVS Bridge Statistics:"
for switch in s1 s13 s14; do
    PACKETS=$(sudo ovs-ofctl dump-ports $switch -O OpenFlow13 2>/dev/null | grep "rx pkts" | awk '{sum+=$3} END {print sum}')
    if [ ! -z "$PACKETS" ] && [ "$PACKETS" != "0" ]; then
        echo "    $switch: $PACKETS packets received"
    fi
done

# 9. CPU Usage
echo ""
echo "9. SYSTEM RESOURCES"
echo "--------------------------------------"
echo "  CPU Usage:"

# Controller CPU
CONTROLLER_CPU=$(ps aux | grep "[r]yu-manager" | awk '{print $3}')
if [ ! -z "$CONTROLLER_CPU" ]; then
    echo "    Controller: ${CONTROLLER_CPU}%"
fi

# OVS CPU
OVS_CPU=$(ps aux | grep "[o]vs-vswitchd" | awk '{print $3}')
if [ ! -z "$OVS_CPU" ]; then
    echo "    OVS: ${OVS_CPU}%"
fi

# 10. Recommendations
echo ""
echo "10. RECOMMENDATIONS"
echo "--------------------------------------"

ISSUES=0

if ! pgrep -f "ryu-manager" > /dev/null; then
    echo "  ⚠ Start controller first"
    ISSUES=$((ISSUES + 1))
fi

if ! pgrep -f "mininet" > /dev/null; then
    echo "  ⚠ Start Mininet topology"
    ISSUES=$((ISSUES + 1))
fi

if ! ping -c 1 -W 1 $VIP > /dev/null 2>&1; then
    echo "  ⚠ VIP is not reachable - check controller and flows"
    ISSUES=$((ISSUES + 1))
fi

if [ $(ps aux | grep "[i]perf3 -s" | wc -l) -eq 0 ]; then
    echo "  ⚠ Start iperf3 servers on h1-h4"
    ISSUES=$((ISSUES + 1))
fi

if [ $ISSUES -eq 0 ]; then
    echo "  ✓ All systems operational!"
    echo ""
    echo "  Ready to run experiments:"
    echo "    python3 scripts/run_experiment.py --quick"
else
    echo ""
    echo "  Fix $ISSUES issue(s) above before running experiments"
fi

# 11. Detailed Flow Analysis (if requested)
if [ "$1" == "--flows" ]; then
    echo ""
    echo "11. DETAILED FLOW ANALYSIS"
    echo "--------------------------------------"
    
    echo ""
    echo "  All switches flow counts:"
    for i in {1..20}; do
        FLOWS=$(sudo ovs-ofctl dump-flows s$i -O OpenFlow13 2>/dev/null | grep -v "OFPST_FLOW" | wc -l)
        if [ $FLOWS -gt 0 ]; then
            printf "    s%-2d: %3d flows\n" $i $FLOWS
        fi
    done
    
    echo ""
    echo "  VIP-related flows on s13:"
    sudo ovs-ofctl dump-flows s13 -O OpenFlow13 2>/dev/null | grep "$VIP" | head -5
fi

echo ""
echo "======================================"
echo "Debug complete"
echo "======================================"
echo ""
echo "Run with --flows for detailed flow analysis"