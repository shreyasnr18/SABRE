# app/twin_sync_deck.py
"""
SABRE Dynamic Synchronization Deck and Lockstep TraCI Playback Engine.
Houses the side-by-side Page 0 interface:
- Left Viewport: OpticalPerceptionWidget (50% width)
- Center Column: Sync Stream to Twin button and status badge (80-90px width)
- Right Viewport: EmbeddedSumoContainer (50% width)
Loads the permanent Bengaluru OpenStreetMap (OSM) digital twin, auto-zones
the camera viewport into the detected junction, and runs lockstep parallel
coordination between OpenVINO AVX2 tracked detections and SUMO simulation steps.
"""
import os
import sys
import math
import time
from typing import Optional, Dict, Any, Set

import numpy as np
from PySide6.QtCore import Qt, Signal, QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QWidget, QHBoxLayout, QVBoxLayout, QPushButton, QLabel, QFrame
)

from app.dynamic_twin_generator import (
    generate_sumo_network,
    TOPOLOGY_T_MERGE,
    TOPOLOGY_ONE_WAY,
)
from app.geo_locator import (
    detect_junction_from_filename,
    auto_zone_camera,
    project_geo_to_cartesian,
    BENGALURU_JUNCTIONS,
)
from scripts.build_bengaluru_osm_twin import build_bengaluru_osm_twin
from app.video_player_widget import OpticalPerceptionWidget, CLASS_COLOR_RGB
from app.embedded_sumo import EmbeddedSumoContainer
from app.traffic_math import (
    PerspectiveHomography,
    calculate_webster_optimal_cycle,
    evaluate_capacity_regime,
)

try:
    import traci
    TRACI_AVAILABLE = True
except ImportError:
    TRACI_AVAILABLE = False


