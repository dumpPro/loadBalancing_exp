#!/usr/bin/env python3
"""
Fairness Analysis Tool for SDN Load Balancing Experiments
==========================================================
Calculates Jain's Fairness Index from experiment results

Features:
- Client fairness (across all flows)
- Server fairness (load distribution)
- Per traffic-type fairness
- Statistical analysis
- CSV output for easy plotting

Author: Research Team
Version: 1.0
"""

import os
import json
import pandas as pd
import numpy as np
from pathlib import Path
from collections import defaultdict
import argparse


class FairnessAnalyzer:
    def __init__(self, results_dir="results/raw"):
        self.results_dir = Path(results_dir)
        self.output_dir = Path("results/processed/fairness")
        self.output_dir.mkdir(parents=True, exist_ok=True)
    
    def jains_fairness(self, values):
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
    
    def load_experiment_data(self, algorithm, weight, load, mix):
        """Load all repetitions for a configuration"""
        exp_dir = self.results_dir / algorithm / weight / load / mix
        
        if not exp_dir.exists():
            return None
        
        data = []
        for rep_file in sorted(exp_dir.glob("metrics_rep*.json")):
            try:
                with open(rep_file, 'r') as f:
                    data.append(json.load(f))
            except Exception as e:
                print(f"Warning: Failed to load {rep_file}: {e}")
        
        return data
    
    def analyze_client_fairness(self, data_list):
        """Analyze fairness across client flows"""
        fairness_values = []
        
        for rep_data in data_list:
            # Extract from pre-calculated fairness
            client_fairness = rep_data.get('fairness_metrics', {}).get('client_fairness_index', 0)
            
            if client_fairness > 0:
                fairness_values.append(client_fairness)
            else:
                # Recalculate if missing
                flows = rep_data.get('flow_details', [])
                successful = [f for f in flows if f.get('success', False)]
                
                if successful:
                    normalized = [f.get('normalized_throughput', 0) for f in successful]
                    fairness = self.jains_fairness(normalized)
                    fairness_values.append(fairness)
        
        if not fairness_values:
            return None
        
        return {
            'mean': np.mean(fairness_values),
            'std': np.std(fairness_values),
            'min': np.min(fairness_values),
            'max': np.max(fairness_values),
            'median': np.median(fairness_values),
            'samples': fairness_values
        }
    
    def analyze_server_fairness(self, data_list):
        """Analyze fairness of server load distribution"""
        fairness_values = []
        
        for rep_data in data_list:
            # Extract from pre-calculated fairness
            server_fairness = rep_data.get('fairness_metrics', {}).get('server_fairness_index', 0)
            
            if server_fairness > 0:
                fairness_values.append(server_fairness)
        
        if not fairness_values:
            return None
        
        return {
            'mean': np.mean(fairness_values),
            'std': np.std(fairness_values),
            'min': np.min(fairness_values),
            'max': np.max(fairness_values),
            'median': np.median(fairness_values),
            'samples': fairness_values
        }
    
    def analyze_per_type_fairness(self, data_list):
        """Analyze fairness per traffic type"""
        per_type_fairness = defaultdict(list)
        
        for rep_data in data_list:
            flows = rep_data.get('flow_details', [])
            
            # Group by traffic type
            by_type = defaultdict(list)
            for f in flows:
                if f.get('success', False):
                    ttype = f.get('traffic_type', 'unknown')
                    normalized = f.get('normalized_throughput', 0)
                    by_type[ttype].append(normalized)
            
            # Calculate fairness per type
            for ttype, values in by_type.items():
                if len(values) >= 2:
                    fairness = self.jains_fairness(values)
                    per_type_fairness[ttype].append(fairness)
        
        results = {}
        for ttype, values in per_type_fairness.items():
            if values:
                results[ttype] = {
                    'mean': np.mean(values),
                    'std': np.std(values),
                    'samples': values
                }
        
        return results
    
    def analyze_configuration(self, algorithm, weight, load, mix):
        """Analyze single configuration"""
        print(f"  Analyzing: {algorithm}/{weight}/{load}/{mix}")
        
        data = self.load_experiment_data(algorithm, weight, load, mix)
        
        if not data:
            print(f"    ✗ No data found")
            return None
        
        print(f"    ✓ Loaded {len(data)} repetitions")
        
        # Client fairness
        client_fairness = self.analyze_client_fairness(data)
        
        # Server fairness
        server_fairness = self.analyze_server_fairness(data)
        
        # Per-type fairness
        per_type_fairness = self.analyze_per_type_fairness(data)
        
        result = {
            'algorithm': algorithm,
            'weight': weight,
            'load': load,
            'mix': mix,
            'repetitions': len(data),
            'client_fairness': client_fairness,
            'server_fairness': server_fairness,
            'per_type_fairness': per_type_fairness
        }
        
        if client_fairness:
            print(f"    Client Fairness: {client_fairness['mean']:.4f} ± {client_fairness['std']:.4f}")
        if server_fairness:
            print(f"    Server Fairness: {server_fairness['mean']:.4f} ± {server_fairness['std']:.4f}")
        
        return result
    
    def generate_summary_csv(self, results):
        """Generate summary CSV"""
        rows = []
        
        for r in results:
            if not r:
                continue
            
            row = {
                'algorithm': r['algorithm'],
                'weight': r['weight'],
                'load': r['load'],
                'mix': r['mix'],
                'repetitions': r['repetitions']
            }
            
            # Client fairness
            if r['client_fairness']:
                row['client_fairness_mean'] = r['client_fairness']['mean']
                row['client_fairness_std'] = r['client_fairness']['std']
                row['client_fairness_min'] = r['client_fairness']['min']
                row['client_fairness_max'] = r['client_fairness']['max']
            
            # Server fairness
            if r['server_fairness']:
                row['server_fairness_mean'] = r['server_fairness']['mean']
                row['server_fairness_std'] = r['server_fairness']['std']
                row['server_fairness_min'] = r['server_fairness']['min']
                row['server_fairness_max'] = r['server_fairness']['max']
            
            # Per-type fairness
            if r['per_type_fairness']:
                for ttype, stats in r['per_type_fairness'].items():
                    row[f'fairness_{ttype}_mean'] = stats['mean']
                    row[f'fairness_{ttype}_std'] = stats['std']
            
            rows.append(row)
        
        df = pd.DataFrame(rows)
        
        output_file = self.output_dir / "fairness_summary.csv"
        df.to_csv(output_file, index=False)
        
        print(f"\n✓ Summary saved: {output_file}")
        return df
    
    def compare_algorithms(self, results):
        """Compare WRR vs WLC fairness"""
        comparisons = []
        
        # Group by weight, load, mix
        by_config = defaultdict(list)
        for r in results:
            if not r:
                continue
            key = (r['weight'], r['load'], r['mix'])
            by_config[key].append(r)
        
        for (weight, load, mix), configs in by_config.items():
            wrr_data = [c for c in configs if c['algorithm'] == 'wrr']
            wlc_data = [c for c in configs if c['algorithm'] == 'wlc']
            
            if not wrr_data or not wlc_data:
                continue
            
            wrr = wrr_data[0]
            wlc = wlc_data[0]
            
            comp = {
                'weight': weight,
                'load': load,
                'mix': mix
            }
            
            # Client fairness comparison
            if wrr.get('client_fairness') and wlc.get('client_fairness'):
                wrr_cf = wrr['client_fairness']['mean']
                wlc_cf = wlc['client_fairness']['mean']
                
                comp['wrr_client_fairness'] = wrr_cf
                comp['wlc_client_fairness'] = wlc_cf
                comp['client_fairness_diff'] = wlc_cf - wrr_cf
                comp['client_fairness_winner'] = 'WLC' if wlc_cf > wrr_cf else 'WRR' if wrr_cf > wlc_cf else 'TIE'
            
            # Server fairness comparison
            if wrr.get('server_fairness') and wlc.get('server_fairness'):
                wrr_sf = wrr['server_fairness']['mean']
                wlc_sf = wlc['server_fairness']['mean']
                
                comp['wrr_server_fairness'] = wrr_sf
                comp['wlc_server_fairness'] = wlc_sf
                comp['server_fairness_diff'] = wlc_sf - wrr_sf
                comp['server_fairness_winner'] = 'WLC' if wlc_sf > wrr_sf else 'WRR' if wrr_sf > wlc_sf else 'TIE'
            
            comparisons.append(comp)
        
        df = pd.DataFrame(comparisons)
        
        output_file = self.output_dir / "algorithm_comparison.csv"
        df.to_csv(output_file, index=False)
        
        print(f"✓ Comparison saved: {output_file}")
        
        # Print summary
        print("\n" + "="*70)
        print("ALGORITHM COMPARISON SUMMARY")
        print("="*70)
        
        if 'client_fairness_winner' in df.columns:
            wrr_wins = len(df[df['client_fairness_winner'] == 'WRR'])
            wlc_wins = len(df[df['client_fairness_winner'] == 'WLC'])
            ties = len(df[df['client_fairness_winner'] == 'TIE'])
            
            print(f"\nClient Fairness:")
            print(f"  WRR wins: {wrr_wins}")
            print(f"  WLC wins: {wlc_wins}")
            print(f"  Ties: {ties}")
        
        if 'server_fairness_winner' in df.columns:
            wrr_wins = len(df[df['server_fairness_winner'] == 'WRR'])
            wlc_wins = len(df[df['server_fairness_winner'] == 'WLC'])
            ties = len(df[df['server_fairness_winner'] == 'TIE'])
            
            print(f"\nServer Fairness:")
            print(f"  WRR wins: {wrr_wins}")
            print(f"  WLC wins: {wlc_wins}")
            print(f"  Ties: {ties}")
        
        print("="*70)
        
        return df
    
    def run_full_analysis(self):
        """Run complete fairness analysis"""
        print("\n" + "="*70)
        print("FAIRNESS ANALYSIS")
        print("="*70)
        
        algorithms = ['wrr', 'wlc']
        weights = ['equal', 'capacity', 'hotspot']
        loads = ['L1', 'L2', 'L3', 'L4', 'H1', 'H2']
        mixes = ['fixed', 'realistic', 'balanced']
        
        results = []
        
        for algo in algorithms:
            for weight in weights:
                for load in loads:
                    for mix in mixes:
                        # Skip non-existent configurations
                        if load in ['L4', 'H1', 'H2'] and mix != 'fixed':
                            continue
                        
                        result = self.analyze_configuration(algo, weight, load, mix)
                        if result:
                            results.append(result)
        
        print(f"\n✓ Analyzed {len(results)} configurations")
        
        # Generate outputs
        print("\nGenerating outputs...")
        self.generate_summary_csv(results)
        self.compare_algorithms(results)
        
        print("\n" + "="*70)
        print("ANALYSIS COMPLETE")
        print("="*70)
        print(f"\nResults saved in: {self.output_dir}")


def main():
    parser = argparse.ArgumentParser(description="Fairness Analysis Tool")
    parser.add_argument("--results-dir", default="results/raw",
                       help="Results directory")
    
    args = parser.parse_args()
    
    analyzer = FairnessAnalyzer(results_dir=args.results_dir)
    analyzer.run_full_analysis()


if __name__ == "__main__":
    main()