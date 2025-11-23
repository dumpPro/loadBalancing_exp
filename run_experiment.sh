#!/bin/bash
# Wrapper script untuk automated experiment

set -e

echo "======================================"
echo "SDN Load Balancing Experiment Runner"
echo "======================================"
echo ""

# Check if running as root
if [ "$EUID" -ne 0 ]; then
    echo "This script must be run with sudo"
    echo "Usage: sudo ./run_experiment.sh [options]"
    exit 1
fi

# Preserve user environment
if [ -z "$SUDO_USER" ]; then
    echo "Error: Could not determine original user"
    exit 1
fi

USER_HOME=$(eval echo ~$SUDO_USER)
echo "User: $SUDO_USER"
echo "Home: $USER_HOME"
echo ""

# Check Ryu environment
RYU_ENV="$USER_HOME/ryu39/bin/activate"
if [ ! -f "$RYU_ENV" ]; then
    echo "Error: Ryu environment not found at $RYU_ENV"
    echo "Please install Ryu first:"
    echo "  python3 -m venv ~/ryu39"
    echo "  source ~/ryu39/bin/activate"
    echo "  pip install ryu==4.34"
    exit 1
fi

echo "✓ Ryu environment found"
echo ""

# Parse arguments
QUICK=false
ALGORITHMS=""
WEIGHTS=""
LOADS=""
REPS=""

while [[ $# -gt 0 ]]; do
    case $1 in
        --quick)
            QUICK=true
            shift
            ;;
        --algorithms)
            ALGORITHMS="--algorithms $2"
            shift 2
            ;;
        --weights)
            WEIGHTS="--weights $2"
            shift 2
            ;;
        --loads)
            LOADS="--loads $2"
            shift 2
            ;;
        --reps)
            REPS="--reps $2"
            shift 2
            ;;
        *)
            echo "Unknown option: $1"
            echo "Usage: sudo ./run_experiment.sh [--quick] [--algorithms wrr wlc] [--weights A_equal] [--loads L1 L2] [--reps 5]"
            exit 1
            ;;
    esac
done

# Build command
CMD="python3 scripts/automated_experiment.py"

if [ "$QUICK" = true ]; then
    CMD="$CMD --quick"
    echo "Mode: QUICK TEST (1 rep, L1, WRR)"
else
    CMD="$CMD $ALGORITHMS $WEIGHTS $LOADS $REPS"
    echo "Mode: FULL EXPERIMENT"
fi

echo ""
echo "Running: $CMD"
echo ""
read -p "Press Enter to start or Ctrl+C to cancel..."
echo ""

# Run experiment
$CMD

# Fix permissions
chown -R $SUDO_USER:$SUDO_USER results/ logs/ 2>/dev/null || true

echo ""
echo "======================================"
echo "Experiment Complete!"
echo "======================================"
echo "Results: results/raw/"
echo "Logs: logs/"