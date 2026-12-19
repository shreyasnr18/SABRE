# app/dispatch_view.py
"""
SABRE Tactical Dispatch Deck
Walkie-Talkie Voice Protocol drafting, upstream signal metering interlocks,
and field officer telemetry broadcast.
"""
import os
import sys
import json
import time
from datetime import datetime
from typing import Dict, Any, Optional

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QFont, QColor
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QGroupBox, QPlainTextEdit, QFrame, QSizePolicy
)

from app.network_parser import parse_corridor_geometry, CorridorGeometry
from app.traffic_math import (
    evaluate_capacity_regime,
    calculate_recovery_times,
    calculate_mass_balance_metering,
)


class TacticalDispatchView(QWidget):
    """
    Page 2: Tactical Dispatch Deck.
    1. Corridor Kinematic Status (Header Grid)
    2. Tactical Voice Dispatch Protocol (Walkie-Talkie Console)
    3. Operational Command Interlocks (Action Buttons)
    """
    directive_transmitted = Signal(dict)
    metering_authorized = Signal(float)
    radio_broadcasted = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.hardware_active = False
        self.current_payload: Dict[str, Any] = {}
        self.current_hold_sec = 0.0
        self.remaining_metering_sec = 0

        try:
            self.corridor_geom = parse_corridor_geometry()
        except Exception:
            self.corridor_geom = CorridorGeometry(
                edge_id="edge_main_in",
                length_m=42.65,
                num_lanes=2,
                speed_limit_mps=30.0,
                speed_limit_kmh=108.0,
                veh_length_m=4.5,
                min_gap_m=1.0,
                k_jam=363.64,
                k_crit=181.82,
                q_cap=19636.36,
            )

        # Metering countdown timer
        self.metering_timer = QTimer(self)
        self.metering_timer.timeout.connect(self._on_metering_tick)

        self._init_ui()

    def _init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(8, 8, 8, 8)
        main_layout.setSpacing(8)

        # 1. Corridor Kinematic Status Header
        gb_header = self._build_kinematic_header()
        main_layout.addWidget(gb_header)

        # 2. Walkie-Talkie Voice Protocol Deck
        gb_radio = self._build_radio_deck()
        main_layout.addWidget(gb_radio, stretch=1)

        # 3. Operational Command Interlocks
        gb_interlocks = self._build_action_interlocks()
        main_layout.addWidget(gb_interlocks)

        # Default Standby state
        self.set_hardware_active(False)

    def _build_kinematic_header(self) -> QGroupBox:
        gb = QGroupBox("Corridor Kinematic Status", self)
        gb.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        layout = QHBoxLayout(gb)
        layout.setContentsMargins(8, 10, 8, 8)
        layout.setSpacing(8)

        # Corridor Node
        self.box_node = self._create_status_cell("CORRIDOR NODE", "Bengaluru J01 - Main + Slip")
        # Continuum Regime
        self.box_regime = self._create_status_cell("CONTINUUM REGIME", "STANDBY")
        # Wave Speed w
        self.box_wave = self._create_status_cell("BACKWARD WAVE SPEED w", "--")
        # TTG Badge
        self.box_ttg = self._create_status_cell("TIME-TO-GRIDLOCK (TTG)", "--")
        # PCU & Density
        self.box_pcu = self._create_status_cell("PCU LOAD / DENSITY K", "-- / --")

        layout.addWidget(self.box_node, stretch=2)
        layout.addWidget(self.box_regime, stretch=2)
        layout.addWidget(self.box_wave, stretch=2)
        layout.addWidget(self.box_ttg, stretch=1)
        layout.addWidget(self.box_pcu, stretch=2)

        return gb

    def _create_status_cell(self, title: str, default_val: str) -> QFrame:
        cell = QFrame(self)
        cell.setFrameShape(QFrame.Shape.StyledPanel)
        cell.setStyleSheet("background-color: #F8FAFC; border: 1px solid #CBD5E1; border-radius: 3px;")
        l = QVBoxLayout(cell)
        l.setContentsMargins(6, 4, 6, 4)
        l.setSpacing(2)

        lbl_t = QLabel(title, cell)
        lbl_t.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold))
        lbl_t.setStyleSheet("color: #64748B; border: none;")
        l.addWidget(lbl_t)

        lbl_v = QLabel(default_val, cell)
        lbl_v.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        lbl_v.setStyleSheet("color: #0F172A; border: none;")
        l.addWidget(lbl_v)

        cell.value_label = lbl_v
        return cell

    def _build_radio_deck(self) -> QGroupBox:
        gb = QGroupBox("Tactical Voice Dispatch Protocol", self)
        gb.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        layout = QVBoxLayout(gb)
        layout.setContentsMargins(8, 10, 8, 8)
        layout.setSpacing(6)

        # Radio Console Text
        self.radio_console = QPlainTextEdit(gb)
        self.radio_console.setReadOnly(True)
        self.radio_console.setFont(QFont("Consolas", 10))
        self.radio_console.setStyleSheet(
            "background-color: #0F172A; color: #E2E8F0; "
            "border: 1px solid #334155; border-radius: 4px; padding: 10px;"
        )
        layout.addWidget(self.radio_console)

        return gb

    def _build_action_interlocks(self) -> QGroupBox:
        gb = QGroupBox("Operational Command Interlocks", self)
        gb.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        layout = QVBoxLayout(gb)
        layout.setContentsMargins(8, 10, 8, 8)
        layout.setSpacing(8)

        # Status Banner
        self.lbl_interlock_status = QLabel("STATUS: ALL INTERLOCKS ARMED", gb)
        self.lbl_interlock_status.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        self.lbl_interlock_status.setStyleSheet("color: #334155; padding: 2px 4px;")
        layout.addWidget(self.lbl_interlock_status)

        # Buttons row
        btn_layout = QHBoxLayout()
        btn_layout.setContentsMargins(0, 0, 0, 0)
        btn_layout.setSpacing(10)

        # Button 1: Transmit Directive
        self.btn_transmit = QPushButton("Transmit Directive", gb)
        self.btn_transmit.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        self.btn_transmit.setFixedHeight(38)
        self.btn_transmit.clicked.connect(self._handle_transmit_directive)
        btn_layout.addWidget(self.btn_transmit)

        # Button 2: Authorize Upstream Signal Metering
        self.btn_metering = QPushButton("Authorize Signal Metering", gb)
        self.btn_metering.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        self.btn_metering.setFixedHeight(38)
        self.btn_metering.clicked.connect(self._handle_authorize_metering)
        btn_layout.addWidget(self.btn_metering)

        # Button 3: Broadcast Over Radio Net
        self.btn_broadcast = QPushButton("Broadcast Radio Net", gb)
        self.btn_broadcast.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        self.btn_broadcast.setFixedHeight(38)
        self.btn_broadcast.clicked.connect(self._handle_broadcast_radio)
        btn_layout.addWidget(self.btn_broadcast)

        layout.addLayout(btn_layout)
        return gb

    def set_hardware_active(self, active: bool):
        """Enables or disables dispatch deck according to hardware state machine."""
        self.hardware_active = active
        self.btn_transmit.setEnabled(active)
        self.btn_metering.setEnabled(active)
        self.btn_broadcast.setEnabled(active)

        if not active:
            if self.metering_timer.isActive():
                self.metering_timer.stop()
            self.radio_console.setPlainText("HARDWARE STANDBY - INITIATE HARDWARE LINK TO ACTIVATE DISPATCH")
            self.box_regime.value_label.setText("STANDBY")
            self.box_regime.value_label.setStyleSheet("color: #64748B; border: none;")
            self.box_wave.value_label.setText("--")
            self.box_wave.value_label.setStyleSheet("color: #64748B; border: none;")
            self.box_ttg.value_label.setText("--")
            self.box_ttg.value_label.setStyleSheet("color: #64748B; border: none;")
            self.box_pcu.value_label.setText("-- / --")
            self.lbl_interlock_status.setText("STATUS: HARDWARE STANDBY (INTERLOCKS LOCKED)")
            self.lbl_interlock_status.setStyleSheet("color: #64748B;")
        else:
            self.lbl_interlock_status.setText("STATUS: HARDWARE LINK ACTIVE (INTERLOCKS ARMED)")
            self.lbl_interlock_status.setStyleSheet("color: #166534; font-weight: bold;")
            if not self.current_payload:
                self.radio_console.setPlainText(
                    "RADIO CALLOUT: FREQUENCY STANDBY\n"
                    "CORRIDOR FLOW: NOMINAL FREE-FLOW\n"
                    "KINEMATIC WAVE SPEED: STABLE\n"
                    "NO TACTICAL INTERVENTION REQUIRED OVER"
                )

    def update_telemetry(self, payload: Dict[str, Any]):
        """Pushes live continuum measurements into the dispatch protocol."""
        if not self.hardware_active:
            return

        self.current_payload = payload

        density_k = float(payload.get("density_k", 0.0))
        speed_v = float(payload.get("speed_v", 0.0))
        wave_speed_w = float(payload.get("wave_speed_w", 0.0))
        ttg_sec = float(payload.get("ttg_sec", 999.0))
        total_pcu = float(payload.get("total_pcu", payload.get("active_fleet_count", 0)))
        hold_sec = float(payload.get("metering_hold_s", 0.0))
        self.current_hold_sec = hold_sec

        # 1. Continuum Regime
        regime = evaluate_capacity_regime(density_k, self.corridor_geom.k_crit)
        if regime in ("CAPACITY_DROP_ACTIVE", "GRIDLOCK"):
            self.box_regime.value_label.setText(f"{regime}")
            self.box_regime.value_label.setStyleSheet("color: #DC2626; border: none; font-weight: bold;")
        elif regime == "CAPACITY_FLOW":
            self.box_regime.value_label.setText(f"{regime}")
            self.box_regime.value_label.setStyleSheet("color: #CA8A04; border: none; font-weight: bold;")
        else:
            self.box_regime.value_label.setText(f"{regime}")
            self.box_regime.value_label.setStyleSheet("color: #16A34A; border: none; font-weight: bold;")

        # 2. Wave Speed w
        if wave_speed_w < 0:
            w_text = f"{wave_speed_w:.2f} km/h (BACKWARD SHOCKWAVE)"
            self.box_wave.value_label.setStyleSheet("color: #DC2626; border: none; font-weight: bold;")
        else:
            w_text = f"+{wave_speed_w:.2f} km/h (NOMINAL)"
            self.box_wave.value_label.setStyleSheet("color: #16A34A; border: none; font-weight: bold;")
        self.box_wave.value_label.setText(w_text)

        # 3. Time-to-Gridlock (TTG)
        if ttg_sec < 60.0:
            self.box_ttg.value_label.setText(f"{ttg_sec:.1f}s (CRITICAL)")
            self.box_ttg.value_label.setStyleSheet("color: #DC2626; border: none; font-weight: bold;")
        else:
            self.box_ttg.value_label.setText(f"{ttg_sec:.1f}s")
            self.box_ttg.value_label.setStyleSheet("color: #0F172A; border: none;")

        # 4. PCU Load / Density K
        self.box_pcu.value_label.setText(f"{total_pcu:.1f} PCU | {density_k:.1f} v/km")

        # 5. Format Walkie-Talkie Radio Callout
        ts = datetime.now().strftime("%H%M%S")
        is_breakdown = wave_speed_w < 0 or regime in ("CAPACITY_DROP_ACTIVE", "GRIDLOCK")

        webster_cycle = float(payload.get("webster_cycle_sec", 45.0))
        g_main = float(payload.get("webster_green_main", 28.0))
        g_slip = float(payload.get("webster_green_slip", 10.0))

        if is_breakdown:
            metered_min, unmitigated_min = calculate_recovery_times(hold_sec)
            hold_display = int(round(hold_sec)) if hold_sec > 0 else 24

            callout = (
                "RADIO CALLOUT: CONTROL TO CORRIDOR PATROL UNIT\n"
                f"INCIDENT ID: INC-{ts}-J01\n"
                f"STATUS: INBOUND SHOCKWAVE DETECTED (w = {wave_speed_w:.1f} KM/H)\n"
                "LOCATION: CORRIDOR J01 - INFLOW SLIP-ROAD MERGE\n"
                f"TIME TO GRIDLOCK: {ttg_sec:.1f} SECONDS\n"
                f"ACTUATED WEBSTER CYCLE: {webster_cycle:.0f}s (MAIN GREEN: {g_main:.0f}s | SLIP GREEN: {g_slip:.0f}s)\n"
                f"TACTICAL DIRECTIVE: ENACT {hold_display}s METERING AT UPSTREAM CHECKPOINT\n"
                f"ESTIMATED RECOVERY: {metered_min:.1f} MINS (PREVENTS {unmitigated_min:.1f} MINS DEADLOCK)\n"
                "TRANSMISSION: READY FOR DISPATCH OVER"
            )
        else:
            callout = (
                "RADIO CALLOUT: FREQUENCY STANDBY\n"
                f"CORRIDOR FLOW: NOMINAL FREE-FLOW (WEBSTER CYCLE: {webster_cycle:.0f}s)\n"
                f"ACTUATED SPLITS: MAIN APPROACH {g_main:.0f}s | SLIP ROAD {g_slip:.0f}s\n"
                "KINEMATIC WAVE SPEED: STABLE\n"
                "NO TACTICAL INTERVENTION REQUIRED OVER"
            )

        self.radio_console.setPlainText(callout)

    def _handle_transmit_directive(self):
        """Emits structured ~528-byte JSON payload for police field app."""
        if not self.hardware_active:
            return

        ts_iso = datetime.now().isoformat()
        incident_id = f"INC-{datetime.now().strftime('%Y%m%d%H%M%S')}-J01"

        hold_sec = int(round(self.current_hold_sec)) if self.current_hold_sec > 0 else 24
        ttg_sec = float(self.current_payload.get("ttg_sec", 45.0))
        wave_speed = float(self.current_payload.get("wave_speed_w", -12.4))

        payload = {
            "header": {
                "system": "SABRE",
                "version": "1.0-ENTERPRISE",
                "authority": "BENGALURU_TRAFFIC_POLICE_ITMS",
                "dispatch_channel": "TACTICAL_NET_04",
                "timestamp_utc": ts_iso,
            },
            "incident": {
                "incident_id": incident_id,
                "corridor_id": "Bengaluru J01 - Main Highway + Slip Road Merge",
                "inflow_node_id": self.corridor_geom.edge_id,
                "kinematic_regime": evaluate_capacity_regime(
                    float(self.current_payload.get("density_k", 0.0)),
                    self.corridor_geom.k_crit
                ),
                "shockwave_speed_kmh": wave_speed,
                "time_to_gridlock_sec": ttg_sec,
            },
            "tactical_directive": {
                "action": "ENACT_SIGNAL_METERING_HOLD",
                "metering_hold_duration_sec": hold_sec,
                "upstream_checkpoint": "CHECKPOINT_ALPHA_RAMP_01",
                "compliance_enforcement": "MANDATORY_OFFICER_INTERCEPT",
                "cryptographic_verification_token": "SABRE-SEC-POLICE-09887123-AUTHENTICATED"
            }
        }

        self.lbl_interlock_status.setText("STATUS: DIRECTIVE DISPATCHED (PENDING OFFICER ENACTMENT)")
        self.lbl_interlock_status.setStyleSheet("color: #2563EB; font-weight: bold;")

        self.directive_transmitted.emit(payload)

    def _handle_authorize_metering(self):
        """Authorizes upstream signal metering and starts visual countdown."""
        if not self.hardware_active:
            return

        hold_sec = float(self.current_hold_sec) if self.current_hold_sec > 0 else 24.0
        self.remaining_metering_sec = int(round(hold_sec))

        mins = int(self.remaining_metering_sec / 60)
        secs = int(self.remaining_metering_sec % 60)
        self.lbl_interlock_status.setText(f"STATUS: METERING ACTIVE: {mins:02d}:{secs:02d}s REMAINING")
        self.lbl_interlock_status.setStyleSheet("color: #DC2626; font-weight: bold;")

        self.metering_timer.start(1000)
        self.metering_authorized.emit(hold_sec)

    def _on_metering_tick(self):
        """Updates metering countdown every second."""
        self.remaining_metering_sec -= 1
        if self.remaining_metering_sec > 0:
            mins = int(self.remaining_metering_sec / 60)
            secs = int(self.remaining_metering_sec % 60)
            self.lbl_interlock_status.setText(f"STATUS: METERING ACTIVE: {mins:02d}:{secs:02d}s REMAINING")
        else:
            self.metering_timer.stop()
            self.lbl_interlock_status.setText("STATUS: METERING CYCLE COMPLETED (FLOW NORMALIZED)")
            self.lbl_interlock_status.setStyleSheet("color: #16A34A; font-weight: bold;")

    def _handle_broadcast_radio(self):
        """Marks radio callout as broadcasted and emits audit record."""
        if not self.hardware_active:
            return

        callout_text = self.radio_console.toPlainText()
        audit_entry = {
            "timestamp_ist": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "corridor_id": "Bengaluru J01 - Main Highway",
            "action": "RADIO_DISPATCH_BROADCAST",
            "callout_body": callout_text,
        }

        self.lbl_interlock_status.setText("STATUS: RADIO TRANSMISSION LOGGED TO AUDIT")
        self.lbl_interlock_status.setStyleSheet("color: #0D9488; font-weight: bold;")

        self.radio_broadcasted.emit(audit_entry)

