#!/usr/bin/env python3
"""
Process and analyze experimental results
Calculate statistics and prepare data for publication
"""

import os
import json
import pandas as pd
import numpy as np
from pathlib import Path
from scipy import stats
import matplotlib.pyplot as plt
import seaborn as sns

class ResultsProcessor:
    def __init__(self, results_dir="results"):
        self.results_dir = Path(results_dir)
        self.raw_dir = self.results_dir / "raw"
        self.processed_dir = self.results_dir / "processed"
        self.figures_dir = self.results_dir / "figures"
        
        # Create output directories
        self.processed_dir.mkdir(exist_ok=True)
        self.figures_dir.mkdir(exist_ok=True)
        
    def load_experiment_data(self, algorithm, weight_set, load_level):
        """Load all repetitions for a specific configuration"""
        exp_dir = self.raw_dir / algorithm / weight_set / load_level
        
        if not exp_dir.exists():
            return None
        
        data = []
        for rep_file in sorted(exp_dir.glob("metrics_rep*.json")):
            with open(rep_file, 'r') as f:
                rep_data = json.load(f)
                data.append(rep_data)
        
        return data
    
    def aggregate_metrics(self, data_list):
        """Aggregate metrics across repetitions"""
        if not data_list:
            return None
        
        aggregated = {
            "throughput": [],
            "delay": [],
            "jitter": [],
            "packet_loss": [],
            "cpu_controller": [],
            "cpu_servers": []
        }
        
        for rep_data in data_list:
            metrics = rep_data["metrics"]
            
            # QoS metrics
            if "throughput_rx" in metrics["qos"]:
                throughput = np.mean(metrics["qos"]["throughput_rx"])
                aggregated["throughput"].append(throughput)
            
            if "delay" in metrics["qos"]:
                delay = np.mean(metrics["qos"]["delay"])
                aggregated["delay"].append(delay)
            
            if "jitter" in metrics["qos"]:
                jitter = np.mean(metrics["qos"]["jitter"])
                aggregated["jitter"].append(jitter)
            
            if "packet_loss" in metrics["qos"]:
                packet_loss = np.mean(metrics["qos"]["packet_loss"])
                aggregated["packet_loss"].append(packet_loss)
            
            # CPU metrics
            if "controller" in metrics["cpu"]:
                cpu_ctrl = np.mean(metrics["cpu"]["controller"])
                aggregated["cpu_controller"].append(cpu_ctrl)
            
            # Average server CPU
            server_cpus = []
            for i in range(1, 5):
                if f"h{i}" in metrics["cpu"]:
                    server_cpus.extend(metrics["cpu"][f"h{i}"])
            if server_cpus:
                aggregated["cpu_servers"].append(np.mean(server_cpus))
        
        # Calculate statistics
        stats_result = {}
        for metric, values in aggregated.items():
            if values:
                stats_result[metric] = {
                    "mean": np.mean(values),
                    "std": np.std(values),
                    "min": np.min(values),
                    "max": np.max(values),
                    "median": np.median(values),
                    "ci_95": stats.t.interval(
                        0.95, 
                        len(values)-1, 
                        loc=np.mean(values), 
                        scale=stats.sem(values)
                    ) if len(values) > 1 else (np.mean(values), np.mean(values))
                }
        
        return stats_result
    
    def compare_algorithms(self, load_level, weight_set, metric):
        """Statistical comparison between WRR and WLC"""
        wrr_data = self.load_experiment_data("wrr", weight_set, load_level)
        wlc_data = self.load_experiment_data("wlc", weight_set, load_level)
        
        if not wrr_data or not wlc_data:
            return None
        
        wrr_values = []
        wlc_values = []
        
        for rep in wrr_data:
            if metric in ["throughput"]:
                val = np.mean(rep["metrics"]["qos"].get("throughput_rx", [0]))
            elif metric in rep["metrics"]["qos"]:
                val = np.mean(rep["metrics"]["qos"][metric])
            elif metric == "cpu_controller":
                val = np.mean(rep["metrics"]["cpu"].get("controller", [0]))
            else:
                continue
            wrr_values.append(val)
        
        for rep in wlc_data:
            if metric in ["throughput"]:
                val = np.mean(rep["metrics"]["qos"].get("throughput_rx", [0]))
            elif metric in rep["metrics"]["qos"]:
                val = np.mean(rep["metrics"]["qos"][metric])
            elif metric == "cpu_controller":
                val = np.mean(rep["metrics"]["cpu"].get("controller", [0]))
            else:
                continue
            wlc_values.append(val)
        
        # Perform t-test
        if len(wrr_values) > 1 and len(wlc_values) > 1:
            t_stat, p_value = stats.ttest_ind(wrr_values, wlc_values)
            
            return {
                "wrr_mean": np.mean(wrr_values),
                "wrr_std": np.std(wrr_values),
                "wlc_mean": np.mean(wlc_values),
                "wlc_std": np.std(wlc_values),
                "t_statistic": t_stat,
                "p_value": p_value,
                "significant": p_value < 0.05
            }
        
        return None
    
    def generate_summary_table(self):
        """Generate summary table for all configurations"""
        algorithms = ["wrr", "wlc"]
        load_levels = ["L1", "L2", "L3", "L4", "H1", "H2", "H3", "H4"]
        weight_sets = ["A_equal", "B_capacity", "C_hotspot"]
        metrics = ["throughput", "delay", "jitter", "packet_loss", "cpu_controller"]
        
        results = []
        
        for algo in algorithms:
            for load in load_levels:
                for weight in weight_sets:
                    data = self.load_experiment_data(algo, weight, load)
                    if data:
                        stats = self.aggregate_metrics(data)
                        
                        row = {
                            "algorithm": algo.upper(),
                            "load": load,
                            "weight": weight,
                        }
                        
                        for metric in metrics:
                            if metric in stats:
                                row[f"{metric}_mean"] = stats[metric]["mean"]
                                row[f"{metric}_std"] = stats[metric]["std"]
                        
                        results.append(row)
        
        df = pd.DataFrame(results)
        
        # Save to CSV
        output_file = self.processed_dir / "summary_statistics.csv"
        df.to_csv(output_file, index=False)
        print(f"✓ Summary table saved to: {output_file}")
        
        return df
    
    def generate_comparison_report(self):
        """Generate statistical comparison report"""
        load_levels = ["L1", "L2", "L3", "L4", "H1", "H2", "H3", "H4"]
        weight_sets = ["A_equal", "B_capacity", "C_hotspot"]
        metrics = ["throughput", "delay", "jitter", "packet_loss", "cpu_controller"]
        
        comparisons = []
        
        for load in load_levels:
            for weight in weight_sets:
                for metric in metrics:
                    result = self.compare_algorithms(load, weight, metric)
                    if result:
                        comparisons.append({
                            "load": load,
                            "weight": weight,
                            "metric": metric,
                            **result
                        })
        
        df = pd.DataFrame(comparisons)
        
        # Save to CSV
        output_file = self.processed_dir / "statistical_comparison.csv"
        df.to_csv(output_file, index=False)
        print(f"✓ Comparison report saved to: {output_file}")
        
        # Print significant differences
        print("\n" + "="*70)
        print("SIGNIFICANT DIFFERENCES (p < 0.05)")
        print("="*70)
        
        significant = df[df["significant"] == True]
        if len(significant) > 0:
            for _, row in significant.iterrows():
                print(f"\n{row['metric'].upper()} - {row['load']} - {row['weight']}:")
                print(f"  WRR: {row['wrr_mean']:.2f} ± {row['wrr_std']:.2f}")
                print(f"  WLC: {row['wlc_mean']:.2f} ± {row['wlc_std']:.2f}")
                print(f"  p-value: {row['p_value']:.4f}")
        else:
            print("No significant differences found")
        
        return df
    
    def plot_comparison_charts(self):
        """Generate comparison visualizations"""
        summary_df = pd.read_csv(self.processed_dir / "summary_statistics.csv")
        
        metrics = ["throughput", "delay", "jitter", "packet_loss", "cpu_controller"]
        
        for metric in metrics:
            fig, axes = plt.subplots(1, 3, figsize=(18, 5))
            fig.suptitle(f'{metric.upper()} Comparison: WRR vs WLC', fontsize=16)
            
            weight_sets = ["A_equal", "B_capacity", "C_hotspot"]
            
            for idx, weight in enumerate(weight_sets):
                ax = axes[idx]
                
                subset = summary_df[summary_df["weight"] == weight]
                
                wrr_data = subset[subset["algorithm"] == "WRR"]
                wlc_data = subset[subset["algorithm"] == "WLC"]
                
                x = np.arange(len(wrr_data))
                width = 0.35
                
                ax.bar(x - width/2, wrr_data[f"{metric}_mean"], width, 
                       label='WRR', yerr=wrr_data[f"{metric}_std"], capsize=5)
                ax.bar(x + width/2, wlc_data[f"{metric}_mean"], width,
                       label='WLC', yerr=wlc_data[f"{metric}_std"], capsize=5)
                
                ax.set_xlabel('Load Level')
                ax.set_ylabel(metric.capitalize())
                ax.set_title(f'Weight: {weight}')
                ax.set_xticks(x)
                ax.set_xticklabels(wrr_data["load"])
                ax.legend()
                ax.grid(axis='y', alpha=0.3)
            
            plt.tight_layout()
            
            output_file = self.figures_dir / f"comparison_{metric}.png"
            plt.savefig(output_file, dpi=300, bbox_inches='tight')
            print(f"✓ Chart saved: {output_file}")
            plt.close()
    
    def run_full_analysis(self):
        """Run complete analysis pipeline"""
        print("\n" + "="*70)
        print("PROCESSING EXPERIMENTAL RESULTS")
        print("="*70)
        
        print("\n1. Generating summary statistics...")
        summary_df = self.generate_summary_table()
        
        print("\n2. Performing statistical comparisons...")
        comparison_df = self.generate_comparison_report()
        
        print("\n3. Creating visualization charts...")
        self.plot_comparison_charts()
        
        print("\n" + "="*70)
        print("ANALYSIS COMPLETE")
        print("="*70)
        print(f"\nResults saved in: {self.processed_dir}")
        print(f"Figures saved in: {self.figures_dir}")


def main():
    processor = ResultsProcessor()
    processor.run_full_analysis()


if __name__ == "__main__":
    main()