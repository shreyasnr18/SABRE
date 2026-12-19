# digital_twin_bridge.py
# Real-Time SUMO Desktop Digital Twin Bridge for Exact 2-Lane + Slip-Road Junction
import os
import sys
import subprocess
import math
import numpy as np

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
SIM_DIR = os.path.join(CURRENT_DIR, "sumo_sim")
VENV_SUMO_DIR = os.path.join(CURRENT_DIR, ".venv", "lib", "site-packages", "sumo")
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

# Native Indian Traffic Vehicle Type Physical Configurations
INDIAN_VEHICLE_TYPES = {
    "auto": {
        "length": 2.8, "width": 1.3, "maxSpeed": 13.9,
        "accel": 1.8, "decel": 3.5, "sigma": 0.5, "minGap": 0.8,
        "color": (255, 255, 0, 255), "shape": "delivery"   # yellow
    },
    "bike": {
        "length": 1.9, "width": 0.8, "maxSpeed": 16.6,
        "accel": 2.5, "decel": 4.5, "sigma": 0.6, "minGap": 0.5,
        "color": (0, 0, 255, 255), "shape": "motorcycle"   # blue
    },
    "bus": {
        "length": 11.5, "width": 2.6, "maxSpeed": 12.0,
        "accel": 1.2, "decel": 2.2, "sigma": 0.3, "minGap": 1.5,
        "color": (255, 0, 0, 255), "shape": "bus"          # red
    },
    "truck": {
        "length": 9.5, "width": 2.5, "maxSpeed": 11.0,
        "accel": 1.0, "decel": 2.0, "sigma": 0.3, "minGap": 1.5,
        "color": (255, 255, 255, 255), "shape": "truck"    # white
    },
    "car": {
        "length": 4.5, "width": 1.8, "maxSpeed": 18.0,
        "accel": 2.2, "decel": 4.0, "sigma": 0.5, "minGap": 1.0,
        "color": (0, 255, 255, 255), "shape": "passenger"  # cyan
    }
}

