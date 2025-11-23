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
