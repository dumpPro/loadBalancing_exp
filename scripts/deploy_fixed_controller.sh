#!/bin/bash
# Deploy Fixed Controllers

echo "======================================"
echo "Deploying FIXED Controllers"
echo "======================================"

# Backup original controllers
if [ ! -f "controllers/wrr_controller.py.original" ]; then
    echo "Backing up original controllers..."
    cp controllers/wrr_controller.py controllers/wrr_controller.py.original
    cp controllers/wlc_controller.py controllers/wlc_controller.py.original
    echo "✓ Backups created"
fi

# Deploy fixed versions
echo ""
echo "Deploying fixed controllers..."
cp controllers/wrr_controller_fixed.py controllers/wrr_controller.py
cp controllers/wlc_controller_fixed.py controllers/wlc_controller.py

echo "✓ Fixed controllers deployed"

# Test syntax
echo ""
echo "Testing syntax..."
python3 -m py_compile controllers/wrr_controller.py
if [ $? -eq 0 ]; then
    echo "✓ WRR controller syntax OK"
else
    echo "✗ WRR controller has syntax errors"
    exit 1
fi

python3 -m py_compile controllers/wlc_controller.py
if [ $? -eq 0 ]; then
    echo "✓ WLC controller syntax OK"
else
    echo "✗ WLC controller has syntax errors"
    exit 1
fi

echo ""
echo "======================================"
echo "Deployment Complete!"
echo "======================================"
echo ""
echo "Key fixes applied:"
echo "  1. ✓ First packet now forwarded after flow installation"
echo "  2. ✓ High priority flows (200) above proactive flows"
echo "  3. ✓ VIP traffic excluded from proactive flows"
echo "  4. ✓ Proper packet_out with buffer handling"
echo ""
echo "To restore original controllers:"
echo "  cp controllers/*.original controllers/"
echo ""
echo "Ready to test!"
echo "  1. Stop old controller: pkill -f ryu-manager"
echo "  2. Start fixed controller:"
echo "     source ~/ryu39/bin/activate"
echo "     ryu-manager controllers/wrr_controller.py"
echo "  3. Run test: sudo python3 scripts/simple_lb_test.py"