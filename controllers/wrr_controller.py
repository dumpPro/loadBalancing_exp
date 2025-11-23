from ryu.base import app_manager
from ryu.controller import ofp_event
from ryu.controller.handler import CONFIG_DISPATCHER, MAIN_DISPATCHER, set_ev_cls
from ryu.ofproto import ofproto_v1_3
from ryu.lib.packet import packet, ethernet, arp, ipv4, tcp, udp
import time
import json
import os
from datetime import datetime


class WRRLoadBalancerController(app_manager.RyuApp):
    """
    Weighted Round Robin Load Balancer - FIXED: TCP Connection Aware
    
    CRITICAL FIX: Now properly handles TCP connections by mapping client IP
    to same server during connection retries
    """
    
    OFP_VERSIONS = [ofproto_v1_3.OFP_VERSION]

    def __init__(self, *args, **kwargs):
        super(WRRLoadBalancerController, self).__init__(*args, **kwargs)
        self.logger.info("=" * 70)
        self.logger.info("WRR Load Balancer Controller (TCP-AWARE) Started")
        self.logger.info("=" * 70)
        
        # ===== LOAD BALANCER CONFIGURATION =====
        self.VIP = "10.0.0.100"
        
        self.servers = {
            "10.0.0.1": {"mac": "00:00:00:00:00:01", "weight": 4},
            "10.0.0.2": {"mac": "00:00:00:00:00:02", "weight": 3},
            "10.0.0.3": {"mac": "00:00:00:00:00:03", "weight": 2},
            "10.0.0.4": {"mac": "00:00:00:00:00:04", "weight": 1},
        }
        
        self.load_weights_config()

        # Build WRR schedule
        self.wrr_schedule = []
        for server_ip, info in self.servers.items():
            self.wrr_schedule.extend([server_ip] * info["weight"])
        
        self.wrr_index = 0
        self.logger.info(f"VIP: {self.VIP}")
        self.logger.info(f"WRR Schedule: {self.wrr_schedule}")
        
        # ===== DATA STRUCTURES =====
        self.datapaths = {}
        self.mac_to_port = {}
        self.arp_table = {}
        self.arp_cache = {}
        
        # CRITICAL: Track client->server mapping for TCP connection persistence
        # Key: (client_ip, dst_port), Value: selected_server
        self.client_to_server = {}
        
        # Track which clients have active flows (for cleanup)
        self.active_flows = {}  # Key: (client_ip, dst_port), Value: timestamp
        
        # Statistics
        self.lb_stats = {server: 0 for server in self.servers.keys()}
        self.flow_counter = 0
        
        # Results logging
        os.makedirs("results/raw/wrr", exist_ok=True)
        self.conn_log = "results/raw/wrr/connections.txt"
        with open(self.conn_log, "w") as f:
            f.write("timestamp,client_ip,client_port,vip,selected_server,protocol\n")
        
        self.logger.info("=" * 70)


    def load_weights_config(self):
        """Load server weights from config file"""
        try:
            with open("weights.json") as f:
                config = json.load(f)
                for server_ip, weight in config.items():
                    if server_ip in self.servers:
                        self.servers[server_ip]["weight"] = weight
                self.logger.info(f"Loaded weights from weights.json: {config}")
        except Exception as e:
            self.logger.info(f"Using default weights")


    def pick_server_wrr(self, client_ip, dst_port, proto):
        """
        Select server using Weighted Round Robin
        
        CRITICAL: For TCP, we maintain connection persistence based on 
        (client_ip, dst_port) to ensure connection retries go to same server
        """
        # For TCP, check if this client already has a mapping for this dest port
        if proto == "TCP":
            client_key = (client_ip, dst_port)
            
            # Check if mapping exists and is recent (< 2 minutes old)
            if client_key in self.client_to_server:
                if client_key in self.active_flows:
                    age = time.time() - self.active_flows[client_key]
                    if age < 120:  # Mapping valid for 2 minutes
                        selected = self.client_to_server[client_key]
                        self.logger.debug(
                            f"Reusing mapping: {client_ip}:{dst_port} -> {selected} "
                            f"(age: {age:.1f}s)"
                        )
                        return selected, False
        
        # New connection - select using WRR
        if not self.wrr_schedule:
            selected = list(self.servers.keys())[0]
        else:
            selected = self.wrr_schedule[self.wrr_index]
            self.wrr_index = (self.wrr_index + 1) % len(self.wrr_schedule)
        
        # Store mapping for TCP connections
        if proto == "TCP":
            client_key = (client_ip, dst_port)
            self.client_to_server[client_key] = selected
            self.active_flows[client_key] = time.time()
        
        self.lb_stats[selected] += 1
        return selected, True


    @set_ev_cls(ofp_event.EventOFPSwitchFeatures, CONFIG_DISPATCHER)
    def switch_features_handler(self, ev):
        datapath = ev.msg.datapath
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        dpid = datapath.id

        self.logger.info(f"Switch s{dpid} connected")
        self.datapaths[dpid] = datapath
        self.mac_to_port.setdefault(dpid, {})

        # Delete all existing flows
        self.del_flow(datapath, parser.OFPMatch())

        # Drop IPv6
        match = parser.OFPMatch(eth_type=0x86dd)
        self.add_flow(datapath, 200, match, [])
        
        # Install VIP ARP flow
        match_arp_vip = parser.OFPMatch(
            eth_type=0x0806,
            arp_op=1,
            arp_tpa=self.VIP
        )
        actions_arp = [parser.OFPActionOutput(ofproto.OFPP_CONTROLLER, 
                                              ofproto.OFPCML_NO_BUFFER)]
        self.add_flow(datapath, 300, match_arp_vip, actions_arp)

        # Table-miss flow
        match = parser.OFPMatch()
        actions = [parser.OFPActionOutput(ofproto.OFPP_CONTROLLER, 
                                         ofproto.OFPCML_NO_BUFFER)]
        self.add_flow(datapath, 0, match, actions)
        
        # Install proactive flows for non-VIP traffic
        self.install_proactive_flows(datapath, dpid)


    def install_proactive_flows(self, datapath, dpid):
        """Install proactive flows ONLY for non-VIP traffic"""
        parser = datapath.ofproto_parser
        
        # Send VIP traffic to controller
        match_vip = parser.OFPMatch(eth_type=0x0800, ipv4_dst=self.VIP)
        actions_vip = [parser.OFPActionOutput(datapath.ofproto.OFPP_CONTROLLER,
                                               datapath.ofproto.OFPCML_NO_BUFFER)]
        self.add_flow(datapath, 150, match_vip, actions_vip)
        
        self.logger.info(f"  s{dpid}: Installed VIP flow (priority 150) -> CONTROLLER")
        
        # Install normal proactive flows for non-VIP traffic
        if 1 <= dpid <= 4:  # Core switches
            for pod in range(4):
                for offset in range(4):
                    dst_ip = f"10.0.0.{pod * 4 + offset + 1}"
                    if dst_ip == self.VIP:
                        continue
                    match = parser.OFPMatch(eth_type=0x0800, ipv4_dst=dst_ip)
                    actions = [parser.OFPActionOutput(pod + 1)]
                    self.add_flow(datapath, 100, match, actions)
            
        elif 5 <= dpid <= 12:  # Aggregation
            pod = (dpid - 5) // 2
            agg_in_pod = (dpid - 5) % 2
            pod_start = pod * 4 + 1
            
            # Local pod traffic
            for edge_offset in range(2):
                for host_offset in range(2):
                    host_num = pod_start + edge_offset * 2 + host_offset
                    dst_ip = f"10.0.0.{host_num}"
                    if dst_ip == self.VIP:
                        continue
                    match = parser.OFPMatch(eth_type=0x0800, ipv4_dst=dst_ip)
                    actions = [parser.OFPActionOutput(edge_offset + 1)]
                    self.add_flow(datapath, 100, match, actions)
            
            # Remote pod traffic
            for remote_pod in range(4):
                if remote_pod != pod:
                    for offset in range(4):
                        remote_host = remote_pod * 4 + offset + 1
                        dst_ip = f"10.0.0.{remote_host}"
                        if dst_ip == self.VIP:
                            continue
                        out_port = 3 if agg_in_pod == 0 else 4
                        match = parser.OFPMatch(eth_type=0x0800, ipv4_dst=dst_ip)
                        actions = [parser.OFPActionOutput(out_port)]
                        self.add_flow(datapath, 100, match, actions)
            
        elif 13 <= dpid <= 20:  # Edge
            edge_num = dpid - 13
            
            # Direct host connections
            for i in range(2):
                host_num = edge_num * 2 + i + 1
                dst_ip = f"10.0.0.{host_num}"
                if dst_ip == self.VIP:
                    continue
                match = parser.OFPMatch(eth_type=0x0800, ipv4_dst=dst_ip)
                actions = [parser.OFPActionOutput(i + 1)]
                self.add_flow(datapath, 100, match, actions)
            
            # Remote hosts
            for remote_host in range(1, 17):
                local_start = edge_num * 2 + 1
                local_end = edge_num * 2 + 2
                
                if remote_host < local_start or remote_host > local_end:
                    dst_ip = f"10.0.0.{remote_host}"
                    if dst_ip == self.VIP:
                        continue
                    out_port = 3 if remote_host % 2 == 1 else 4
                    match = parser.OFPMatch(eth_type=0x0800, ipv4_dst=dst_ip)
                    actions = [parser.OFPActionOutput(out_port)]
                    self.add_flow(datapath, 90, match, actions)


    def add_flow(self, datapath, priority, match, actions, idle_timeout=0, hard_timeout=0):
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        inst = [parser.OFPInstructionActions(ofproto.OFPIT_APPLY_ACTIONS, actions)]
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
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        mod = parser.OFPFlowMod(
            datapath=datapath,
            command=ofproto.OFPFC_DELETE,
            out_port=ofproto.OFPP_ANY,
            out_group=ofproto.OFPG_ANY,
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
        
        if eth.ethertype == 0x88cc:  # LLDP
            return

        # Learn MAC address
        self.mac_to_port[dpid][eth.src] = in_port

        # Handle ARP
        if eth.ethertype == 0x0806:
            self.handle_arp(datapath, in_port, pkt, eth)
            return

        # Handle IP packets
        if eth.ethertype == 0x0800:
            self.handle_ip(datapath, in_port, pkt, eth, msg)
            return


    def handle_ip(self, datapath, in_port, pkt, eth, msg):
        """Handle IP packets with VIP load balancing - TCP AWARE"""
        dpid = datapath.id
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        
        ip_pkt = pkt.get_protocol(ipv4.ipv4)
        if not ip_pkt:
            return
        
        src_ip = ip_pkt.src
        dst_ip = ip_pkt.dst
        
        # Get transport layer info
        tcp_pkt = pkt.get_protocol(tcp.tcp)
        udp_pkt = pkt.get_protocol(udp.udp)
        
        if tcp_pkt:
            src_port = tcp_pkt.src_port
            dst_port = tcp_pkt.dst_port
            proto = "TCP"
            ip_proto = 6
        elif udp_pkt:
            src_port = udp_pkt.src_port
            dst_port = udp_pkt.dst_port
            proto = "UDP"
            ip_proto = 17
        else:
            src_port = ip_pkt.identification if hasattr(ip_pkt, 'identification') else 0
            dst_port = 0
            proto = "ICMP"
            ip_proto = ip_pkt.proto
        
        # ===== LOAD BALANCING LOGIC =====
        if dst_ip == self.VIP:
            # Select real server using WRR (with TCP awareness)
            selected_server, is_new = self.pick_server_wrr(src_ip, dst_port, proto)
            server_info = self.servers[selected_server]
            
            if is_new:
                self.flow_counter += 1
                self.logger.info(
                    f"[LB-NEW] Flow #{self.flow_counter}: "
                    f"{src_ip}:{src_port} -> VIP:{dst_port} => "
                    f"Server {selected_server} ({proto})"
                )
                self.log_connection(src_ip, src_port, self.VIP, selected_server, proto)
            
            # Build match for forward flow
            if tcp_pkt:
                match_fwd = parser.OFPMatch(
                    eth_type=0x0800,
                    ipv4_src=src_ip,
                    ipv4_dst=self.VIP,
                    ip_proto=6,
                    tcp_dst=dst_port  # CRITICAL: Only match dst_port for TCP
                                      # This allows retries with different src_port
                )
            elif udp_pkt:
                match_fwd = parser.OFPMatch(
                    eth_type=0x0800,
                    ipv4_src=src_ip,
                    ipv4_dst=self.VIP,
                    ip_proto=17,
                    udp_src=src_port,
                    udp_dst=dst_port
                )
            else:
                match_fwd = parser.OFPMatch(
                    eth_type=0x0800,
                    ipv4_src=src_ip,
                    ipv4_dst=self.VIP,
                    ip_proto=ip_proto
                )
            
            # Find output port to server
            out_port = self.get_path_to_server(dpid, selected_server)
            
            if out_port is None:
                self.logger.warning(f"Cannot find path to {selected_server} from s{dpid}")
                return
            
            # Actions: rewrite dst IP/MAC, output to server
            actions_fwd = [
                parser.OFPActionSetField(ipv4_dst=selected_server),
                parser.OFPActionSetField(eth_dst=server_info["mac"]),
                parser.OFPActionOutput(out_port)
            ]
            
            # Install forward flow with HIGH priority
            self.add_flow(datapath, 200, match_fwd, actions_fwd, 
                         idle_timeout=120, hard_timeout=0)
            
            # Build match for reverse flow
            if tcp_pkt:
                match_rev = parser.OFPMatch(
                    eth_type=0x0800,
                    ipv4_src=selected_server,
                    ipv4_dst=src_ip,
                    ip_proto=6,
                    tcp_src=dst_port  # Match server response port
                )
            elif udp_pkt:
                match_rev = parser.OFPMatch(
                    eth_type=0x0800,
                    ipv4_src=selected_server,
                    ipv4_dst=src_ip,
                    ip_proto=17,
                    udp_src=dst_port,
                    udp_dst=src_port
                )
            else:
                match_rev = parser.OFPMatch(
                    eth_type=0x0800,
                    ipv4_src=selected_server,
                    ipv4_dst=src_ip,
                    ip_proto=ip_proto
                )
            
            # Find output port back to client
            out_port_rev = self.get_path_to_host(dpid, src_ip)
            if out_port_rev is None:
                out_port_rev = in_port
            
            # Actions: rewrite src IP back to VIP
            actions_rev = [
                parser.OFPActionSetField(ipv4_src=self.VIP),
                parser.OFPActionOutput(out_port_rev)
            ]
            
            # Install reverse flow
            self.add_flow(datapath, 200, match_rev, actions_rev,
                         idle_timeout=120, hard_timeout=0)
            
            # Forward the first packet
            data = msg.data if msg.buffer_id == ofproto.OFP_NO_BUFFER else None
            out = parser.OFPPacketOut(
                datapath=datapath,
                buffer_id=msg.buffer_id,
                in_port=in_port,
                actions=actions_fwd,
                data=data
            )
            datapath.send_msg(out)
            
            self.logger.debug(f"Forwarded packet: {src_ip}:{src_port} -> {selected_server}:{dst_port}")
            return
        
        # ===== NORMAL FORWARDING (non-VIP) =====
        dst_mac = eth.dst
        
        if dst_mac in self.mac_to_port[dpid]:
            out_port = self.mac_to_port[dpid][dst_mac]
        else:
            out_port = ofproto.OFPP_FLOOD
        
        actions = [parser.OFPActionOutput(out_port)]
        
        if out_port != ofproto.OFPP_FLOOD:
            match = parser.OFPMatch(eth_dst=dst_mac)
            self.add_flow(datapath, 10, match, actions, idle_timeout=30)
        
        data = msg.data if msg.buffer_id == ofproto.OFP_NO_BUFFER else None
        out = parser.OFPPacketOut(
            datapath=datapath,
            buffer_id=msg.buffer_id,
            in_port=in_port,
            actions=actions,
            data=data
        )
        datapath.send_msg(out)


    def handle_arp(self, datapath, in_port, pkt, eth):
        """Handle ARP with VIP support"""
        dpid = datapath.id
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser

        arp_pkt = pkt.get_protocol(arp.arp)
        if not arp_pkt:
            return
            
        src_ip = arp_pkt.src_ip
        dst_ip = arp_pkt.dst_ip
        src_mac = arp_pkt.src_mac

        # Learn ARP mapping
        self.arp_table[src_ip] = src_mac

        # Handle VIP ARP requests
        if arp_pkt.opcode == arp.ARP_REQUEST and dst_ip == self.VIP:
            self.logger.info(f"[ARP-VIP] Request from {src_ip} (MAC:{src_mac}) on s{dpid} port {in_port}")

            # Create ARP reply
            reply_pkt = packet.Packet()
            
            reply_pkt.add_protocol(ethernet.ethernet(
                ethertype=0x0806,
                dst=src_mac,
                src="00:00:00:00:00:ff"
            ))
            
            reply_pkt.add_protocol(arp.arp(
                opcode=arp.ARP_REPLY,
                src_mac="00:00:00:00:00:ff",
                src_ip=self.VIP,
                dst_mac=src_mac,
                dst_ip=src_ip
            ))
            
            reply_pkt.serialize()
            
            self.logger.info(f"[ARP-VIP] Sending reply: VIP {self.VIP} is at 00:00:00:00:00:ff")

            actions = [parser.OFPActionOutput(in_port)]
            out = parser.OFPPacketOut(
                datapath=datapath,
                buffer_id=ofproto.OFP_NO_BUFFER,
                in_port=ofproto.OFPP_CONTROLLER,
                actions=actions,
                data=reply_pkt.data
            )
            datapath.send_msg(out)
            return

        # ARP flood prevention
        arp_key = (dpid, src_ip, dst_ip, arp_pkt.opcode)
        current_time = time.time()

        if arp_key in self.arp_cache:
            if current_time - self.arp_cache[arp_key] < 5:
                return

        self.arp_cache[arp_key] = current_time

        # Flood ARP
        out_ports = self.get_arp_output_ports(dpid, in_port, dst_ip)

        for port in out_ports:
            if port != in_port:
                actions = [parser.OFPActionOutput(port)]
                out = parser.OFPPacketOut(
                    datapath=datapath,
                    buffer_id=ofproto.OFP_NO_BUFFER,
                    in_port=in_port,
                    actions=actions,
                    data=pkt.data
                )
                datapath.send_msg(out)


    def get_arp_output_ports(self, dpid, in_port, dst_ip):
        """Determine ARP output ports"""
        out_ports = []
        
        if 13 <= dpid <= 20:  # Edge
            edge_num = dpid - 13
            local_ips = [f"10.0.0.{edge_num * 2 + 1}", 
                        f"10.0.0.{edge_num * 2 + 2}"]
            
            if in_port <= 2:
                if dst_ip in local_ips:
                    out_ports = [local_ips.index(dst_ip) + 1]
                else:
                    out_ports = [3, 4]
            else:
                out_ports = [1, 2]
                
        elif 5 <= dpid <= 12:  # Aggregation
            pod = (dpid - 5) // 2
            pod_start = pod * 4 + 1
            pod_end = pod * 4 + 4
            
            if in_port <= 2:
                try:
                    host_num = int(dst_ip.split('.')[-1])
                    if pod_start <= host_num <= pod_end:
                        edge_offset = (host_num - pod_start) // 2
                        out_ports = [edge_offset + 1]
                    else:
                        out_ports = [3, 4]
                except:
                    out_ports = [3, 4]
            else:
                out_ports = [1, 2]
                
        elif 1 <= dpid <= 4:  # Core
            try:
                host_num = int(dst_ip.split('.')[-1])
                if 1 <= host_num <= 16:
                    target_pod = (host_num - 1) // 4
                    out_ports = [target_pod + 1]
                else:
                    out_ports = [1, 2, 3, 4]
            except:
                out_ports = [1, 2, 3, 4]
        
        return out_ports


    def get_path_to_server(self, dpid, server_ip):
        """Determine output port to reach server"""
        server_to_edge = {
            "10.0.0.1": (13, 1),
            "10.0.0.2": (13, 2),
            "10.0.0.3": (14, 1),
            "10.0.0.4": (14, 2),
        }

        if server_ip not in server_to_edge:
            return None

        target_edge, host_port = server_to_edge[server_ip]

        if dpid == target_edge:
            return host_port

        if 13 <= dpid <= 20:
            return 3 if int(server_ip.split('.')[-1]) % 2 == 1 else 4

        if 5 <= dpid <= 12:
            return 3 if int(server_ip.split('.')[-1]) % 2 == 1 else 4

        if 1 <= dpid <= 4:
            return 1

        return None


    def get_path_to_host(self, dpid, host_ip):
        """Get output port to reach host"""
        try:
            host_num = int(host_ip.split('.')[-1])
            edge_dpid = 13 + (host_num - 1) // 2
            host_port = ((host_num - 1) % 2) + 1
            
            if dpid == edge_dpid:
                return host_port
            
            if host_ip in self.arp_table:
                host_mac = self.arp_table[host_ip]
                if host_mac in self.mac_to_port[dpid]:
                    return self.mac_to_port[dpid][host_mac]
            
            return None
        except:
            return None


    def log_connection(self, client_ip, client_port, vip, selected_server, protocol):
        """Log load balancing decisions"""
        try:
            with open(self.conn_log, "a") as f:
                timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
                f.write(f"{timestamp},{client_ip},{client_port},{vip},{selected_server},{protocol}\n")
        except Exception as e:
            self.logger.error(f"Failed to log connection: {e}")