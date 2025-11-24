#!/bin/bash
###############################################################################
# SDN Load Balancing - Full Experiment Automation Script
# 
# This script runs the complete experiment as defined in the master plan:
# - Main Analysis: L1-L3 (all mixes, 10 reps)
# - Scalability: L4-H2 (fixed only, 5 reps)
# - Both algorithms: WRR and WLC
# - All weight sets: Equal, Capacity, Hotspot
#
# Total: 630 tests × 2 algorithms × 3 weights = 3,780 tests
# Estimated time: ~125 hours (can be split into sessions)
#
# Usage: ./scripts/run_full_experiment.sh [session]
#   session: main-wrr, main-wlc, scale-wrr, scale-wlc, or all
###############################################################################

set -e  # Exit on error

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Configuration
PYTHON="python3"
SCRIPT="run_experiment_v3.py"
CONTROLLER_SCRIPT="./start_controller.sh"
LOG_DIR="logs/experiments"

# Session configuration
SESSION=${1:-all}

# Ensure log directory exists
mkdir -p "$LOG_DIR"

###############################################################################
# Functions
###############################################################################

print_header() {
    echo -e "${BLUE}======================================================================${NC}"
    echo -e "${BLUE}$1${NC}"
    echo -e "${BLUE}======================================================================${NC}"
}

print_success() {
    echo -e "${GREEN}✓ $1${NC}"
}

print_error() {
    echo -e "${RED}✗ $1${NC}"
}

print_warning() {
    echo -e "${YELLOW}⚠ $1${NC}"
}

print_info() {
    echo -e "${BLUE}→ $1${NC}"
}

check_prerequisites() {
    print_header "Checking Prerequisites"
    
    # Check if running as root
    if [ "$EUID" -ne 0 ]; then
        print_error "Must run as root (use sudo)"
        exit 1
    fi
    print_success "Running as root"
    
    # Check Python
    if ! command -v $PYTHON &> /dev/null; then
        print_error "Python3 not found"
        exit 1
    fi
    print_success "Python3 found"
    
    # Check script exists
    if [ ! -f "$SCRIPT" ]; then
        print_error "Script not found: $SCRIPT"
        exit 1
    fi
    print_success "Experiment script found"
    
    # Check psutil
    if ! $PYTHON -c "import psutil" 2>/dev/null; then
        print_warning "psutil not installed (recommended)"
        print_info "Install with: pip3 install psutil"
    else
        print_success "psutil installed"
    fi
    
    # Check disk space (need at least 10GB)
    available=$(df -BG . | tail -1 | awk '{print $4}' | sed 's/G//')
    if [ "$available" -lt 10 ]; then
        print_warning "Low disk space: ${available}GB available"
        print_info "Recommended: 10GB+"
    else
        print_success "Disk space OK: ${available}GB"
    fi
    
    # Check RAM
    total_ram=$(free -g | awk '/^Mem:/{print $2}')
    if [ "$total_ram" -lt 8 ]; then
        print_warning "Low RAM: ${total_ram}GB"
        print_info "Recommended: 16GB for full experiment"
    else
        print_success "RAM OK: ${total_ram}GB"
    fi
    
    echo ""
}

start_controller() {
    local algo=$1
    local weight=$2
    
    print_info "Starting controller: $algo with $weight weights"
    
    # Kill existing controller
    pkill -f ryu-manager || true
    sleep 2
    
    # Copy weight file
    if [ -f "config/weights/${weight}.json" ]; then
        cp "config/weights/${weight}.json" weights.json
        print_success "Weights configured: $weight"
    else
        print_error "Weight file not found: config/weights/${weight}.json"
        return 1
    fi
    
    # Start controller in background
    $CONTROLLER_SCRIPT $algo $weight > "$LOG_DIR/controller_${algo}_${weight}.log" 2>&1 &
    CONTROLLER_PID=$!
    
    sleep 5
    
    # Check if controller is running
    if ps -p $CONTROLLER_PID > /dev/null; then
        print_success "Controller started (PID: $CONTROLLER_PID)"
        return 0
    else
        print_error "Controller failed to start"
        return 1
    fi
}

stop_controller() {
    print_info "Stopping controller"
    pkill -f ryu-manager || true
    sleep 2
    print_success "Controller stopped"
}

