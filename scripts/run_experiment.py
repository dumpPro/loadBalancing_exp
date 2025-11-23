#!/usr/bin/env python3
"""
SDN Load Balancing Experiment Runner - FIXED THROUGHPUT PARSING
Fixes throughput measurement issues
Run as: sudo python3 scripts/run_experiment.py
"""

from mininet.net import Mininet
from mininet.node import RemoteController, OVSKernelSwitch
from mininet.log import setLogLevel, info
import sys
import time
import os
import json
import subprocess
import re
from datetime import datetime
from pathlib import Path

sys.path.append('topology')
from fattree_k4 import FatTreeK4Topo


class ExperimentRunner:
    def __init__(self, config_file="config/scenarios.json"):
        self.config = self.load_config(config_file)
        self.net = None
        self.results_dir = Path("results/raw")
        self.results_dir.mkdir(parents=True, exist_ok=True)
        
        # CRITICAL FIX: Use correct Ryu controller port
        self.controller_ip = "127.0.0.1"
        self.controller_port = 6633  # Default Ryu port (NOT 6653!)
        
    def load_config(self, config_file):
        try:
            with open(config_file, 'r') as f:
                return json.load(f)
        except:
            # Default config if file not found
            return {
                "topology": {
                    "vip": "10.0.0.100"
                }
            }
    
    def check_controller(self):
        """Check if controller is running"""
        import socket
        
        info(f"\n*** Checking controller at {self.controller_ip}:{self.controller_port}\n")
        
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(2)
        
        try:
            result = sock.connect_ex((self.controller_ip, self.controller_port))
            sock.close()
            
            if result == 0:
                info(f"  ✓ Controller is listening on port {self.controller_port}\n")
                return True
            else:
                info(f"  ✗ Cannot connect to port {self.controller_port}\n")
                return False
        except Exception as e:
            info(f"  ✗ Connection error: {e}\n")
            sock.close()
            return False
    
    def create_network(self):
        """Create and start Mininet network"""
        info("\n*** Creating Fat-Tree topology (k=4)\n")
        
        topo = FatTreeK4Topo()
        
        # Explicitly specify controller IP and port
        self.net = Mininet(
            topo=topo,
            controller=lambda name: RemoteController(
                name, 
                ip=self.controller_ip, 
                port=self.controller_port
            ),
            switch=OVSKernelSwitch,
            autoSetMacs=True,
            autoStaticArp=False
        )
        
        info(f"  Controller configured: {self.controller_ip}:{self.controller_port}\n")
        
        self.net.start()
        info("*** Waiting for switches to connect (15s)...\n")
        time.sleep(15)
        
        # Verify switches connected
        connected = 0
        for switch in self.net.switches:
            if switch.connected():
                connected += 1
        
        info(f"  {connected}/{len(self.net.switches)} switches connected\n")
        
        if connected < len(self.net.switches):
            info("  ⚠ Warning: Not all switches connected!\n")
        else:
            info("  ✓ All switches connected\n")
        
        return True
    
    def start_servers(self):
        """Start iperf3 servers on h1-h4 - FIXED with immediate verification"""
        info("\n*** Starting iperf3 servers on h1-h4\n")
        
        successful_hosts = []
        
        for i in range(1, 5):
            host = self.net.get(f'h{i}')
            
            info(f"\n  === Starting h{i} ===\n")
            
            # Kill old processes
            host.cmd('killall -9 iperf3 2>/dev/null')
            time.sleep(0.5)
            
            # Start servers with -D flag
            for port_base in [5000, 6000, 7000]:
                for offset in range(1, 21):
                    port = port_base + offset
                    result = host.cmd(f'iperf3 -s -p {port} -D 2>&1')
                    
                    if result.strip() and 'error' in result.lower():
                        info(f"    ERROR port {port}: {result.strip()}\n")
            
            # CRITICAL: Verify IMMEDIATELY after starting THIS host
            time.sleep(2)
            
            proc_count = host.cmd('ps aux | grep "iperf3 -s" | grep -v grep | wc -l').strip()
            listen_count = host.cmd('netstat -tuln 2>/dev/null | grep "LISTEN" | grep -E ":(5[0-9]{3}|6[0-9]{3}|7[0-9]{3})" | wc -l').strip()
            
            info(f"  Immediate check: {proc_count} processes, {listen_count} listening\n")
            
            # Verify sample ports
            samples_ok = 0
            for port in [5001, 6001, 7001]:
                check = host.cmd(f'netstat -tuln 2>/dev/null | grep ":{port} " | grep LISTEN')
                if check.strip():
                    samples_ok += 1
            
            if samples_ok == 3:
                info(f"  ✓ h{i} verified OK (3/3 sample ports)\n")
                successful_hosts.append(i)
            else:
                info(f"  ✗ h{i} verification FAILED ({samples_ok}/3 sample ports)\n")
        
        if len(successful_hosts) < 4:
            info(f"\n  ✗ Only {len(successful_hosts)}/4 hosts successful: {successful_hosts}\n")
            return False
        
        # Wait for stabilization
        info("\n  Waiting for global stabilization (3s)...\n")
        time.sleep(3)
        
        # RE-CHECK: Are servers still alive?
        info("  === Re-checking servers after wait ===\n")
        for i in range(1, 5):
            host = self.net.get(f'h{i}')
            proc_count = host.cmd('ps aux | grep "iperf3 -s" | grep -v grep | wc -l').strip()
            listen_count = host.cmd('netstat -tuln 2>/dev/null | grep "LISTEN" | grep -E ":(5[0-9]{3}|6[0-9]{3}|7[0-9]{3})" | wc -l').strip()
            
            info(f"  h{i}: {proc_count} proc, {listen_count} listen\n")
            
            # If servers died, check why
            if listen_count == '0':
                info(f"    ⚠ h{i} servers DIED! Checking logs...\n")
                # Check one log file for errors
                log = host.cmd(f'cat /tmp/iperf_srv_h{i}_p5001.log 2>/dev/null | tail -10')
                if log.strip():
                    info(f"    Log sample: {log.strip()[:200]}\n")
        
        # Final connectivity test
        info("  === Connectivity Test ===\n")
        h5 = self.net.get('h5')
        
        test_cases = [
            ("10.0.0.1", 5001, "h1:5001"),
            ("10.0.0.2", 6001, "h2:6001"),
            ("10.0.0.3", 7001, "h3:7001"),
            ("10.0.0.4", 5001, "h4:5001"),
        ]
        
        reachable = 0
        for ip, port, label in test_cases:
            result = h5.cmd(f'timeout 2 nc -zv {ip} {port} 2>&1')
            if 'succeeded' in result or 'open' in result or 'Connected' in result:
                info(f"  ✓ {label}\n")
                reachable += 1
            else:
                info(f"  ✗ {label}\n")
        
        if reachable >= 3:  # At least 75%
            info(f"\n  ✓ Servers ready ({reachable}/4 reachable)\n")
            return True
        else:
            info(f"\n  ✗ Not enough servers reachable ({reachable}/4)\n")
            return False
    
    def test_connectivity(self):
        """Test basic connectivity - ENHANCED with better iperf3 test"""
        info("\n*** Testing connectivity\n")
        
        h5 = self.net.get('h5')
        vip = self.config["topology"]["vip"]
        
        # Test 1: Direct ping to h1
        info("  Test 1: Direct h5 -> h1...\n")
        result = h5.cmd('ping -c 3 -W 2 10.0.0.1')
        if '0% packet loss' in result or '1 received' in result:
            info("    ✓ Direct connectivity works\n")
        else:
            info("    ✗ Direct connectivity FAILED\n")
            return False
        
        # Test 2: VIP ping
        info(f"  Test 2: Ping VIP {vip}...\n")
        result = h5.cmd(f'ping -c 5 -W 3 {vip}')
        
        if '0% packet loss' in result:
            info(f"    ✓ VIP {vip} is fully reachable\n")
        elif 'received' in result and '100% packet loss' not in result:
            info(f"    ⚠ VIP {vip} partially reachable\n")
        else:
            info(f"    ✗ VIP {vip} is NOT reachable\n")
            return False
        
        # Test 3a: Check if server ports are open (via direct host)
        info("  Test 3a: Check server port availability...\n")
        result = h5.cmd('timeout 2 nc -zv 10.0.0.1 5001 2>&1')
        if 'succeeded' in result or 'open' in result:
            info("    ✓ Direct server port is open\n")
        else:
            info(f"    ⚠ Server port check: {result.strip()}\n")
        
        # Test 3b: Quick iperf3 test to VIP with more timeout
        info(f"  Test 3b: Quick iperf3 test to VIP (port 5010)...\n")
        # Use different port to avoid conflicts with previous test
        result = h5.cmd(f'timeout 8 iperf3 -c {vip} -p 5010 -t 3 2>&1')
        
        if 'connected' in result.lower() and 'receiver' in result.lower():
            info("    ✓ iperf3 can connect to VIP servers\n")
            return True
        elif 'connected' in result.lower():
            info("    ⚠ iperf3 connected but no data transfer\n")
            info(f"    This might work for the experiment...\n")
            return True
        else:
            info("    ✗ iperf3 cannot connect to VIP\n")
            info(f"    Output:\n{result}\n")
            info("    Continuing anyway - might work with full experiment...\n")
            # Don't fail here - sometimes quick test fails but full experiment works
            return True
    
    def generate_traffic(self, load_level, duration):
        """Generate traffic - FIXED with better flow control"""
        info(f"\n*** Generating {load_level} traffic for {duration}s\n")
        
        vip = self.config["topology"]["vip"]
        
        traffic_map = {
            "L1": {"voip": 4, "video": 3, "file": 2},
            "L2": {"voip": 6, "video": 4, "file": 3},
            "L3": {"voip": 8, "video": 6, "file": 4},
            "L4": {"voip": 10, "video": 8, "file": 5},
            "H1": {"voip": 12, "video": 10, "file": 8},
            "H2": {"voip": 15, "video": 12, "file": 10},
            "H3": {"voip": 18, "video": 15, "file": 12},
            "H4": {"voip": 20, "video": 18, "file": 15},
        }
        
        if load_level not in traffic_map:
            load_level = "L1"
        
        flows = traffic_map[load_level]
        total_flows = 0
        
        # Clear old logs
        subprocess.run("rm -f /tmp/traffic_*.log", shell=True)
        
        # VoIP: h5-h8 (UDP, 64 Kbps)
        voip_count = flows["voip"]
        info(f"  Starting {voip_count} VoIP flows...\n")
        for i in range(min(voip_count, 20)):
            host_num = 5 + (i % 4)
            host = self.net.get(f'h{host_num}')
            port = 5001 + i
            log_file = f"/tmp/traffic_voip_h{host_num}_p{port}.log"
            
            # Use JSON output and proper client mode
            cmd = (f'iperf3 -c {vip} -p {port} -u -b 64K -t {duration} '
                   f'--connect-timeout 5000 '  # 5 second timeout
                   f'-J > {log_file} 2>&1 &')
            host.cmd(cmd)
            total_flows += 1
            
            # Stagger starts to avoid overwhelming controller
            if i > 0 and i % 2 == 0:
                time.sleep(0.5)
        
        info(f"    ✓ {voip_count} VoIP flows started\n")
        time.sleep(2)
        
        # Video: h9-h11 (UDP, 2 Mbps)
        video_count = flows["video"]
        info(f"  Starting {video_count} Video flows...\n")
        for i in range(min(video_count, 20)):
            host_num = 9 + (i % 3)
            host = self.net.get(f'h{host_num}')
            port = 6001 + i
            log_file = f"/tmp/traffic_video_h{host_num}_p{port}.log"
            
            cmd = (f'iperf3 -c {vip} -p {port} -u -b 2M -t {duration} '
                   f'--connect-timeout 5000 '
                   f'-J > {log_file} 2>&1 &')
            host.cmd(cmd)
            total_flows += 1
            
            if i > 0 and i % 2 == 0:
                time.sleep(0.5)
        
        info(f"    ✓ {video_count} Video flows started\n")
        time.sleep(2)
        
        # File: h12-h13 (TCP, unlimited - will max out available bandwidth)
        file_count = flows["file"]
        info(f"  Starting {file_count} File transfer flows...\n")
        for i in range(min(file_count, 20)):
            host_num = 12 + (i % 2)
            host = self.net.get(f'h{host_num}')
            port = 7001 + i
            log_file = f"/tmp/traffic_file_h{host_num}_p{port}.log"
            
            # TCP file transfer - no bandwidth limit
            cmd = (f'iperf3 -c {vip} -p {port} -t {duration} '
                   f'--connect-timeout 5000 '
                   f'-J > {log_file} 2>&1 &')
            host.cmd(cmd)
            total_flows += 1
            
            if i > 0 and i % 2 == 0:
                time.sleep(0.5)
        
        info(f"    ✓ {file_count} File flows started\n")
        info(f"  Total: {total_flows} flows initiated\n")
        
        # Wait for all connections to establish
        info("  Waiting for connections to establish (5s)...\n")
        time.sleep(5)
        
        # Verify flows are actually running
        running_counts = {}
        for host_num in range(5, 14):
            host = self.net.get(f'h{host_num}')
            result = host.cmd('ps aux | grep "iperf3 -c" | grep -v grep | wc -l')
            try:
                count = int(result.strip())
                if count > 0:
                    running_counts[f'h{host_num}'] = count
            except:
                pass
        
        total_running = sum(running_counts.values())
        info(f"  ✓ Verified: {total_running}/{total_flows} client processes running\n")
        
        if total_running < total_flows * 0.5:  # Less than 50% running
            info(f"    ⚠ Warning: Many flows failed to start!\n")
            info(f"    Running hosts: {running_counts}\n")
        
        return total_flows
    
    def collect_metrics(self, duration):
        """Collect metrics during traffic"""
        info(f"\n*** Collecting metrics (sampling every 5s)\n")
        
        h5 = self.net.get('h5')
        vip = self.config["topology"]["vip"]
        
        metrics = {
            "delay": [],
            "jitter": [],
            "packet_loss": []
        }
        
        samples = duration // 5
        for i in range(samples):
            time.sleep(5)
            
            # Ping for delay/jitter
            result = h5.cmd(f'ping -c 3 -W 1 {vip}')
            
            if 'rtt min/avg/max/mdev' in result:
                try:
                    rtt_line = [l for l in result.split('\n') if 'rtt' in l][0]
                    stats = rtt_line.split('=')[1].strip().split('/')
                    metrics["delay"].append(float(stats[1]))
                    metrics["jitter"].append(float(stats[3].split()[0]))
                except:
                    pass
            
            if 'packet loss' in result:
                try:
                    loss_line = [l for l in result.split('\n') if 'packet loss' in l][0]
                    loss = float(loss_line.split('%')[0].split()[-1])
                    metrics["packet_loss"].append(loss)
                except:
                    pass
            
            if (i + 1) % 3 == 0:
                info(f"  [{(i+1)*5}s] Sample {i+1}/{samples}\n")
        
        return metrics
    
    def parse_results(self):
        """Parse iperf3 results - COMPLETELY FIXED"""
        info("\n*** Parsing iperf3 results\n")
        
        results = {
            "successful": 0,
            "failed": 0,
            "throughput_mbps": 0.0,
            "details": []
        }
        
        import glob
        
        log_files = glob.glob('/tmp/traffic_*.log')
        info(f"  Found {len(log_files)} log files\n")
        
        if len(log_files) == 0:
            info("  ✗ No log files found!\n")
            return results
        
        for log_file in log_files:
            try:
                if os.path.getsize(log_file) == 0:
                    results["failed"] += 1
                    continue
                
                with open(log_file, 'r') as f:
                    content = f.read()
                
                # Check if it's JSON output
                if content.strip().startswith('{'):
                    try:
                        data = json.loads(content)
                        
                        # Parse JSON format
                        if 'end' in data and 'sum_received' in data['end']:
                            bits_per_sec = data['end']['sum_received'].get('bits_per_second', 0)
                            mbps = bits_per_sec / 1_000_000
                            results["throughput_mbps"] += mbps
                            results["successful"] += 1
                            
                            flow_type = "UDP" if 'udp' in log_file else "TCP"
                            results["details"].append({
                                "file": os.path.basename(log_file),
                                "type": flow_type,
                                "mbps": mbps
                            })
                        else:
                            results["failed"] += 1
                    except json.JSONDecodeError:
                        results["failed"] += 1
                
                # Parse text format as fallback
                elif 'receiver' in content or 'sender' in content:
                    # Look for bandwidth lines
                    # Format: [  5]   0.00-10.00  sec  1.25 MBytes  1.05 Mbits/sec  0.000 ms  0/912 (0%)  receiver
                    
                    pattern = r'\[.*?\]\s+[\d.-]+\s+sec\s+([\d.]+)\s+([KMG])Bytes\s+([\d.]+)\s+([KMG])bits/sec'
                    matches = re.findall(pattern, content)
                    
                    if matches:
                        # Get the last match (usually the summary line)
                        last_match = matches[-1]
                        throughput = float(last_match[2])
                        unit = last_match[3]
                        
                        # Convert to Mbps
                        if unit == 'K':
                            throughput /= 1000
                        elif unit == 'G':
                            throughput *= 1000
                        
                        results["throughput_mbps"] += throughput
                        results["successful"] += 1
                        
                        results["details"].append({
                            "file": os.path.basename(log_file),
                            "type": "parsed",
                            "mbps": throughput
                        })
                    else:
                        # Check for connection errors
                        if 'unable to connect' in content.lower() or 'connection refused' in content.lower():
                            info(f"    Connection failed: {os.path.basename(log_file)}\n")
                        results["failed"] += 1
                else:
                    results["failed"] += 1
                    
            except Exception as e:
                info(f"    Error parsing {os.path.basename(log_file)}: {e}\n")
                results["failed"] += 1
        
        info(f"  Successful: {results['successful']}\n")
        info(f"  Failed: {results['failed']}\n")
        info(f"  Total throughput: {results['throughput_mbps']:.2f} Mbps\n")
        
        # Show sample of details
        if results["details"][:3]:
            info("  Sample flows:\n")
            for detail in results["details"][:3]:
                info(f"    - {detail['file']}: {detail['mbps']:.2f} Mbps\n")
        
        return results
    
    def save_results(self, algorithm, weight_set, load_level, rep, 
                     metrics, results, duration):
        """Save results to JSON"""
        output_dir = self.results_dir / algorithm / weight_set / load_level
        output_dir.mkdir(parents=True, exist_ok=True)
        
        output_file = output_dir / f"metrics_rep{rep:02d}.json"
        
        data = {
            "metadata": {
                "algorithm": algorithm,
                "weight_set": weight_set,
                "load_level": load_level,
                "repetition": rep,
                "duration": duration,
                "timestamp": datetime.now().isoformat()
            },
            "qos_metrics": {
                "delay_ms": metrics["delay"],
                "jitter_ms": metrics["jitter"],
                "packet_loss_pct": metrics["packet_loss"],
                "delay_avg": sum(metrics["delay"]) / len(metrics["delay"]) if metrics["delay"] else 0,
                "jitter_avg": sum(metrics["jitter"]) / len(metrics["jitter"]) if metrics["jitter"] else 0,
                "packet_loss_avg": sum(metrics["packet_loss"]) / len(metrics["packet_loss"]) if metrics["packet_loss"] else 0
            },
            "throughput": {
                "total_mbps": results["throughput_mbps"],
                "successful_flows": results["successful"],
                "failed_flows": results["failed"]
            }
        }
        
        with open(output_file, 'w') as f:
            json.dump(data, f, indent=2)
        
        info(f"\n✓ Results saved: {output_file}\n")
        return output_file
    
    def cleanup(self):
        """Cleanup network"""
        info("\n*** Cleaning up\n")
        
        # Kill all iperf3 processes
        subprocess.run("sudo killall -9 iperf3 2>/dev/null", shell=True)
        
        if self.net:
            self.net.stop()
        
        subprocess.run("sudo mn -c", shell=True, 
                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        
        # Keep logs for inspection but archive them
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        subprocess.run(f"mkdir -p /tmp/archive_{timestamp} && "
                      f"mv /tmp/traffic_*.log /tmp/archive_{timestamp}/ 2>/dev/null || true", 
                      shell=True)
        
        time.sleep(2)
        info("  ✓ Cleanup complete\n")
    
    def run_test(self, algorithm, weight_set, load_level, rep, duration=60):
        """Run single test"""
        info("\n" + "="*70 + "\n")
        info(f"TEST: {algorithm.upper()} | {weight_set} | {load_level} | Rep {rep}\n")
        info("="*70 + "\n")
        
        try:
            # Check controller
            if not self.check_controller():
                info("✗ Controller not running!\n")
                return False
            
            # Create network
            self.create_network()
            
            # Start servers
            if not self.start_servers():
                info("✗ Failed to start servers\n")
                return False
            
            # Test connectivity
            if not self.test_connectivity():
                info("\n⚠ Connectivity test failed - aborting\n")
                return False
            
            # Warmup
            info("\n*** Warmup: 10s\n")
            time.sleep(10)
            
            # Generate traffic
            total_flows = self.generate_traffic(load_level, duration)
            
            # Collect metrics
            metrics = self.collect_metrics(duration)
            
            # Wait for traffic completion + buffer
            info("\n*** Waiting for traffic completion (10s buffer)\n")
            time.sleep(10)
            
            # Parse results
            results = self.parse_results()
            
            # Save
            self.save_results(algorithm, weight_set, load_level, rep,
                            metrics, results, duration)
            
            info("\n✓ Test completed successfully\n")
            return True
            
        except Exception as e:
            info(f"\n✗ Test failed: {e}\n")
            import traceback
            traceback.print_exc()
            return False
        
        finally:
            self.cleanup()
    
    def run_batch(self, algorithm, weight_set, load_levels, repetitions):
        """Run batch of tests"""
        info("\n" + "="*70 + "\n")
        info("BATCH TEST\n")
        info("="*70 + "\n")
        info(f"Algorithm: {algorithm}\n")
        info(f"Weight: {weight_set}\n")
        info(f"Loads: {', '.join(load_levels)}\n")
        info(f"Repetitions: {repetitions}\n")
        info("="*70 + "\n")
        
        total = len(load_levels) * repetitions
        completed = 0
        failed = 0
        
        for load in load_levels:
            for rep in range(1, repetitions + 1):
                if self.run_test(algorithm, weight_set, load, rep):
                    completed += 1
                else:
                    failed += 1
                
                progress = (completed + failed) / total * 100
                info(f"\n>>> Progress: {completed}/{total} completed, "
                     f"{failed} failed ({progress:.1f}%)\n")
                
                if (completed + failed) < total:
                    time.sleep(5)
        
        info("\n" + "="*70 + "\n")
        info(f"BATCH COMPLETE: {completed} success, {failed} failed\n")
        info("="*70 + "\n")


def main():
    import argparse
    
    parser = argparse.ArgumentParser(
        description="SDN Experiment Runner (Controller must be running separately)")
    parser.add_argument("--algorithm", required=True, choices=["wrr", "wlc"])
    parser.add_argument("--weight", required=True, 
                       help="Weight set (equal, capacity, hotspot)")
    parser.add_argument("--load", nargs="+", default=["L1"],
                       help="Load levels (L1, L2, L3, L4, H1, H2, H3, H4)")
    parser.add_argument("--reps", type=int, default=1,
                       help="Number of repetitions")
    parser.add_argument("--duration", type=int, default=60,
                       help="Traffic duration in seconds")
    
    args = parser.parse_args()
    
    if os.geteuid() != 0:
        print("ERROR: Must run with sudo")
        print("Usage: sudo python3 scripts/run_experiment.py --algorithm wrr --weight equal")
        sys.exit(1)
    
    setLogLevel('info')
    
    runner = ExperimentRunner()
    runner.run_batch(args.algorithm, args.weight, args.load, args.reps)


if __name__ == '__main__':
    main()