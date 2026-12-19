# app/corridor_carousel.py
"""
SABRE Multi-Junction Round-Robin Corridor Carousel Engine.
Schedules sequential surveillance sweeps across Bengaluru primary arterial nodes:
- MG Road & Kasturba Junction
- Central Silk Board Intermodal Interchange
- Hebbal Elevated Rotary Interchange
- Tin Factory KR Puram Chokepoint
- Indiranagar 100 Feet Road Corridor
Automatically snaps digital twin cameras, polls virtual induction loop telemetry,
and computes Webster actuated cycle splits without overloading dual-core CPUs.
"""
import os
import sys

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(CURRENT_DIR)
if PROJECT_DIR not in sys.path:
    sys.path.insert(0, PROJECT_DIR)

import time
import math
from typing import Dict, List, Any, Optional

from PySide6.QtCore import QObject, Signal, QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QWidget, QHBoxLayout, QPushButton, QLabel, QFrame
)

from app.geo_locator import (
    BENGALURU_JUNCTIONS,
    get_nearest_cctv_viewpoint,
    auto_zone_camera,
)
from app.traffic_math import (
    calculate_webster_optimal_cycle,
    evaluate_capacity_regime,
    calculate_mass_balance_metering,
    calculate_recovery_times,
)


CAROUSEL_CORRIDORS: List[str] = [
    "bengaluru_junction",
    "silk_board",
    "hebbal_flyover",
    "tin_factory",
    "indiranagar_100ft",
]


class CorridorCarouselEngine(QObject):
    """
    Event-driven round-robin poller cycling across municipal surveillance junctions.
    Paces execution to ensure near-zero CPU overhead while maintaining city-scale situational awareness.
    """
    node_switched = Signal(dict)
    telemetry_polled = Signal(dict)

    def __init__(self, cycle_interval_sec: float = 3.0, parent=None):
        super().__init__(parent)
        self.cycle_interval_ms = int(cycle_interval_sec * 1000.0)
        self.current_index = 0
        self.is_auto_cycle_enabled = True

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._on_carousel_tick)

    def start(self):
        """Starts automatic round-robin surveillance polling."""
        if not self.timer.isActive():
            self.timer.start(self.cycle_interval_ms)
            self._dispatch_current_node()

    def stop(self):
        """Halts automatic round-robin polling."""
        if self.timer.isActive():
            self.timer.stop()

    def set_cycle_interval(self, seconds: float):
        """Adjusts carousel cycle dwell time."""
        self.cycle_interval_ms = max(1000, int(seconds * 1000.0))
        if self.timer.isActive():
            self.timer.setInterval(self.cycle_interval_ms)

    def select_node(self, junction_id: str, traci_conn=None) -> Dict[str, Any]:
        """Manually snaps the surveillance carousel to a specific junction."""
        if junction_id in CAROUSEL_CORRIDORS:
            self.current_index = CAROUSEL_CORRIDORS.index(junction_id)
        return self._dispatch_current_node(traci_conn=traci_conn)

    def next_node(self, traci_conn=None) -> Dict[str, Any]:
        """Advances carousel to the next sequential arterial node."""
        self.current_index = (self.current_index + 1) % len(CAROUSEL_CORRIDORS)
        return self._dispatch_current_node(traci_conn=traci_conn)

    def _on_carousel_tick(self):
        if self.is_auto_cycle_enabled:
            self.next_node()

    def _dispatch_current_node(self, traci_conn=None) -> Dict[str, Any]:
        """Snaps digital twin camera and polls telemetry for active junction node."""
        j_id = CAROUSEL_CORRIDORS[self.current_index]
        j_info = BENGALURU_JUNCTIONS.get(j_id, BENGALURU_JUNCTIONS["bengaluru_junction"])

        # Auto-zone camera viewport to physical CCTV vantage point
        zone_data = auto_zone_camera(j_id, traci_conn=traci_conn)
        nearest_cctv = get_nearest_cctv_viewpoint(j_info["lat"], j_info["lon"], max_dist_m=800.0)

        # Baseline macroscopic traffic estimates for the localized junction
        base_density = 28.5 + (self.current_index * 6.2)
        base_speed = max(15.0, 52.0 - (self.current_index * 7.5))
        flux_q = base_density * base_speed
        k_crit = 45.0

        regime = evaluate_capacity_regime(base_density, k_crit)
        wave_speed_w = -16.5 if regime in ("CAPACITY_DROP_ACTIVE", "GRIDLOCK") else 2.5

        # Compute Webster actuated cycle splits
        main_demand = base_density * 0.7
        slip_demand = max(2.0, base_density * 0.3)
        webster_cycle, phase_greens = calculate_webster_optimal_cycle([main_demand, slip_demand])

        hold_sec = calculate_mass_balance_metering(
            current_vehicles=base_density * 0.5,
            k_crit=k_crit,
            segment_length_m=45.0,
            measured_outflow_rate_per_sec=1.5
        )
        rec_metered, rec_unmitigated = calculate_recovery_times(hold_sec)

        payload = {
            "junction_id": j_id,
            "corridor_name": j_info["name"],
            "carousel_index": self.current_index + 1,
            "total_corridors": len(CAROUSEL_CORRIDORS),
            "lat": j_info["lat"],
            "lon": j_info["lon"],
            "target_x": zone_data["target_x"],
            "target_y": zone_data["target_y"],
            "optimal_heading": zone_data["heading"],
            "default_zoom": zone_data["zoom"],
            "cctv_node_id": nearest_cctv.get("camera_id") if nearest_cctv else "cctv_virtual",
            "cctv_mount": nearest_cctv.get("mount", "pole") if nearest_cctv else "pole",
            "density_k": round(base_density, 1),
            "speed_v": round(base_speed, 1),
            "flux_q": round(flux_q, 1),
            "wave_speed_w": round(wave_speed_w, 1),
            "capacity_regime": regime,
            "webster_cycle_sec": webster_cycle,
            "webster_green_main": phase_greens[0] if phase_greens else 25.0,
            "webster_green_slip": phase_greens[1] if len(phase_greens) > 1 else 15.0,
            "metering_hold_sec": int(round(hold_sec)),
            "recovery_metered_min": rec_metered,
            "recovery_unmitigated_min": rec_unmitigated,
        }

        self.node_switched.emit(payload)
        self.telemetry_polled.emit(payload)
        return payload


