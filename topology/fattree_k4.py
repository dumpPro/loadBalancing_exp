from mininet.topo import Topo

class FatTreeK4Topo(Topo):
    """
    FatTree topology with k=4 (classic):
        - Core: 4 switches
        - Aggregation: 8
        - Edge: 8
        - Hosts: 16
    """

    def build(self, k=4):
        pods = k
        half = k // 2

        core_n = half * half
        agg_n = k * half
        edge_n = k * half
        host_n = (k ** 3) // 4

        core = []
        agg = []
        edge = []
        hosts = []

        # --- CORE switches (DPID 1–4)
        for i in range(core_n):
            dpid = format(i + 1, '016x')
            sw = self.addSwitch(f"s{i+1}", dpid=dpid)
            core.append(sw)

        # --- AGGREGATION switches (DPID 5–12)
        for i in range(agg_n):
            dpid_num = i + 5
            dpid = format(dpid_num, '016x')
            sw = self.addSwitch(f"s{dpid_num}", dpid=dpid)
            agg.append(sw)

        # --- EDGE switches (DPID 13–20)
        for i in range(edge_n):
            dpid_num = i + 13
            dpid = format(dpid_num, '016x')
            sw = self.addSwitch(f"s{dpid_num}", dpid=dpid)
            edge.append(sw)

        # --- HOSTS (IP 10.0.0.1–10.0.0.16)
        for i in range(host_n):
            ip = f"10.0.0.{i+1}/24"
            mac = f"00:00:00:00:00:{format(i+1, '02x')}"
            h = self.addHost(f"h{i+1}", ip=ip, mac=mac)
            hosts.append(h)

        # --- EDGE <-> Hosts (2 per edge)
        for e_idx in range(edge_n):
            for j in range(half):
                h_index = e_idx * half + j
                self.addLink(edge[e_idx], hosts[h_index])

        # --- AGG <-> EDGE links (pod-based)
        for pod in range(pods):
            for a in range(half):
                agg_idx = pod * half + a
                for e in range(half):
                    edge_idx = pod * half + e
                    self.addLink(agg[agg_idx], edge[edge_idx])

        # --- CORE <-> AGG links
        for c in range(core_n):
            col = c % half
            for pod in range(pods):
                agg_idx = pod * half + col
                self.addLink(core[c], agg[agg_idx])


topos = {"fattree_k4": (lambda: FatTreeK4Topo())}