class SUMODigitalTwinBridge:
    """
    SUMO Desktop Digital Twin Bridge:
    - Mirrors the exact 2-lane vertical highway + curving slip-road junction from CCTV footage.
    - Locks timestep to 0.04s per step (25 FPS video lockstep).
    - Synchronizes vehicles with native desktop sumo-gui application via TraCI.
    """
    def __init__(
        self,
        sim_dir=SIM_DIR,
        road_width_m=15.0,
        road_length_m=60.0,
        step_length=0.04,
        use_gui=True
    ):
        self.sim_dir = sim_dir
        self.road_width_m = float(road_width_m)
        self.road_length_m = float(road_length_m)
        self.step_length = float(step_length)
        self.use_gui = use_gui

        self.is_connected = False
        self.active_vehicles = set()
        self.sumo_bin = None

        # Trajectory EMA Smoothing & Velocity Regulation State (alpha in 0.35 - 0.40)
        self.ema_alpha = 0.38
        self.vehicle_states = {}  # {veh_id: {"smooth_x": float, "smooth_y": float, "smooth_speed": float}}

        # Telemetry State
        self.total_vehicles = 0
        self.avg_speed_kmh = 0.0
        self.congestion_index_pct = 0.0
        self.simulation_time_str = "00:00:00"

        # Registered SUMO Routes Cache (Network-Agnostic)
        self.registered_routes = set()

        if SUMO_AVAILABLE:
            if self.use_gui:
                try:
                    self.sumo_bin = sumolib.checkBinary("sumo-gui")
                except Exception:
                    self.sumo_bin = "sumo-gui"
            else:
                try:
                    self.sumo_bin = sumolib.checkBinary("sumo")
                except Exception:
                    self.sumo_bin = "sumo"

    def generate_network(self):
        """Compiles exact 2-lane + slip-road network."""
        nod_file = os.path.join(self.sim_dir, "road.nod.xml")
        edg_file = os.path.join(self.sim_dir, "road.edg.xml")
        net_file = os.path.join(self.sim_dir, "network.net.xml")

        if not os.path.exists(nod_file) or not os.path.exists(edg_file):
            raise FileNotFoundError("road.nod.xml or road.edg.xml missing.")

        netconvert_bin = sumolib.checkBinary("netconvert") if SUMO_AVAILABLE else "netconvert"
        cmd = [
            netconvert_bin,
            f"--node-files={nod_file}",
            f"--edge-files={edg_file}",
            f"--output-file={net_file}",
            "--junctions.corner-detail=5",
            "--no-warnings"
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"netconvert failed: {res.stderr}")
        print(f"[SUMO Bridge] Network compiled: {net_file}")

    def start(self):
        """Boots native desktop SUMO-GUI window in parallel via TraCI and loads road network."""
        if not SUMO_AVAILABLE:
            print("[SUMO Bridge] Warning: TraCI not available.")
            return False

        cfg_path = os.path.join(self.sim_dir, "sim.sumocfg")
        net_path = os.path.join(self.sim_dir, "network.net.xml")
        if not os.path.exists(cfg_path) or not os.path.exists(net_path):
            self.generate_network()

        # Load sumolib road network for precision edge-snapping and lane projection
        try:
            self.sumo_net = sumolib.net.readNet(net_path)
            print(f"[SUMO Bridge] Loaded SUMO network topology ({len(self.sumo_net.getEdges())} edges)")
        except Exception as e:
            print(f"[SUMO Bridge] Warning: could not load sumolib net: {e}")
            self.sumo_net = None

        binary = self.sumo_bin or ("sumo-gui" if self.use_gui else "sumo")
        cmd = [
            binary,
            "-c", cfg_path,
            "--start",
            "--quit-on-end"
        ]

        try:
            print(f"[SUMO Bridge] Booting Native SUMO-GUI: {' '.join(cmd)}")
            traci.start(cmd)
            self.is_connected = True
            self.active_vehicles.clear()
            self.vehicle_states.clear()
            try:
                self.registered_routes = set(traci.route.getIDList())
            except Exception:
                self.registered_routes = set()
            print("[SUMO Bridge] Connected to native SUMO-GUI window via TraCI!")
            self.ensure_vehicle_types()
            return True
        except Exception as e:
            print(f"[SUMO Bridge] Warning: Failed to boot GUI ({e}). Falling back to headless...")
            if self.use_gui:
                try:
                    fallback_bin = sumolib.checkBinary("sumo")
                    fallback_cmd = [fallback_bin, "-c", cfg_path, "--start", "true"]
                    traci.start(fallback_cmd)
                    self.is_connected = True
                    self.active_vehicles.clear()
                    self.vehicle_states.clear()
                    try:
                        self.registered_routes = set(traci.route.getIDList())
                    except Exception:
                        self.registered_routes = set()
                    print("[SUMO Bridge] Connected to headless SUMO engine.")
                    self.ensure_vehicle_types()
                    return True
                except Exception as ex2:
                    print(f"[SUMO Bridge] Fallback failed: {ex2}")
            self.is_connected = False
            return False

    def ensure_vehicle_types(self):
        """
        Task 1: Dynamically configures explicit physical Indian traffic <vType> definitions
        via TraCI if missing at runtime, ensuring exact length, width, maxSpeed, accel, decel,
        sigma, minGap, and color attributes.
        """
        if not self.is_connected or not SUMO_AVAILABLE:
            return
        try:
            existing = set(traci.vehicletype.getIDList())
            for vtype_id, params in INDIAN_VEHICLE_TYPES.items():
                if vtype_id not in existing:
                    traci.vehicletype.copy("DEFAULT_VEHTYPE", vtype_id)
                traci.vehicletype.setLength(vtype_id, params["length"])
                traci.vehicletype.setWidth(vtype_id, params["width"])
                traci.vehicletype.setMaxSpeed(vtype_id, params["maxSpeed"])
                traci.vehicletype.setAccel(vtype_id, params["accel"])
                traci.vehicletype.setDecel(vtype_id, params["decel"])
                traci.vehicletype.setImperfection(vtype_id, params["sigma"])
                traci.vehicletype.setMinGap(vtype_id, params["minGap"])
                traci.vehicletype.setColor(vtype_id, params["color"])
                if "shape" in params:
                    traci.vehicletype.setShapeClass(vtype_id, params["shape"])
            print("[SUMO Bridge] Verified explicit physical Indian vehicle types in SUMO via TraCI.")
        except Exception as e:
            print(f"[SUMO Bridge] Warning while configuring vTypes: {e}")

    def get_or_create_route(self, edge_id, preferred_next_edge=None):
        """
        Task 3: Dynamic Route Registration (Network-Agnostic).
        Checks if a valid route starting at edge_id exists in SUMO.
        If not, dynamically registers a valid route via traci.route.add()
        using that edge (and its valid successor edges via sumolib) so arbitrary
        OpenStreetMap road segments and custom networks never throw TraCI route errors.
        """
        if not self.is_connected or not edge_id:
            return ""

        # Update cache from live TraCI route list
        try:
            live_routes = set(traci.route.getIDList())
            self.registered_routes.update(live_routes)
        except Exception:
            live_routes = set()

        # Check existing registered routes for one starting at edge_id
        matching_routes = []
        for r_id in list(self.registered_routes):
            if r_id in live_routes:
                try:
                    edges = traci.route.getEdges(r_id)
                    if edges and edges[0] == edge_id:
                        if preferred_next_edge and len(edges) > 1 and edges[1] == preferred_next_edge:
                            return r_id
                        matching_routes.append(r_id)
                except Exception:
                    pass

        if matching_routes and not preferred_next_edge:
            return matching_routes[0]

        # Construct a forward path of edges starting at edge_id
        path = [edge_id]
        if hasattr(self, "sumo_net") and self.sumo_net:
            try:
                curr_edge = self.sumo_net.getEdge(edge_id)
                visited = {edge_id}

                # Follow preferred_next_edge if valid and connected
                if preferred_next_edge and curr_edge.getOutgoing():
                    outgoing_edges = {e.getID(): e for e in curr_edge.getOutgoing().keys() if hasattr(e, "getID")}
                    if preferred_next_edge in outgoing_edges:
                        path.append(preferred_next_edge)
                        visited.add(preferred_next_edge)
                        curr_edge = outgoing_edges[preferred_next_edge]

                # Continue forward traversal across downstream edges (up to 15 edges or until sink)
                while curr_edge and curr_edge.getOutgoing() and len(path) < 15:
                    outgoing_edges = [
                        e for e in curr_edge.getOutgoing().keys()
                        if hasattr(e, "getID") and not e.getID().startswith(":") and e.getID() not in visited
                    ]
                    if not outgoing_edges:
                        break
                    next_edge = outgoing_edges[0]
                    path.append(next_edge.getID())
                    visited.add(next_edge.getID())
                    curr_edge = next_edge
            except Exception:
                pass

        # Build clean unique route ID
        route_id = f"dyn_rt_{'_'.join(path)}"
        if route_id in live_routes:
            return route_id

        try:
            traci.route.add(route_id, path)
            self.registered_routes.add(route_id)
            return route_id
        except Exception:
            pass

        if matching_routes:
            return matching_routes[0]
        fallback_routes = [r for r in live_routes if not r.startswith(":")]
        return fallback_routes[0] if fallback_routes else "route_main"

    def snap_to_road(self, X_m, Y_m):
        """
        Task 3: Dynamic Spatial Snapping (Network-Agnostic).
        Audited to ensure zero hardcoded edge IDs or static road assumptions.
        Utilizes sumolib spatial lane search and orthogonal polygon projection
        (polygonOffsetAndDistanceToPoint) to dynamically resolve the closest edge,
        lane index, and longitudinal distance (pos_s) for incoming coordinates
        across any network topology (custom, corridor, or OpenStreetMap).
        """
        if not hasattr(self, "sumo_net") or self.sumo_net is None:
            fallback_edge = ""
            if self.is_connected:
                normal_edges = [e for e in traci.edge.getIDList() if not e.startswith(":")]
                if normal_edges:
                    fallback_edge = normal_edges[0]
            return None, fallback_edge, 0, max(0.5, float(Y_m))

        try:
            sumo_x = float(X_m)
            sumo_y = float(Y_m)

            # Spatial lane search with expanding search radius
            lanes = self.sumo_net.getNeighboringLanes(sumo_x, sumo_y, r=35.0)
            if not lanes:
                lanes = self.sumo_net.getNeighboringLanes(sumo_x, sumo_y, r=100.0)
            if not lanes:
                lanes = self.sumo_net.getNeighboringLanes(sumo_x, sumo_y, r=250.0)

            # If still not found within radius, fallback to all non-internal edges in network
            if not lanes:
                all_normal_lanes = []
                for edge in self.sumo_net.getEdges():
                    if not edge.getID().startswith(":"):
                        for l in edge.getLanes():
                            all_normal_lanes.append((l, 999.0))
                lanes = all_normal_lanes

            if not lanes:
                fallback_edge = ""
                edges = [e.getID() for e in self.sumo_net.getEdges() if not e.getID().startswith(":")]
                if edges:
                    fallback_edge = edges[0]
                return None, fallback_edge, 0, max(0.5, sumo_y)

            # Score candidates strictly by orthogonal polygon projection distance
            candidates = []
            for item in lanes:
                lane = item[0] if isinstance(item, (tuple, list)) else item
                edge_id = lane.getEdge().getID()
                if edge_id.startswith(":"):
                    continue

                shape = lane.getShape()
                pos_s, p_dist = sumolib.geomhelper.polygonOffsetAndDistanceToPoint((sumo_x, sumo_y), shape)
                
                lane_len = lane.getLength()
                clamped_pos = max(0.5, min(pos_s, max(0.5, lane_len - 0.5)))
                
                candidates.append((p_dist, lane, edge_id, lane.getIndex(), clamped_pos))

            if not candidates:
                fallback_edge = ""
                edges = [e.getID() for e in self.sumo_net.getEdges() if not e.getID().startswith(":")]
                if edges:
                    fallback_edge = edges[0]
                return None, fallback_edge, 0, max(0.5, sumo_y)

            candidates.sort(key=lambda c: c[0])
            best_dist, best_lane, best_edge_id, best_lane_idx, best_pos_s = candidates[0]
            return best_lane, best_edge_id, best_lane_idx, best_pos_s

        except Exception:
            fallback_edge = ""
            if hasattr(self, "sumo_net") and self.sumo_net:
                edges = [e.getID() for e in self.sumo_net.getEdges() if not e.getID().startswith(":")]
                if edges:
                    fallback_edge = edges[0]
            return None, fallback_edge, 0, max(0.5, float(Y_m))

    def sync_frame(self, tracks, frame_idx=0, fps=25.0):
        """
        Real-Time Synchronization with Physics Smoothing & Smart Edge-Snapping:
        - Snaps 2D coordinates to closest lane using sumolib geometric polygon projection.
        - Spawns vehicles once and sets target speeds via traci.vehicle.setSpeed().
        - SUMO's native Krauss car-following engine governs smooth acceleration, braking, and momentum.
        - Eliminates harsh moveToXY force-stamping.
        """
        if not self.is_connected:
            return

        current_track_ids = set()
        try:
            live_sim_vehs = set(traci.vehicle.getIDList())
        except Exception:
            live_sim_vehs = set()

        for tid, obj in tracks.items():
            veh_id = f"cctv_{tid}"
            current_track_ids.add(veh_id)

            raw_X_m, raw_Y_m = obj.get("metric_pos", (0.0, 0.0))
            on_slip = obj.get("on_slip", False)
            cls_name = obj.get("cls_name", "car").lower()
            raw_speed_kmph = float(obj.get("speed_kmph", 0.0))
            raw_speed_m_s = max(1.0, raw_speed_kmph / 3.6)

            # TASK 2: Trajectory EMA Smoothing (alpha in 0.35 - 0.40)
            if veh_id not in self.vehicle_states:
                self.vehicle_states[veh_id] = {
                    "smooth_x": float(raw_X_m),
                    "smooth_y": float(raw_Y_m),
                    "smooth_speed": float(raw_speed_m_s)
                }
            else:
                st = self.vehicle_states[veh_id]
                alpha = self.ema_alpha
                st["smooth_x"] = alpha * float(raw_X_m) + (1.0 - alpha) * st["smooth_x"]
                st["smooth_y"] = alpha * float(raw_Y_m) + (1.0 - alpha) * st["smooth_y"]
                st["smooth_speed"] = alpha * float(raw_speed_m_s) + (1.0 - alpha) * st["smooth_speed"]

            smooth_x = self.vehicle_states[veh_id]["smooth_x"]
            smooth_y = self.vehicle_states[veh_id]["smooth_y"]
            smooth_speed_m_s = self.vehicle_states[veh_id]["smooth_speed"]

            # TASK 1: Dynamic Binding to Native Indian Vehicle typeID
            if cls_name in ["auto", "rickshaw", "auto-rickshaw"]:
                sumo_type = "auto"
            elif cls_name in ["bike", "motorcycle", "two-wheeler", "bicycle"]:
                sumo_type = "bike"
            elif cls_name in ["bus"]:
                sumo_type = "bus"
            elif cls_name in ["truck", "lcv", "multiaxle", "tractor", "pickup", "trailer"]:
                sumo_type = "truck"
            else:
                sumo_type = "car"

            # 1. Geometric Edge-Snapping using Smoothed Ground Coordinates (Network-Agnostic)
            lane, edge_id, lane_idx, pos_s = self.snap_to_road(smooth_x, smooth_y)

            # Determine route dynamically across any network topology
            preferred_next = None
            if lane:
                try:
                    out_edges = [e.getID() for e in lane.getOutgoingEdges() if not e.getID().startswith(":")]
                    if on_slip and len(out_edges) > 1:
                        preferred_next = out_edges[0]
                    elif len(out_edges) == 1:
                        preferred_next = out_edges[0]
                except Exception:
                    pass

            route_id = self.get_or_create_route(edge_id, preferred_next_edge=preferred_next)

            # 2. Spawning vehicle if first seen in simulation
            if veh_id not in live_sim_vehs and veh_id not in self.active_vehicles:
                try:
                    lane_len = lane.getLength() if lane else 40.0
                    safe_pos = max(0.5, min(pos_s, max(0.5, lane_len - 0.5)))
                    max_v_speed = INDIAN_VEHICLE_TYPES.get(sumo_type, {}).get("maxSpeed", 11.0)
                    safe_depart_speed = max(0.5, min(smooth_speed_m_s, max_v_speed - 0.2))

                    traci.vehicle.add(
                        vehID=veh_id,
                        routeID=route_id,
                        typeID=sumo_type,
                        depart="now",
                        departLane=str(max(0, lane_idx)),
                        departPos=str(safe_pos),
                        departSpeed=str(safe_depart_speed)
                    )
                    # Enable SUMO's Krauss car-following safety and physics
                    traci.vehicle.setSpeedMode(veh_id, 31)
                    traci.vehicle.setLaneChangeMode(veh_id, 0b010101010101)
                    v_color = INDIAN_VEHICLE_TYPES.get(sumo_type, {}).get("color")
                    if v_color:
                        traci.vehicle.setColor(veh_id, v_color)
                    self.active_vehicles.add(veh_id)
                except Exception:
                    # If addition failed on route, fallback with any valid registered route
                    try:
                        fallback_rt = route_id or (list(self.registered_routes)[0] if self.registered_routes else "")
                        if fallback_rt:
                            traci.vehicle.add(vehID=veh_id, routeID=fallback_rt, typeID=sumo_type)
                            traci.vehicle.setSpeedMode(veh_id, 31)
                            traci.vehicle.setLaneChangeMode(veh_id, 0b010101010101)
                            v_color = INDIAN_VEHICLE_TYPES.get(sumo_type, {}).get("color")
                            if v_color:
                                traci.vehicle.setColor(veh_id, v_color)
                            self.active_vehicles.add(veh_id)
                    except Exception:
                        pass
            elif veh_id in live_sim_vehs:
                # 3. Continuous Physics Smoothing & Closed-Loop Velocity Regulation
                try:
                    sim_edge = traci.vehicle.getRoadID(veh_id)
                    curr_lane_idx = traci.vehicle.getLaneIndex(veh_id)

                    # Smooth lane change request if detected across lanes on same edge
                    if sim_edge == edge_id and curr_lane_idx != lane_idx and lane_idx >= 0:
                        traci.vehicle.changeLane(veh_id, lane_idx, duration=1.0)

                    # Eliminate bounding box micro-jitter by feeding smoothed velocity vectors into traci.vehicle.setSpeed()
                    if sim_edge == edge_id:
                        sim_pos = traci.vehicle.getLanePosition(veh_id)
                        pos_error = float(pos_s - sim_pos)
                        # Gentle proportional longitudinal regulation
                        speed_trim = float(np.clip(pos_error * 0.40, -2.5, 2.5))
                        regulated_speed = max(0.5, smooth_speed_m_s + speed_trim)
                        traci.vehicle.setSpeed(veh_id, regulated_speed)
                    else:
                        traci.vehicle.setSpeed(veh_id, smooth_speed_m_s)

                    # Maintain Krauss car-following mode and cooperative lane-changing
                    traci.vehicle.setSpeedMode(veh_id, 31)
                    traci.vehicle.setLaneChangeMode(veh_id, 0b010101010101)
                except Exception:
                    pass

        # 4. Cleanly remove tracks that dropped
        dropped_vehicles = (live_sim_vehs | self.active_vehicles) - current_track_ids
        if dropped_vehicles:
            try:
                current_live = set(traci.vehicle.getIDList())
            except Exception:
                current_live = set()
            for vid in dropped_vehicles:
                if vid in current_live:
                    try:
                        traci.vehicle.remove(vehID=vid)
                    except Exception:
                        pass
                self.active_vehicles.discard(vid)
                self.vehicle_states.pop(vid, None)

        self.active_vehicles = current_track_ids

        # 5. Advance SUMO simulation step in lockstep with video frame (dt = 0.04s)
        try:
            traci.simulationStep()
        except Exception:
            pass

        # 6. Live Telemetry
        try:
            total_active = len(self.active_vehicles)
            live_now = set(traci.vehicle.getIDList())
            valid_speeds = []
            for v in live_now:
                try:
                    s = traci.vehicle.getSpeed(v)
                    if s >= 0.0:
                        valid_speeds.append(s * 3.6)
                except Exception:
                    pass
            avg_spd = float(np.mean(valid_speeds)) if valid_speeds else 0.0
            
            # Congestion index on the 2-lane corridor
            cong_idx = min(100.0, (total_active / 8.0) * 100.0)

            sim_time_sec = frame_idx * self.step_length
            hrs = int(sim_time_sec // 3600)
            mins = int((sim_time_sec % 3600) // 60)
            secs = int(sim_time_sec % 60)
            self.simulation_time_str = f"{hrs:02d}:{mins:02d}:{secs:02d}"

            self.total_vehicles = total_active
            self.avg_speed_kmh = avg_spd
            self.congestion_index_pct = cong_idx
        except Exception:
            pass

    def get_telemetry_dict(self):
        """Returns structured telemetry data for status bar and logging."""
        return {
            "time": self.simulation_time_str,
            "total_vehicles": self.total_vehicles,
            "avg_speed_kmh": self.avg_speed_kmh,
            "congestion_index_pct": self.congestion_index_pct,
            "real_time": True
        }

    def get_vehicle_snapshot(self):
        """
        Captures instantaneous physical state of all active vehicles for the shadow lookahead simulation:
        Returns list of dicts: [veh_id, edge_id, lane_idx, pos_s, speed_m_s, type_id, route_id, route_edges].
        """
        snapshot = []
        if not self.is_connected:
            return snapshot

        try:
            live_vehs = set(traci.vehicle.getIDList())
            known_routes = set(traci.route.getIDList())
        except Exception:
            live_vehs = set()
            known_routes = set()

        for vid in list(self.active_vehicles):
            st = self.vehicle_states.get(vid, {})
            road_id = st.get("edge_id", "edge_main_in")
            lane_idx = st.get("lane_idx", 0)
            pos_s = st.get("pos_s", 5.0)
            spd = st.get("smooth_speed", 5.0)
            type_id = st.get("sumo_type", "car")
            route_id = st.get("route_id", "route_main")

            if vid in live_vehs:
                try:
                    r = traci.vehicle.getRoadID(vid)
                    if r and not r.startswith(":"):
                        road_id = r
                        lane_idx = traci.vehicle.getLaneIndex(vid)
                        pos_s = traci.vehicle.getLanePosition(vid)
                        spd = max(0.2, traci.vehicle.getSpeed(vid))
                        type_id = traci.vehicle.getTypeID(vid)
                        route_id = traci.vehicle.getRouteID(vid)
                except Exception:
                    pass

            if road_id and not road_id.startswith(":"):
                route_edges = [road_id]
                if route_id in known_routes:
                    try:
                        edges = list(traci.route.getEdges(route_id))
                        if edges:
                            route_edges = edges
                    except Exception:
                        pass

                snapshot.append({
                    "veh_id": vid,
                    "edge_id": road_id,
                    "lane_idx": int(max(0, lane_idx)),
                    "pos_s": float(max(0.5, pos_s)),
                    "speed_m_s": float(max(0.5, spd)),
                    "type_id": type_id,
                    "route_id": route_id,
                    "route_edges": route_edges
                })
        return snapshot

    def close(self):
        """Cleanly closes TraCI session and releases desktop SUMO window."""
        if self.is_connected:
            try:
                for vid in list(self.active_vehicles):
                    try:
                        traci.vehicle.remove(vid)
                    except Exception:
                        pass
                traci.close()
                print("[SUMO Bridge] Native SUMO-GUI session closed cleanly.")
            except Exception as e:
                print(f"[SUMO Bridge] Close warning: {e}")
            finally:
                self.is_connected = False
                self.active_vehicles.clear()
                self.vehicle_states.clear()

if __name__ == "__main__":
    bridge = SUMODigitalTwinBridge(use_gui=False)
    bridge.generate_network()
    ok = bridge.start()
    if ok:
        sample = {
            1: {"cls_name": "car", "metric_pos": (-1.75, 20.0), "heading_deg": 0.0, "speed_kmph": 35.0},
            2: {"cls_name": "auto", "metric_pos": (12.0, 42.0), "heading_deg": 45.0, "speed_kmph": 22.0, "on_slip": True}
        }
        bridge.sync_frame(sample, frame_idx=1)
        telem = bridge.get_telemetry_dict()
        print(f"Telemetry: {telem}")
        bridge.close()
