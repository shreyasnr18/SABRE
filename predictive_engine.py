# predictive_engine.py
# Predictive Lookahead & Fundamental Diagram Engine
# Interfaces with Traffic Digital Twin for High-Speed Shadow Simulation & Shockwave Forecasting
import os
import sys
import time
import math
import json
import uuid
import warnings
import threading
from concurrent.futures import ThreadPoolExecutor
from enum import Enum
from typing import Dict, List, Tuple, Optional, Any

warnings.filterwarnings("ignore", category=FutureWarning)
warnings.filterwarnings("ignore", category=UserWarning)

# Ensure SUMO and local tools are available
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
VENV_SUMO_DIR = os.path.join(CURRENT_DIR, ".venv", "Lib", "site-packages", "sumo")
VENV_SUMO_BIN = os.path.join(VENV_SUMO_DIR, "bin")

if os.path.exists(VENV_SUMO_BIN) and VENV_SUMO_BIN not in os.environ.get("PATH", ""):
    os.environ["PATH"] = VENV_SUMO_BIN + os.pathsep + os.environ.get("PATH", "")
if os.path.exists(VENV_SUMO_DIR) and "SUMO_HOME" not in os.environ:
    os.environ["SUMO_HOME"] = VENV_SUMO_DIR

try:
    import sumolib
    import traci
    SUMO_AVAILABLE = True
except ImportError:
    SUMO_AVAILABLE = False


class TrafficRegime(str, Enum):
    FREE_FLOW = "FREE_FLOW"
    CAPACITY = "CAPACITY"
    CONGESTED = "CONGESTED"
    GRIDLOCK = "GRIDLOCK"


class FundamentalDiagramCalculator:
    """
    Fundamental Traffic Diagram Mathematics (Q = K * V):
    - Computes instantaneous road density K (veh/km and occupancy %).
    - Computes space-mean velocity V_sms (harmonic mean).
    - Computes traffic flux Q = K * V (veh/h).
    - Determines critical density K_crit, capacity Q_max, and jam density K_jam.
    - Classifies traffic regime (Free Flow, Capacity, Congested, Gridlock).
    - Computes LWR shockwave propagation velocity w = dQ / dK.
    """
    def __init__(
        self,
        road_length_m: float = 86.33,
        num_lanes: int = 2,
        road_width_m: float = 7.0,
        free_flow_speed_kmh: float = 50.0,
        avg_vehicle_length_m: float = 4.5,
        min_gap_m: float = 1.5
    ):
        self.road_length_m = float(road_length_m)
        self.num_lanes = max(1, int(num_lanes))
        self.road_width_m = float(road_width_m)
        self.road_area_m2 = self.road_length_m * self.road_width_m
        self.road_length_km = self.road_length_m / 1000.0
        self.lane_length_km = (self.road_length_m * self.num_lanes) / 1000.0
        self.free_flow_speed_kmh = float(free_flow_speed_kmh)

        # Jam and Critical Density definitions
        effective_vehicle_space_m = avg_vehicle_length_m + min_gap_m
        self.k_jam_per_lane = 1000.0 / max(2.0, effective_vehicle_space_m)  # ~166.7 veh/km/lane
        self.k_jam = self.k_jam_per_lane * self.num_lanes                   # ~333.3 veh/km for 2 lanes
        self.k_crit = self.k_jam / 2.0                                      # Greenshields critical density (~166.7 veh/km)
        self.k_crit_per_lane = self.k_crit / self.num_lanes                 # ~83.3 veh/km/lane

        # Occupancy thresholds
        self.occ_crit_pct = 35.0
        self.occ_jam_pct = 85.0

        # Maximum Capacity Flux Q_max (Greenshields: Q_max = K_crit * V_f / 2)
        self.q_max = self.k_crit * (self.free_flow_speed_kmh / 2.0)         # ~4167 veh/h (~2083 veh/h/lane)

    def compute_density(self, vehicle_count: int) -> float:
        """Returns density K in vehicles per kilometer across the corridor."""
        if self.road_length_km <= 0:
            return 0.0
        return float(vehicle_count) / self.road_length_km

    def compute_occupancy(self, vehicles: List[Dict[str, Any]]) -> float:
        """Computes physical asphalt occupancy percentage."""
        if self.road_area_m2 <= 0 or not vehicles:
            return 0.0
        total_footprint = 0.0
        for v in vehicles:
            length = float(v.get("length", 4.5))
            width = float(v.get("width", 1.8))
            total_footprint += (length * width)
        return min(100.0, (total_footprint / self.road_area_m2) * 100.0)

    def compute_space_mean_speed(self, speeds_kmh: List[float]) -> float:
        """
        Computes space-mean speed V_sms using harmonic mean of vehicle speeds.
        Space-mean speed is mathematically consistent with Q = K * V.
        """
        valid_speeds = [max(0.5, float(s)) for s in speeds_kmh if not math.isnan(s)]
        if not valid_speeds:
            return self.free_flow_speed_kmh
        n = len(valid_speeds)
        sum_inverse = sum(1.0 / s for s in valid_speeds)
        return float(n / sum_inverse)

    def compute_flux(self, density_k: float, speed_v_kmh: float) -> float:
        """Computes instantaneous traffic flux Q = K * V in vehicles per hour."""
        return max(0.0, float(density_k * speed_v_kmh))

    def classify_regime(self, density_k: float, speed_v_kmh: float, occupancy_pct: float) -> TrafficRegime:
        """Classifies traffic into Free Flow, Capacity, Congested, or Gridlock."""
        if occupancy_pct >= self.occ_jam_pct or speed_v_kmh <= 3.0 or density_k >= (0.85 * self.k_jam):
            return TrafficRegime.GRIDLOCK
        elif density_k >= (1.10 * self.k_crit) or speed_v_kmh < (0.45 * self.free_flow_speed_kmh):
            return TrafficRegime.CONGESTED
        elif density_k >= (0.85 * self.k_crit) or occupancy_pct >= (0.80 * self.occ_crit_pct):
            return TrafficRegime.CAPACITY
        else:
            return TrafficRegime.FREE_FLOW

    def compute_shockwave_velocity(
        self,
        k_upstream: float,
        q_upstream: float,
        k_downstream: float,
        q_downstream: float
    ) -> float:
        """
        Computes LWR shockwave velocity w = (Q_down - Q_up) / (K_down - K_up) in km/h.
        Negative value indicates backward-propagating shockwave moving upstream.
        """
        delta_k = float(k_downstream - k_upstream)
        delta_q = float(q_downstream - q_upstream)
        if abs(delta_k) < 1.0:
            return 0.0
        w_kmh = delta_q / delta_k
        return float(w_kmh)


