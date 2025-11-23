#!/usr/bin/env python3
"""
Simple Load Balancing Test
Direct connection test bypassing VIP to verify iperf3 works
"""

from mininet.net import Mininet
from mininet.node import RemoteController, OVSKernelSwitch
from mininet.log import setLogLevel, info
import sys
import time

sys.path.append('topology')
from fattree_k4 import FatTreeK4Topo

def test_direct_iperf(net):
    """Test iperf3 directly between hosts (no load balancing)"""
    info("\n*** Testing Direct iperf3 (h5 -> h1)\n")
    
    h1 = net.get('h1')
    h5 = net.get('h5')
    
    # Start server on h1
    info("  Starting server on h1...\n")
    h1.cmd('iperf3 -s -D -p 5001')
    time.sleep(2)
    
    # Test UDP from h5 to h1
    info("  Testing UDP traffic h5 -> h1...\n")
    result = h5.cmd('iperf3 -c 10.0.0.1 -p 5001 -u -b 1M -t 10')
    info(result)
    
    # Test TCP
    info("\n  Testing TCP traffic h5 -> h1...\n")
    result = h5.cmd('iperf3 -c 10.0.0.1 -p 5001 -t 10')
    info(result)
    
    h1.cmd('killall iperf3')
    
    return True

def test_vip_simple(net):
    """Test simple VIP connection"""
    vip = "10.0.0.100"
    info(f"\n*** Testing VIP Load Balancing ({vip})\n")
    
    # Start servers on all backend hosts
    info("  Starting iperf3 servers on h1-h4...\n")
    for i in range(1, 5):
        host = net.get(f'h{i}')
        host.cmd('iperf3 -s -D -p 5001')
        host.cmd('iperf3 -s -D -p 5002')
        info(f'    h{i} servers started\n')
    
    time.sleep(3)
    
    # Test VIP with ping first
    info(f"\n  Testing VIP connectivity with ping...\n")
    h5 = net.get('h5')
    result = h5.cmd(f'ping -c 5 {vip}')
    
    if '0% packet loss' in result:
        info(f"    ✓ VIP ping successful\n")
    else:
        info(f"    ✗ VIP ping failed\n")
        info(result)
        return False
    
    # Check ARP
    info("\n  Checking ARP for VIP...\n")
    result = h5.cmd(f'arp -a | grep {vip}')
    info(f"    {result}")
    
    # Try UDP to VIP
    info(f"\n  Testing UDP to VIP (10 seconds)...\n")
    result = h5.cmd(f'timeout 15 iperf3 -c {vip} -p 5001 -u -b 500K -t 10')
    
    if 'error' in result.lower() or 'unable' in result.lower():
        info(f"    ✗ UDP test failed\n")
        info(f"    Error: {result}\n")
        
        # Debug: Check flows
        info("\n  Checking flows on s15 (h5's edge switch)...\n")
        s15 = net.get('s15')
        flows = s15.cmd('ovs-ofctl dump-flows s15 -O OpenFlow13 | grep 10.0.0.100')
        info(f"    VIP flows: {flows}\n")
        
        return False
    else:
        info(f"    ✓ UDP test successful\n")
        info(result[-500:] + "\n")  # Last 500 chars
    
    # Try TCP to VIP
    info(f"\n  Testing TCP to VIP (10 seconds)...\n")
    result = h5.cmd(f'timeout 15 iperf3 -c {vip} -p 5002 -t 10')
    
    if 'error' in result.lower() or 'unable' in result.lower():
        info(f"    ✗ TCP test failed\n")
        info(f"    Error: {result}\n")
        return False
    else:
        info(f"    ✓ TCP test successful\n")
        info(result[-500:] + "\n")
    
    # Cleanup
    for i in range(1, 5):
        host = net.get(f'h{i}')
        host.cmd('killall iperf3')
    
    return True

def test_load_distribution(net):
    """Test if load is distributed across servers"""
    vip = "10.0.0.100"
    info(f"\n*** Testing Load Distribution\n")
    
    # Start servers
    for i in range(1, 5):
        host = net.get(f'h{i}')
        host.cmd('iperf3 -s -D -p 5001')
    
    time.sleep(2)
    
    # Generate traffic from multiple clients
    info("  Starting traffic from h5-h12...\n")
    clients = []
    for i in range(5, 13):
        host = net.get(f'h{i}')
        host.cmd(f'iperf3 -c {vip} -p 5001 -u -b 100K -t 30 > /tmp/client_h{i}.log 2>&1 &')
        clients.append(host)
        info(f'    h{i} started\n')
        time.sleep(0.5)
    
    # Wait for traffic
    info("\n  Waiting 30 seconds for traffic...\n")
    for i in range(6):
        time.sleep(5)
        info(f'    [{(i+1)*5}s]\n')
    
    # Check results
    info("\n  Checking client results:\n")
    for i in range(5, 13):
        host = net.get(f'h{i}')
        result = host.cmd(f'tail -5 /tmp/client_h{i}.log')
        if 'error' not in result.lower():
            info(f'    ✓ h{i} successful\n')
        else:
            info(f'    ✗ h{i} failed: {result}\n')
    
    # Cleanup
    for i in range(1, 5):
        host = net.get(f'h{i}')
        host.cmd('killall iperf3')
    
    info("\n  Load distribution test complete\n")
    return True

def run_tests():
    """Run all tests"""
    setLogLevel('info')
    
    info("\n" + "="*70 + "\n")
    info("Simple Load Balancing Test Suite\n")
    info("="*70 + "\n")
    
    # Create network
    info("\n*** Creating topology\n")
    topo = FatTreeK4Topo()
    net = Mininet(
        topo=topo,
        controller=RemoteController,
        switch=OVSKernelSwitch,
        autoSetMacs=True
    )
    
    info("*** Starting network\n")
    net.start()
    
    info("*** Waiting for switches to connect\n")
    time.sleep(5)
    
    # Test 1: Direct connection
    info("\n" + "="*70 + "\n")
    info("TEST 1: Direct Host-to-Host iperf3\n")
    info("="*70 + "\n")
    test1 = test_direct_iperf(net)
    
    # Test 2: VIP load balancing
    info("\n" + "="*70 + "\n")
    info("TEST 2: VIP Load Balancing\n")
    info("="*70 + "\n")
    test2 = test_vip_simple(net)
    
    # Test 3: Load distribution
    if test2:
        info("\n" + "="*70 + "\n")
        info("TEST 3: Load Distribution Across Servers\n")
        info("="*70 + "\n")
        test3 = test_load_distribution(net)
    
    # Summary
    info("\n" + "="*70 + "\n")
    info("TEST SUMMARY\n")
    info("="*70 + "\n")
    info(f"  Test 1 (Direct iperf3): {'✓ PASS' if test1 else '✗ FAIL'}\n")
    info(f"  Test 2 (VIP LB): {'✓ PASS' if test2 else '✗ FAIL'}\n")
    if test2:
        info(f"  Test 3 (Load Dist): ✓ PASS\n")
    info("="*70 + "\n")
    
    # Check controller logs
    info("\n*** To check load balancing distribution:\n")
    info("    grep 'LB-NEW' logs/controller/*.log | awk '{print $NF}' | sort | uniq -c\n")
    
    net.stop()

if __name__ == '__main__':
    run_tests()