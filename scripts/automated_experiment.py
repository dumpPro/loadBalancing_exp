#!/usr/bin/env python3
"""
Automated SDN Load Balancing Experiment
Run as: sudo -E python3 scripts/automated_experiment.py

This script:
1. Starts controller in background
2. Creates Mininet topology
3. Generates traffic according to scenarios
4. Collects metrics
5. Saves results
6. Repeats for all configurations
"""

from mininet.net import Mininet
from mininet.node import RemoteController, OVSKernelSwitch
from mininet.log import setLogLevel, info
from mininet.cli import CLI
import sys
import time
import os
import json
import subprocess
import signal
import psutil
from datetime import datetime
from pathlib import Path

sys.path.append('topology')
from fattree_k4 import FatTreeK4Topo


class AutomatedExperiment:
    def __init__(self, config_file="config/scenarios.json"):
        self.base_dir = Path.cwd()
        self.config = self.load_config(config_file)
        self.net = None
        self.controller_proc = None
        self.results_dir = Path("results/raw")
        self.results_dir.mkdir(parents=True, exist_ok=True)
        
        # Get user home for Ryu environment
        self.user_home = os.environ.get('SUDO_USER', os.environ.get('USER', 'rahel'))
        if self.user_home != 'root':
            self.user_home = f"/home/{self.user_home}"
        else:
            self.user_home = "/home/rahel"
        
        self.ryu_env = f"{self.user_home}/ryu39/bin/activate"
        
    def load_config(self, config_file):
        with open(config_file, 'r') as f:
            return json.load(f)
    
    def start_controller(self, algorithm, weight_set):
        """Start Ryu controller in background"""
        info(f"\n*** Starting {algorithm.upper()} controller with {weight_set} weights\n")
        
        # Setup weights
        weight_file = f"config/weights/{weight_set.lower()}.json"
        if os.path.exists(weight_file):
            subprocess.run(['cp', weight_file, 'weights.json'])
        
        # Kill existing controller
        subprocess.run("pkill -f ryu-manager", shell=True, stderr=subprocess.DEVNULL)
        time.sleep(2)
        
        # Start new controller
        controller_file = f"controllers/{algorithm}_controller.py"
        log_file = f"logs/controller_{algorithm}_{weight_set}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
        
        cmd = f"bash -c 'source {self.ryu_env} && ryu-manager {controller_file} > {log_file} 2>&1 &'"
        subprocess.run(cmd, shell=True)
        
        # Wait for controller to start
        time.sleep(5)
        
        # Verify controller is running
        for proc in psutil.process_iter(['name', 'cmdline']):
            if 'python' in proc.info['name']:
                cmdline = ' '.join(proc.info['cmdline'])
                if 'ryu-manager' in cmdline:
                    info(f"    ✓ Controller started (PID: {proc.pid})\n")
                    return log_file
        
        info("    ✗ Controller failed to start\n")
        return None
    
    def create_network(self):
        """Create and start Mininet network"""
        info("\n*** Creating Fat-Tree topology\n")
        
        topo = FatTreeK4Topo()
        self.net = Mininet(
            topo=topo,
            controller=RemoteController,
            switch=OVSKernelSwitch,
            autoSetMacs=True,
            autoStaticArp=False
        )
        
        self.net.start()
        time.sleep(10)
        
        info("    ✓ Network started\n")
        return True
    
    def start_servers(self):
        """Start iperf3 servers on h1-h4 with multiple ports"""
        info("\n*** Starting iperf3 servers\n")
        
        for i in range(1, 5):
            host = self.net.get(f'h{i}')
            
            # Start servers on multiple ports (5001-5020, 6001-6020, 7001-7020)
            for port_base in [5000, 6000, 7000]:
                for port_offset in range(1, 21):
                    port = port_base + port_offset
                    host.cmd(f'iperf3 -s -D -p {port} > /dev/null 2>&1 &')
            
            info(f"    h{i}: servers started on ports 5001-5020, 6001-6020, 7001-7020\n")
        
        time.sleep(3)
        return True
    
    def test_vip(self):
        """Test VIP connectivity"""
        info("\n*** Testing VIP connectivity\n")
        
        h5 = self.net.get('h5')
        vip = self.config["topology"]["vip"]
        
        result = h5.cmd(f'ping -c 3 -W 2 {vip}')
        
        if '0% packet loss' in result or '1 received' in result:
            info(f"    ✓ VIP {vip} is reachable\n")
            return True
        else:
            info(f"    ✗ VIP {vip} is NOT reachable\n")
            return False
    
    def generate_traffic(self, load_level, duration):
        """Generate traffic based on load level"""
        info(f"\n*** Generating {load_level} traffic for {duration}s\n")
        
        vip = self.config["topology"]["vip"]
        load_config = self.config["load_levels"][load_level]
        clients_config = self.config["topology"]["clients"]
        
        traffic_processes = []
        flow_count = 0
        
        # VoIP Traffic (h5-h8) - UDP, small packets
        voip_clients = clients_config["voip"]
        for idx, client_ip in enumerate(voip_clients[:4]):
            host_num = client_ip.split('.')[-1]
            host = self.net.get(f'h{host_num}')
            
            # Each client generates multiple flows to different ports
            sessions = min(int(load_config["voip"]["per_client"]), 5)
            for session in range(sessions):
                port = 5001 + (idx * 5) + session  # Different ports
                log_file = f'/tmp/voip_h{host_num}_s{session}.log'
                
                host.cmd(f'iperf3 -c {vip} -p {port} -u -b 64K -l 64 -t {duration} > {log_file} 2>&1 &')
                flow_count += 1
        
        info(f"    VoIP: {flow_count} flows started\n")
        
        # Video Traffic (h9-h11) - UDP, high bitrate
        video_clients = clients_config["video"]
        video_flow_count = 0
        for idx, client_ip in enumerate(video_clients[:3]):
            host_num = client_ip.split('.')[-1]
            host = self.net.get(f'h{host_num}')
            
            sessions = min(int(load_config["video"]["per_client"]), 5)
            for session in range(sessions):
                port = 6001 + (idx * 5) + session
                log_file = f'/tmp/video_h{host_num}_s{session}.log'
                
                host.cmd(f'iperf3 -c {vip} -p {port} -u -b 2M -t {duration} > {log_file} 2>&1 &')
                video_flow_count += 1
        
        info(f"    Video: {video_flow_count} flows started\n")
        
        # File Transfer (h12-h13) - TCP
        file_clients = clients_config["file"]
        file_flow_count = 0
        for idx, client_ip in enumerate(file_clients[:2]):
            host_num = client_ip.split('.')[-1]
            host = self.net.get(f'h{host_num}')
            
            sessions = min(int(load_config["file"]["per_client"]), 5)
            for session in range(sessions):
                port = 7001 + (idx * 5) + session
                log_file = f'/tmp/file_h{host_num}_s{session}.log'
                
                host.cmd(f'iperf3 -c {vip} -p {port} -t {duration} > {log_file} 2>&1 &')
                file_flow_count += 1
        
        info(f"    File: {file_flow_count} flows started\n")
        
        total_flows = flow_count + video_flow_count + file_flow_count
        info(f"    Total: {total_flows} flows running\n")
        
        return total_flows
    
    def collect_metrics(self, duration, algorithm, weight_set, load_level, rep):
        """Collect metrics during traffic"""
        info(f"\n*** Collecting metrics for {duration}s\n")
        
        metrics = {
            "metadata": {
                "algorithm": algorithm,
                "weight_set": weight_set,
                "load_level": load_level,
                "repetition": rep,
                "duration": duration,
                "timestamp": datetime.now().isoformat()
            },
            "qos": {
                "throughput": [],
                "delay": [],
                "jitter": [],
                "packet_loss": []
            },
            "flows": []
        }
        
        h5 = self.net.get('h5')
        vip = self.config["topology"]["vip"]
        
        # Collect samples every 5 seconds
        samples = duration // 5
        
        for i in range(samples):
            time.sleep(5)
            
            # Ping test for delay
            result = h5.cmd(f'ping -c 3 -W 1 {vip}')
            
            # Parse ping results
            if 'rtt min/avg/max/mdev' in result:
                rtt_line = [l for l in result.split('\n') if 'rtt min/avg/max/mdev' in l][0]
                stats = rtt_line.split('=')[1].strip().split('/')
                metrics["qos"]["delay"].append(float(stats[1]))  # avg
                metrics["qos"]["jitter"].append(float(stats[3].split()[0]))  # mdev
            
            # Packet loss
            if 'packet loss' in result:
                loss_line = [l for l in result.split('\n') if 'packet loss' in l][0]
                loss = float(loss_line.split('%')[0].split()[-1])
                metrics["qos"]["packet_loss"].append(loss)
            
            info(f"    [{(i+1)*5}s] Sample collected\n")
        
        return metrics
    
    def parse_results(self, algorithm, weight_set, load_level, rep):
        """Parse iperf3 log files for results"""
        info("\n*** Parsing results\n")
        
        results = {
            "successful_flows": 0,
            "failed_flows": 0,
            "total_throughput": 0.0,
            "flows": []
        }
        
        # Check VoIP logs
        for host_num in range(5, 9):
            for session in range(5):
                log_file = f'/tmp/voip_h{host_num}_s{session}.log'
                if os.path.exists(log_file):
                    with open(log_file, 'r') as f:
                        content = f.read()
                        if 'receiver' in content and 'Mbits/sec' in content:
                            results["successful_flows"] += 1
                            # Parse throughput
                            try:
                                lines = content.split('\n')
                                for line in lines:
                                    if 'receiver' in line and 'Mbits/sec' in line:
                                        parts = line.split()
                                        for i, part in enumerate(parts):
                                            if 'Mbits/sec' in part:
                                                throughput = float(parts[i-1])
                                                results["total_throughput"] += throughput
                                                break
                            except:
                                pass
                        else:
                            results["failed_flows"] += 1
        
        # Check video logs
        for host_num in range(9, 12):
            for session in range(5):
                log_file = f'/tmp/video_h{host_num}_s{session}.log'
                if os.path.exists(log_file):
                    with open(log_file, 'r') as f:
                        content = f.read()
                        if 'receiver' in content:
                            results["successful_flows"] += 1
                        else:
                            results["failed_flows"] += 1
        
        # Check file logs
        for host_num in range(12, 14):
            for session in range(5):
                log_file = f'/tmp/file_h{host_num}_s{session}.log'
                if os.path.exists(log_file):
                    with open(log_file, 'r') as f:
                        content = f.read()
                        if 'receiver' in content:
                            results["successful_flows"] += 1
                        else:
                            results["failed_flows"] += 1
        
        info(f"    Successful flows: {results['successful_flows']}\n")
        info(f"    Failed flows: {results['failed_flows']}\n")
        info(f"    Total throughput: {results['total_throughput']:.2f} Mbps\n")
        
        return results
    
    def check_load_distribution(self, controller_log):
        """Check how flows were distributed across servers"""
        info("\n*** Checking load distribution\n")
        
        distribution = {
            "10.0.0.1": 0,
            "10.0.0.2": 0,
            "10.0.0.3": 0,
            "10.0.0.4": 0
        }
        
        try:
            with open(controller_log, 'r') as f:
                content = f.read()
                for server in distribution.keys():
                    count = content.count(f"Server {server}")
                    distribution[server] = count
                    info(f"    {server}: {count} flows\n")
        except:
            info("    ⚠ Could not read controller log\n")
        
        return distribution
    
    def save_results(self, algorithm, weight_set, load_level, rep, metrics, results, distribution):
        """Save all results to JSON file"""
        output_dir = self.results_dir / algorithm / weight_set / load_level
        output_dir.mkdir(parents=True, exist_ok=True)
        
        output_file = output_dir / f"metrics_rep{rep:02d}.json"
        
        combined_results = {
            "metadata": metrics["metadata"],
            "qos_metrics": metrics["qos"],
            "iperf_results": results,
            "load_distribution": distribution
        }
        
        with open(output_file, 'w') as f:
            json.dump(combined_results, f, indent=2)
        
        info(f"\n*** Results saved to: {output_file}\n")
        return output_file
    
    def cleanup(self):
        """Cleanup network and processes"""
        info("\n*** Cleaning up\n")
        
        if self.net:
            self.net.stop()
        
        subprocess.run("pkill -f ryu-manager", shell=True, stderr=subprocess.DEVNULL)
        subprocess.run("pkill -f iperf3", shell=True, stderr=subprocess.DEVNULL)
        subprocess.run("sudo mn -c", shell=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        
        if os.path.exists("weights.json"):
            os.remove("weights.json")
        
        # Clean temp logs
        subprocess.run("rm -f /tmp/*perf*.log", shell=True)
        
        time.sleep(2)
        info("    ✓ Cleanup complete\n")
    
    def run_single_test(self, algorithm, weight_set, load_level, rep):
        """Run a single test configuration"""
        info("\n" + "="*70 + "\n")
        info(f"TEST: {algorithm.upper()} | Weight: {weight_set} | Load: {load_level} | Rep: {rep}\n")
        info("="*70 + "\n")
        
        try:
            # 1. Start controller
            controller_log = self.start_controller(algorithm, weight_set)
            if not controller_log:
                return False
            
            # 2. Create network
            if not self.create_network():
                return False
            
            # 3. Start servers
            self.start_servers()
            
            # 4. Test VIP
            if not self.test_vip():
                info("    ✗ VIP test failed, skipping\n")
                return False
            
            # 5. Wait for warmup
            warmup = self.config["experiment"]["warmup_time"]
            info(f"\n*** Warmup: {warmup}s\n")
            time.sleep(warmup)
            
            # 6. Generate traffic
            duration = self.config["experiment"]["duration"]
            total_flows = self.generate_traffic(load_level, duration)
            
            # 7. Collect metrics while traffic runs
            metrics = self.collect_metrics(duration, algorithm, weight_set, load_level, rep)
            
            # 8. Wait for traffic to complete
            info(f"\n*** Waiting for traffic completion\n")
            time.sleep(5)
            
            # 9. Parse results
            results = self.parse_results(algorithm, weight_set, load_level, rep)
            
            # 10. Check distribution
            distribution = self.check_load_distribution(controller_log)
            
            # 11. Save results
            self.save_results(algorithm, weight_set, load_level, rep, 
                            metrics, results, distribution)
            
            info("\n✓ Test completed successfully\n")
            return True
            
        except Exception as e:
            info(f"\n✗ Test failed: {e}\n")
            import traceback
            traceback.print_exc()
            return False
        
        finally:
            self.cleanup()
    
    def run_experiment(self, algorithms=None, weight_sets=None, load_levels=None, repetitions=None):
        """Run full experiment"""
        if algorithms is None:
            algorithms = ["wrr", "wlc"]
        if weight_sets is None:
            weight_sets = ["A_equal", "B_capacity", "C_hotspot"]
        if load_levels is None:
            load_levels = ["L1", "L2", "L3", "L4"]
        if repetitions is None:
            repetitions = self.config["experiment"]["repetitions"]
        
        total_tests = len(algorithms) * len(weight_sets) * len(load_levels) * repetitions
        completed = 0
        failed = 0
        
        info("\n" + "="*70 + "\n")
        info("SDN LOAD BALANCING AUTOMATED EXPERIMENT\n")
        info("="*70 + "\n")
        info(f"Algorithms: {', '.join(algorithms)}\n")
        info(f"Weight Sets: {', '.join(weight_sets)}\n")
        info(f"Load Levels: {', '.join(load_levels)}\n")
        info(f"Repetitions: {repetitions}\n")
        info(f"Total Tests: {total_tests}\n")
        info("="*70 + "\n")
        
        start_time = time.time()
        
        try:
            for algorithm in algorithms:
                for weight_set in weight_sets:
                    for load_level in load_levels:
                        for rep in range(1, repetitions + 1):
                            if self.run_single_test(algorithm, weight_set, load_level, rep):
                                completed += 1
                            else:
                                failed += 1
                            
                            progress = (completed + failed) / total_tests * 100
                            info(f"\n>>> Progress: {completed}/{total_tests} completed, "
                                f"{failed} failed ({progress:.1f}%)\n")
                            
                            # Pause between tests
                            time.sleep(3)
        
        except KeyboardInterrupt:
            info("\n\n>>> Experiment interrupted by user\n")
        
        end_time = time.time()
        duration = end_time - start_time
        
        info("\n" + "="*70 + "\n")
        info("EXPERIMENT SUMMARY\n")
        info("="*70 + "\n")
        info(f"Total Tests: {total_tests}\n")
        info(f"Completed: {completed}\n")
        info(f"Failed: {failed}\n")
        info(f"Duration: {duration/3600:.2f} hours\n")
        info(f"Results: {self.results_dir}\n")
        info("="*70 + "\n")


def main():
    import argparse
    
    parser = argparse.ArgumentParser(description="Automated SDN Load Balancing Experiment")
    parser.add_argument("--algorithms", nargs="+", choices=["wrr", "wlc"], 
                       help="Algorithms to test")
    parser.add_argument("--weights", nargs="+", 
                       help="Weight sets to test (A_equal, B_capacity, C_hotspot)")
    parser.add_argument("--loads", nargs="+",
                       help="Load levels to test (L1, L2, L3, L4, H1, H2, H3, H4)")
    parser.add_argument("--reps", type=int, help="Number of repetitions")
    parser.add_argument("--quick", action="store_true", 
                       help="Quick test: 1 rep, L1 only, WRR only")
    
    args = parser.parse_args()
    
    # Check if running as root
    if os.geteuid() != 0:
        print("ERROR: This script must be run with sudo")
        print("Usage: sudo -E python3 scripts/automated_experiment.py [options]")
        sys.exit(1)
    
    setLogLevel('info')
    
    exp = AutomatedExperiment()
    
    if args.quick:
        info(">>> Running QUICK TEST mode\n")
        exp.config["experiment"]["duration"] = 30
        exp.run_experiment(
            algorithms=["wrr"],
            weight_sets=["A_equal"],
            load_levels=["L1"],
            repetitions=1
        )
    else:
        exp.run_experiment(
            algorithms=args.algorithms,
            weight_sets=args.weights,
            load_levels=args.loads,
            repetitions=args.reps
        )


if __name__ == '__main__':
    main()