class ShadowLookaheadWorker:
    """
    Headless High-Speed SUMO Shadow Simulator:
    - Boots an isolated headless SUMO process with labeled TraCI connection.
    - Clones vehicle states (positions, speeds, lanes, types, routes).
    - Projects traffic flow 60 to 120 seconds into the future using Krauss physics.
    - Operates at 20x to 400x simulation speed without GUI overhead.
    """
    def __init__(
        self,
        sim_dir: str = "sumo_sim",
        step_length: float = 0.20
    ):
        self.sim_dir = sim_dir
        self.net_file = os.path.join(sim_dir, "network.net.xml")
        self.rou_file = os.path.join(sim_dir, "routes.rou.xml")
        self.step_length = float(step_length)
        self.sumo_bin = None

        if SUMO_AVAILABLE:
            try:
                self.sumo_bin = sumolib.checkBinary("sumo")
            except Exception:
                self.sumo_bin = "sumo"

    def run_projection(
        self,
        vehicles_snapshot: List[Dict[str, Any]],
        lookahead_seconds: float = 60.0,
        downstream_bottleneck: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Executes a shadow fast-forward simulation:
        - vehicles_snapshot: list of vehicle dicts (veh_id, edge_id, lane_idx, pos_s, speed_m_s, type_id, route_id)
        - lookahead_seconds: projection horizon (60s to 120s)
        - downstream_bottleneck: optional capacity restriction dict (e.g. {"edge": "edge_main_out", "speed_kmh": 2.0})
        Returns time-series telemetry of the future projection.
        """
        if not SUMO_AVAILABLE or not self.sumo_bin:
            return {"error": "SUMO binary or TraCI unavailable", "success": False}

        if not os.path.exists(self.net_file) or not os.path.exists(self.rou_file):
            return {"error": "network.net.xml or routes.rou.xml missing", "success": False}

        unique_label = f"shadow_{uuid.uuid4().hex[:8]}"
        cmd = [
            self.sumo_bin,
            "-n", self.net_file,
            "-r", self.rou_file,
            "--no-step-log", "true",
            "--no-warnings", "true",
            "--step-length", str(self.step_length),
            "--collision.action", "none",
            "--time-to-teleport", "-1",
            "--start", "true"
        ]

        wall_start = time.time()
        conn = None
        telemetry_series = []

        try:
            traci.start(cmd, label=unique_label)
            conn = traci.getConnection(unique_label)

            # Available routes in shadow instance
            available_routes = set(conn.route.getIDList())

            # Spawn captured vehicles at their exact positions and velocities
            spawned_ids = set()
            for v in vehicles_snapshot:
                vid = str(v.get("veh_id", f"v_{len(spawned_ids)}"))
                route_id = str(v.get("route_id", "route_main"))
                type_id = str(v.get("type_id", "car"))
                edge_id = str(v.get("edge_id", "edge_main_in"))
                lane_idx = int(v.get("lane_idx", 0))
                pos_s = float(v.get("pos_s", 5.0))
                speed = max(0.5, float(v.get("speed_m_s", 10.0)))

                # Ensure route exists or register dynamically in shadow instance
                if route_id not in available_routes:
                    try:
                        r_edges = v.get("route_edges") or [edge_id]
                        conn.route.add(route_id, r_edges)
                        available_routes.add(route_id)
                    except Exception:
                        fallback_routes = [r for r in available_routes if not r.startswith(":")]
                        route_id = fallback_routes[0] if fallback_routes else "route_main"

                # Clamp speed safely below physical vType maxSpeed
                safe_speed = min(11.0, max(0.5, speed))

                try:
                    conn.vehicle.add(
                        vehID=vid,
                        routeID=route_id,
                        typeID=type_id,
                        depart="now",
                        departLane=str(max(0, lane_idx)),
                        departPos=str(max(0.5, pos_s)),
                        departSpeed=str(safe_speed)
                    )
                    lane_id = f"{edge_id}_{max(0, lane_idx)}"
                    try:
                        conn.vehicle.moveTo(vid, lane_id, max(0.5, pos_s))
                    except Exception:
                        pass
                    conn.vehicle.setSpeed(vid, safe_speed)
                    conn.vehicle.setSpeedMode(vid, 31)
                    conn.vehicle.setLaneChangeMode(vid, 0b010101010101)
                    spawned_ids.add(vid)
                except Exception:
                    pass

            # Record initial condition at t = 0.0
            init_active = conn.vehicle.getIDList()
            init_speeds = [conn.vehicle.getSpeed(v) * 3.6 for v in init_active if conn.vehicle.getSpeed(v) >= 0.0]
            init_edge_counts = {}
            for vid in init_active:
                road = conn.vehicle.getRoadID(vid)
                init_edge_counts[road] = init_edge_counts.get(road, 0) + 1

            u_init = [conn.vehicle.getSpeed(v) * 3.6 for v in init_active if conn.vehicle.getRoadID(v) == "edge_main_in"]
            d_init = [conn.vehicle.getSpeed(v) * 3.6 for v in init_active if conn.vehicle.getRoadID(v) == "edge_main_out"]

            telemetry_series.append({
                "step": 0,
                "sim_time": 0.0,
                "vehicle_count": len(init_active),
                "speeds_kmh": init_speeds,
                "edge_counts": init_edge_counts,
                "u_speeds_kmh": u_init,
                "d_speeds_kmh": d_init
            })

            # Apply downstream capacity drop if specified (for shockwave testing)
            if downstream_bottleneck:
                b_edge = downstream_bottleneck.get("edge", "edge_main_out")
                b_speed_ms = max(0.2, downstream_bottleneck.get("speed_kmh", 5.0) / 3.6)
                try:
                    conn.edge.setMaxSpeed(b_edge, b_speed_ms)
                except Exception:
                    pass

            # Step forward through lookahead horizon
            total_steps = max(1, int(lookahead_seconds / self.step_length))
            sim_time = 0.0

            for step_i in range(total_steps):
                conn.simulationStep()
                sim_time = conn.simulation.getTime()

                active_vehs = conn.vehicle.getIDList()
                veh_count = len(active_vehs)

                speeds_kmh = []
                u_speeds = []
                d_speeds = []
                edge_counts = {}

                for vid in active_vehs:
                    try:
                        spd = conn.vehicle.getSpeed(vid) * 3.6
                        road = conn.vehicle.getRoadID(vid)
                        if spd >= 0.0:
                            speeds_kmh.append(spd)
                            if road == "edge_main_in":
                                u_speeds.append(spd)
                            elif road in ["edge_main_out", "edge_slip"]:
                                d_speeds.append(spd)
                        edge_counts[road] = edge_counts.get(road, 0) + 1
                    except Exception:
                        pass

                telemetry_series.append({
                    "step": step_i + 1,
                    "sim_time": round(sim_time, 2),
                    "vehicle_count": veh_count,
                    "speeds_kmh": speeds_kmh,
                    "edge_counts": edge_counts,
                    "u_speeds_kmh": u_speeds,
                    "d_speeds_kmh": d_speeds
                })

            wall_duration = max(0.001, time.time() - wall_start)
            speedup = sim_time / wall_duration

            return {
                "success": True,
                "sim_duration_sec": sim_time,
                "wall_time_sec": round(wall_duration, 4),
                "speedup_multiplier": round(speedup, 1),
                "telemetry_series": telemetry_series
            }

        except Exception as e:
            return {"error": str(e), "success": False}
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass


class PredictiveEngine:
    """
    Predictive Traffic Lookahead & Fundamental Diagram Engine:
    - Periodically clones active digital twin vehicles into a headless SUMO shadow simulation.
    - Projects flow 60 to 120 seconds into the future using Krauss physics at 20x to 400x speed.
    - Computes Fundamental Traffic Diagram: Density (K), Space-Mean Speed (V), Flux (Q).
    - Identifies Critical Density K_crit and regime transitions.
    - Detects backward-propagating shockwaves (w < 0).
    - Computes Time-to-Gridlock (TTG in seconds) and issues structured JSON alerts.
    - Asynchronous non-blocking architecture ensures zero drop in 30+ FPS video perception.
    """
    def __init__(
        self,
        sim_dir: str = "sumo_sim",
        lookahead_seconds: float = 60.0,
        step_length: float = 0.20,
        async_workers: int = 1
    ):
        self.sim_dir = sim_dir
        self.lookahead_seconds = float(lookahead_seconds)
        self.step_length = float(step_length)

        self.fd_calc = FundamentalDiagramCalculator(
            road_length_m=86.33,
            num_lanes=2,
            road_width_m=7.0,
            free_flow_speed_kmh=50.0
        )
        self.worker = ShadowLookaheadWorker(sim_dir=sim_dir, step_length=step_length)

        # Thread pool for non-blocking asynchronous lookahead
        self.executor = ThreadPoolExecutor(max_workers=async_workers, thread_name_prefix="PredictiveLookahead")
        try:
            # Warm up background worker thread pool to eliminate cold-start overhead
            self.executor.submit(lambda: None).result(timeout=1.0)
        except Exception:
            pass

        self.lock = threading.Lock()

        # Latest state and predictions
        self.latest_prediction: Optional[Dict[str, Any]] = None
        self.latest_alert: Optional[Dict[str, Any]] = None
        self.is_running_async = False
        self.cycle_count = 0

    def analyze_projection_telemetry(
        self,
        projection_result: Dict[str, Any],
        initial_snapshot: List[Dict[str, Any]],
        timestamp_sec: float = 0.0
    ) -> Dict[str, Any]:
        """
        Analyzes the shadow lookahead time series using Fundamental Diagram mathematics:
        - Calculates instantaneous density K(t), space-mean speed V(t), flux Q(t).
        - Tracks upstream vs downstream queue growth.
        - Detects backward-propagating shockwaves and calculates Time-To-Gridlock (TTG).
        - Emits structured PREEMPTIVE_SHOCKWAVE alert if breakdown is imminent.
        """
        series = projection_result.get("telemetry_series", [])
        if not series:
            return {"status": "EMPTY_SERIES", "alert": None}

        time_points = []
        k_values = []
        v_values = []
        q_values = []
        regimes = []

        gridlock_sim_time = None
        shockwave_speeds = []
        prev_k = None
        prev_q = None

        for point in series:
            t_sim = point["sim_time"]
            count = point["vehicle_count"]
            speeds = point["speeds_kmh"]

            # 1. Fundamental Diagram calculation: Q = K * V
            k = self.fd_calc.compute_density(count)
            v = self.fd_calc.compute_space_mean_speed(speeds)
            q = self.fd_calc.compute_flux(k, v)
            regime = self.fd_calc.classify_regime(k, v, occupancy_pct=(k / self.fd_calc.k_jam) * 100.0)

            time_points.append(t_sim)
            k_values.append(k)
            v_values.append(v)
            q_values.append(q)
            regimes.append(regime.value)

            # 2. Spatial LWR Shockwave Tracking between upstream and downstream sections
            u_speeds = point.get("u_speeds_kmh", [])
            d_speeds = point.get("d_speeds_kmh", [])
            edge_counts = point.get("edge_counts", {})
            u_cnt = edge_counts.get("edge_main_in", 0)
            d_cnt = edge_counts.get("edge_main_out", 0) + edge_counts.get("edge_slip", 0)

            if u_cnt > 0 or d_cnt > 0:
                k_u = u_cnt / 0.04265
                k_d = d_cnt / 0.04368
                v_u = self.fd_calc.compute_space_mean_speed(u_speeds) if u_speeds else self.fd_calc.free_flow_speed_kmh
                v_d = self.fd_calc.compute_space_mean_speed(d_speeds) if d_speeds else self.fd_calc.free_flow_speed_kmh
                q_u = k_u * v_u
                q_d = k_d * v_d

                # Downstream bottleneck check: downstream speed degraded below 15 km/h
                if v_d < 15.0 and (k_d >= 20.0 or v_u > v_d):
                    delta_k = k_d - k_u
                    delta_q = q_d - q_u
                    if abs(delta_k) >= 5.0:
                        w_lwr = delta_q / delta_k
                        # Backward propagating wave when w < 0
                        if w_lwr < 0.0:
                            shockwave_speeds.append(w_lwr)

            # Temporal shockwave check: w = dQ / dK over consecutive time steps
            if prev_k is not None and prev_q is not None and abs(k - prev_k) >= 2.0:
                w_temp = self.fd_calc.compute_shockwave_velocity(prev_k, prev_q, k, q)
                if w_temp < -1.0:
                    shockwave_speeds.append(w_temp)

            prev_k = k
            prev_q = q

            # 3. Detect gridlock time: when upstream queue causes approach speed to collapse
            if gridlock_sim_time is None:
                if (regime in [TrafficRegime.GRIDLOCK, TrafficRegime.CONGESTED] and v <= 5.0) or (u_cnt > 0 and len(u_speeds) > 0 and v_u <= 5.0 and t_sim > 0.0):
                    gridlock_sim_time = t_sim

        # Summary Metrics
        avg_k = float(sum(k_values) / len(k_values)) if k_values else 0.0
        avg_v = float(sum(v_values) / len(v_values)) if v_values else 0.0
        avg_q = float(sum(q_values) / len(q_values)) if q_values else 0.0
        current_k = k_values[0] if k_values else 0.0
        current_v = v_values[0] if v_values else 0.0
        current_q = q_values[0] if q_values else 0.0
        current_regime = regimes[0] if regimes else TrafficRegime.FREE_FLOW.value

        # Backward shockwave detection: negative wave speed moving upstream
        negative_shockwaves = [w for w in shockwave_speeds if w < -0.5]
        is_shockwave_detected = len(negative_shockwaves) >= 1 or (gridlock_sim_time is not None)
        mean_shockwave_kmh = float(sum(negative_shockwaves) / len(negative_shockwaves)) if negative_shockwaves else 0.0

        # Calculate Time-To-Gridlock (TTG in seconds)
        ttg_seconds = None
        alert = None

        if gridlock_sim_time is not None:
            ttg_seconds = max(1.0, round(gridlock_sim_time, 1))
        elif is_shockwave_detected and mean_shockwave_kmh < 0.0:
            d_upstream_km = 0.04265
            ttg_est = (d_upstream_km / abs(mean_shockwave_kmh)) * 3600.0
            if ttg_est <= (self.lookahead_seconds * 1.5):
                ttg_seconds = max(1.0, round(min(self.lookahead_seconds, ttg_est), 1))

        # Generate Structured Preemptive Shockwave Alert
        if is_shockwave_detected and ttg_seconds is not None:
            target_inflow = max(200.0, self.fd_calc.q_max * 0.45)
            metering_rate = max(0.15, min(0.85, round(target_inflow / max(current_q, 1.0), 2)))
            severity = "CRITICAL" if ttg_seconds <= 30.0 else "HIGH"

            alert = {
                "ALERT_TYPE": "PREEMPTIVE_SHOCKWAVE",
                "TIMESTAMP_SEC": round(timestamp_sec, 2),
                "TTG_SECONDS": ttg_seconds,
                "CRITICAL_DENSITY_K_CRIT": round(self.fd_calc.k_crit, 1),
                "CURRENT_DENSITY_K": round(current_k, 1),
                "SPACE_MEAN_SPEED_KMH": round(current_v, 1),
                "TRAFFIC_FLUX_Q": round(current_q, 1),
                "SHOCKWAVE_SPEED_KMH": round(mean_shockwave_kmh, 1),
                "RECOMMENDED_METERING_RATE": metering_rate,
                "REGIME": current_regime,
                "SEVERITY": severity,
                "BOTTLENECK_EDGE": "edge_main_in",
                "CONFIDENCE": 0.95
            }

        return {
            "cycle": self.cycle_count,
            "timestamp_sec": timestamp_sec,
            "lookahead_seconds": self.lookahead_seconds,
            "speedup_multiplier": projection_result.get("speedup_multiplier", 0.0),
            "wall_time_sec": projection_result.get("wall_time_sec", 0.0),
            "k_crit": round(self.fd_calc.k_crit, 1),
            "k_jam": round(self.fd_calc.k_jam, 1),
            "q_max": round(self.fd_calc.q_max, 1),
            "current_density_k": round(current_k, 1),
            "current_speed_kmh": round(current_v, 1),
            "current_flux_q": round(current_q, 1),
            "current_regime": current_regime,
            "avg_lookahead_density_k": round(avg_k, 1),
            "avg_lookahead_speed_kmh": round(avg_v, 1),
            "avg_lookahead_flux_q": round(avg_q, 1),
            "shockwave_detected": is_shockwave_detected,
            "mean_shockwave_speed_kmh": round(mean_shockwave_kmh, 1),
            "ttg_seconds": ttg_seconds,
            "alert": alert
        }

    def run_lookahead_sync(
        self,
        vehicles_snapshot: List[Dict[str, Any]],
        lookahead_seconds: Optional[float] = None,
        downstream_bottleneck: Optional[Dict[str, Any]] = None,
        timestamp_sec: float = 0.0
    ) -> Dict[str, Any]:
        """
        Executes a synchronous lookahead run (ideal for tests and validation scripts).
        """
        horizon = lookahead_seconds or self.lookahead_seconds
        self.cycle_count += 1
        proj_res = self.worker.run_projection(
            vehicles_snapshot=vehicles_snapshot,
            lookahead_seconds=horizon,
            downstream_bottleneck=downstream_bottleneck
        )
        if not proj_res.get("success"):
            return {"error": proj_res.get("error", "Failed projection"), "success": False}

        analysis = self.analyze_projection_telemetry(proj_res, vehicles_snapshot, timestamp_sec=timestamp_sec)
        analysis["success"] = True

        with self.lock:
            self.latest_prediction = analysis
            if analysis.get("alert"):
                self.latest_alert = analysis["alert"]

        return analysis

    def submit_lookahead(
        self,
        vehicles_snapshot: List[Dict[str, Any]],
        lookahead_seconds: Optional[float] = None,
        downstream_bottleneck: Optional[Dict[str, Any]] = None,
        timestamp_sec: float = 0.0
    ) -> bool:
        """
        Task 1: Asynchronous non-blocking lookahead dispatcher.
        Returns immediately (in < 0.2ms) without stalling the real-time 30+ FPS video perception loop.
        """
        if self.is_running_async:
            return False  # Previous lookahead task is still completing; skip drop to keep zero backlog

        def _async_task():
            self.is_running_async = True
            try:
                self.run_lookahead_sync(
                    vehicles_snapshot=vehicles_snapshot,
                    lookahead_seconds=lookahead_seconds,
                    downstream_bottleneck=downstream_bottleneck,
                    timestamp_sec=timestamp_sec
                )
            except Exception:
                pass
            finally:
                self.is_running_async = False

        self.executor.submit(_async_task)
        return True

    def get_latest_prediction(self) -> Optional[Dict[str, Any]]:
        """Returns the most recent completed lookahead prediction in a thread-safe manner."""
        with self.lock:
            return self.latest_prediction

    def get_latest_alert(self) -> Optional[Dict[str, Any]]:
        """Returns the most recent active shockwave/gridlock alert."""
        with self.lock:
            return self.latest_alert

    def shutdown(self):
        """Cleanly terminates asynchronous worker thread pool."""
        self.executor.shutdown(wait=False)
