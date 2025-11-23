#!/bin/bash
# Controller Manager Script
# Usage: ./start_controller.sh [wrr|wlc] [equal|capacity|hotspot]

ALGO=${1:-wrr}
WEIGHT=${2:-equal}

echo "======================================"
echo "Starting SDN Controller"
echo "======================================"
echo "Algorithm: $ALGO"
echo "Weights: $WEIGHT"
echo ""

# Check Ryu environment
RYU_ENV="$HOME/ryu39/bin/activate"
if [ ! -f "$RYU_ENV" ]; then
    echo "Error: Ryu environment not found at $RYU_ENV"
    exit 1
fi

# Kill existing controller
pkill -f ryu-manager
sleep 2

# Setup weights
WEIGHT_FILE="config/weights/${WEIGHT}.json"
if [ -f "$WEIGHT_FILE" ]; then
    cp "$WEIGHT_FILE" weights.json
    echo "✓ Weights configured: $WEIGHT"
else
    echo "Warning: Weight file not found, using default"
fi

# Create logs directory
mkdir -p logs

# Start controller
CONTROLLER_FILE="controllers/${ALGO}_controller.py"
LOG_FILE="logs/controller_${ALGO}_${WEIGHT}_$(date +%Y%m%d_%H%M%S).log"

echo ""
echo "Starting controller..."
echo "Log file: $LOG_FILE"
echo ""
echo "Press Ctrl+C to stop controller"
echo "======================================"
echo ""

# Activate Ryu environment and run controller
source "$RYU_ENV"
ryu-manager "$CONTROLLER_FILE" 2>&1 | tee "$LOG_FILE"