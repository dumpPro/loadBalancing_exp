#!/usr/bin/env python3
"""
Debug script to check iperf3 server issues
"""
from mininet.net import Mininet
from mininet.node import RemoteController
from mininet.log import setLogLevel, info
import sys
import time
import os

sys.path.append('topology')
from fattree_k4 import FatTreeK4Topo

setLogLevel('info')

info("\n*** Creating network...\n")
topo = FatTreeK4Topo()
net = Mininet(
    topo=topo,
    controller=lambda name: RemoteController(name, ip='127.0.0.1', port=6633),
    autoSetMacs=True
)
net.start()
time.sleep(10)

info("\n*** Starting servers on h1 with debugging...\n")
h1 = net.get('h1')

# Kill existing
h1.cmd('killall -9 iperf3 2>/dev/null')
time.sleep(1)

# Start a few servers with verbose output
test_ports = [5001, 5002, 6001]
for port in test_ports:
    info(f"  Starting server on port {port}...\n")
    result = h1.cmd(f'iperf3 -s -p {port} -D 2>&1')
    info(f"    Output: {result}\n")
    time.sleep(0.5)

time.sleep(2)

# Check processes
info("\n*** Checking processes...\n")
result = h1.cmd('ps aux | grep iperf3 | grep -v grep')
info(f"{result}\n")

# Check listening ports
info("\n*** Checking listening ports...\n")
result = h1.cmd('netstat -tuln | grep iperf')
info(f"{result}\n")

# Check specific ports
for port in test_ports:
    result = h1.cmd(f'netstat -tuln | grep ":{port} "')
    status = "LISTENING" if result.strip() else "NOT listening"
    info(f"  Port {port}: {status}\n")
    
    if not result.strip():
        # Check if process exists but not listening
        result = h1.cmd(f'ps aux | grep "iperf3 -s -p {port}"')
        info(f"    Process: {result}\n")

# Check error logs
info("\n*** Checking error logs...\n")
for port in test_ports:
    log_file = f'/tmp/iperf_server_h1_p{port}.log'
    result = h1.cmd(f'cat {log_file} 2>/dev/null | head -20')
    if result.strip():
        info(f"  Log for port {port}:\n{result}\n")

# Test connectivity from h5
info("\n*** Testing connectivity from h5...\n")
h5 = net.get('h5')

for port in test_ports:
    result = h5.cmd(f'timeout 2 nc -zv 10.0.0.1 {port} 2>&1')
    info(f"  Port {port}: {result.strip()}\n")

# Try iperf3 client
info("\n*** Testing iperf3 client...\n")
result = h5.cmd('timeout 5 iperf3 -c 10.0.0.1 -p 5001 -t 2 2>&1')
info(f"{result}\n")

net.stop()
info("\n*** Done\n")