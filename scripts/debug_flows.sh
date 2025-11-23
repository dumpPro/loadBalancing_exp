#!/bin/bash
# Debug OpenFlow flows for load balancing

echo "======================================"
echo "Debugging Load Balancing Flows"
echo "======================================"

VIP="10.0.0.100"

echo ""
echo "1. Flows on s15 (h5's edge switch):"
echo "--------------------------------------"
sudo ovs-ofctl dump-flows s15 -O OpenFlow13 | grep -E "priority=200|$VIP|10.0.0.5"

echo ""
echo "2. Flows on s13 (h1/h2's edge switch):"
echo "--------------------------------------"
sudo ovs-ofctl dump-flows s13 -O OpenFlow13 | grep -E "priority=200|$VIP|10.0.0.1"

echo ""
echo "3. Check if reverse flow exists:"
echo "--------------------------------------"
echo "Looking for: 10.0.0.1 -> 10.0.0.5 with src_ip rewrite to VIP"
sudo ovs-ofctl dump-flows s13 -O OpenFlow13 | grep "nw_src=10.0.0.1.*nw_dst=10.0.0.5"
sudo ovs-ofctl dump-flows s15 -O OpenFlow13 | grep "nw_src=10.0.0.1.*nw_dst=10.0.0.5"

echo ""
echo "4. All priority 200 flows (load balancing):"
echo "--------------------------------------"
sudo ovs-ofctl dump-flows s13 -O OpenFlow13 | grep "priority=200"
sudo ovs-ofctl dump-flows s15 -O OpenFlow13 | grep "priority=200"

echo ""
echo "5. Packet counters:"
echo "--------------------------------------"
echo "Flows with packets:"
sudo ovs-ofctl dump-flows s15 -O OpenFlow13 | grep "n_packets=[1-9]" | grep -E "$VIP|10.0.0.5"

echo ""
echo "======================================"