run_experiment_set() {
    local algo=$1
    local weight=$2
    local loads=$3
    local mixes=$4
    local reps_map=$5
    local session_name=$6
    
    print_header "Running: $session_name"
    print_info "Algorithm: $algo"
    print_info "Weight: $weight"
    print_info "Loads: $loads"
    print_info "Mixes: $mixes"
    print_info "Repetitions: $reps_map"
    echo ""
    
    # Start controller
    if ! start_controller $algo $weight; then
        print_error "Failed to start controller for $session_name"
        return 1
    fi
    
    # Run experiment
    local log_file="$LOG_DIR/${session_name}_$(date +%Y%m%d_%H%M%S).log"
    print_info "Log file: $log_file"
    
    local cmd="sudo $PYTHON $SCRIPT"
    cmd="$cmd --algorithm $algo"
    cmd="$cmd --weight $weight"
    cmd="$cmd --load $loads"
    cmd="$cmd --mix $mixes"
    
    # Add reps-map if provided
    if [ -n "$reps_map" ]; then
        cmd="$cmd --reps-map $reps_map"
    fi
    
    print_info "Command: $cmd"
    echo ""
    
    # Run with auto-yes
    echo "y" | $cmd 2>&1 | tee "$log_file"
    
    local exit_code=${PIPESTATUS[1]}
    
    # Stop controller
    stop_controller
    
    if [ $exit_code -eq 0 ]; then
        print_success "$session_name completed successfully"
        return 0
    else
        print_error "$session_name failed with exit code $exit_code"
        return 1
    fi
}

###############################################################################
# Session Configurations
###############################################################################

run_main_analysis_wrr() {
    print_header "SESSION 1: MAIN ANALYSIS - WRR"
    
    for weight in equal capacity hotspot; do
        run_experiment_set \
            "wrr" \
            "$weight" \
            "L1 L2 L3" \
            "fixed realistic balanced" \
            "L1:10 L2:10 L3:10" \
            "main_wrr_${weight}"
        
        print_info "Cooling down (60s)..."
        sleep 60
    done
}

run_main_analysis_wlc() {
    print_header "SESSION 2: MAIN ANALYSIS - WLC"
    
    for weight in equal capacity hotspot; do
        run_experiment_set \
            "wlc" \
            "$weight" \
            "L1 L2 L3" \
            "fixed realistic balanced" \
            "L1:10 L2:10 L3:10" \
            "main_wlc_${weight}"
        
        print_info "Cooling down (60s)..."
        sleep 60
    done
}

run_scalability_wrr() {
    print_header "SESSION 3: SCALABILITY - WRR"
    
    for weight in equal capacity hotspot; do
        run_experiment_set \
            "wrr" \
            "$weight" \
            "L4 H1 H2" \
            "fixed" \
            "L4:5 H1:5 H2:5" \
            "scale_wrr_${weight}"
        
        print_info "Cooling down (60s)..."
        sleep 60
    done
}

run_scalability_wlc() {
    print_header "SESSION 4: SCALABILITY - WLC"
    
    for weight in equal capacity hotspot; do
        run_experiment_set \
            "wlc" \
            "$weight" \
            "L4 H1 H2" \
            "fixed" \
            "L4:5 H1:5 H2:5" \
            "scale_wlc_${weight}"
        
        print_info "Cooling down (60s)..."
        sleep 60
    done
}

###############################################################################
# Main Execution
###############################################################################

main() {
    clear
    print_header "SDN Load Balancing - Full Experiment Automation"
    echo ""
    echo "Session: $SESSION"
    echo ""
    
    check_prerequisites
    
    START_TIME=$(date +%s)
    
    case "$SESSION" in
        main-wrr)
            run_main_analysis_wrr
            ;;
        main-wlc)
            run_main_analysis_wlc
            ;;
        scale-wrr)
            run_scalability_wrr
            ;;
        scale-wlc)
            run_scalability_wlc
            ;;
        all)
            print_warning "Running ALL sessions - This will take ~125 hours!"
            print_warning "Consider running in screen/tmux session"
            sleep 5
            
            run_main_analysis_wrr
            run_main_analysis_wlc
            run_scalability_wrr
            run_scalability_wlc
            ;;
        *)
            print_error "Unknown session: $SESSION"
            echo ""
            echo "Available sessions:"
            echo "  main-wrr   : Main analysis with WRR (~18 hours)"
            echo "  main-wlc   : Main analysis with WLC (~18 hours)"
            echo "  scale-wrr  : Scalability with WRR (~4.5 hours)"
            echo "  scale-wlc  : Scalability with WLC (~4.5 hours)"
            echo "  all        : All sessions (~125 hours)"
            echo ""
            echo "Usage: $0 [session]"
            exit 1
            ;;
    esac
    
    END_TIME=$(date +%s)
    DURATION=$((END_TIME - START_TIME))
    HOURS=$((DURATION / 3600))
    MINUTES=$(( (DURATION % 3600) / 60 ))
    
    print_header "EXPERIMENT COMPLETE"
    print_success "Total time: ${HOURS}h ${MINUTES}m"
    print_info "Results saved in: results/raw/"
    print_info "Logs saved in: $LOG_DIR"
    
    echo ""
    print_info "Next steps:"
    echo "  1. Process results: python3 analysis/process_results.py"
    echo "  2. Calculate fairness: python3 analysis/calculate_fairness.py"
    echo "  3. Generate plots: python3 analysis/plot_graphs.py"
    echo ""
}

# Trap Ctrl+C
trap 'print_error "Interrupted by user"; stop_controller; exit 1' INT

main "$@"