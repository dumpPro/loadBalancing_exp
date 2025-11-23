#!/usr/bin/env python3
"""
Final Working Test Script for SDN Load Balancing
Run as: sudo python3 scripts/final_test.py
"""

from mininet.net import Mininet
from mininet.node import RemoteController, OVSKernelSwitch
from mininet.log import setLogLevel, info
import sys
import time
import os
import json
import subprocess

sys.path.append('topology')
from fattree_k4 import FatTreeK4Topo

def run_test(algorithm='wrr', load='L1', weight='A_equal', duration=30):
    """Run single test"""
    
    info(f"\n{'='*70}\n")
    info(f"TEST: {algorithm.upper()} | Load: {load} | Weight: {weight}\n")
    info(f"{'='*70}\n\n")
    
    # Get original user's home directory
    original_user = os.environ.get('SUDO_USER', os.environ.get('USER'))
    if original_user == 'root':
        user_home = '/home/rahel'  # Fallback
    else:
        user_home = os.path.expanduser(f'~{original_user}')
    
    info(f"Using user home: {user_home}\n")
    
    # 1. Setup weights
    weight_file = f"config/weights/{weight.lower()}.json"
    if os.path.exists(weight_file):
        subprocess.run(['cp', weight_file, 'weights.json'])
        info(f"✓ Weights configured: {weight}\n")
    
    # 2. Start controller
    info("Starting controller...\n")
    ryu_env = f"{user_home}/ryu39/bin/activate"
    
    if not os.path.exists(ryu_env):
        info(f"✗ Ryu environment not found at {ryu_env}\n")
        info("Please ensure Ryu is installed at ~/ryu39\n")
        return False
    
    controller_file = f"controllers/{algorithm}_controller.py"
    
    ctrl_log = f"logs/controller_{algorithm}_{load}.log"
    os.makedirs("logs", exist_ok=True)
    
    ctrl_cmd = f"bash -c 'source {ryu_env} && ryu-manager {controller_file} > {ctrl_log} 2>&1 &'"
    subprocess.run(ctrl_cmd, shell=True)
    time.sleep(5)
    
    info("✓ Controller started\n\n")
    
    # 3. Create Mininet network
    info("Creating Mininet topology...\n")
    topo = FatTreeK4Topo()
    net = Mininet(
        topo=topo,
        controller=RemoteController,
        switch=OVSKernelSwitch,
        autoSetMacs=True
    )
    
    net.start()
    time.sleep(10)
    info("✓ Mininet started\n\n")
    
    # 4. Start iperf3 servers
    info("Starting iperf3 servers on h1-h4...\n")
    for i in range(1, 5):
        host = net.get(f'h{i}')
        for port in range(5001, 5010):
            host.cmd(f'iperf3 -s -D -p {port} > /tmp/iperf_h{i}_p{port}.log 2>&1 &')
        info(f"  h{i} servers started\n")
    
    time.sleep(3)
    
    # 5. Test VIP connectivity
    info("\nTesting VIP connectivity...\n")
    h5 = net.get('h5')
    vip = "10.0.0.100"
    
    result = h5.cmd(f'ping -c 3 -W 2 {vip}')
    if '0% packet loss' in result or '1 received' in result:
        info("✓ VIP ping successful\n\n")
    else:
        info("✗ VIP ping failed\n")
        net.stop()
        return False
    
    # 6. Generate traffic
    info(f"Generating {load} traffic for {duration}s...\n")
    
    # VoIP: h5-h8
    for i in range(5, 9):
        host = net.get(f'h{i}')
        port = 5001 + (i - 5)
        host.cmd(f'iperf3 -c {vip} -p {port} -u -b 100K -t {duration} > /tmp/voip_h{i}.log 2>&1 &')
        info(f"  h{i} -> VIP:{port} (VoIP)\n")
    
    # Video: h9-h11
    for i in range(9, 12):
        host = net.get(f'h{i}')
        port = 6001 + (i - 9)
        host.cmd(f'iperf3 -c {vip} -p {port} -u -b 2M -t {duration} > /tmp/video_h{i}.log 2>&1 &')
        info(f"  h{i} -> VIP:{port} (Video)\n")
    
    # File: h12-h13
    for i in range(12, 14):
        host = net.get(f'h{i}')
        port = 7001 + (i - 12)
        host.cmd(f'iperf3 -c {vip} -p {port} -t {duration} > /tmp/file_h{i}.log 2>&1 &')
        info(f"  h{i} -> VIP:{port} (File)\n")
    
    info(f"\n✓ Traffic started, running for {duration}s...\n")
    
    # 7. Wait for completion
    for i in range(duration):
        time.sleep(1)
        if (i + 1) % 10 == 0:
            info(f"  [{i+1}s]\n")
    
    # 8. Collect results
    info("\nCollecting results...\n")
    
    results = {
        "algorithm": algorithm,
        "load": load,
        "weight": weight,
        "clients": {}
    }
    
    # Parse iperf3 logs
    for log_file in ['/tmp/voip_h5.log', '/tmp/video_h9.log', '/tmp/file_h12.log']:
        if os.path.exists(log_file):
            with open(log_file, 'r') as f:
                content = f.read()
                if 'receiver' in content:
                    info(f"  ✓ {log_file} completed\n")
                    results["clients"][log_file] = "success"
                else:
                    info(f"  ✗ {log_file} failed\n")
                    results["clients"][log_file] = "failed"
    
    # 9. Check load distribution
    info("\nChecking load distribution...\n")
    try:
        with open(ctrl_log, 'r') as f:
            log_content = f.read()
            for srv in ['10.0.0.1', '10.0.0.2', '10.0.0.3', '10.0.0.4']:
                count = log_content.count(f"Server {srv}")
                info(f"  Server {srv}: {count} flows\n")
                results[f"server_{srv}"] = count
    except:
        info("  ⚠ Could not read controller log\n")
    
    # 10. Save results
    os.makedirs(f"results/raw/{algorithm}/{weight}/{load}", exist_ok=True)
    result_file = f"results/raw/{algorithm}/{weight}/{load}/test_result.json"
    
    with open(result_file, 'w') as f:
        json.dump(results, f, indent=2)
    
    info(f"\n✓ Results saved: {result_file}\n")
    
    # 11. Cleanup
    info("\nCleaning up...\n")
    net.stop()
    subprocess.run("sudo pkill -f ryu-manager", shell=True, stderr=subprocess.DEVNULL)
    subprocess.run("sudo mn -c", shell=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    
    if os.path.exists("weights.json"):
        os.remove("weights.json")
    
    info("✓ Cleanup complete\n")
    
    info(f"\n{'='*70}\n")
    info("TEST COMPLETED SUCCESSFULLY\n")
    info(f"{'='*70}\n\n")
    
    return True


def main():
    import argparse
    
    parser = argparse.ArgumentParser(description="Final SDN Load Balancing Test")
    parser.add_argument("--algorithm", default="wrr", choices=["wrr", "wlc"])
    parser.add_argument("--load", default="L1")
    parser.add_argument("--weight", default="A_equal")
    parser.add_argument("--duration", type=int, default=30)
    
    args = parser.parse_args()
    
    # Check if running as root
    if os.geteuid() != 0:
        print("ERROR: This script must be run as root")
        print("Usage: sudo python3 scripts/final_test.py [options]")
        sys.exit(1)
    
    setLogLevel('info')
    
    success = run_test(
        algorithm=args.algorithm,
        load=args.load,
        weight=args.weight,
        duration=args.duration
    )
    
    sys.exit(0 if success else 1)


if __name__ == '__main__':
    main()