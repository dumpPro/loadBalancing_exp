#!/usr/bin/env python3
"""
Test VIP ARP directly from Mininet
"""

from mininet.net import Mininet
from mininet.node import RemoteController, OVSKernelSwitch
from mininet.log import setLogLevel, info
import sys
import time

sys.path.append('topology')
from fattree_k4 import FatTreeK4Topo

def test_arp():
    setLogLevel('info')
    
    info("\n*** Creating topology\n")
    topo = FatTreeK4Topo()
    net = Mininet(topo=topo, controller=RemoteController, 
                  switch=OVSKernelSwitch, autoSetMacs=True)
    
    net.start()
    time.sleep(5)
    
    h5 = net.get('h5')
    vip = "10.0.0.100"
    
    info("\n*** Testing ARP for VIP\n")
    
    # Clear ARP cache
    h5.cmd('ip -s neigh flush all')
    time.sleep(1)
    
    # Send ARP request
    info(f"  Sending ARP request for {vip}...\n")
    result = h5.cmd(f'arping -c 3 -I h5-eth0 {vip}')
    info(f"  Result:\n{result}\n")
    
    # Check ARP table
    info("\n  Checking ARP table:\n")
    arp_table = h5.cmd('arp -a')
    info(f"  {arp_table}\n")
    
    # Try to ping
    info(f"\n  Trying to ping {vip}...\n")
    ping_result = h5.cmd(f'ping -c 3 {vip}')
    info(f"  {ping_result}\n")
    
    # Check switch flows
    info("\n  Checking flows on s15:\n")
    s15 = net.get('s15')
    flows = s15.cmd('ovs-ofctl dump-flows s15 -O OpenFlow13 | grep -v NXST')
    info(f"  {flows}\n")
    
    net.stop()

if __name__ == '__main__':
    test_arp()