class CarouselControlBar(QFrame):
    """
    Compact workstation bar providing one-click manual selection
    and automated round-robin carousel controls.
    """
    node_selected = Signal(str)
    auto_cycle_toggled = Signal(bool)

    def __init__(self, carousel_engine: CorridorCarouselEngine, parent=None):
        super().__init__(parent)
        self.engine = carousel_engine
        self.buttons: Dict[str, QPushButton] = {}

        self.setStyleSheet(
            "background-color: #D4D0C8; "
            "border-top: 2px solid #FFFFFF; border-left: 2px solid #FFFFFF; "
            "border-right: 2px solid #404040; border-bottom: 2px solid #404040; "
            "padding: 2px;"
        )

        self._init_ui()
        self.engine.node_switched.connect(self._on_node_switched)

    def _init_ui(self):
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.setSpacing(6)

        lbl_title = QLabel("Surveillance Carousel:", self)
        lbl_title.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        lbl_title.setStyleSheet("color: #000000; border: none;")
        layout.addWidget(lbl_title)

        corridor_labels = {
            "bengaluru_junction": "MG Road",
            "silk_board": "Silk Board",
            "hebbal_flyover": "Hebbal",
            "tin_factory": "Tin Factory",
            "indiranagar_100ft": "Indiranagar",
        }

        for j_id in CAROUSEL_CORRIDORS:
            name = corridor_labels.get(j_id, j_id)
            btn = QPushButton(name, self)
            btn.setFont(QFont("Segoe UI", 8))
            btn.setFixedHeight(22)
            btn.setCheckable(True)
            btn.setStyleSheet(
                "QPushButton { background-color: #D4D0C8; color: #000000; "
                "border-top: 1px solid #FFFFFF; border-left: 1px solid #FFFFFF; "
                "border-right: 1px solid #404040; border-bottom: 1px solid #404040; "
                "padding: 1px 8px; } "
                "QPushButton:checked { background-color: #000080; color: #FFFFFF; font-weight: bold; } "
                "QPushButton:hover { background-color: #E2E8F0; }"
            )
            btn.clicked.connect(lambda checked, node_id=j_id: self._on_corridor_clicked(node_id))
            self.buttons[j_id] = btn
            layout.addWidget(btn)

        layout.addStretch()

        self.btn_auto = QPushButton("Auto-Sweep: ON", self)
        self.btn_auto.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        self.btn_auto.setFixedHeight(22)
        self.btn_auto.setCheckable(True)
        self.btn_auto.setChecked(True)
        self.btn_auto.setStyleSheet(
            "QPushButton { background-color: #D4D0C8; color: #166534; "
            "border-top: 1px solid #FFFFFF; border-left: 1px solid #FFFFFF; "
            "border-right: 1px solid #404040; border-bottom: 1px solid #404040; "
            "padding: 1px 8px; font-weight: bold; } "
            "QPushButton:checked { background-color: #DCFCE7; color: #15803D; } "
            "QPushButton:!checked { background-color: #F1F5F9; color: #64748B; }"
        )
        self.btn_auto.clicked.connect(self._toggle_auto_sweep)
        layout.addWidget(self.btn_auto)

    def _on_corridor_clicked(self, junction_id: str):
        self.engine.select_node(junction_id)
        self.node_selected.emit(junction_id)

    def _toggle_auto_sweep(self, checked: bool):
        self.engine.is_auto_cycle_enabled = checked
        if checked:
            self.btn_auto.setText("Auto-Sweep: ON")
            self.engine.start()
        else:
            self.btn_auto.setText("Auto-Sweep: PAUSED")
            self.engine.stop()
        self.auto_cycle_toggled.emit(checked)

    def _on_node_switched(self, payload: dict):
        active_id = payload.get("junction_id")
        for j_id, btn in self.buttons.items():
            btn.setChecked(j_id == active_id)

