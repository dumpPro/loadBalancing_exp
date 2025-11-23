#!/usr/bin/env python3
"""
Debug script to check iperf3 server issues - ENHANCED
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

# Test ALL server hosts, not just h1
for host_num in range(1, 5):
    host = net.get(f'h{host_num}')
    
    info(f"\n{'='*60}\n")
    info(f"*** Testing h{host_num} ***\n")
    info(f"{'='*60}\n")
    
    # Kill existing
    host.cmd('killall -9 iperf3 2>/dev/null')
    time.sleep(1)
    
    # Start servers using same method as experiment
    info(f"  Starting 60 servers...\n")
    started = 0
    for port_base in [5000, 6000, 7000]:
        for offset in range(1, 21):
            port = port_base + offset
            result = host.cmd(f'iperf3 -s -p {port} -D 2>&1')
            if result.strip():
                info(f"    Port {port} output: {result.strip()}\n")
            started += 1
            
            if started % 10 == 0:
                time.sleep(0.2)
    
    info(f"  Initiated {started} servers\n")
    time.sleep(2)
    
    # Check processes
    info(f"\n  Checking processes...\n")
    result = host.cmd('ps aux | grep "iperf3 -s" | grep -v grep | wc -l')
    info(f"    Process count: {result.strip()}\n")
    
    # Check listening ports
    info(f"\n  Checking listening ports...\n")
    result = host.cmd('netstat -tuln 2>/dev/null | grep "LISTEN" | grep -E ":(5[0-9]{3}|6[0-9]{3}|7[0-9]{3})" | wc -l')
    info(f"    Listening ports: {result.strip()}\n")
    
    # Check specific sample ports
    sample_ports = [5001, 5010, 6001, 7001]
    info(f"\n  Checking sample ports:\n")
    for port in sample_ports:
        # Check if listening
        result = host.cmd(f'netstat -tuln 2>/dev/null | grep ":{port} "')
        if result.strip():
            info(f"    ✓ Port {port} LISTENING\n")
        else:
            info(f"    ✗ Port {port} NOT listening\n")
            
            # Check if process exists
            result = host.cmd(f'ps aux | grep "iperf3 -s -p {port}" | grep -v grep')
            if result.strip():
                info(f"      Process exists but not bound to port\n")
                info(f"      {result.strip()[:80]}\n")
            else:
                info(f"      Process not found\n")
            
            # Check for errors in system
            result = host.cmd(f'dmesg | tail -5')
            if 'iperf' in result.lower() or 'bind' in result.lower():
                info(f"      System errors: {result.strip()}\n")
    
    # Check system limits
    info(f"\n  Checking system limits...\n")
    result = host.cmd('ulimit -n')
    info(f"    Open files limit: {result.strip()}\n")
    
    result = host.cmd('cat /proc/sys/net/ipv4/ip_local_port_range')
    info(f"    Port range: {result.strip()}\n")
    
    # Test connectivity from h5
    info(f"\n  Testing connectivity from h5...\n")
    h5 = net.get('h5')
    
    for port in [5001, 6001, 7001]:
        result = h5.cmd(f'timeout 2 nc -zv 10.0.0.{host_num} {port} 2>&1')
        if 'succeeded' in result or 'open' in result or 'Connected' in result:
            info(f"    ✓ Port {port} reachable\n")
        else:
            info(f"    ✗ Port {port}: {result.strip()[:60]}\n")
    
    time.sleep(1)

# Summary
info(f"\n{'='*60}\n")
info("*** SUMMARY ***\n")
info(f"{'='*60}\n")

for host_num in range(1, 5):
    host = net.get(f'h{host_num}')
    
    proc_count = host.cmd('ps aux | grep "iperf3 -s" | grep -v grep | wc -l').strip()
    listen_count = host.cmd('netstat -tuln 2>/dev/null | grep "LISTEN" | grep -E ":(5[0-9]{3}|6[0-9]{3}|7[0-9]{3})" | wc -l').strip()
    
    info(f"h{host_num}: {proc_count} processes, {listen_count} listening\n")

net.stop()
info("\n*** Done\n")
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