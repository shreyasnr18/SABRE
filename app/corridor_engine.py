# app/corridor_engine.py
"""
SABRE Universal Surge and Signal Timing Engine.
Ingests real-time computer vision metrics (PCU flow rate, space-mean speed, vehicle counts)
and coordinates preemptive downstream traffic signal green extensions.
Guarantees sub-5ms deterministic CPU execution.
"""
import os
import json
import time
from datetime import datetime
from typing import Dict, Any, Optional

from app.city_graph import CityNetworkGraph


class CityCorridorEngine:
    """
    Computes downstream corridor jam predictions, arrival shockwave timing,
    and recommended Webster signal extensions from live computer vision telemetry.
    """
    def __init__(self, city_graph: Optional[CityNetworkGraph] = None):
        self.graph = city_graph or CityNetworkGraph()
        self.baseline_flow_map: Dict[str, float] = {
            "bengaluru_junction": 1.2,
            "silk_board": 1.8,
            "hebbal_flyover": 1.6,
            "tin_factory": 1.5,
            "indiranagar_100ft": 1.1,
        }
        self.last_prediction: Dict[str, Any] = {}

    def process_telemetry(
        self,
        active_junction_id: str,
        live_flow_per_sec: float,
        live_speed_kmh: float,
        baseline_flow_per_sec: Optional[float] = None,
        active_counts: Optional[Dict[str, int]] = None,
    ) -> Dict[str, Any]:
        """
        Executes real-time corridor surge prediction and green extension coordination:
        1. Queries static downstream junction and metric distance from CityNetworkGraph.
        2. Detects surge: triggers when live flow exceeds baseline by 30%.
        3. Computes arrival time: travel_time_sec = int(distance_meters / max(2.0, (live_speed_kmh * 0.2778)))
        4. Calculates needed green extension (+10s to +30s) to clear queue before surge arrives.
        5. Computes action trigger timing: trigger_in_sec = max(0, travel_time_sec - 15).
        6. Formats clean field radio walkie-talkie message.
        """
        t0 = time.time()
        active_key = str(active_junction_id).strip().lower()

        # Resolve current junction metadata and downstream connection
        current_meta = self.graph.get_junction_details(active_key)
        current_name = current_meta.get("name", "Active Corridor")
        downstream_name, distance_m = self.graph.get_downstream_junction(active_key)

        # Baseline flow per second
        base_flow = (
            baseline_flow_per_sec
            if baseline_flow_per_sec is not None and baseline_flow_per_sec > 0.0
            else self.baseline_flow_map.get(active_key, 1.2)
        )

        flow_val = max(0.0, float(live_flow_per_sec))
        speed_val = max(1.0, float(live_speed_kmh))

        # Detect vehicle surge (exceeds baseline by 30%)
        surge_ratio = flow_val / max(0.1, base_flow)
        is_surge = surge_ratio >= 1.30

        # Calculate arrival travel time to downstream intersection
        speed_mps = speed_val * 0.2778
        travel_time_sec = int(distance_m / max(2.0, speed_mps))
        travel_time_sec = max(5, travel_time_sec)

        # Downstream signal green extension calculation (+10s to +30s)
        # Scaled dynamically based on surge intensity
        if is_surge:
            # Scale extension proportionally from 10s up to 30s
            excess_ratio = min(2.5, surge_ratio - 1.30)
            extension_sec = int(10 + (excess_ratio / 2.5) * 20)
            extension_sec = max(10, min(30, extension_sec))
            surge_status = "SURGE DETECTED"
        else:
            # Baseline maintenance green allowance
            extension_sec = 10 if flow_val > base_flow else 0
            surge_status = "FLOW NOMINAL"

        # Action timing: trigger signal change 15 seconds before surge arrives
        trigger_in_sec = max(0, travel_time_sec - 15)

        # Field Radio Walkie-Talkie Message (Simple everyday English)
        radio_message = (
            f"{downstream_name} Post: {current_name} surge incoming in {travel_time_sec}s. "
            f"Extend Green {extension_sec}s to clear approach."
        )

        elapsed_ms = (time.time() - t0) * 1000.0

        result = {
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "current_junction_id": active_key,
            "current_junction_name": current_name,
            "downstream_junction_name": downstream_name,
            "distance_meters": round(distance_m, 1),
            "live_flow_per_sec": round(flow_val, 2),
            "baseline_flow_per_sec": round(base_flow, 2),
            "live_speed_kmh": round(speed_val, 1),
            "is_surge": is_surge,
            "surge_status": surge_status,
            "surge_ratio": round(surge_ratio, 2),
            "travel_time_sec": travel_time_sec,
            "extension_sec": extension_sec,
            "trigger_in_sec": trigger_in_sec,
            "radio_message": radio_message,
            "active_counts": active_counts or {},
            "calculation_latency_ms": round(elapsed_ms, 3),
        }

        self.last_prediction = result
        return result

    def transmit_signal_packet(self, payload: Optional[Dict[str, Any]] = None) -> str:
        """Saves signal timing packet to user audit logs."""
        from app.path_resolver import get_writable_user_dir
        data_to_save = payload or self.last_prediction
        out_dir = os.path.join(get_writable_user_dir(), "audit_logs")
        os.makedirs(out_dir, exist_ok=True)
        file_path = os.path.join(out_dir, "signal_packets.json")

        records = []
        if os.path.exists(file_path):
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    records = json.load(f)
                    if not isinstance(records, list):
                        records = []
            except Exception:
                records = []

        records.append(data_to_save)
        # Retain last 200 packets
        if len(records) > 200:
            records = records[-200:]

        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(records, f, indent=2)

        return file_path

    def send_radio_dispatch(self, message: Optional[str] = None) -> str:
        """Saves field dispatch line to user audit logs."""
        from app.path_resolver import get_writable_user_dir
        msg_text = message or self.last_prediction.get("radio_message", "No active surge message.")
        out_dir = os.path.join(get_writable_user_dir(), "audit_logs")
        os.makedirs(out_dir, exist_ok=True)
        file_path = os.path.join(out_dir, "radio_dispatches.txt")

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        log_line = f"{now_str} | {msg_text}\n"

        with open(file_path, "a", encoding="utf-8") as f:
            f.write(log_line)

        return file_path

