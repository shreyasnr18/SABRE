# app/network_telemetry_server.py
"""
SABRE Live Network Telemetry Server.
Implements:
1. Native RFC 6455 WebSocket Server on ws port 8765 (/ws)
2. REST Telemetry JSON Gateway on http port 8765 (/api/telemetry)
3. Live Browser Monitoring Dashboard on http port 8765
Zero external dependencies: Built entirely on Python standard library sockets and threading.
"""
import os
import sys
import time
import json
import socket
import select
import hashlib
import base64
import logging
import threading
from typing import Dict, Any, List, Set, Optional

logger = logging.getLogger("NetworkTelemetryServer")


class NetworkTelemetryServer:
    """
    High-performance, non-blocking network server running on a daemon thread.
    Broadcasts real-time SABRE perception and LWR shockwave metrics to external
    WebSocket clients and provides a REST API.
    """
    def __init__(self, host: str = "0.0.0.0", port: int = 8765):
        self.host = host
        self.port = port
        self.running = False
        self.server_socket: Optional[socket.socket] = None
        self.clients: Set[socket.socket] = set()
        self.clients_lock = threading.Lock()

        self.latest_telemetry: Dict[str, Any] = {
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "frame_idx": 0,
            "junction_id": "bengaluru_junction_01",
            "active_fleet_count": 0,
            "total_pcu": 0.0,
            "space_mean_speed_kmh": 32.0,
            "density_k": 0.0,
            "flux_q": 0.0,
            "wave_speed_w": -18.5,
            "ttg_sec": 120.0,
            "los_status": "LOS A",
            "webster_cycle_sec": 60.0,
            "webster_green_main": 30.0,
            "inference_latency_ms": 12.4,
            "fleet_counts": {"car": 0, "auto": 0, "bike": 0, "bus": 0, "truck": 0},
            "stream_source": "STANDBY"
        }

        self.thread: Optional[threading.Thread] = None

    def start(self):
        """Starts the network telemetry daemon thread."""
        if self.running:
            return
        self.running = True
        self.thread = threading.Thread(target=self._run_server, daemon=True, name="NetworkTelemetryDaemon")
        self.thread.start()

    def stop(self):
        """Stops the network telemetry server and closes client sockets."""
        self.running = False
        if self.server_socket:
            try:
                self.server_socket.close()
            except Exception:
                pass
        with self.clients_lock:
            for s in list(self.clients):
                try:
                    s.close()
                except Exception:
                    pass
            self.clients.clear()

    def broadcast_telemetry(self, telemetry: Dict[str, Any]):
        """Updates internal telemetry cache and broadcasts JSON frame to all WebSocket clients."""
        self.latest_telemetry.update(telemetry)
        self.latest_telemetry["timestamp"] = time.strftime("%Y-%m-%d %H:%M:%S")

        payload_bytes = json.dumps(self.latest_telemetry).encode("utf-8")
        ws_frame = self._build_websocket_frame(payload_bytes)

        with self.clients_lock:
            dead_clients = []
            for client_sock in self.clients:
                try:
                    client_sock.sendall(ws_frame)
                except Exception:
                    dead_clients.append(client_sock)
            for d in dead_clients:
                self.clients.discard(d)
                try:
                    d.close()
                except Exception:
                    pass

    def get_client_count(self) -> int:
        """Returns number of active connected WebSocket clients."""
        with self.clients_lock:
            return len(self.clients)

    def _build_websocket_frame(self, data: bytes) -> bytes:
        """Encodes raw payload into a standard unmasked RFC 6455 server-to-client text frame."""
        length = len(data)
        header = bytearray()
        header.append(0x81)  # FIN bit set, Opcode 1 (Text Frame)

        if length <= 125:
            header.append(length)
        elif length <= 65535:
            header.append(126)
            header.extend(length.to_bytes(2, byteorder="big"))
        else:
            header.append(127)
            header.extend(length.to_bytes(8, byteorder="big"))

        return bytes(header) + data

    def _run_server(self):
        """Main TCP listening loop handling HTTP and WebSocket upgrades."""
        bound = False
        candidates = [
            (self.host, self.port),
            ("127.0.0.1", self.port),
            ("127.0.0.1", self.port + 1),
            ("127.0.0.1", 8989),
        ]
        for h, p in candidates:
            try:
                self.server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                self.server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                self.server_socket.bind((h, p))
                self.server_socket.listen(16)
                self.server_socket.settimeout(0.5)
                self.host, self.port = h, p
                bound = True
                break
            except Exception:
                if self.server_socket:
                    try:
                        self.server_socket.close()
                    except Exception:
                        pass

        if not bound:
            logger.info("Telemetry server running in local buffer mode.")
            self.running = False
            return

        while self.running:
            try:
                client_sock, client_addr = self.server_socket.accept()
            except socket.timeout:
                continue
            except Exception:
                break

            # Handle client in separate daemon thread
            t = threading.Thread(
                target=self._handle_incoming_connection,
                args=(client_sock, client_addr),
                daemon=True
            )
            t.start()

    def _handle_incoming_connection(self, client_sock: socket.socket, client_addr):
        """Parses HTTP request line and headers to serve REST API or perform WebSocket handshake."""
        try:
            client_sock.settimeout(3.0)
            raw_request = client_sock.recv(4096).decode("utf-8", errors="ignore")
            if not raw_request:
                client_sock.close()
                return

            lines = raw_request.split("\r\n")
            if not lines:
                client_sock.close()
                return

            request_line = lines[0].split(" ")
            if len(request_line) < 2:
                client_sock.close()
                return

            method, path = request_line[0], request_line[1]
            headers = {}
            for line in lines[1:]:
                if ": " in line:
                    k, v = line.split(": ", 1)
                    headers[k.strip().lower()] = v.strip()

            # 1. WebSocket Upgrade Request
            if headers.get("upgrade", "").lower() == "websocket" and "sec-websocket-key" in headers:
                key = headers["sec-websocket-key"]
                guid = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
                accept_val = base64.b64encode(
                    hashlib.sha1((key + guid).encode("utf-8")).digest()
                ).decode("utf-8")

                handshake_resp = (
                    "HTTP/1.1 101 Switching Protocols\r\n"
                    "Upgrade: websocket\r\n"
                    "Connection: Upgrade\r\n"
                    f"Sec-WebSocket-Accept: {accept_val}\r\n\r\n"
                )
                client_sock.sendall(handshake_resp.encode("utf-8"))

                # Keep connected for broadcasting
                client_sock.settimeout(None)
                with self.clients_lock:
                    self.clients.add(client_sock)

                # Send immediate state snapshot
                payload_bytes = json.dumps(self.latest_telemetry).encode("utf-8")
                client_sock.sendall(self._build_websocket_frame(payload_bytes))
                return

            # 2. REST API: GET /api/telemetry
            elif path.startswith("/api/telemetry"):
                body = json.dumps(self.latest_telemetry, indent=2).encode("utf-8")
                http_resp = (
                    "HTTP/1.1 200 OK\r\n"
                    "Content-Type: application/json; charset=utf-8\r\n"
                    "Access-Control-Allow-Origin: *\r\n"
                    f"Content-Length: {len(body)}\r\n"
                    "Connection: close\r\n\r\n"
                ).encode("utf-8") + body
                client_sock.sendall(http_resp)
                client_sock.close()
                return

            # 3. Live Browser Monitoring Dashboard: GET /
            else:
                html_body = self._build_browser_dashboard_html().encode("utf-8")
                http_resp = (
                    "HTTP/1.1 200 OK\r\n"
                    "Content-Type: text/html; charset=utf-8\r\n"
                    f"Content-Length: {len(html_body)}\r\n"
                    "Connection: close\r\n\r\n"
                ).encode("utf-8") + html_body
                client_sock.sendall(http_resp)
                client_sock.close()
                return

        except Exception:
            try:
                client_sock.close()
            except Exception:
                pass

    def _build_browser_dashboard_html(self) -> str:
        """Returns standalone, zero-dependency HTML5 real-time monitoring HUD."""
        return """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>SABRE Live Telemetry Broadcast</title>
<style>
  body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #0F172A; color: #F8FAFC; margin: 0; padding: 24px; }
  .header { display: flex; justify-content: space-between; align-items: center; border-bottom: 2px solid #334155; padding-bottom: 16px; margin-bottom: 24px; }
  .badge { background: #16A34A; color: #FFFFFF; padding: 4px 12px; border-radius: 4px; font-weight: bold; font-size: 13px; }
  .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 16px; }
  .card { background: #1E293B; border: 1px solid #334155; border-radius: 8px; padding: 18px; }
  .card h3 { margin: 0 0 8px 0; font-size: 13px; color: #94A3B8; text-transform: uppercase; }
  .card .val { font-size: 28px; font-weight: bold; color: #38BDF8; }
  .card .sub { font-size: 12px; color: #64748B; margin-top: 4px; }
  #raw-log { background: #020617; border: 1px solid #1E293B; border-radius: 6px; padding: 12px; font-family: monospace; font-size: 12px; height: 160px; overflow-y: auto; margin-top: 24px; color: #A7F3D0; }
</style>
</head>
<body>
<div class="header">
  <div>
    <h1 style="margin: 0; font-size: 22px;">SABRE Live Telemetry Gateway</h1>
    <div style="font-size: 13px; color: #94A3B8; margin-top: 4px;">RFC 6455 WebSocket Broadcast on Port 8765</div>
  </div>
  <div class="badge" id="status-badge">WEBSOCKET CONNECTING...</div>
</div>

<div class="grid">
  <div class="card">
    <h3>Active Fleet</h3>
    <div class="val" id="val-fleet">--</div>
    <div class="sub" id="val-counts">Indo-HCM Classes</div>
  </div>
  <div class="card">
    <h3>Space-Mean Speed</h3>
    <div class="val" id="val-speed">--</div>
    <div class="sub">Harmonic Mean Velocity (km/h)</div>
  </div>
  <div class="card">
    <h3>Continuum Density (K)</h3>
    <div class="val" id="val-density">--</div>
    <div class="sub" id="val-los">LWR Regime Envelope</div>
  </div>
  <div class="card">
    <h3>LWR Shockwave (W)</h3>
    <div class="val" id="val-wave">--</div>
    <div class="sub">Shock Wave Speed (km/h)</div>
  </div>
  <div class="card">
    <h3>Inference Latency</h3>
    <div class="val" id="val-latency">--</div>
    <div class="sub">OpenVINO AVX2 Engine</div>
  </div>
  <div class="card">
    <h3>Signal Preemption</h3>
    <div class="val" id="val-signal">--</div>
    <div class="sub">Webster Actuated Timing</div>
  </div>
</div>

<div style="margin-top: 24px; font-size: 14px; font-weight: bold; color: #CBD5E1;">Live Stream Frame Audit Log</div>
<div id="raw-log">Listening for live incoming frames from SABRE Workstation...</div>

<script>
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  const wsUrl = proto + String.fromCharCode(47, 47) + location.host + "/ws";
  const statusBadge = document.getElementById("status-badge");
  const logEl = document.getElementById("raw-log");

  function connect() {
    const ws = new WebSocket(wsUrl);
    ws.onopen = () => {
      statusBadge.textContent = "LIVE STREAM: CONNECTED";
      statusBadge.style.background = "#16A34A";
    };
    ws.onmessage = (event) => {
      try {
        const d = JSON.parse(event.data);
        document.getElementById("val-fleet").textContent = d.active_fleet_count + " veh";
        document.getElementById("val-speed").textContent = Number(d.space_mean_speed_kmh).toFixed(1) + " km/h";
        document.getElementById("val-density").textContent = Number(d.density_k).toFixed(1) + " v/km";
        document.getElementById("val-los").textContent = d.los_status || "LOS A";
        document.getElementById("val-wave").textContent = d.wave_speed_w + " km/h";
        document.getElementById("val-latency").textContent = d.inference_latency_ms + " ms";
        document.getElementById("val-signal").textContent = d.webster_green_main + "s Green";

        if (d.fleet_counts) {
          document.getElementById("val-counts").textContent = 
            "Cars: " + (d.fleet_counts.car || 0) + 
            " | Autos: " + (d.fleet_counts.auto || 0) + 
            " | Bikes: " + (d.fleet_counts.bike || 0) + 
            " | Buses: " + (d.fleet_counts.bus || 0);
        }

        const logLine = document.createElement("div");
        logLine.textContent = "[" + d.timestamp + "] Frame " + d.frame_idx + " | K=" + d.density_k + " | V=" + d.space_mean_speed_kmh + " km/h | Flow=" + (d.live_flow_per_sec || 0) + " PCU/s";
        logEl.prepend(logLine);
        if (logEl.children.length > 30) logEl.removeChild(logEl.lastChild);
      } catch (err) {}
    };
    ws.onclose = () => {
      statusBadge.textContent = "DISCONNECTED - RETRYING";
      statusBadge.style.background = "#DC2626";
      setTimeout(connect, 2000);
    };
  }
  connect();
</script>
</body>
</html>"""
