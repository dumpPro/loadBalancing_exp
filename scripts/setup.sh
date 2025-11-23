#!/bin/bash
# Setup script for SDN Load Balancing Research

set -e

echo "======================================"
echo "SDN Load Balancing Research Setup"
echo "======================================"

# Check if running as root for some operations
if [ "$EUID" -eq 0 ]; then 
    echo "Please don't run as root"
    exit 1
fi

# Create directory structure
echo ""
echo "Creating directory structure..."
mkdir -p config/weights
mkdir -p topology
mkdir -p controllers
mkdir -p traffic
mkdir -p scripts
mkdir -p monitoring
mkdir -p results/raw/{wrr,wlc}
mkdir -p results/processed
mkdir -p results/figures
mkdir -p analysis
mkdir -p logs/{controller,mininet,traffic}

# Create weight configuration files
echo ""
echo "Creating weight configurations..."

# Equal weights
cat > config/weights/equal.json << EOF
{
  "10.0.0.1": 1,
  "10.0.0.2": 1,
  "10.0.0.3": 1,
  "10.0.0.4": 1
}
EOF

# Capacity-based weights
cat > config/weights/capacity.json << EOF
{
  "10.0.0.1": 3,
  "10.0.0.2": 1,
  "10.0.0.3": 2,
  "10.0.0.4": 1
}
EOF

# Hotspot weights
cat > config/weights/hotspot.json << EOF
{
  "10.0.0.1": 4,
  "10.0.0.2": 1,
  "10.0.0.3": 1,
  "10.0.0.4": 1
}
EOF

echo "✓ Weight configurations created"

# Check Python version
echo ""
echo "Checking Python installation..."
python3 --version

# Check if Ryu environment exists
echo ""
echo "Checking Ryu environment..."
if [ -d "$HOME/ryu39" ]; then
    echo "✓ Ryu environment found at ~/ryu39"
else
    echo "⚠ Ryu environment not found at ~/ryu39"
    echo "  Creating Ryu virtual environment..."
    python3 -m venv ~/ryu39
    source ~/ryu39/bin/activate
    pip install --upgrade pip
    pip install ryu==4.34
    deactivate
    echo "✓ Ryu environment created"
fi

# Install Python dependencies
echo ""
echo "Installing Python dependencies..."
if [ -f "requirements.txt" ]; then
    pip3 install -r requirements.txt
    echo "✓ Python dependencies installed"
else
    echo "⚠ requirements.txt not found"
fi

# Check Mininet installation
echo ""
echo "Checking Mininet installation..."
if command -v mn &> /dev/null; then
    echo "✓ Mininet is installed"
    mn --version
else
    echo "⚠ Mininet not found"
    echo "  Install with: sudo apt-get install mininet"
fi

# Check iperf3 installation
echo ""
echo "Checking iperf3 installation..."
if command -v iperf3 &> /dev/null; then
    echo "✓ iperf3 is installed"
    iperf3 --version
else
    echo "⚠ iperf3 not found"
    echo "  Install with: sudo apt-get install iperf3"
fi

# Check Open vSwitch
echo ""
echo "Checking Open vSwitch..."
if command -v ovs-vsctl &> /dev/null; then
    echo "✓ Open vSwitch is installed"
    ovs-vsctl --version | head -1
else
    echo "⚠ Open vSwitch not found"
    echo "  Install with: sudo apt-get install openvswitch-switch"
fi

# Make scripts executable
echo ""
echo "Making scripts executable..."
chmod +x scripts/*.sh
chmod +x scripts/*.py
chmod +x monitoring/*.py
echo "✓ Scripts are executable"

# Test controller syntax
echo ""
echo "Testing controller syntax..."
if [ -f "controllers/wrr_controller.py" ]; then
    python3 -m py_compile controllers/wrr_controller.py
    echo "✓ WRR controller syntax OK"
fi

if [ -f "controllers/wlc_controller.py" ]; then
    python3 -m py_compile controllers/wlc_controller.py
    echo "✓ WLC controller syntax OK"
fi

# Create README
cat > README.md << 'EOF'
# SDN Load Balancing Research

## Struktur Proyek
```
sdn-load-balancing/
├── config/           # Konfigurasi eksperimen
├── topology/         # Definisi topologi Fat-Tree
├── controllers/      # Controller WRR dan WLC
├── scripts/          # Script otomasi
├── monitoring/       # Pengumpul metrik
├── results/          # Hasil eksperimen
└── analysis/         # Analisis dan visualisasi
```

## Cara Menjalankan

### 1. Quick Test (Single Test)
```bash
python3 scripts/run_experiment.py --quick
```

### 2. Full Experiment
```bash
python3 scripts/run_experiment.py
```

### 3. Custom Test
```bash
python3 scripts/run_experiment.py \
  --algorithms wrr wlc \
  --loads L1 L2 H1 \
  --weights A_equal B_capacity
```

## Menjalankan Manual

### Terminal 1: Controller
```bash
source ~/ryu39/bin/activate
ryu-manager controllers/wrr_controller.py
```

### Terminal 2: Mininet
```bash
sudo mn --custom topology/fattree_k4.py --topo fattree_k4 \
  --controller remote --switch ovsk,protocols=OpenFlow13
```

### Terminal 3: Traffic Generation
```bash
# Dari Mininet CLI
mininet> h5 iperf3 -c 10.0.0.100 -u -b 64K -t 60 &
```

## Analisis Hasil
```bash
python3 analysis/process_results.py
python3 analysis/plot_graphs.py
```
EOF

echo ""
echo "======================================"
echo "Setup Complete!"
echo "======================================"
echo ""
echo "Next steps:"
echo "1. Run quick test: python3 scripts/run_experiment.py --quick"
echo "2. Check results in: results/"
echo "3. View logs in: logs/"
echo ""
echo "For full experiment (30 reps x 8 loads x 3 weights x 2 algos = 1440 tests):"
echo "  python3 scripts/run_experiment.py"
echo ""