#!/usr/bin/env python3
"""
Improved Metrics Collector for SDN Load Balancing
Fixed to work with actual Mininet environment
"""

import os
import sys
import time
import json
import psutil
import subprocess
import argparse
from datetime import datetime
from collections import defaultdict
import re

class MetricsCollectorV2:
    def __init__(self, duration, output_file, vip, interval=1.0):
        self.duration = duration
        self.output_file = output_file
        self.vip = vip
        self.interval = interval
        
        self.metrics = {
            "qos": defaultdict(list),
            "cpu": defaultdict(list),
            "flow_stats": [],
            "timestamps": []
        }
        
        self.running = False
        self.start_time = None
        self.last_rx_bytes = {}
        self.last_tx_bytes = {}
        
    def get_switch_cpu(self):
        """Get OVS switch CPU usage"""
        try:
            cpu_usage = {}
            for proc in psutil.process_iter(['pid', 'name', 'cpu_percent']):
                if 'ovs-vswitchd' in proc.info['name']:
                    cpu_usage['ovs'] = proc.info['cpu_percent']
                elif 'ovsdb-server' in proc.info['name']:
                    cpu_usage['ovsdb'] = proc.info['cpu_percent']
            return cpu_usage
        except:
            return {}
    
    def get_controller_cpu(self):
        """Get Ryu controller CPU usage"""
        try:
            for proc in psutil.process_iter(['pid', 'name', 'cmdline', 'cpu_percent']):
                if proc.info['cmdline']:
                    cmdline = ' '.join(proc.info['cmdline'])
                    if 'ryu-manager' in cmdline and 'controller' in cmdline:
                        return proc.info['cpu_percent']
            return 0.0
        except:
            return 0.0
    
    def measure_ping_real(self, dst_ip, count=5):
        """Measure RTT using actual ping command"""
        try:
            # Use ping with proper interface
            result = subprocess.run(
                f"ping -c {count} -i 0.2 -W 1 {dst_ip}",
                shell=True,
                capture_output=True,
                text=True,
                timeout=3
            )
            
            if result.returncode != 0:
                return {"delay": 0, "jitter": 0, "packet_loss": 100}
            
            output = result.stdout
            
            # Parse packet loss
            packet_loss = 0.0
            loss_match = re.search(r'(\d+)% packet loss', output)
            if loss_match:
                packet_loss = float(loss_match.group(1))
            
            # Parse RTT stats
            delay = 0.0
            jitter = 0.0
            rtt_match = re.search(r'= ([\d.]+)/([\d.]+)/([\d.]+)/([\d.]+) ms', output)
            if rtt_match:
                delay = float(rtt_match.group(2))  # avg
                jitter = float(rtt_match.group(4))  # mdev (stddev)
            
            return {
                "delay": delay,
                "jitter": jitter,
                "packet_loss": packet_loss
            }
        except Exception as e:
            return {"delay": 0, "jitter": 0, "packet_loss": 100}
    
    def get_ovs_interface_stats(self, interface):
        """Get OVS interface statistics"""
        try:
            result = subprocess.run(
                f"sudo ovs-ofctl dump-ports s13 -O OpenFlow13 | grep 'port.*{interface}'",
                shell=True,
                capture_output=True,
                text=True,
                timeout=2
            )
            
            if not result.stdout:
                return {"rx": 0, "tx": 0}
            
            # Parse OVS port stats
            rx_bytes = 0
            tx_bytes = 0
            
            # Look for rx_bytes and tx_bytes in output
            rx_match = re.search(r'rx.*?bytes=(\d+)', result.stdout)
            tx_match = re.search(r'tx.*?bytes=(\d+)', result.stdout)
            
            if rx_match:
                rx_bytes = int(rx_match.group(1))
            if tx_match:
                tx_bytes = int(tx_match.group(1))
            
            return {"rx": rx_bytes, "tx": tx_bytes}
        except:
            return {"rx": 0, "tx": 0}
    
    def get_total_traffic(self):
        """Get total traffic from all interfaces"""
        total_rx = 0
        total_tx = 0
        
        try:
            # Get stats from OVS for all client interfaces
            for host in range(5, 17):  # h5-h16 (clients)
                result = subprocess.run(
                    f"cat /sys/class/net/s*-eth{host}/statistics/rx_bytes 2>/dev/null || echo 0",
                    shell=True,
                    capture_output=True,
                    text=True
                )
                
                if result.stdout.strip():
                    try:
                        total_rx += int(result.stdout.strip())
                    except:
                        pass
                
                result = subprocess.run(
                    f"cat /sys/class/net/s*-eth{host}/statistics/tx_bytes 2>/dev/null || echo 0",
                    shell=True,
                    capture_output=True,
                    text=True
                )
                
                if result.stdout.strip():
                    try:
                        total_tx += int(result.stdout.strip())
                    except:
                        pass
        except:
            pass
        
        return total_rx, total_tx
    
    def get_iperf_stats(self):
        """Parse iperf3 log files for real throughput"""
        total_bitrate = 0
        packet_loss_avg = 0
        jitter_avg = 0
        count = 0
        
        try:
            # Find all iperf client logs
            log_files = subprocess.run(
                "ls /tmp/*perf*.log 2>/dev/null",
                shell=True,
                capture_output=True,
                text=True
            ).stdout.strip().split('\n')
            
            for log_file in log_files:
                if not log_file:
                    continue
                
                try:
                    with open(log_file, 'r') as f:
                        content = f.read()
                        
                        # Parse bitrate (Mbits/sec or Kbits/sec)
                        bitrate_match = re.search(r'([\d.]+)\s+(Mbits|Kbits)/sec', content)
                        if bitrate_match:
                            rate = float(bitrate_match.group(1))
                            unit = bitrate_match.group(2)
                            if unit == 'Kbits':
                                rate /= 1000
                            total_bitrate += rate
                            count += 1
                        
                        # Parse packet loss
                        loss_match = re.search(r'\(([\d.]+)%\)', content)
                        if loss_match:
                            packet_loss_avg += float(loss_match.group(1))
                        
                        # Parse jitter
                        jitter_match = re.search(r'([\d.]+)\s+ms.*jitter', content, re.IGNORECASE)
                        if jitter_match:
                            jitter_avg += float(jitter_match.group(1))
                except:
                    continue
            
            if count > 0:
                packet_loss_avg /= count
                jitter_avg /= count
            
            return {
                "throughput": total_bitrate,
                "packet_loss": packet_loss_avg,
                "jitter": jitter_avg
            }
        except:
            return {"throughput": 0, "packet_loss": 0, "jitter": 0}
    
    def get_flow_table_size(self):
        """Get OpenFlow flow table sizes from all switches"""
        try:
            total_flows = 0
            for switch in range(1, 21):  # s1-s20
                result = subprocess.run(
                    f"sudo ovs-ofctl dump-flows s{switch} -O OpenFlow13 2>/dev/null | wc -l",
                    shell=True,
                    capture_output=True,
                    text=True,
                    timeout=2
                )
                
                if result.stdout.strip():
                    # Subtract 1 for OFPST_FLOW reply line
                    count = int(result.stdout.strip()) - 1
                    total_flows += max(0, count)
            
            return total_flows
        except:
            return 0
    
    def collect_metrics_sample(self):
        """Collect one sample of all metrics"""
        timestamp = time.time() - self.start_time
        self.metrics["timestamps"].append(timestamp)
        
        # Get iperf statistics
        iperf_stats = self.get_iperf_stats()
        
        # QoS metrics from iperf logs
        self.metrics["qos"]["throughput_rx"].append(iperf_stats["throughput"])
        self.metrics["qos"]["throughput_tx"].append(iperf_stats["throughput"])
        self.metrics["qos"]["packet_loss"].append(iperf_stats["packet_loss"])
        self.metrics["qos"]["jitter"].append(iperf_stats["jitter"])
        
        # Delay from ping
        ping_result = self.measure_ping_real("10.0.0.1", count=3)
        self.metrics["qos"]["delay"].append(ping_result["delay"])
        
        # CPU metrics
        self.metrics["cpu"]["controller"].append(self.get_controller_cpu())
        
        switch_cpu = self.get_switch_cpu()
        for switch, cpu in switch_cpu.items():
            self.metrics["cpu"][switch].append(cpu)
        
        # Server CPU (approximation from system load)
        try:
            load_avg = os.getloadavg()[0]
            # Distribute load across 4 servers
            server_load = (load_avg / 4) * 100
            for i in range(1, 5):
                self.metrics["cpu"][f"h{i}"].append(min(server_load, 100.0))
        except:
            for i in range(1, 5):
                self.metrics["cpu"][f"h{i}"].append(0.0)
        
        # Flow table stats
        flow_count = self.get_flow_table_size()
        self.metrics["flow_stats"].append({
            "timestamp": timestamp,
            "flow_count": flow_count
        })
        
        # Progress indicator
        if len(self.metrics["timestamps"]) % 10 == 0:
            print(f"  [{int(timestamp)}s] Throughput: {iperf_stats['throughput']:.2f} Mbps, "
                  f"Delay: {ping_result['delay']:.2f}ms, "
                  f"Flows: {flow_count}")
    
    def collection_loop(self):
        """Main collection loop"""
        self.start_time = time.time()
        self.running = True
        
        print(f"Starting metrics collection for {self.duration}s...")
        print(f"Collecting: throughput, delay, jitter, packet loss, CPU, flow stats")
        print("")
        
        next_sample = self.start_time
        
        while self.running and (time.time() - self.start_time) < self.duration:
            try:
                self.collect_metrics_sample()
                
                # Sleep until next sample
                next_sample += self.interval
                sleep_time = next_sample - time.time()
                if sleep_time > 0:
                    time.sleep(sleep_time)
                
            except Exception as e:
                print(f"Error collecting metrics: {e}")
        
        print("\nMetrics collection completed")
    
    def save_results(self):
        """Save collected metrics to file"""
        # Calculate summary statistics
        summary = {}
        for metric_type in ["qos", "cpu"]:
            summary[metric_type] = {}
            for metric_name, values in self.metrics[metric_type].items():
                if values:
                    import numpy as np
                    summary[metric_type][metric_name] = {
                        "mean": float(np.mean(values)),
                        "std": float(np.std(values)),
                        "min": float(np.min(values)),
                        "max": float(np.max(values))
                    }
        
        output = {
            "metadata": {
                "start_time": datetime.fromtimestamp(self.start_time).isoformat(),
                "duration": self.duration,
                "interval": self.interval,
                "vip": self.vip,
                "samples_collected": len(self.metrics["timestamps"])
            },
            "summary": summary,
            "metrics": dict(self.metrics)
        }
        
        # Create directory if needed
        output_dir = os.path.dirname(self.output_file)
        if output_dir:  # Only if there's a directory component
            os.makedirs(output_dir, exist_ok=True)
        
        with open(self.output_file, 'w') as f:
            json.dump(output, f, indent=2)
        
        print(f"\nResults saved to: {self.output_file}")
        print(f"\nSummary:")
        print(f"  Avg Throughput: {summary['qos'].get('throughput_rx', {}).get('mean', 0):.2f} Mbps")
        print(f"  Avg Delay: {summary['qos'].get('delay', {}).get('mean', 0):.2f} ms")
        print(f"  Avg Jitter: {summary['qos'].get('jitter', {}).get('mean', 0):.2f} ms")
        print(f"  Avg Packet Loss: {summary['qos'].get('packet_loss', {}).get('mean', 0):.2f} %")
    
    def run(self):
        """Run collector"""
        try:
            self.collection_loop()
        finally:
            self.save_results()


def main():
    parser = argparse.ArgumentParser(description="SDN Metrics Collector V2")
    parser.add_argument("--duration", type=int, required=True, help="Collection duration (seconds)")
    parser.add_argument("--output", required=True, help="Output JSON file")
    parser.add_argument("--vip", required=True, help="Virtual IP address")
    parser.add_argument("--interval", type=float, default=1.0, help="Sampling interval (seconds)")
    
    args = parser.parse_args()
    
    collector = MetricsCollectorV2(
        duration=args.duration,
        output_file=args.output,
        vip=args.vip,
        interval=args.interval
    )
    
    collector.run()


if __name__ == "__main__":
    main()