class DynamicTwinSyncDeck(QWidget):
    """
    Side-by-side Page 0 Synchronization Deck:
    Left: Optical Perception Player
    Center: Sync Stream to Twin button & Status Badge
    Right: Embedded Eclipse SUMO 2D Digital Twin
    """
    twin_calibrated = Signal(dict)
    telemetry_tick = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.topology_type = TOPOLOGY_T_MERGE
        self.detected_lanes = 2
        self.homography_matrix: Optional[np.ndarray] = None
        self.net_path: Optional[str] = None
        self.cfg_path: Optional[str] = None
        self.video_path: Optional[str] = None
        self.junction_id: str = "bengaluru_junction"
        self.is_calibrated = False
        self.is_active = False
        self._busy = False

        self.traci_conn = None
        self.active_traci_vehicles: Set[str] = set()
        self.available_routes: list = []
        self.latest_loop_telemetry: dict = {}
        self.homography = PerspectiveHomography(1280, 720, road_width_m=14.0, corridor_depth_m=65.0)

        self._init_ui()
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        urls = event.mimeData().urls()
        if urls:
            fpath = urls[0].toLocalFile()
            if os.path.exists(fpath):
                self.optical_player.load_video(fpath)
                event.acceptProposedAction()

    def _init_ui(self):
        deck_layout = QHBoxLayout(self)
        deck_layout.setContentsMargins(0, 0, 0, 0)
        deck_layout.setSpacing(6)

        # 1. Left Viewport: Optical Perception Player Widget (50% width)
        self.optical_player = OpticalPerceptionWidget(self)
        self.optical_player.footage_analyzed.connect(self._on_footage_analyzed)
        self.optical_player.frame_rendered.connect(self._on_frame_rendered)
        self.optical_player.telemetry_emitted.connect(self.telemetry_tick.emit)
        deck_layout.addWidget(self.optical_player, stretch=5)

        # 2. Center Sync Column (88px width)
        sync_column = QWidget(self)
        sync_column.setFixedWidth(88)
        col_layout = QVBoxLayout(sync_column)
        col_layout.setContentsMargins(2, 24, 2, 24)
        col_layout.setSpacing(10)
        col_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.btn_sync = QPushButton("Sync Stream\nto Twin", sync_column)
        self.btn_sync.setFont(QFont("Tahoma", 8, QFont.Weight.Bold))
        self.btn_sync.setFixedHeight(54)
        self.btn_sync.setToolTip("Auto-zone digital twin and initialize lockstep synchronization")
        self.btn_sync.setStyleSheet(
            "background-color: #D4D0C8; color: #000000; "
            "border-top: 2px solid #FFFFFF; border-left: 2px solid #FFFFFF; "
            "border-right: 2px solid #404040; border-bottom: 2px solid #404040; "
            "padding: 4px;"
        )
        self.btn_sync.clicked.connect(self._on_sync_clicked)
        col_layout.addWidget(self.btn_sync)

        # Status Badge below button
        self.status_badge = QLabel("Awaiting\nFootage", sync_column)
        self.status_badge.setFont(QFont("Tahoma", 8))
        self.status_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_badge.setWordWrap(True)
        self.status_badge.setMinimumHeight(44)
        self._set_badge_style("Awaiting Footage", "neutral")
        col_layout.addWidget(self.status_badge)

        col_layout.addStretch()
        deck_layout.addWidget(sync_column, stretch=0)

        # 3. Right Viewport: Embedded SUMO Container (50% width)
        self.sumo_wrapper = QFrame(self)
        self.sumo_wrapper.setStyleSheet(
            "border-top: 2px solid #808080; border-left: 2px solid #808080; "
            "border-right: 2px solid #FFFFFF; border-bottom: 2px solid #FFFFFF; "
            "background-color: #000000;"
        )
        sumo_wrapper_layout = QVBoxLayout(self.sumo_wrapper)
        sumo_wrapper_layout.setContentsMargins(0, 0, 0, 0)

        master_cfg = os.path.join(os.getcwd(), "data", "osm_bengaluru", "bengaluru.sumocfg")
        self.sumo_container = EmbeddedSumoContainer(
            sim_dir="data/osm_bengaluru", preferred_port=59420, auto_start=False, parent=self.sumo_wrapper
        )
        if os.path.exists(master_cfg):
            self.sumo_container.set_custom_config(master_cfg)

        self.sumo_container.sumo_ready.connect(self._on_sumo_ready)
        sumo_wrapper_layout.addWidget(self.sumo_container)
        deck_layout.addWidget(self.sumo_wrapper, stretch=5)

    def _set_badge_style(self, text: str, state: str):
        """Applies high-contrast classic badge status styling."""
        self.status_badge.setText(text.replace(" ", "\n", 1))
        if state == "neutral":
            self.status_badge.setStyleSheet(
                "background-color: #D4D0C8; color: #475569; "
                "border: 1px solid #808080; padding: 4px;"
            )
        elif state == "amber":
            self.status_badge.setStyleSheet(
                "background-color: #FEF3C7; color: #B45309; "
                "border: 1px solid #D97706; font-weight: bold; padding: 4px;"
            )
        elif state == "blue":
            self.status_badge.setStyleSheet(
                "background-color: #DBEAFE; color: #1D4ED8; "
                "border: 1px solid #2563EB; font-weight: bold; padding: 4px;"
            )
        elif state == "green":
            self.status_badge.setStyleSheet(
                "background-color: #DCFCE7; color: #15803D; "
                "border: 1px solid #16A34A; font-weight: bold; padding: 4px;"
            )

    def _on_footage_analyzed(self, payload: dict):
        """Called when video player finishes optical analysis."""
        self.topology_type = payload.get("topology_type", TOPOLOGY_ONE_WAY)
        self.detected_lanes = payload.get("detected_lanes", 2)
        self.video_path = payload.get("video_path", "")
        if self.video_path:
            self.junction_id = detect_junction_from_filename(self.video_path)

        j_data = BENGALURU_JUNCTIONS.get(self.junction_id, BENGALURU_JUNCTIONS["bengaluru_junction"])
        j_name = j_data.get("name", self.junction_id)
        self._set_badge_style(f"Identified:\n{j_name}", "amber")

        # Automatically start the entire pipeline the second video is loaded
        self.auto_start_pipeline()

    def auto_start_pipeline(self):
        """Immediately starts digital twin and begins video playback and tracking."""
        is_alive = (
            self.sumo_container.sumo_process is not None and
            self.sumo_container.sumo_process.poll() is None
        )
        if is_alive:
            self.start_lockstep()
            self._set_badge_style("Lockstep Active", "green")
            return
        self._on_sync_clicked()

    def _on_sync_clicked(self):
        """Initializes permanent Bengaluru OSM digital twin and auto-zones into detected junction."""
        self._set_badge_style("Loading OSM Twin...", "blue")

        try:
            master_cfg = os.path.join(os.getcwd(), "data", "osm_bengaluru", "bengaluru.sumocfg")
            master_net = os.path.join(os.getcwd(), "data", "osm_bengaluru", "bengaluru_master.net.xml")

            if not os.path.exists(master_cfg) or not os.path.exists(master_net):
                build_bengaluru_osm_twin("data/osm_bengaluru")

            self.cfg_path = master_cfg
            self.net_path = master_net
            self.is_calibrated = True

            # Configure and boot embedded SUMO with permanent OSM master configuration
            self.sumo_container.set_custom_config(master_cfg)
            self.sumo_container.boot_sumo()

            self._set_badge_style("Digital Twin Ready", "green")
            self.twin_calibrated.emit({
                "junction_id": self.junction_id,
                "topology_type": self.topology_type,
                "detected_lanes": self.detected_lanes,
                "net_path": self.net_path,
                "cfg_path": self.cfg_path,
            })
        except Exception as exc:
            self._set_badge_style("Sync Error", "neutral")
            self.sumo_container.placeholder.setText(f"OSM Twin error: {exc}")

    def _on_sumo_ready(self, port: int):
        """Called when SUMO GUI window is embedded and TraCI socket is open."""
        self.allocated_port = port
        self.optical_player.sumo_port = port
        if self.optical_player.worker:
            self.optical_player.worker.sumo_port = port
        QTimer.singleShot(250, self.start_lockstep)

    def apply_camera_auto_zoning(self):
        """Zones the SUMO camera viewport directly onto the detected Bengaluru junction."""
        conn = self.get_traci_connection()
        if conn:
            try:
                auto_zone_camera(self.junction_id, conn, view_id="View #0")
                self._set_badge_style("Camera Zoned", "green")
            except Exception as exc:
                print(f"Camera zoning notice: {exc}")

    def get_traci_connection(self):
        """Resolves shared or direct TraCI connection avoiding socket contention."""
        if self.traci_conn:
            try:
                # Test connectivity
                self.traci_conn.simulation.getTime()
                return self.traci_conn
            except Exception:
                self.traci_conn = None

        parent_widget = self.parent()
        if parent_widget and hasattr(parent_widget, "telemetry_worker") and parent_widget.telemetry_worker:
            worker_conn = getattr(parent_widget.telemetry_worker, "traci_conn", None)
            if worker_conn:
                try:
                    worker_conn.simulation.getTime()
                    return worker_conn
                except Exception:
                    pass

        if TRACI_AVAILABLE:
            try:
                self.traci_conn = traci.connect(port=self.sumo_container.allocated_port, numRetries=2)
                self.available_routes = list(self.traci_conn.route.getIDList())
                return self.traci_conn
            except Exception:
                pass
        return None

    def start_lockstep(self):
        """Initiates lockstep parallel playback across video and SUMO."""
        self.is_active = True
        self.optical_player.play()

    def pause_lockstep(self):
        """Pauses lockstep playback retaining current frame state."""
        self.is_active = False
        self.optical_player.pause()

    def _on_frame_rendered(self, frame_idx: int, frame: np.ndarray, tracks: list):
        """
        Coordinates mathematical lockstep synchronization:
        Projects OpenVINO detections onto real OSM road geometry at the localized junction.
        Injects/updates vehicles dynamically via TraCI moveToXY.
        """
        if not self.is_active or self._busy:
            return

        if hasattr(self.optical_player, "worker") and self.optical_player.worker and self.optical_player.worker.isRunning():
            return

        self._busy = True
        try:
            conn = self.get_traci_connection()
            if not conn:
                return

            current_frame_veh_ids = set()
            j_data = BENGALURU_JUNCTIONS.get(self.junction_id, BENGALURU_JUNCTIONS["bengaluru_junction"])
            center_x, center_y = project_geo_to_cartesian(j_data["lon"], j_data["lat"], traci_conn=conn)
            route_id = j_data.get("route_id", "route_main")
            heading_deg = j_data.get("heading", 45.0)
            heading_rad = math.radians(heading_deg)

            frame_w = frame.shape[1] if frame is not None else 1280
            frame_h = frame.shape[0] if frame is not None else 720
            half_w = max(1.0, frame_w * 0.5)
            half_h = max(1.0, frame_h * 0.5)

            for trk in tracks:
                tid = trk.get("track_id", 0)
                veh_id = f"veh_{tid}"
                current_frame_veh_ids.add(veh_id)

                bbox = trk.get("bbox", [0, 0, 0, 0])
                if bbox and len(bbox) == 4:
                    cx = float(bbox[0] + bbox[2]) * 0.5
                    cy = float(bbox[1] + bbox[3]) * 0.5
                    y_ground = float(bbox[3])
                else:
                    cx = float(half_w)
                    cy = float(half_h)
                    y_ground = float(frame_h)

                cls_name = trk.get("cls_name", "car").lower()
                speed_kmh = float(trk.get("speed_kmh", 25.0))
                speed_mps = max(0.5, speed_kmh / 3.6)

                # Map ground tire contact point via planar perspective homography
                sumo_x, sumo_y = self.homography.project_to_sumo(
                    u=cx,
                    v=y_ground,
                    center_x=center_x,
                    center_y=center_y,
                    heading_deg=heading_deg
                )

                try:
                    if veh_id not in self.active_traci_vehicles:
                        try:
                            conn.vehicle.add(veh_id, route_id, typeID=cls_name, departSpeed=str(speed_mps))
                        except Exception:
                            try:
                                conn.vehicle.add(veh_id, route_id)
                            except Exception:
                                pass

                        # Set exact Indo-HCM color coding
                        qcol = CLASS_COLOR_RGB.get(cls_name, None)
                        if qcol:
                            conn.vehicle.setColor(
                                veh_id, (qcol.red(), qcol.green(), qcol.blue(), 255)
                            )

                        # Set initial ground-plane placement
                        try:
                            conn.vehicle.moveToXY(
                                veh_id,
                                edgeID="",
                                laneIndex=-1,
                                x=sumo_x,
                                y=sumo_y,
                                angle=-1073741824.0,
                                keepRoute=2
                            )
                        except Exception:
                            pass
                        conn.vehicle.setSpeed(veh_id, speed_mps)
                        self.active_traci_vehicles.add(veh_id)
                    elif frame_idx % 8 == 0:
                        # Periodic soft alignment correcting cumulative optical drift
                        # lets native SUMO Krauss car-following micro-physics govern intervening steps
                        try:
                            conn.vehicle.moveToXY(
                                veh_id,
                                edgeID="",
                                laneIndex=-1,
                                x=sumo_x,
                                y=sumo_y,
                                angle=-1073741824.0,
                                keepRoute=2
                            )
                            conn.vehicle.setSpeed(veh_id, speed_mps)
                        except Exception:
                            pass
                except Exception:
                    pass

            # Remove vehicles that left the camera viewport
            departed = self.active_traci_vehicles - current_frame_veh_ids
            for d_id in departed:
                try:
                    conn.vehicle.remove(d_id)
                except Exception:
                    pass
                self.active_traci_vehicles.discard(d_id)

            # Advance SUMO simulation exactly 1 timestep (0.04s)
            try:
                conn.simulationStep()
            except Exception:
                pass

            # Read live telemetry from calibrated virtual CCTV induction loops
            try:
                loop_ids = conn.inductionloop.getIDList()
                if loop_ids:
                    loop_speeds = []
                    total_loop_passes = 0
                    loop_occupancies = []
                    for lid in loop_ids:
                        spd = conn.inductionloop.getLastStepMeanSpeed(lid)
                        if spd >= 0.0:
                            loop_speeds.append(spd * 3.6)
                        occ = conn.inductionloop.getLastStepOccupancy(lid)
                        if occ >= 0.0:
                            loop_occupancies.append(occ)
                        cnt = conn.inductionloop.getLastStepVehicleNumber(lid)
                        total_loop_passes += cnt

                    mean_spd = sum(loop_speeds) / len(loop_speeds) if loop_speeds else 0.0
                    mean_occ = sum(loop_occupancies) / len(loop_occupancies) if loop_occupancies else 0.0
                    self.latest_loop_telemetry = {
                        "active_loops": len(loop_ids),
                        "vehicle_passes": total_loop_passes,
                        "mean_speed_kmh": round(mean_spd, 1),
                        "mean_occupancy_pct": round(mean_occ, 2),
                    }
            except Exception:
                pass

            # Calculate Webster optimal actuated cycle splits
            total_pcu = sum(trk.get("pcu", 1.0) for trk in tracks)
            main_pcu = sum(trk.get("pcu", 1.0) for trk in tracks if trk.get("bbox", [0, 0, 0, 0])[0] < frame_w * 0.65)
            slip_pcu = max(1.0, total_pcu - main_pcu)
            opt_cycle, phase_greens = calculate_webster_optimal_cycle([main_pcu, slip_pcu])

            avg_spd = float(np.mean([trk.get("speed_kmh", 25.0) for trk in tracks])) if tracks else 40.0
            density_k = total_pcu * 20.0
            flux_q = density_k * avg_spd

            telemetry_payload = {
                "active_fleet_count": len(tracks),
                "total_pcu": round(total_pcu, 1),
                "density_k": round(density_k, 1),
                "speed_v": round(avg_spd, 1),
                "flux_q": round(flux_q, 1),
                "wave_speed_w": -18.5,
                "ttg_sec": round(max(5.0, (1.0 - min(0.9, total_pcu / 50.0)) * opt_cycle), 1),
                "los_status": "LOS A" if total_pcu < 8.0 else ("LOS B" if total_pcu < 16.0 else ("LOS C" if total_pcu < 25.0 else ("LOS D" if total_pcu < 35.0 else "LOS E"))),
                "webster_cycle_sec": opt_cycle,
                "webster_green_main": phase_greens[0] if phase_greens else 25.0,
                "webster_green_slip": phase_greens[1] if len(phase_greens) > 1 else 15.0,
                "capacity_regime": evaluate_capacity_regime(density_k, 45.0),
                "loop_telemetry": self.latest_loop_telemetry,
                "junction_id": self.junction_id,
            }
            self.telemetry_tick.emit(telemetry_payload)
        finally:
            self._busy = False

    def get_cctv_detector_telemetry(self) -> dict:
        """Returns the most recent aggregate reading from virtual CCTV induction loops."""
        return dict(self.latest_loop_telemetry)
