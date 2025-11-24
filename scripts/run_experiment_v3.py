#!/usr/bin/env python3
"""
SDN Load Balancing Experiment Runner V3 - COMPLETE VERSION
============================================================
Features:
- 7 Metrics: Throughput, Delay, Jitter, Packet Loss, CPU, Response Time, Fairness
- 3 Traffic Mixes: Fixed, Realistic, Balanced
- Per-flow tracking
- Integration with metrics_collector.py
- Enhanced JSON output with fairness analysis

Author: Research Team
Version: 3.0
Date: November 2024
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
import random
from datetime import datetime
from pathlib import Path
from collections import defaultdict

sys.path.append('topology')
from fattree_k4 import FatTreeK4Topo


class ExperimentRunnerV3:
    def __init__(self, config_file="config/scenarios.json"):
        self.config = self.load_config(config_file)
        self.net = None
        self.results_dir = Path("results/raw")
        self.results_dir.mkdir(parents=True, exist_ok=True)
        
        self.controller_ip = "127.0.0.1"
        self.controller_port = 6633
        
        # Traffic profiles
        self.traffic_profiles = {
            'voip': {'bw_mbps': 0.064, 'protocol': 'udp'},
            'video': {'bw_mbps': 4.0, 'protocol': 'udp'},
            'file': {'bw_mbps': 10.0, 'protocol': 'tcp'},
            'web': {'bw_mbps': 2.0, 'protocol': 'tcp'}
        }
        
        # Metrics collector process
        self.metrics_collector = None
        
    def load_config(self, config_file):
        try:
            with open(config_file, 'r') as f:
                return json.load(f)
        except:
            return {
                "topology": {"vip": "10.0.0.100"},
                "experiment": {"duration": 60}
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
                info(f"  ⚠ CPU usage high!\n")
            
            if mem.percent > 85:
                info(f"  ⚠ RAM usage high!\n")
                return False
            
            info(f"  ✓ System resources OK\n")
            return True
            
        except ImportError:
            info(f"  ⚠ psutil not installed, skipping resource check\n")
            return True
    
    def check_file_descriptors(self):
        """Check and adjust file descriptor limit"""
        import resource
        
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        
        info(f"\n*** File Descriptor Limit\n")
        info(f"  Current: {soft} (soft) / {hard} (hard)\n")
        
        if soft < 4096:
            info(f"  Increasing to 4096...\n")
            try:
                resource.setrlimit(resource.RLIMIT_NOFILE, (4096, hard))
                info(f"  ✓ Limit increased\n")
            except:
                info(f"  ✗ Cannot increase limit\n")
        else:
            info(f"  ✓ Limit adequate\n")
    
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
                info(f"  ✓ Controller listening on port {self.controller_port}\n")
                return True
            else:
                info(f"  ✗ Cannot connect to port {self.controller_port}\n")
                info(f"  Start controller: ./start_controller.sh wrr equal\n")
                return False
        except Exception as e:
            info(f"  ✗ Connection error: {e}\n")
            sock.close()
            return False
    
    def create_network(self):
        """Create and start Mininet network"""
        info("\n*** Creating Fat-Tree topology (k=4)\n")
        
        topo = FatTreeK4Topo()
        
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
        
        info(f"  Controller: {self.controller_ip}:{self.controller_port}\n")
        
        self.net.start()
        info("*** Waiting for switches to connect (15s)...\n")
        time.sleep(15)
        
        connected = sum(1 for sw in self.net.switches if sw.connected())
        
        info(f"  {connected}/{len(self.net.switches)} switches connected\n")
        
        if connected < len(self.net.switches):
            info("  ⚠ Not all switches connected!\n")
        else:
            info("  ✓ All switches connected\n")
        
        return True
    
    def get_server_count_for_load(self, load_level):
        """Get optimal server count based on load level"""
        server_map = {
            "L1": 8, "L2": 10, "L3": 12,
            "L4": 15, "H1": 18, "H2": 20,
            "H3": 22, "H4": 25
        }
        return server_map.get(load_level, 8)
    
    def start_servers(self, load_level="L1"):
        """Start iperf3 servers on h1-h4"""
        info("\n*** Starting iperf3 servers on h1-h4\n")
        
        servers_per_host = self.get_server_count_for_load(load_level)
        
        info(f"  Load: {load_level} → {servers_per_host} servers per host\n")
        info(f"  Total: {servers_per_host * 4} servers\n")
        
        successful = []
        
        for i in range(1, 5):
            host = self.net.get(f'h{i}')
            
            info(f"\n  === h{i} ===\n")
            
            host.cmd('killall -9 iperf3 2>/dev/null')
            time.sleep(0.5)
            
            started = 0
            for port_base in [5000, 6000, 7000]:
                ports_per_base = (servers_per_host + 2) // 3
                
                for offset in range(1, ports_per_base + 1):
                    if started >= servers_per_host:
                        break
                    
                    port = port_base + offset
                    log_file = f'/tmp/iperf3_srv_h{i}_p{port}.log'
                    
                    # Start server with proper output redirection
                    cmd = f'iperf3 -s -p {port} > {log_file} 2>&1 &'
                    host.cmd(cmd)
                    
                    # CRITICAL: Wait for process to initialize
                    time.sleep(0.2)  # 200ms - same as working diagnostic
                    
                    # Verify it started
                    check = host.cmd(f'netstat -tuln 2>/dev/null | grep ":{port} " | grep LISTEN')
                    if check.strip():
                        started += 1
                    else:
                        info(f"    ✗ Port {port} failed\n")
                
                if started >= servers_per_host:
                    break
                
                if started >= servers_per_host:
                    break
            
            info(f"  Started: {started} servers\n")
            
            # CRITICAL: Wait longer for process stabilization
            time.sleep(2)
            
            proc_count = host.cmd('ps aux | grep "iperf3 -s" | grep -v grep | wc -l').strip()
            listen_count = host.cmd('netstat -tuln 2>/dev/null | grep LISTEN | grep -E ":(5[0-9]{3}|6[0-9]{3}|7[0-9]{3})" | wc -l').strip()
            
            info(f"  Verify: {proc_count} proc, {listen_count} listen\n")
            
            samples = [5001, 6001, 7001]
            samples_ok = sum(1 for p in samples if host.cmd(f'netstat -tuln 2>/dev/null | grep ":{p} "').strip())
            
            if samples_ok >= 2:
                info(f"  ✓ h{i} OK ({samples_ok}/3)\n")
                successful.append(i)
            else:
                info(f"  ✗ h{i} FAILED ({samples_ok}/3)\n")
        
        if len(successful) < 4:
            info(f"\n  ✗ Only {len(successful)}/4 OK: {successful}\n")
            return False
        
        # CRITICAL: Longer stabilization time
        info("\n  Stabilizing (10s)...\n")
        time.sleep(10)
        
        info("  === Re-check ===\n")
        alive = 0
        for i in range(1, 5):
            host = self.net.get(f'h{i}')
            listen = host.cmd('netstat -tuln 2>/dev/null | grep LISTEN | grep -E ":(5[0-9]{3}|6[0-9]{3}|7[0-9]{3})" | wc -l').strip()
            
            try:
                if int(listen) > 0:
                    info(f"  h{i}: ✓\n")
                    alive += 1
                else:
                    info(f"  h{i}: ✗\n")
            except:
                info(f"  h{i}: ✗\n")
        
        if alive >= 3:
            info(f"\n  ✓ {alive}/4 alive\n")
        else:
            info(f"\n  ✗ Too few alive ({alive}/4)\n")
            return False
        
        # Connectivity test
        info("  === Connectivity ===\n")
        h5 = self.net.get('h5')
        
        tests = [
            ("10.0.0.1", 5001, "h1:5001"),
            ("10.0.0.2", 6001, "h2:6001"),
            ("10.0.0.3", 7001, "h3:7001"),
            ("10.0.0.4", 5001, "h4:5001"),
        ]
        
        reachable = 0
        for ip, port, label in tests:
            result = h5.cmd(f'timeout 2 nc -zv {ip} {port} 2>&1')
            if any(x in result for x in ['succeeded', 'open', 'Connected']):
                info(f"  ✓ {label}\n")
                reachable += 1
            else:
                info(f"  ✗ {label}\n")
        
        if reachable >= 3:
            info(f"\n  ✓ Ready ({reachable}/4)\n")
            return True
        else:
            info(f"\n  ✗ Not enough ({reachable}/4)\n")
            return False
    
    def test_connectivity(self):
        """Test basic connectivity"""
        info("\n*** Testing connectivity\n")
        
        h5 = self.net.get('h5')
        vip = self.config["topology"]["vip"]
        
        info("  Test 1: h5 → h1...\n")
        result = h5.cmd('ping -c 3 -W 2 10.0.0.1')
        if '0% packet loss' in result or '1 received' in result:
            info("    ✓ Direct OK\n")
        else:
            info("    ✗ Direct FAILED\n")
            return False
        
        info(f"  Test 2: VIP {vip}...\n")
        result = h5.cmd(f'ping -c 5 -W 3 {vip}')
        
        if '0% packet loss' in result:
            info(f"    ✓ VIP fully reachable\n")
        elif 'received' in result:
            info(f"    ⚠ VIP partially reachable\n")
        else:
            info(f"    ✗ VIP NOT reachable\n")
            return False
        
        info(f"  Test 3: iperf3 to VIP...\n")
        result = h5.cmd(f'timeout 8 iperf3 -c {vip} -p 5010 -t 3 2>&1')
        
        if 'connected' in result.lower():
            info("    ✓ iperf3 OK\n")
            return True
        else:
            info("    ⚠ iperf3 issue (continuing...)\n")
            return True
    
    def assign_traffic_mix(self, num_clients, mix_type):
        """Assign traffic types to clients based on mix"""
        if mix_type == 'fixed':
            # Fixed host-based assignment
            mapping = {}
            for i in range(num_clients):
                client_id = i + 5  # h5-h16
                if 5 <= client_id <= 8:
                    mapping[client_id] = 'voip'
                elif 9 <= client_id <= 11:
                    mapping[client_id] = 'video'
                elif 12 <= client_id <= 13:
                    mapping[client_id] = 'file'
                else:
                    mapping[client_id] = 'web'
            return mapping
        
        elif mix_type == 'realistic':
            # 10% VoIP, 55% Video, 15% File, 20% Web
            voip_n = max(1, round(num_clients * 0.10))
            video_n = max(1, round(num_clients * 0.55))
            file_n = max(1, round(num_clients * 0.15))
            web_n = num_clients - voip_n - video_n - file_n
            
        elif mix_type == 'balanced':
            # 25% each
            each = num_clients // 4
            voip_n = video_n = file_n = web_n = each
            remainder = num_clients - (each * 4)
            web_n += remainder
        
        else:
            raise ValueError(f"Unknown mix type: {mix_type}")
        
        # Create shuffled assignment
        types = ['voip'] * voip_n + ['video'] * video_n + ['file'] * file_n + ['web'] * web_n
        random.shuffle(types)
        
        mapping = {}
        for i in range(min(num_clients, len(types))):
            mapping[i + 5] = types[i]
        
        return mapping
    
    def generate_traffic(self, load_level, mix_type, duration):
        """Generate traffic based on load and mix"""
        info(f"\n*** Generating {load_level} traffic ({mix_type} mix, {duration}s)\n")
        
        vip = self.config["topology"]["vip"]
        
        # Define client counts per load
        client_counts = {
            "L1": 12, "L2": 16, "L3": 22,
            "L4": 28, "H1": 38, "H2": 47
        }
        
        num_clients = client_counts.get(load_level, 12)
        
        # Assign traffic types
        traffic_assignment = self.assign_traffic_mix(num_clients, mix_type)
        
        # Show distribution
        counts = defaultdict(int)
        for t in traffic_assignment.values():
            counts[t] += 1
        
        info('\n  Traffic Distribution:\n')
        for ttype in ['voip', 'video', 'file', 'web']:
            if counts[ttype] > 0:
                bw = self.traffic_profiles[ttype]['bw_mbps']
                info(f"    {ttype:8s}: {counts[ttype]:2d} × {bw:5.2f} Mbps\n")
        
        # Clear old logs
        subprocess.run("rm -f /tmp/traffic_*.log", shell=True)
        
        # Start traffic flows
        flow_details = []
        total_started = 0
        
        for client_id, ttype in sorted(traffic_assignment.items()):
            host = self.net.get(f'h{client_id}')
            profile = self.traffic_profiles[ttype]
            
            port = 5000 + client_id * 10 + (total_started % 10)
            log_file = f"/tmp/traffic_{ttype}_h{client_id}_p{port}.log"
            
            bw = profile['bw_mbps']
            proto = profile['protocol']
            
            if proto == 'udp':
                cmd = (f'iperf3 -c {vip} -p {port} -u -b {bw}M -t {duration} '
                       f'--connect-timeout 5000 -J > {log_file} 2>&1 &')
            else:
                cmd = (f'iperf3 -c {vip} -p {port} -t {duration} '
                       f'--connect-timeout 5000 -J > {log_file} 2>&1 &')
            
            host.cmd(cmd)
            
            flow_details.append({
                'flow_id': f'h{client_id}_{ttype}_{port}',
                'client': f'h{client_id}',
                'client_ip': f'10.0.0.{client_id}',
                'traffic_type': ttype,
                'target_bw_mbps': bw,
                'port': port,
                'protocol': proto,
                'log_file': log_file
            })
            
            total_started += 1
            
            if total_started > 0 and total_started % 5 == 0:
                time.sleep(0.5)
        
        info(f"  Total flows: {total_started}\n")
        
        info("  Waiting for connections (5s)...\n")
        time.sleep(5)
        
        # Verify running
        running = 0
        for client_id in range(5, 5 + num_clients):
            host = self.net.get(f'h{client_id}')
            count = host.cmd('ps aux | grep "iperf3 -c" | grep -v grep | wc -l').strip()
            try:
                running += int(count)
            except:
                pass
        
        info(f"  ✓ Verified: {running}/{total_started} running\n")
        
        if running < total_started * 0.5:
            info(f"    ⚠ Many flows failed!\n")
        
        return total_started, flow_details
    
    def start_metrics_collector(self, duration, output_file, vip):
        """Start metrics collector as subprocess"""
        info("\n*** Starting metrics collector\n")
        
        cmd = [
            'python3', 'monitoring/metrics_collector.py',
            '--duration', str(duration),
            '--output', output_file,
            '--vip', vip,
            '--interval', '1.0'
        ]
        
        try:
            self.metrics_collector = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE
            )
            info(f"  ✓ Collector started (PID: {self.metrics_collector.pid})\n")
            return True
        except Exception as e:
            info(f"  ✗ Failed to start: {e}\n")
            return False
    
    def collect_metrics_inline(self, duration, vip):
        """Collect metrics inline (fallback if metrics_collector fails)"""
        info(f"\n*** Collecting metrics ({duration}s)\n")
        
        h5 = self.net.get('h5')
        
        metrics = {
            "delay": [],
            "jitter": [],
            "packet_loss": [],
            "response_time": [],
            "cpu_utilization": []
        }
        
        samples = max(1, duration // 5)
        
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
            
            # Response time (simple TCP connect)
            start = time.time()
            result = h5.cmd(f'timeout 3 nc -zv {vip} 5001 2>&1')
            elapsed = (time.time() - start) * 1000
            
            if any(x in result for x in ['succeeded', 'open', 'Connected']):
                metrics["response_time"].append(elapsed)
            
            # CPU (system-wide approximation)
            try:
                import psutil
                metrics["cpu_utilization"].append(psutil.cpu_percent(interval=0.1))
            except:
                pass
            
            if (i + 1) % 3 == 0:
                info(f"  [{(i+1)*5}s] Sample {i+1}/{samples}\n")
        
        return metrics
    
    def parse_flow_results(self, flow_details):
        """Parse iperf3 results for each flow"""
        info("\n*** Parsing flow results\n")
        
        results = {
            "successful": 0,
            "failed": 0,
            "total_throughput_mbps": 0.0,
            "flow_results": []
        }
        
        for flow in flow_details:
            log_file = flow['log_file']
            
            if not os.path.exists(log_file) or os.path.getsize(log_file) == 0:
                results["failed"] += 1
                flow_result = flow.copy()
                flow_result['actual_throughput_mbps'] = 0.0
                flow_result['success'] = False
                results["flow_results"].append(flow_result)
                continue
            
            try:
                with open(log_file, 'r') as f:
                    content = f.read()
                
                throughput = 0.0
                
                # Try JSON format
                if content.strip().startswith('{'):
                    try:
                        data = json.loads(content)
                        if 'end' in data and 'sum_received' in data['end']:
                            bits_per_sec = data['end']['sum_received'].get('bits_per_second', 0)
                            throughput = bits_per_sec / 1_000_000
                    except:
                        pass
                
                # Fallback: parse text
                if throughput == 0:
                    pattern = r'([\d.]+)\s+([KMG])bits/sec'
                    matches = re.findall(pattern, content)
                    if matches:
                        last = matches[-1]
                        throughput = float(last[0])
                        unit = last[1]
                        if unit == 'K':
                            throughput /= 1000
                        elif unit == 'G':
                            throughput *= 1000
                
                if throughput > 0:
                    results["successful"] += 1
                    results["total_throughput_mbps"] += throughput
                else:
                    results["failed"] += 1
                
                flow_result = flow.copy()
                flow_result['actual_throughput_mbps'] = round(throughput, 4)
                flow_result['normalized_throughput'] = round(throughput / flow['target_bw_mbps'], 4) if flow['target_bw_mbps'] > 0 else 0
                flow_result['success'] = throughput > 0
                results["flow_results"].append(flow_result)
                
            except Exception as e:
                results["failed"] += 1
                flow_result = flow.copy()
                flow_result['actual_throughput_mbps'] = 0.0
                flow_result['success'] = False
                results["flow_results"].append(flow_result)
        
        info(f"  Successful: {results['successful']}\n")
        info(f"  Failed: {results['failed']}\n")
        info(f"  Total throughput: {results['total_throughput_mbps']:.2f} Mbps\n")
        
        return results
    
    def calculate_jains_fairness(self, values):
        """Calculate Jain's Fairness Index"""
        if not values or len(values) < 2:
            return 1.0
        
        n = len(values)
        sum_x = sum(values)
        sum_x2 = sum(x**2 for x in values)
        
        if sum_x2 == 0:
            return 1.0
        
        fairness = (sum_x ** 2) / (n * sum_x2)
        return fairness
    
    def calculate_fairness_metrics(self, flow_results):
        """Calculate client and server fairness"""
        info("\n*** Calculating fairness\n")
        
        # Client fairness (based on normalized throughput)
        successful_flows = [f for f in flow_results if f['success']]
        
        if not successful_flows:
            info("  ✗ No successful flows\n")
            return {
                "client_fairness": 0.0,
                "server_fairness": 0.0,
                "per_type_fairness": {}
            }
        
        normalized_throughputs = [f['normalized_throughput'] for f in successful_flows]
        client_fairness = self.calculate_jains_fairness(normalized_throughputs)
        
        info(f"  Client Fairness: {client_fairness:.4f}\n")
        
        # Per traffic type fairness
        per_type = defaultdict(list)
        for f in successful_flows:
            per_type[f['traffic_type']].append(f['normalized_throughput'])
        
        per_type_fairness = {}
        for ttype, values in per_type.items():
            if len(values) >= 2:
                per_type_fairness[ttype] = self.calculate_jains_fairness(values)
        
        # Server fairness (from connection logs if available)
        server_fairness = self.calculate_server_fairness()
        
        info(f"  Server Fairness: {server_fairness:.4f}\n")
        
        return {
            "client_fairness": round(client_fairness, 6),
            "server_fairness": round(server_fairness, 6),
            "per_type_fairness": {k: round(v, 6) for k, v in per_type_fairness.items()}
        }
    
    def calculate_server_fairness(self):
        """Calculate server load fairness from connection logs"""
        try:
            # Try to read controller connection log
            for algo in ['wrr', 'wlc']:
                log_file = f'results/raw/{algo}/connections.txt'
                if os.path.exists(log_file):
                    with open(log_file, 'r') as f:
                        lines = f.readlines()
                    
                    if len(lines) < 2:
                        continue
                    
                    # Count connections per server (last 100 lines)
                    server_counts = defaultdict(int)
                    for line in lines[-100:]:
                        parts = line.strip().split(',')
                        if len(parts) >= 5:
                            server = parts[4]
                            server_counts[server] += 1
                    
                    if server_counts:
                        counts = list(server_counts.values())
                        return self.calculate_jains_fairness(counts)
            
            return 1.0
        except:
            return 1.0
    
    def save_results(self, algorithm, weight_set, load_level, mix_type, rep,
                     metrics, flow_results, fairness, duration):
        """Save comprehensive results to JSON"""
        output_dir = self.results_dir / algorithm / weight_set / load_level / mix_type
        output_dir.mkdir(parents=True, exist_ok=True)
        
        output_file = output_dir / f"metrics_rep{rep:02d}.json"
        
        # Load metrics from collector if available
        collector_file = f"/tmp/metrics_collector_{rep}.json"
        collector_metrics = {}
        if os.path.exists(collector_file):
            try:
                with open(collector_file, 'r') as f:
                    collector_data = json.load(f)
                    collector_metrics = collector_data.get('summary', {})
            except:
                pass
        
        data = {
            "metadata": {
                "algorithm": algorithm,
                "weight_set": weight_set,
                "load_level": load_level,
                "traffic_mix": mix_type,
                "repetition": rep,
                "duration": duration,
                "timestamp": datetime.now().isoformat(),
                "total_flows": len(flow_results["flow_results"])
            },
            "qos_metrics": {
                "throughput": {
                    "total_mbps": round(flow_results["total_throughput_mbps"], 4),
                    "per_flow_avg": round(flow_results["total_throughput_mbps"] / max(1, flow_results["successful"]), 4),
                    "samples": collector_metrics.get('qos', {}).get('throughput_rx', {})
                },
                "delay_ms": {
                    "samples": metrics.get("delay", []),
                    "avg": round(sum(metrics["delay"]) / len(metrics["delay"]), 4) if metrics.get("delay") else 0,
                    "min": round(min(metrics["delay"]), 4) if metrics.get("delay") else 0,
                    "max": round(max(metrics["delay"]), 4) if metrics.get("delay") else 0,
                    "std": round(self.calculate_std(metrics["delay"]), 4) if metrics.get("delay") else 0
                },
                "jitter_ms": {
                    "samples": metrics.get("jitter", []),
                    "avg": round(sum(metrics["jitter"]) / len(metrics["jitter"]), 4) if metrics.get("jitter") else 0,
                    "min": round(min(metrics["jitter"]), 4) if metrics.get("jitter") else 0,
                    "max": round(max(metrics["jitter"]), 4) if metrics.get("jitter") else 0,
                    "std": round(self.calculate_std(metrics["jitter"]), 4) if metrics.get("jitter") else 0
                },
                "packet_loss_pct": {
                    "samples": metrics.get("packet_loss", []),
                    "avg": round(sum(metrics["packet_loss"]) / len(metrics["packet_loss"]), 4) if metrics.get("packet_loss") else 0,
                    "min": round(min(metrics["packet_loss"]), 4) if metrics.get("packet_loss") else 0,
                    "max": round(max(metrics["packet_loss"]), 4) if metrics.get("packet_loss") else 0
                },
                "response_time_ms": {
                    "samples": metrics.get("response_time", []),
                    "avg": round(sum(metrics["response_time"]) / len(metrics["response_time"]), 4) if metrics.get("response_time") else 0,
                    "min": round(min(metrics["response_time"]), 4) if metrics.get("response_time") else 0,
                    "max": round(max(metrics["response_time"]), 4) if metrics.get("response_time") else 0
                }
            },
            "system_metrics": {
                "cpu_utilization_pct": {
                    "samples": metrics.get("cpu_utilization", []),
                    "avg": round(sum(metrics["cpu_utilization"]) / len(metrics["cpu_utilization"]), 4) if metrics.get("cpu_utilization") else 0,
                    "controller": collector_metrics.get('cpu', {}).get('controller', {}),
                    "servers": {
                        f"h{i}": collector_metrics.get('cpu', {}).get(f'h{i}', {})
                        for i in range(1, 5)
                    }
                }
            },
            "fairness_metrics": {
                "client_fairness_index": fairness["client_fairness"],
                "server_fairness_index": fairness["server_fairness"],
                "per_traffic_type": fairness["per_type_fairness"]
            },
            "flow_details": flow_results["flow_results"],
            "summary": {
                "successful_flows": flow_results["successful"],
                "failed_flows": flow_results["failed"],
                "success_rate_pct": round((flow_results["successful"] / max(1, len(flow_results["flow_results"]))) * 100, 2)
            }
        }
        
        with open(output_file, 'w') as f:
            json.dump(data, f, indent=2)
        
        info(f"\n✓ Results saved: {output_file}\n")
        return output_file
    
    def calculate_std(self, values):
        """Calculate standard deviation"""
        if not values or len(values) < 2:
            return 0.0
        mean = sum(values) / len(values)
        variance = sum((x - mean) ** 2 for x in values) / len(values)
        return variance ** 0.5
    
    def cleanup(self):
        """Cleanup network and processes"""
        info("\n*** Cleaning up\n")
        
        # Stop metrics collector
        if self.metrics_collector and self.metrics_collector.poll() is None:
            try:
                self.metrics_collector.terminate()
                self.metrics_collector.wait(timeout=5)
            except:
                try:
                    self.metrics_collector.kill()
                except:
                    pass
        
        # Kill iperf3
        subprocess.run("sudo killall -9 iperf3 2>/dev/null", shell=True)
        time.sleep(1)
        
        # Stop Mininet with error handling
        if self.net:
            try:
                self.net.stop()
            except Exception as e:
                info(f"  ⚠ Network cleanup warning: {e}\n")
                # Force cleanup
                try:
                    for host in self.net.hosts:
                        host.terminate()
                    for switch in self.net.switches:
                        switch.terminate()
                    for controller in self.net.controllers:
                        controller.terminate()
                except:
                    pass
        
        # Clean Mininet
        subprocess.run("sudo mn -c", shell=True, 
                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        
        # Archive logs
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        archive_dir = f"/tmp/archive_{timestamp}"
        subprocess.run(f"mkdir -p {archive_dir} && "
                      f"mv /tmp/traffic_*.log {archive_dir}/ 2>/dev/null || true && "
                      f"mv /tmp/iperf3_srv_*.log {archive_dir}/ 2>/dev/null || true", 
                      shell=True)
        
        time.sleep(2)
        info("  ✓ Cleanup complete\n")
    
    def run_test(self, algorithm, weight_set, load_level, mix_type, rep, duration=60):
        """Run single test"""
        info("\n" + "="*70 + "\n")
        info(f"TEST: {algorithm.upper()} | {weight_set} | {load_level} | {mix_type} | Rep {rep}\n")
        info("="*70 + "\n")
        
        try:
            # Pre-flight checks
            if not self.check_system_resources():
                info("✗ Insufficient resources\n")
                return False
            
            self.check_file_descriptors()
            
            if not self.check_controller():
                info("✗ Controller not running\n")
                return False
            
            # Create network
            self.create_network()
            
            # Start servers
            if not self.start_servers(load_level=load_level):
                info("✗ Server start failed\n")
                return False
            
            # Test connectivity
            if not self.test_connectivity():
                info("\n⚠ Connectivity failed\n")
                return False
            
            # Warmup
            info("\n*** Warmup (10s)\n")
            time.sleep(10)
            
            # Generate traffic
            total_flows, flow_details = self.generate_traffic(load_level, mix_type, duration)
            
            if total_flows == 0:
                info("✗ No flows generated\n")
                return False
            
            # Start metrics collector (background)
            vip = self.config["topology"]["vip"]
            collector_output = f"/tmp/metrics_collector_{rep}.json"
            
            collector_started = self.start_metrics_collector(duration, collector_output, vip)
            
            # Collect inline metrics (fallback)
            metrics = self.collect_metrics_inline(duration, vip)
            
            # Wait for traffic completion
            info("\n*** Waiting for completion (10s buffer)\n")
            time.sleep(10)
            
            # Wait for collector
            if collector_started and self.metrics_collector:
                info("  Waiting for metrics collector...\n")
                try:
                    self.metrics_collector.wait(timeout=30)
                except:
                    info("  ⚠ Collector timeout\n")
            
            # Parse results
            flow_results = self.parse_flow_results(flow_details)
            
            if flow_results["successful"] == 0:
                info("\n⚠ No successful flows\n")
            
            # Calculate fairness
            fairness = self.calculate_fairness_metrics(flow_results["flow_results"])
            
            # Save results
            self.save_results(algorithm, weight_set, load_level, mix_type, rep,
                            metrics, flow_results, fairness, duration)
            
            info("\n✓ Test completed\n")
            return True
            
        except KeyboardInterrupt:
            info("\n\n⚠ Interrupted by user\n")
            return False
            
        except Exception as e:
            info(f"\n✗ Test failed: {e}\n")
            import traceback
            traceback.print_exc()
            return False
        
        finally:
            self.cleanup()
    
    def run_batch(self, algorithm, weight_set, load_levels, mix_types, 
                  repetitions_map, duration=60):
        """Run batch of tests with different repetition counts"""
        info("\n" + "="*70 + "\n")
        info("BATCH TEST CONFIGURATION\n")
        info("="*70 + "\n")
        info(f"Algorithm: {algorithm}\n")
        info(f"Weight Set: {weight_set}\n")
        info(f"Load Levels: {', '.join(load_levels)}\n")
        info(f"Traffic Mixes: {', '.join(mix_types)}\n")
        info(f"Repetitions: {repetitions_map}\n")
        info(f"Duration: {duration}s per test\n")
        info("="*70 + "\n")
        
        completed = 0
        failed = 0
        
        start_time = time.time()
        
        for load in load_levels:
            reps = repetitions_map.get(load, 5)
            
            # Determine which mixes to use
            if load in ['L1', 'L2', 'L3']:
                # Main analysis: all mixes
                test_mixes = mix_types
            else:
                # Scalability: fixed only
                test_mixes = ['fixed']
            
            for mix in test_mixes:
                info(f"\n>>> Starting: {load} | {mix}\n")
                
                for rep in range(1, reps + 1):
                    test_start = time.time()
                    
                    if self.run_test(algorithm, weight_set, load, mix, rep, duration):
                        completed += 1
                        status = "✓ SUCCESS"
                    else:
                        failed += 1
                        status = "✗ FAILED"
                    
                    test_duration = time.time() - test_start
                    total_done = completed + failed
                    
                    info(f"\n>>> Test #{total_done}: {status}\n")
                    info(f">>> Duration: {test_duration:.1f}s\n")
                    info(f">>> Progress: {completed} OK, {failed} FAILED\n")
                    
                    # Delay between tests
                    if rep < reps or mix != test_mixes[-1] or load != load_levels[-1]:
                        info(">>> Cooling (10s)...\n")
                        time.sleep(10)
        
        total_duration = time.time() - start_time
        
        info("\n" + "="*70 + "\n")
        info("BATCH COMPLETE\n")
        info("="*70 + "\n")
        info(f"Successful: {completed}\n")
        info(f"Failed: {failed}\n")
        info(f"Total time: {total_duration/60:.1f} minutes\n")
        info("="*70 + "\n")
        
        info(f"\nResults: results/raw/{algorithm}/{weight_set}/\n")
        
        return completed > 0


def main():
    import argparse
    
    parser = argparse.ArgumentParser(
        description="SDN Load Balancing Experiment Runner V3",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Single test
  sudo python3 run_experiment_v3.py --algorithm wrr --weight equal --load L1 --mix fixed --reps 1
  
  # Main analysis (L1-L3, all mixes, 10 reps)
  sudo python3 run_experiment_v3.py --algorithm wrr --weight equal --load L1 L2 L3 --mix fixed realistic balanced --reps 10
  
  # Scalability (L4-H2, fixed only, 5 reps)
  sudo python3 run_experiment_v3.py --algorithm wlc --weight capacity --load L4 H1 H2 --mix fixed --reps 5
  
  # Custom repetitions per load
  sudo python3 run_experiment_v3.py --algorithm wrr --weight hotspot --load L1 L2 L3 L4 --mix fixed --reps-map L1:10 L2:10 L3:10 L4:5

Important:
  1. Start controller FIRST: ./start_controller.sh wrr equal
  2. Run with sudo
  3. Enough RAM (8GB+ for L1-L3, 16GB+ for H1-H2)
  4. Install psutil: pip3 install psutil
        """
    )
    
    parser.add_argument("--algorithm", required=True, choices=["wrr", "wlc"],
                       help="Load balancing algorithm")
    parser.add_argument("--weight", required=True, 
                       choices=["equal", "capacity", "hotspot"],
                       help="Weight set")
    parser.add_argument("--load", nargs="+", required=True,
                       choices=["L1", "L2", "L3", "L4", "H1", "H2", "H3", "H4"],
                       help="Load levels")
    parser.add_argument("--mix", nargs="+", default=["fixed"],
                       choices=["fixed", "realistic", "balanced"],
                       help="Traffic mix types")
    parser.add_argument("--reps", type=int, default=5,
                       help="Default repetitions per load")
    parser.add_argument("--reps-map", nargs="*", default=[],
                       help="Custom reps per load (e.g., L1:10 L2:10 L3:8)")
    parser.add_argument("--duration", type=int, default=60,
                       help="Traffic duration in seconds")
    
    args = parser.parse_args()
    
    # Check root
    if os.geteuid() != 0:
        print("\n" + "="*70)
        print("ERROR: Must run with sudo")
        print("="*70)
        print("\nUsage:")
        print("  sudo python3 run_experiment_v3.py --algorithm wrr --weight equal --load L1 --mix fixed --reps 5")
        print("\nController must be running:")
        print("  ./start_controller.sh wrr equal")
        print("="*70 + "\n")
        sys.exit(1)
    
    # Validate duration
    if args.duration < 10:
        print("ERROR: Duration must be >= 10 seconds")
        sys.exit(1)
    
    # Parse repetitions map
    repetitions_map = {}
    for item in args.reps_map:
        if ':' in item:
            load, reps = item.split(':')
            repetitions_map[load] = int(reps)
    
    # Default repetitions
    default_reps = {
        'L1': 10, 'L2': 10, 'L3': 10,
        'L4': 5, 'H1': 5, 'H2': 5,
        'H3': 3, 'H4': 3
    }
    
    # Merge with custom
    for load in args.load:
        if load not in repetitions_map:
            repetitions_map[load] = default_reps.get(load, args.reps)
    
    # Show config
    print("\n" + "="*70)
    print("EXPERIMENT CONFIGURATION")
    print("="*70)
    print(f"Algorithm:   {args.algorithm.upper()}")
    print(f"Weight Set:  {args.weight}")
    print(f"Load Levels: {', '.join(args.load)}")
    print(f"Traffic Mix: {', '.join(args.mix)}")
    print(f"Repetitions: {repetitions_map}")
    print(f"Duration:    {args.duration}s")
    print("="*70)
    
    # Estimate
    total_tests = 0
    for load in args.load:
        reps = repetitions_map[load]
        if load in ['L1', 'L2', 'L3']:
            total_tests += reps * len(args.mix)
        else:
            total_tests += reps * 1  # Fixed only
    
    estimated_time = total_tests * (args.duration + 60) / 60
    
    print(f"\nTotal tests: {total_tests}")
    print(f"Estimated time: ~{estimated_time:.0f} minutes ({estimated_time/60:.1f} hours)")
    
    print("\nPrerequisites:")
    print("  1. Controller running: ./start_controller.sh wrr equal")
    print("  2. Free RAM: 8GB+ (16GB+ for H1-H2)")
    print("  3. Close other applications")
    print("  4. psutil installed: pip3 install psutil")
    
    response = input("\nReady to start? (y/n): ")
    if response.lower() != 'y':
        print("Aborted")
        sys.exit(0)
    
    # Run
    setLogLevel('info')
    
    runner = ExperimentRunnerV3()
    success = runner.run_batch(
        args.algorithm, 
        args.weight, 
        args.load, 
        args.mix,
        repetitions_map, 
        args.duration
    )
    
    sys.exit(0 if success else 1)


if __name__ == '__main__':
    main()