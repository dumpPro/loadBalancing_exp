#!/bin/bash
# Fix typos in controller files

echo "Fixing controller typos..."

# Fix WRR controller - line 432 typo
sed -i 's/OFPacketOut/OFPPacketOut/g' controllers/wrr_controller.py

echo "✓ Fixed OFPacketOut → OFPPacketOut in wrr_controller.py"

# Test syntax
python3 -m py_compile controllers/wrr_controller.py
if [ $? -eq 0 ]; then
    echo "✓ WRR controller syntax OK"
else
    echo "✗ WRR controller has syntax errors"
fi

python3 -m py_compile controllers/wlc_controller.py
if [ $? -eq 0 ]; then
    echo "✓ WLC controller syntax OK"
else
    echo "✗ WLC controller has syntax errors"
fi

echo ""
echo "Controllers ready to use!"