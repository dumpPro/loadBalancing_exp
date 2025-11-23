#!/usr/bin/env python3
"""
Test Traffic Generator - Runs INSIDE Mininet
This script should be executed from within Mininet CLI or as a Mininet program
"""

from mininet.net import Mininet
from mininet.node import RemoteController, OVSKernelSwitch
from mininet.cli import CLI
from mininet.log import setLogLevel, info
import sys
import time

sys.path.append('topology')
from fattree_k4 import FatTreeK4Topo

def start_iperf_servers(net):
    """Start iperf3 servers on h1-h4"""
    info("*** Starting iperf3 servers on h1-h4\n")
    
    servers = []
    for i in range(1, 5):
        host = net.get(f'h{i}')
        
        # Start multiple iperf3 servers on different ports
        for port in range(5001, 5006):
            result = host.cmd(f'iperf3 -s -D -p {port} > /tmp/iperf_h{i}_p{port}.log 2>&1')
            info(f'  h{i}:{port} started\n')
        
        # Video ports
        for port in range(6001, 6004):
            host.cmd(f'iperf3 -s -D -p {port} > /tmp/iperf_h{i}_p{port}.log 2>&1')
        
        # File transfer ports
        for port in range(7001, 7004):
            host.cmd(f'iperf3 -s -D -p {port} > /tmp/iperf_h{i}_p{port}.log 2>&1')
        
        servers.append(host)
    
    time.sleep(2)
    info("*** iperf3 servers ready\n\n")
    return servers

def test_vip_connectivity(net):
    """Test VIP connectivity from clients"""
    vip = "10.0.0.100"
    info(f"*** Testing VIP ({vip}) connectivity\n")
    
    # Test from h5
    h5 = net.get('h5')
    result = h5.cmd(f'ping -c 3 -W 1 {vip}')
    
    if '0% packet loss' in result:
        info(f"  ✓ VIP is reachable from h5\n")
        return True
    else:
        info(f"  ✗ VIP is NOT reachable from h5\n")
        info(f"  Output: {result}\n")
        return False

def generate_simple_traffic(net, duration=60):
    """Generate simple traffic to test load balancing"""
    vip = "10.0.0.100"
    info(f"\n*** Generating traffic to VIP for {duration}s\n")
    
    traffic_clients = []
    
    # VoIP traffic from h5-h8
    info("  Starting VoIP traffic (h5-h8)...\n")
    for i in range(5, 9):
        host = net.get(f'h{i}')
        port = 5001 + (i - 5)
        
        # Start UDP traffic
        cmd = f'iperf3 -c {vip} -p {port} -u -b 64K -l 64 -t {duration} > /tmp/voip_h{i}.log 2>&1 &'
        host.cmd(cmd)
        info(f'    h{i} -> VIP:{port} (UDP 64K)\n')
        traffic_clients.append((host, i, 'voip'))
    
    time.sleep(1)
    
    # Video traffic from h9-h11
    info("  Starting Video traffic (h9-h11)...\n")
    for i in range(9, 12):
        host = net.get(f'h{i}')
        port = 6001 + (i - 9)
        
        cmd = f'iperf3 -c {vip} -p {port} -u -b 2M -t {duration} > /tmp/video_h{i}.log 2>&1 &'
        host.cmd(cmd)
        info(f'    h{i} -> VIP:{port} (UDP 2M)\n')
        traffic_clients.append((host, i, 'video'))
    
    time.sleep(1)
    
    # File transfer from h12-h13
    info("  Starting File transfer (h12-h13)...\n")
    for i in range(12, 14):
        host = net.get(f'h{i}')
        port = 7001 + (i - 12)
        
        cmd = f'iperf3 -c {vip} -p {port} -t {duration} > /tmp/file_h{i}.log 2>&1 &'
        host.cmd(cmd)
        info(f'    h{i} -> VIP:{port} (TCP)\n')
        traffic_clients.append((host, i, 'file'))
    
    info(f"\n*** Traffic started! Running for {duration}s...\n")
    return traffic_clients

def monitor_traffic(net, interval=10, duration=60):
    """Monitor traffic statistics"""
    info("\n*** Monitoring traffic...\n")
    
    iterations = duration // interval
    
    for i in range(iterations):
        time.sleep(interval)
        
        # Check iperf3 processes
        h5 = net.get('h5')
        result = h5.cmd('ps aux | grep "[i]perf3 -c" | wc -l')
        active_flows = int(result.strip()) if result.strip() else 0
        
        info(f"  [{(i+1)*interval}s] Active flows: {active_flows}\n")
        
        # Sample throughput from one client
        if (i + 1) * interval == 30:  # At 30s mark
            info("\n  Sample iperf3 output from h5:\n")
            h5 = net.get('h5')
            result = h5.cmd('tail -5 /tmp/voip_h5.log')
            info(f"  {result}\n")
    
    info("\n*** Traffic generation completed\n")

def run_test():
    """Main test function"""
    setLogLevel('info')
    
    info("\n" + "="*70 + "\n")
    info("SDN Load Balancing Traffic Test\n")
    info("="*70 + "\n\n")
    
    # Create network
    info("*** Creating Fat-Tree topology (k=4)\n")
    topo = FatTreeK4Topo()
    
    net = Mininet(
        topo=topo,
        controller=RemoteController,
        switch=OVSKernelSwitch,
        autoSetMacs=True,
        autoStaticArp=False
    )
    
    # Start network
    info("*** Starting network\n")
    net.start()
    
    info("*** Waiting for controller connection...\n")
    time.sleep(5)
    
    # Test connectivity
    info("\n*** Testing basic connectivity\n")
    loss = net.pingAll()
    if loss > 10:
        info(f"  ✗ PingAll failed with {loss}% loss!\n")
        info("  Check controller is running\n")
        net.stop()
        return
    else:
        info(f"  ✓ PingAll successful ({loss}% loss)\n")
    
    # Start iperf servers
    servers = start_iperf_servers(net)
    
    # Test VIP
    vip_ok = test_vip_connectivity(net)
    if not vip_ok:
        info("\n*** VIP test failed. Checking flows...\n")
        info("*** Dumping flows on s13:\n")
        result = net.get('s13').cmd('ovs-ofctl dump-flows s13 -O OpenFlow13')
        info(result + "\n")
    
    # Generate traffic
    duration = 60
    clients = generate_simple_traffic(net, duration)
    
    # Monitor
    monitor_traffic(net, interval=10, duration=duration)
    
    # Show results
    info("\n*** Checking results:\n")
    for host, host_num, traffic_type in clients[:3]:  # Check first 3
        log_file = f'/tmp/{traffic_type}_h{host_num}.log'
        result = host.cmd(f'tail -10 {log_file}')
        info(f"\n  Results for h{host_num} ({traffic_type}):\n")
        info(f"  {result}\n")
    
    # Cleanup
    info("\n*** Stopping traffic...\n")
    for host, _, _ in clients:
        host.cmd('killall iperf3')
    
    info("\n*** Traffic test completed!\n")
    info("*** Results saved in /tmp/*perf*.log\n")
    
    # Optional: Enter CLI for manual testing
    info("\n*** Enter 'exit' to stop, or run manual tests\n")
    CLI(net)
    
    # Stop network
    info("*** Stopping network\n")
    net.stop()

if __name__ == '__main__':
    run_test()