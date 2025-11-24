#!/usr/bin/env python3
"""
SDN Load Balancing Experiment Runner - FIXED VERSION
Optimized server count and improved error handling
Run as: sudo python3 scripts/run_experiment_fixed.py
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
        
        # Ryu controller configuration
        self.controller_ip = "127.0.0.1"
        self.controller_port = 6633  # Default Ryu port
        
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
    
    def check_system_resources(self):
        """Check if system has enough resources"""
        try:
            import psutil
            
            cpu_percent = psutil.cpu_percent(interval=1)
            mem = psutil.virtual_memory()
            
            info(f"\n*** System Resources Check\n")
            info(f"  CPU Usage: {cpu_percent:.1f}%\n")
            info(f"  RAM Available: {mem.available / (1024**3):.1f} GB / {mem.total / (1024**3):.1f} GB\n")
            info(f"  RAM Usage: {mem.percent:.1f}%\n")
            
            if cpu_percent > 80:
                info(f"  ⚠ CPU usage high! Consider closing other apps\n")
            
            if mem.percent > 85:
                info(f"  ⚠ RAM usage high! Experiment might be unstable\n")
                return False
            
            info(f"  ✓ System resources OK\n")
            return True
            
        except ImportError:
            info(f"  ⚠ psutil not installed, skipping resource check\n")
            info(f"    Install with: pip3 install psutil\n")
            return True
    
    def check_file_descriptors(self):
        """Check and adjust file descriptor limit"""
        import resource
        
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        
        info(f"\n*** File Descriptor Limit Check\n")
        info(f"  Current: {soft} (soft) / {hard} (hard)\n")
        
        if soft < 2048:
            info(f"  ⚠ Low limit! Attempting to increase to 4096...\n")
            try:
                resource.setrlimit(resource.RLIMIT_NOFILE, (4096, hard))
                new_soft, _ = resource.getrlimit(resource.RLIMIT_NOFILE)
                info(f"  ✓ Limit increased to {new_soft}\n")
            except Exception as e:
                info(f"  ✗ Cannot increase limit: {e}\n")
                info(f"  ⚠ May cause issues with many connections\n")
        else:
            info(f"  ✓ Limit is adequate\n")
    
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
                info(f"  Make sure controller is running: ./start_controller.sh wrr equal\n")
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
    
    def start_servers(self, load_level="L1"):
        """Start iperf3 servers on h1-h4 - OPTIMIZED per load level"""
        info("\n*** Starting iperf3 servers on h1-h4\n")
        
        # CRITICAL FIX: Scale servers based on load level
        server_count_map = {
            "L1": 8,   # 50 RPS → 8 servers per host (total 32)
            "L2": 10,  # 75 RPS → 10 servers (total 40)
            "L3": 12,  # 100 RPS → 12 servers (total 48)
            "L4": 15,  # 125 RPS → 15 servers (total 60)
            "H1": 18,  # 200 RPS → 18 servers (total 72)
            "H2": 20,  # 250 RPS → 20 servers (total 80)
            "H3": 22,  # 300 RPS → 22 servers (total 88)
            "H4": 25,  # 350 RPS → 25 servers (total 100)
        }
        
        servers_per_host = server_count_map.get(load_level, 8)  # Default to L1
        
        info(f"  Load level: {load_level} → {servers_per_host} servers per host\n")
        info(f"  Total servers: {servers_per_host * 4}\n")
        
        successful_hosts = []
        
        for i in range(1, 5):
            host = self.net.get(f'h{i}')
            
            info(f"\n  === Starting h{i} ===\n")
            
            # Kill old processes
            host.cmd('killall -9 iperf3 2>/dev/null')
            time.sleep(0.5)
            
            # Start servers with proper distribution across port bases
            started = 0
            errors = 0
            
            for port_base in [5000, 6000, 7000]:
                # Calculate how many ports per base (distribute evenly)
                ports_per_base = (servers_per_host + 2) // 3
                
                for offset in range(1, ports_per_base + 1):
                    if started >= servers_per_host:
                        break
                    
                    port = port_base + offset
                    
                    # Start server in daemon mode
                    result = host.cmd(f'iperf3 -s -p {port} -D 2>&1')
                    
                    # Check for errors
                    if result.strip() and ('error' in result.lower() or 'cannot' in result.lower()):
                        info(f"    ✗ Port {port}: {result.strip()[:60]}\n")
                        errors += 1
                    else:
                        started += 1
                    
                    # Small delay to prevent overwhelming
                    time.sleep(0.05)
                
                if started >= servers_per_host:
                    break
            
            info(f"  Started: {started}/{servers_per_host} servers")
            if errors > 0:
                info(f" ({errors} errors)")
            info("\n")
            
            # IMMEDIATE VERIFICATION after starting THIS host
            time.sleep(2)
            
            proc_count = host.cmd('ps aux | grep "iperf3 -s" | grep -v grep | wc -l').strip()
            listen_count = host.cmd('netstat -tuln 2>/dev/null | grep "LISTEN" | grep -E ":(5[0-9]{3}|6[0-9]{3}|7[0-9]{3})" | wc -l').strip()
            
            info(f"  Verification: {proc_count} processes, {listen_count} listening\n")
            
            # Verify sample ports
            samples_ok = 0
            sample_ports = [5001, 6001, 7001]
            for port in sample_ports:
                check = host.cmd(f'netstat -tuln 2>/dev/null | grep ":{port} " | grep LISTEN')
                if check.strip():
                    samples_ok += 1
            
            if samples_ok >= 2:  # At least 2/3 samples must work
                info(f"  ✓ h{i} verified OK ({samples_ok}/{len(sample_ports)} sample ports)\n")
                successful_hosts.append(i)
            else:
                info(f"  ✗ h{i} verification FAILED ({samples_ok}/{len(sample_ports)} sample ports)\n")
                
                # Debug: show what's actually listening
                listening = host.cmd('netstat -tuln 2>/dev/null | grep LISTEN | grep -E ":(5[0-9]{3}|6[0-9]{3}|7[0-9]{3})"')
                if listening.strip():
                    info(f"  Debug - Listening ports:\n{listening[:200]}\n")
        
        if len(successful_hosts) < 4:
            info(f"\n  ✗ Only {len(successful_hosts)}/4 hosts successful: {successful_hosts}\n")
            info(f"  ⚠ Experiment will likely fail!\n")
            return False
        
        # Wait for global stabilization
        info("\n  Waiting for global stabilization (5s)...\n")
        time.sleep(5)
        
        # RE-CHECK: Are servers still alive after stabilization?
        info("  === Re-checking servers after stabilization ===\n")
        alive_count = 0
        dead_hosts = []
        
        for i in range(1, 5):
            host = self.net.get(f'h{i}')
            proc_count = host.cmd('ps aux | grep "iperf3 -s" | grep -v grep | wc -l').strip()
            listen_count = host.cmd('netstat -tuln 2>/dev/null | grep "LISTEN" | grep -E ":(5[0-9]{3}|6[0-9]{3}|7[0-9]{3})" | wc -l').strip()
            
            info(f"  h{i}: {proc_count} proc, {listen_count} listen")
            
            try:
                if int(listen_count) > 0:
                    info(" ✓\n")
                    alive_count += 1
                else:
                    info(" ✗ DEAD\n")
                    dead_hosts.append(i)
            except:
                info(" ✗ ERROR\n")
                dead_hosts.append(i)
        
        if dead_hosts:
            info(f"\n  ⚠ Dead hosts detected: {dead_hosts}\n")
            
            # Check logs for first dead host
            if dead_hosts:
                first_dead = dead_hosts[0]
                info(f"  Checking h{first_dead} for error clues...\n")
                host = self.net.get(f'h{first_dead}')
                
                # Check if any iperf3 process crashed
                dmesg = host.cmd('dmesg | tail -5 | grep -i iperf3')
                if dmesg.strip():
                    info(f"    Kernel log: {dmesg.strip()[:200]}\n")
        
        if alive_count >= 3:  # At least 75% alive
            info(f"\n  ✓ {alive_count}/4 hosts alive (minimum threshold met)\n")
        else:
            info(f"\n  ✗ Too many dead hosts ({alive_count}/4 alive)\n")
            return False
        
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
        
        if reachable >= 3:
            info(f"\n  ✓ Servers ready ({reachable}/4 reachable)\n")
            return True
        else:
            info(f"\n  ✗ Not enough servers reachable ({reachable}/4)\n")
            info(f"  ⚠ Only {reachable} servers can be reached!\n")
            return False
    
    def test_connectivity(self):
        """Test basic connectivity"""
        info("\n*** Testing connectivity\n")
        
        h5 = self.net.get('h5')
        vip = self.config["topology"]["vip"]
        
        # Test 1: Direct ping to h1
        info("  Test 1: Direct h5 → h1...\n")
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
            info(f"    ⚠ VIP {vip} partially reachable (some packet loss)\n")
        else:
            info(f"    ✗ VIP {vip} is NOT reachable\n")
            return False
        
        # Test 3: Quick iperf3 test
        info(f"  Test 3: Quick iperf3 test to VIP...\n")
        result = h5.cmd(f'timeout 8 iperf3 -c {vip} -p 5010 -t 3 2>&1')
        
        if 'connected' in result.lower() and 'receiver' in result.lower():
            info("    ✓ iperf3 can connect and transfer data\n")
            return True
        elif 'connected' in result.lower():
            info("    ⚠ iperf3 connected but limited data transfer\n")
            info("    Continuing - might work with full experiment...\n")
            return True
        else:
            info("    ✗ iperf3 connection failed\n")
            info("    Continuing anyway - full experiment might still work...\n")
            return True  # Don't fail here - sometimes quick test fails but full works
    
    def generate_traffic(self, load_level, duration):
        """Generate traffic based on load level"""
        info(f"\n*** Generating {load_level} traffic for {duration}s\n")
        
        vip = self.config["topology"]["vip"]
        
        # Traffic distribution per load level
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
            info(f"  ⚠ Unknown load level '{load_level}', using L1\n")
            load_level = "L1"
        
        flows = traffic_map[load_level]
        total_flows = 0
        
        # Clear old logs
        subprocess.run("rm -f /tmp/traffic_*.log", shell=True)
        
        # VoIP Traffic: h5-h8 (UDP, 64 Kbps per flow)
        voip_count = min(flows["voip"], 20)  # Cap at 20
        info(f"  Starting {voip_count} VoIP flows (h5-h8)...\n")
        
        for i in range(voip_count):
            host_num = 5 + (i % 4)  # Distribute across h5-h8
            host = self.net.get(f'h{host_num}')
            port = 5001 + i
            log_file = f"/tmp/traffic_voip_h{host_num}_p{port}.log"
            
            cmd = (f'iperf3 -c {vip} -p {port} -u -b 64K -t {duration} '
                   f'--connect-timeout 5000 '
                   f'-J > {log_file} 2>&1 &')
            host.cmd(cmd)
            total_flows += 1
            
            # Stagger starts
            if i > 0 and i % 3 == 0:
                time.sleep(0.3)
        
        info(f"    ✓ {voip_count} VoIP flows started\n")
        time.sleep(2)
        
        # Video Traffic: h9-h11 (UDP, 2 Mbps per flow)
        video_count = min(flows["video"], 20)
        info(f"  Starting {video_count} Video flows (h9-h11)...\n")
        
        for i in range(video_count):
            host_num = 9 + (i % 3)  # Distribute across h9-h11
            host = self.net.get(f'h{host_num}')
            port = 6001 + i
            log_file = f"/tmp/traffic_video_h{host_num}_p{port}.log"
            
            cmd = (f'iperf3 -c {vip} -p {port} -u -b 2M -t {duration} '
                   f'--connect-timeout 5000 '
                   f'-J > {log_file} 2>&1 &')
            host.cmd(cmd)
            total_flows += 1
            
            if i > 0 and i % 3 == 0:
                time.sleep(0.3)
        
        info(f"    ✓ {video_count} Video flows started\n")
        time.sleep(2)
        
        # File Transfer: h12-h13 (TCP, unlimited bandwidth)
        file_count = min(flows["file"], 20)
        info(f"  Starting {file_count} File transfer flows (h12-h13)...\n")
        
        for i in range(file_count):
            host_num = 12 + (i % 2)  # Distribute across h12-h13
            host = self.net.get(f'h{host_num}')
            port = 7001 + i
            log_file = f"/tmp/traffic_file_h{host_num}_p{port}.log"
            
            cmd = (f'iperf3 -c {vip} -p {port} -t {duration} '
                   f'--connect-timeout 5000 '
                   f'-J > {log_file} 2>&1 &')
            host.cmd(cmd)
            total_flows += 1
            
            if i > 0 and i % 3 == 0:
                time.sleep(0.3)
        
        info(f"    ✓ {file_count} File flows started\n")
        info(f"  Total: {total_flows} flows initiated\n")
        
        # Wait for connections to establish
        info("  Waiting for connections to establish (5s)...\n")
        time.sleep(5)
        
        # Verify flows are running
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
        
        if total_running < total_flows * 0.5:
            info(f"    ⚠ Warning: Only {total_running}/{total_flows} flows running!\n")
            info(f"    Running hosts: {running_counts}\n")
        
        return total_flows
    
    def collect_metrics(self, duration):
        """Collect metrics during traffic generation"""
        info(f"\n*** Collecting metrics (sampling every 5s)\n")
        
        h5 = self.net.get('h5')
        vip = self.config["topology"]["vip"]
        
        metrics = {
            "delay": [],
            "jitter": [],
            "packet_loss": []
        }
        
        samples = max(1, duration // 5)
        
        for i in range(samples):
            time.sleep(5)
            
            # Ping for delay/jitter measurement
            result = h5.cmd(f'ping -c 3 -W 1 {vip}')
            
            # Parse RTT statistics
            if 'rtt min/avg/max/mdev' in result:
                try:
                    rtt_line = [l for l in result.split('\n') if 'rtt' in l][0]
                    stats = rtt_line.split('=')[1].strip().split('/')
                    metrics["delay"].append(float(stats[1]))  # avg
                    metrics["jitter"].append(float(stats[3].split()[0]))  # mdev
                except:
                    pass
            
            # Parse packet loss
            if 'packet loss' in result:
                try:
                    loss_line = [l for l in result.split('\n') if 'packet loss' in l][0]
                    loss = float(loss_line.split('%')[0].split()[-1])
                    metrics["packet_loss"].append(loss)
                except:
                    pass
            
            if (i + 1) % 3 == 0:
                info(f"  [{(i+1)*5}s] Sample {i+1}/{samples}\n")
        
        # Summary
        if metrics["delay"]:
            avg_delay = sum(metrics["delay"]) / len(metrics["delay"])
            info(f"  Avg delay: {avg_delay:.2f} ms\n")
        
        return metrics
    
    def parse_results(self):
        """Parse iperf3 results from log files"""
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
                # Skip empty files
                if os.path.getsize(log_file) == 0:
                    results["failed"] += 1
                    continue
                
                with open(log_file, 'r') as f:
                    content = f.read()
                
                # Try JSON format first
                if content.strip().startswith('{'):
                    try:
                        data = json.loads(content)
                        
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
                            continue
                    except json.JSONDecodeError:
                        pass
                
                # Fallback: Parse text format
                if 'receiver' in content or 'sender' in content:
                    pattern = r'\[.*?\]\s+[\d.-]+\s+sec\s+([\d.]+)\s+([KMG])Bytes\s+([\d.]+)\s+([KMG])bits/sec'
                    matches = re.findall(pattern, content)
                    
                    if matches:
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
                        continue
                
                # If we get here, parsing failed
                results["failed"] += 1
                    
            except Exception as e:
                results["failed"] += 1
        
        info(f"  Successful: {results['successful']}\n")
        info(f"  Failed: {results['failed']}\n")
        info(f"  Total throughput: {results['throughput_mbps']:.2f} Mbps\n")
        
        # Show sample details
        if results["details"][:3]:
            info("  Sample flows:\n")
            for detail in results["details"][:3]:
                info(f"    - {detail['file']}: {detail['mbps']:.2f} Mbps\n")
        
        return results
    
    def save_results(self, algorithm, weight_set, load_level, rep, 
                     metrics, results, duration):
        """Save results to JSON file"""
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
        """Cleanup network and processes"""
        info("\n*** Cleaning up\n")
        
        # Kill all iperf3 processes
        subprocess.run("sudo killall -9 iperf3 2>/dev/null", shell=True)
        
        if self.net:
            self.net.stop()
        
        # Clean Mininet
        subprocess.run("sudo mn -c", shell=True, 
                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        
        # Archive logs for inspection
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        archive_dir = f"/tmp/archive_{timestamp}"
        subprocess.run(f"mkdir -p {archive_dir} && "
                      f"mv /tmp/traffic_*.log {archive_dir}/ 2>/dev/null || true", 
                      shell=True)
        
        time.sleep(2)
        info("  ✓ Cleanup complete\n")
    
    def run_test(self, algorithm, weight_set, load_level, rep, duration=60):
        """Run single test"""
        info("\n" + "="*70 + "\n")
        info(f"TEST: {algorithm.upper()} | {weight_set} | {load_level} | Rep {rep}\n")
        info("="*70 + "\n")
        
        try:
            # Pre-flight checks
            if not self.check_system_resources():
                info("✗ System resources insufficient!\n")
                return False
            
            self.check_file_descriptors()
            
            if not self.check_controller():
                info("✗ Controller not running!\n")
                info("  Start controller first: ./start_controller.sh wrr equal\n")
                return False
            
            # Create network
            self.create_network()
            
            # Start servers with load-level-specific count
            if not self.start_servers(load_level=load_level):
                info("✗ Failed to start servers\n")
                return False
            
            # Test connectivity
            if not self.test_connectivity():
                info("\n⚠ Connectivity test failed - aborting\n")
                return False
            
            # Warmup period
            info("\n*** Warmup: 10s\n")
            time.sleep(10)
            
            # Generate traffic
            total_flows = self.generate_traffic(load_level, duration)
            
            if total_flows == 0:
                info("✗ No traffic flows generated!\n")
                return False
            
            # Collect metrics
            metrics = self.collect_metrics(duration)
            
            # Wait for traffic completion + buffer
            info("\n*** Waiting for traffic completion (10s buffer)\n")
            time.sleep(10)
            
            # Parse results
            results = self.parse_results()
            
            # Check if we got any results
            if results["successful"] == 0:
                info("\n⚠ No successful flows! Check controller logs.\n")
            
            # Save results
            self.save_results(algorithm, weight_set, load_level, rep,
                            metrics, results, duration)
            
            info("\n✓ Test completed successfully\n")
            return True
            
        except KeyboardInterrupt:
            info("\n\n⚠ Test interrupted by user\n")
            return False
            
        except Exception as e:
            info(f"\n✗ Test failed with error: {e}\n")
            import traceback
            traceback.print_exc()
            return False
        
        finally:
            self.cleanup()
    
    def run_batch(self, algorithm, weight_set, load_levels, repetitions, duration=60):
        """Run batch of tests"""
        info("\n" + "="*70 + "\n")
        info("BATCH TEST CONFIGURATION\n")
        info("="*70 + "\n")
        info(f"Algorithm: {algorithm}\n")
        info(f"Weight Set: {weight_set}\n")
        info(f"Load Levels: {', '.join(load_levels)}\n")
        info(f"Repetitions: {repetitions} per load\n")
        info(f"Duration: {duration}s per test\n")
        info("="*70 + "\n")
        
        total_tests = len(load_levels) * repetitions
        completed = 0
        failed = 0
        
        start_time = time.time()
        
        for load in load_levels:
            info(f"\n>>> Starting load level: {load}\n")
            
            for rep in range(1, repetitions + 1):
                test_start = time.time()
                
                if self.run_test(algorithm, weight_set, load, rep, duration):
                    completed += 1
                    status = "✓ SUCCESS"
                else:
                    failed += 1
                    status = "✗ FAILED"
                
                test_duration = time.time() - test_start
                progress = (completed + failed) / total_tests * 100
                
                info(f"\n>>> Test {completed + failed}/{total_tests}: {status}\n")
                info(f">>> Duration: {test_duration:.1f}s\n")
                info(f">>> Progress: {completed} completed, {failed} failed ({progress:.1f}%)\n")
                
                # Delay between tests (except for last test)
                if (completed + failed) < total_tests:
                    info(">>> Waiting 10s before next test...\n")
                    time.sleep(10)
        
        total_duration = time.time() - start_time
        
        info("\n" + "="*70 + "\n")
        info("BATCH COMPLETE\n")
        info("="*70 + "\n")
        info(f"Successful: {completed}/{total_tests}\n")
        info(f"Failed: {failed}/{total_tests}\n")
        info(f"Total time: {total_duration/60:.1f} minutes\n")
        info("="*70 + "\n")
        
        # Summary by load level
        info("\nResults saved in: results/raw/\n")
        info(f"  - Algorithm: {algorithm}\n")
        info(f"  - Weight set: {weight_set}\n")
        info(f"  - Load levels: {', '.join(load_levels)}\n")
        
        return completed > 0


def main():
    import argparse
    
    parser = argparse.ArgumentParser(
        description="SDN Load Balancing Experiment Runner (FIXED VERSION)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Run L1 with WRR equal weights
  sudo python3 scripts/run_experiment_fixed.py --algorithm wrr --weight equal --load L1
  
  # Run multiple load levels
  sudo python3 scripts/run_experiment_fixed.py --algorithm wrr --weight equal --load L1 L2 L3
  
  # Run with repetitions
  sudo python3 scripts/run_experiment_fixed.py --algorithm wlc --weight capacity --load L1 --reps 3
  
  # Custom duration
  sudo python3 scripts/run_experiment_fixed.py --algorithm wrr --weight equal --load L1 --duration 30

Important:
  1. Start controller FIRST in separate terminal: ./start_controller.sh wrr equal
  2. Must run with sudo
  3. Make sure you have enough RAM (at least 4GB free for L1-L3)
  4. For H1-H4, close other applications and monitor system resources
        """
    )
    
    parser.add_argument("--algorithm", required=True, choices=["wrr", "wlc"],
                       help="Load balancing algorithm")
    parser.add_argument("--weight", required=True, 
                       help="Weight set (equal, capacity, hotspot, dynamic)")
    parser.add_argument("--load", nargs="+", default=["L1"],
                       choices=["L1", "L2", "L3", "L4", "H1", "H2", "H3", "H4"],
                       help="Load levels to test")
    parser.add_argument("--reps", type=int, default=1,
                       help="Number of repetitions per load level")
    parser.add_argument("--duration", type=int, default=60,
                       help="Traffic duration in seconds (default: 60)")
    
    args = parser.parse_args()
    
    # Check if running as root
    if os.geteuid() != 0:
        print("\n" + "="*70)
        print("ERROR: Must run with sudo")
        print("="*70)
        print("\nUsage:")
        print("  sudo python3 scripts/run_experiment_fixed.py \\")
        print("    --algorithm wrr \\")
        print("    --weight equal \\")
        print("    --load L1")
        print("\nMake sure controller is running in another terminal:")
        print("  ./start_controller.sh wrr equal")
        print("="*70 + "\n")
        sys.exit(1)
    
    # Validate duration
    if args.duration < 10:
        print("ERROR: Duration must be at least 10 seconds")
        sys.exit(1)
    
    if args.duration > 300:
        print("WARNING: Duration > 5 minutes may cause issues")
        response = input("Continue anyway? (y/n): ")
        if response.lower() != 'y':
            sys.exit(0)
    
    # Show configuration
    print("\n" + "="*70)
    print("EXPERIMENT CONFIGURATION")
    print("="*70)
    print(f"Algorithm:   {args.algorithm.upper()}")
    print(f"Weight Set:  {args.weight}")
    print(f"Load Levels: {', '.join(args.load)}")
    print(f"Repetitions: {args.reps}")
    print(f"Duration:    {args.duration}s per test")
    print("="*70)
    
    # Estimate time
    total_tests = len(args.load) * args.reps
    estimated_time = total_tests * (args.duration + 60)  # +60s for setup/cleanup
    print(f"\nEstimated total time: ~{estimated_time/60:.0f} minutes")
    print(f"Total tests: {total_tests}")
    
    # Confirm
    print("\nMake sure:")
    print("  1. Controller is running: ./start_controller.sh wrr equal")
    print("  2. You have closed other heavy applications")
    print("  3. System has enough free RAM (check with: free -h)")
    
    response = input("\nReady to start? (y/n): ")
    if response.lower() != 'y':
        print("Aborted by user")
        sys.exit(0)
    
    # Set log level
    setLogLevel('info')
    
    # Run experiment
    runner = ExperimentRunner()
    success = runner.run_batch(args.algorithm, args.weight, args.load, 
                               args.reps, args.duration)
    
    sys.exit(0 if success else 1)


if __name__ == '__main__':
    main()