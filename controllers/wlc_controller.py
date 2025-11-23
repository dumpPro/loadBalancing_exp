# Same fixes applied to WLC controller
# Key change: Forward first packet after installing flows

from ryu.base import app_manager
from ryu.controller import ofp_event
from ryu.controller.handler import CONFIG_DISPATCHER, MAIN_DISPATCHER, set_ev_cls
from ryu.ofproto import ofproto_v1_3
from ryu.lib.packet import packet, ethernet, arp, ipv4, tcp, udp
import time
import json
import os
from datetime import datetime
from collections import defaultdict


class WLCLoadBalancerController(app_manager.RyuApp):
    """
    Weighted Least Connection Load Balancer - FIXED VERSION
    """
    
    OFP_VERSIONS = [ofproto_v1_3.OFP_VERSION]

    def __init__(self, *args, **kwargs):
        super(WLCLoadBalancerController, self).__init__(*args, **kwargs)
        self.logger.info("=" * 70)
        self.logger.info("WLC Load Balancer (FIXED) Started")
        self.logger.info("=" * 70)
        
        self.VIP = "10.0.0.100"
        
        self.servers = {
            "10.0.0.1": {"mac": "00:00:00:00:00:01", "weight": 4, "active_conns": 0},
            "10.0.0.2": {"mac": "00:00:00:00:00:02", "weight": 3, "active_conns": 0},
            "10.0.0.3": {"mac": "00:00:00:00:00:03", "weight": 2, "active_conns": 0},
            "10.0.0.4": {"mac": "00:00:00:00:00:04", "weight": 1, "active_conns": 0},
        }
        
        self.load_weights_config()
        
        self.active_connections = {}
        self.connection_timeouts = {}
        self.CONNECTION_TIMEOUT = 60
        
        self.datapaths = {}
        self.mac_to_port = defaultdict(dict)
        self.arp_table = {}
        self.arp_cache = {}
        
        self.lb_stats = {server: 0 for server in self.servers.keys()}
        self.flow_counter = 0
        
        os.makedirs("results/raw/wlc", exist_ok=True)
        self.conn_log = "results/raw/wlc/connections.txt"
        with open(self.conn_log, "w") as f:
            f.write("timestamp,client_ip,client_port,vip,selected_server,protocol,active_conns\n")


    def load_weights_config(self):
        try:
            with open("weights.json") as f:
                config = json.load(f)
                for server_ip, weight in config.items():
                    if server_ip in self.servers:
                        self.servers[server_ip]["weight"] = weight
                self.logger.info(f"Loaded weights: {config}")
        except:
            self.logger.info("Using default weights")


    def pick_server_wlc(self, client_ip, client_port, proto):
        conn_key = (client_ip, 0, "ICMP") if proto == "ICMP" else (client_ip, client_port, proto)
        
        if conn_key in self.active_connections:
            server = self.active_connections[conn_key]
            self.connection_timeouts[conn_key] = time.time()
            return server, False
        
        min_ratio = float('inf')
        selected_server = None
        
        for server_ip, info in self.servers.items():
            weight = info["weight"]
            active = info["active_conns"]
            ratio = active / weight if weight > 0 else float('inf')
            
            if ratio < min_ratio:
                min_ratio = ratio
                selected_server = server_ip
        
        if selected_server is None:
            selected_server = list(self.servers.keys())[0]
        
        self.active_connections[conn_key] = selected_server
        self.connection_timeouts[conn_key] = time.time()
        self.servers[selected_server]["active_conns"] += 1
        self.lb_stats[selected_server] += 1
        
        return selected_server, True


    @set_ev_cls(ofp_event.EventOFPSwitchFeatures, CONFIG_DISPATCHER)
    def switch_features_handler(self, ev):
        datapath = ev.msg.datapath
        parser = datapath.ofproto_parser
        dpid = datapath.id

        self.datapaths[dpid] = datapath
        self.mac_to_port[dpid] = {}

        self.del_flow(datapath, parser.OFPMatch())
        
        match = parser.OFPMatch(eth_type=0x86dd)
        self.add_flow(datapath, 200, match, [])

        match = parser.OFPMatch()
        actions = [parser.OFPActionOutput(datapath.ofproto.OFPP_CONTROLLER, 
                                         datapath.ofproto.OFPCML_NO_BUFFER)]
        self.add_flow(datapath, 0, match, actions)


    def add_flow(self, datapath, priority, match, actions, idle_timeout=0, hard_timeout=0):
        parser = datapath.ofproto_parser
        inst = [parser.OFPInstructionActions(datapath.ofproto.OFPIT_APPLY_ACTIONS, actions)]
        mod = parser.OFPFlowMod(
            datapath=datapath,
            priority=priority,
            match=match,
            instructions=inst,
            idle_timeout=idle_timeout,
            hard_timeout=hard_timeout
        )
        datapath.send_msg(mod)


    def del_flow(self, datapath, match):
        mod = datapath.ofproto_parser.OFPFlowMod(
            datapath=datapath,
            command=datapath.ofproto.OFPFC_DELETE,
            out_port=datapath.ofproto.OFPP_ANY,
            out_group=datapath.ofproto.OFPG_ANY,
            match=match
        )
        datapath.send_msg(mod)


    @set_ev_cls(ofp_event.EventOFPPacketIn, MAIN_DISPATCHER)
    def packet_in_handler(self, ev):
        msg = ev.msg
        datapath = msg.datapath
        dpid = datapath.id
        in_port = msg.match['in_port']

        pkt = packet.Packet(msg.data)
        eth = pkt.get_protocol(ethernet.ethernet)
        
        if eth.ethertype == 0x88cc:
            return

        self.mac_to_port[dpid][eth.src] = in_port

        if eth.ethertype == 0x0806:
            self.handle_arp(datapath, in_port, pkt, eth)
            return

        if eth.ethertype == 0x0800:
            self.handle_ip(datapath, in_port, pkt, eth, msg)
            return


    def handle_ip(self, datapath, in_port, pkt, eth, msg):
        """FIXED: Now forwards first packet"""
        dpid = datapath.id
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        
        ip_pkt = pkt.get_protocol(ipv4.ipv4)
        if not ip_pkt:
            return
        
        src_ip = ip_pkt.src
        dst_ip = ip_pkt.dst
        
        tcp_pkt = pkt.get_protocol(tcp.tcp)
        udp_pkt = pkt.get_protocol(udp.udp)
        
        if tcp_pkt:
            src_port, dst_port, proto, ip_proto = tcp_pkt.src_port, tcp_pkt.dst_port, "TCP", 6
        elif udp_pkt:
            src_port, dst_port, proto, ip_proto = udp_pkt.src_port, udp_pkt.dst_port, "UDP", 17
        else:
            src_port, dst_port, proto, ip_proto = 0, 0, "ICMP", ip_pkt.proto
        
        if dst_ip == self.VIP:
            selected_server, is_new = self.pick_server_wlc(src_ip, src_port, proto)
            server_info = self.servers[selected_server]
            
            if is_new:
                self.flow_counter += 1
                self.logger.info(
                    f"[WLC-NEW] Flow #{self.flow_counter}: "
                    f"{src_ip}:{src_port} -> VIP => {selected_server} ({proto})"
                )
            
            # Build matches
            if tcp_pkt:
                match_fwd = parser.OFPMatch(eth_type=0x0800, ipv4_src=src_ip, 
                                            ipv4_dst=self.VIP, ip_proto=6,
                                            tcp_src=src_port, tcp_dst=dst_port)
            elif udp_pkt:
                match_fwd = parser.OFPMatch(eth_type=0x0800, ipv4_src=src_ip,
                                            ipv4_dst=self.VIP, ip_proto=17,
                                            udp_src=src_port, udp_dst=dst_port)
            else:
                match_fwd = parser.OFPMatch(eth_type=0x0800, ipv4_src=src_ip,
                                            ipv4_dst=self.VIP, ip_proto=ip_proto)
            
            # Get output port
            out_port = self.get_simple_path(dpid, selected_server)
            if out_port is None:
                return
            
            # Forward actions
            actions_fwd = [
                parser.OFPActionSetField(ipv4_dst=selected_server),
                parser.OFPActionSetField(eth_dst=server_info["mac"]),
                parser.OFPActionOutput(out_port)
            ]
            
            # Install forward flow
            self.add_flow(datapath, 200, match_fwd, actions_fwd, 
                         idle_timeout=120, hard_timeout=0)
            
            # Reverse flow
            if tcp_pkt:
                match_rev = parser.OFPMatch(eth_type=0x0800, ipv4_src=selected_server,
                                            ipv4_dst=src_ip, ip_proto=6,
                                            tcp_src=dst_port, tcp_dst=src_port)
            elif udp_pkt:
                match_rev = parser.OFPMatch(eth_type=0x0800, ipv4_src=selected_server,
                                            ipv4_dst=src_ip, ip_proto=17,
                                            udp_src=dst_port, udp_dst=src_port)
            else:
                match_rev = parser.OFPMatch(eth_type=0x0800, ipv4_src=selected_server,
                                            ipv4_dst=src_ip, ip_proto=ip_proto)
            
            actions_rev = [
                parser.OFPActionSetField(ipv4_src=self.VIP),
                parser.OFPActionOutput(in_port)
            ]
            
            self.add_flow(datapath, 200, match_rev, actions_rev,
                         idle_timeout=120, hard_timeout=0)
            
            # ===== CRITICAL: Forward first packet =====
            data = msg.data if msg.buffer_id == ofproto.OFP_NO_BUFFER else None
            out = parser.OFPPacketOut(
                datapath=datapath,
                buffer_id=msg.buffer_id,
                in_port=in_port,
                actions=actions_fwd,
                data=data
            )
            datapath.send_msg(out)
            return


    def handle_arp(self, datapath, in_port, pkt, eth):
        parser = datapath.ofproto_parser
        arp_pkt = pkt.get_protocol(arp.arp)
        
        if arp_pkt.opcode == arp.ARP_REQUEST and arp_pkt.dst_ip == self.VIP:
            self.logger.info(f"[ARP] VIP request from {arp_pkt.src_ip}")
            
            reply = packet.Packet()
            reply.add_protocol(ethernet.ethernet(
                dst=eth.src, src="00:00:00:00:00:FF", ethertype=eth.ethertype))
            reply.add_protocol(arp.arp(
                opcode=arp.ARP_REPLY,
                src_mac="00:00:00:00:00:FF", src_ip=self.VIP,
                dst_mac=arp_pkt.src_mac, dst_ip=arp_pkt.src_ip))
            
            actions = [parser.OFPActionOutput(in_port)]
            out = parser.OFPPacketOut(
                datapath=datapath,
                buffer_id=datapath.ofproto.OFP_NO_BUFFER,
                in_port=datapath.ofproto.OFPP_CONTROLLER,
                actions=actions,
                data=reply.data
            )
            datapath.send_msg(out)


    def get_simple_path(self, dpid, server_ip):
        """Simplified path calculation"""
        server_to_edge = {
            "10.0.0.1": (13, 1), "10.0.0.2": (13, 2),
            "10.0.0.3": (14, 1), "10.0.0.4": (14, 2)
        }
        
        if server_ip not in server_to_edge:
            return None
        
        target_edge, host_port = server_to_edge[server_ip]
        
        if dpid == target_edge:
            return host_port
        if 13 <= dpid <= 20:
            return 3
        return 1


    def log_connection(self, client_ip, client_port, vip, server, proto, active):
        try:
            with open(self.conn_log, "a") as f:
                ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
                f.write(f"{ts},{client_ip},{client_port},{vip},{server},{proto},{active}\n")
        except Exception as e:
            self.logger.error(f"Log failed: {e}")