# app/ui_corridor_panel.py
"""
SABRE City Corridor Jam Predictor and Signal Coordination Panel.
Replaces the legacy SUMO canvas with an ultra-responsive, real-time
arterial surge forecasting and traffic signal coordination console.
Zero external simulation processes, zero TraCI dependencies, zero freeze risk.
"""
import os
from typing import Dict, Any, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont, QColor
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGroupBox,
    QLabel, QComboBox, QPushButton, QTextEdit, QFrame, QSizePolicy, QCompleter
)

from app.city_graph import CityNetworkGraph
from app.corridor_engine import CityCorridorEngine


class CityCorridorPanel(QWidget):
    """
    Real-Time City Corridor Jam Predictor and Signal Coordination Viewport.
    Displays:
    1. Active Camera Location searchable dropdown with comprehensive Bengaluru corridors.
    2. Downstream Route Card (Target landmark, road distance).
    3. Prediction & Timing Card (Surge arrival, green extension, trigger timing).
    4. Field Radio Walkie-Talkie Card (Live text dispatch, Transmit Signal & Send Radio actions).
    """
    junction_changed = Signal(str)
    signal_transmitted = Signal(dict)
    radio_sent = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.graph = CityNetworkGraph()
        self.engine = CityCorridorEngine(city_graph=self.graph)
        self.current_junction_id = "103"
        self.latest_prediction: Dict[str, Any] = {}

        self._init_ui()
        self.set_active_junction(self.current_junction_id)

    def _init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(8, 8, 8, 8)
        main_layout.setSpacing(8)

        # 1. Top Section: Active Camera Location Bar
        top_group = QGroupBox("Active Camera Surveillance Node", self)
        top_group.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        top_layout = QHBoxLayout(top_group)
        top_layout.setContentsMargins(8, 8, 8, 8)
        top_layout.setSpacing(8)

        lbl_select = QLabel("Monitored Corridor:", top_group)
        lbl_select.setFont(QFont("Segoe UI", 9))
        top_layout.addWidget(lbl_select)

        self.combo_junction = QComboBox(top_group)
        self.combo_junction.setFont(QFont("Segoe UI", 9))
        self.combo_junction.setFixedHeight(30)
        self.combo_junction.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.combo_junction.setEditable(True)
        self.combo_junction.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.combo_junction.setMaxVisibleItems(15)

        # High-contrast readable stylesheet with visible drop down arrow and padded popup
        self.combo_junction.setStyleSheet("""
            QComboBox {
                background-color: #FFFFFF;
                color: #0F172A;
                border: 1px solid #94A3B8;
                border-radius: 3px;
                padding: 2px 26px 2px 8px;
                font-weight: 600;
            }
            QComboBox:hover, QComboBox:focus {
                border: 1px solid #2563EB;
            }
            QComboBox::drop-down {
                subcontrol-origin: padding;
                subcontrol-position: top right;
                width: 24px;
                border-left: 1px solid #CBD5E1;
                background-color: #F1F5F9;
                border-top-right-radius: 3px;
                border-bottom-right-radius: 3px;
            }
            QComboBox::down-arrow {
                border-left: 4px solid transparent;
                border-right: 4px solid transparent;
                border-top: 5px solid #1E293B;
                width: 0px;
                height: 0px;
            }
            QComboBox QAbstractItemView {
                background-color: #FFFFFF;
                color: #0F172A;
                border: 1px solid #94A3B8;
                selection-background-color: #2563EB;
                selection-color: #FFFFFF;
                padding: 4px;
            }
        """)

        # Optimize view for large dataset
        view = self.combo_junction.view()
        if hasattr(view, "setUniformItemSizes"):
            view.setUniformItemSizes(True)

        for item in self.graph.get_junction_list():
            self.combo_junction.addItem(item["name"], item["id"])

        # Configure case-insensitive substring autocompleter
        completer = self.combo_junction.completer()
        if completer:
            completer.setFilterMode(Qt.MatchFlag.MatchContains)
            completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
            completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)

        self.combo_junction.currentIndexChanged.connect(self._on_combo_junction_changed)
        self.combo_junction.activated.connect(self._on_combo_junction_activated)
        if self.combo_junction.lineEdit():
            self.combo_junction.lineEdit().returnPressed.connect(self._on_line_edit_return_pressed)

        top_layout.addWidget(self.combo_junction)

        self.lbl_node_badge = QLabel("ACTIVE NODE", top_group)
        self.lbl_node_badge.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        self.lbl_node_badge.setStyleSheet(
            "background-color: #DCFCE7; color: #166534; border: 1px solid #86EFAC; "
            "padding: 3px 8px; border-radius: 3px;"
        )
        top_layout.addWidget(self.lbl_node_badge)

        main_layout.addWidget(top_group)

        # 2. Downstream Route Card
        route_group = QGroupBox("Connected Downstream Route", self)
        route_group.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        route_layout = QVBoxLayout(route_group)
        route_layout.setContentsMargins(8, 8, 8, 8)
        route_layout.setSpacing(6)

        row_target = QHBoxLayout()
        lbl_t_hdr = QLabel("Target Landmark:", route_group)
        lbl_t_hdr.setFont(QFont("Segoe UI", 9))
        lbl_t_hdr.setFixedWidth(130)
        self.lbl_target_name = QLabel("Residency Road - Trinity Circle", route_group)
        self.lbl_target_name.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        self.lbl_target_name.setStyleSheet("color: #1E3A8A;")
        row_target.addWidget(lbl_t_hdr)
        row_target.addWidget(self.lbl_target_name)
        row_target.addStretch()
        route_layout.addLayout(row_target)

        row_dist = QHBoxLayout()
        lbl_d_hdr = QLabel("Corridor Distance:", route_group)
        lbl_d_hdr.setFont(QFont("Segoe UI", 9))
        lbl_d_hdr.setFixedWidth(130)
        self.lbl_distance = QLabel("2878 meters", route_group)
        self.lbl_distance.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        self.lbl_distance.setStyleSheet("color: #0F172A;")
        row_dist.addWidget(lbl_d_hdr)
        row_dist.addWidget(self.lbl_distance)
        row_dist.addStretch()
        route_layout.addLayout(row_dist)

        main_layout.addWidget(route_group)

        # 3. Prediction & Timing Card
        pred_group = QGroupBox("Corridor Jam Forecast && Signal Timing", self)
        pred_group.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        pred_layout = QVBoxLayout(pred_group)
        pred_layout.setContentsMargins(8, 8, 8, 8)
        pred_layout.setSpacing(6)

        # 3-cell metric tiles
        tiles_layout = QHBoxLayout()
        tiles_layout.setSpacing(6)

        self.tile_arrival = self._create_tile("Surge Arrival In", "-- seconds", "#1E3A8A")
        self.tile_extension = self._create_tile("Recommended Green Extension", "-- seconds", "#166534")
        self.tile_trigger = self._create_tile("Action Timing", "-- seconds", "#B45309")

        tiles_layout.addWidget(self.tile_arrival)
        tiles_layout.addWidget(self.tile_extension)
        tiles_layout.addWidget(self.tile_trigger)
        pred_layout.addLayout(tiles_layout)

        # Status readout row
        self.lbl_surge_status = QLabel("CORRIDOR FLOW NOMINAL - AWAITING SURGE EVENT", pred_group)
        self.lbl_surge_status.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        self.lbl_surge_status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_surge_status.setStyleSheet(
            "background-color: #F1F5F9; color: #475569; border: 1px solid #CBD5E1; "
            "padding: 6px; border-radius: 3px;"
        )
        pred_layout.addWidget(self.lbl_surge_status)

        main_layout.addWidget(pred_group)

        # 4. Field Radio Walkie-Talkie Card
        radio_group = QGroupBox("Field Radio Walkie-Talkie Dispatch", self)
        radio_group.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        radio_layout = QVBoxLayout(radio_group)
        radio_layout.setContentsMargins(8, 8, 8, 8)
        radio_layout.setSpacing(6)

        self.text_radio_message = QTextEdit(radio_group)
        self.text_radio_message.setFont(QFont("Segoe UI", 9))
        self.text_radio_message.setReadOnly(True)
        self.text_radio_message.setFixedHeight(64)
        self.text_radio_message.setStyleSheet(
            "background-color: #FFFFFF; color: #0F172A; border: 1px solid #CBD5E1; "
            "border-radius: 3px; padding: 4px;"
        )
        self.text_radio_message.setText("Monitoring corridor. Surge messages will generate here automatically.")
        radio_layout.addWidget(self.text_radio_message)

        # Action Buttons
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(8)

        self.btn_transmit = QPushButton("Transmit Signal", radio_group)
        self.btn_transmit.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        self.btn_transmit.setFixedHeight(34)
        self.btn_transmit.setStyleSheet(
            "background-color: #2563EB; color: #FFFFFF; border: none; "
            "border-radius: 3px; padding: 4px 14px;"
        )
        self.btn_transmit.clicked.connect(self._on_transmit_signal_clicked)
        btn_layout.addWidget(self.btn_transmit)

        self.btn_send_radio = QPushButton("Send Radio", radio_group)
        self.btn_send_radio.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        self.btn_send_radio.setFixedHeight(34)
        self.btn_send_radio.setStyleSheet(
            "background-color: #059669; color: #FFFFFF; border: none; "
            "border-radius: 3px; padding: 4px 14px;"
        )
        self.btn_send_radio.clicked.connect(self._on_send_radio_clicked)
        btn_layout.addWidget(self.btn_send_radio)

        radio_layout.addLayout(btn_layout)

        self.lbl_dispatch_feedback = QLabel("Dispatcher idle - ready to transmit.", radio_group)
        self.lbl_dispatch_feedback.setFont(QFont("Segoe UI", 8))
        self.lbl_dispatch_feedback.setStyleSheet("color: #64748B;")
        radio_layout.addWidget(self.lbl_dispatch_feedback)

        main_layout.addWidget(radio_group)
        main_layout.addStretch()

    def _create_tile(self, title: str, init_val: str, text_color: str) -> QFrame:
        """Helper to create clean sunken metric cards."""
        card = QFrame(self)
        card.setFrameShape(QFrame.Shape.StyledPanel)
        card.setStyleSheet("background-color: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 3px;")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(2)

        lbl_t = QLabel(title, card)
        lbl_t.setFont(QFont("Segoe UI", 8))
        lbl_t.setStyleSheet("color: #64748B;")
        lbl_t.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(lbl_t)

        lbl_v = QLabel(init_val, card)
        lbl_v.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        lbl_v.setStyleSheet(f"color: {text_color};")
        lbl_v.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card.value_label = lbl_v
        layout.addWidget(lbl_v)

        return card

    def _on_combo_junction_changed(self, idx: int):
        j_id = self.combo_junction.currentData()
        if j_id and str(j_id) != str(self.current_junction_id):
            self.set_active_junction(j_id)

    def _on_combo_junction_activated(self, idx: int):
        j_id = self.combo_junction.itemData(idx)
        if j_id and str(j_id) != str(self.current_junction_id):
            self.set_active_junction(j_id)

    def _on_line_edit_return_pressed(self):
        txt = self.combo_junction.currentText().strip().lower()
        for i in range(self.combo_junction.count()):
            if txt in self.combo_junction.itemText(i).lower():
                self.combo_junction.setCurrentIndex(i)
                j_id = self.combo_junction.itemData(i)
                if j_id:
                    self.set_active_junction(j_id)
                break

    def set_active_junction(self, junction_id: str):
        """Sets active monitored junction and refreshes downstream cards."""
        self.current_junction_id = str(junction_id).strip().lower()
        idx = self.combo_junction.findData(self.current_junction_id)
        if idx >= 0 and idx != self.combo_junction.currentIndex():
            self.combo_junction.blockSignals(True)
            self.combo_junction.setCurrentIndex(idx)
            self.combo_junction.blockSignals(False)

        self._refresh_static_route_card()
        curr_details = self.graph.get_junction_details(self.current_junction_id)
        curr_name = curr_details.get("name", "Corridor")
        ds_name, dist_m = self.graph.get_downstream_junction(self.current_junction_id)
        self.text_radio_message.setText(
            f"{ds_name} Post: Monitoring {curr_name} flow. Route distance {int(dist_m)}m. All signals coordinated."
        )
        self.junction_changed.emit(self.current_junction_id)

    def _refresh_static_route_card(self):
        """Updates static downstream landmark name and distance."""
        ds_name, dist_m = self.graph.get_downstream_junction(self.current_junction_id)
        self.lbl_target_name.setText(ds_name)
        self.lbl_distance.setText(f"{int(dist_m)} meters")

    def update_telemetry(self, telemetry: Dict[str, Any]):
        """
        Ingests real-time telemetry from the vision thread and updates forecast tiles.
        Deterministic sub-millisecond execution.
        """
        flow_sec = float(telemetry.get("live_flow_per_sec", telemetry.get("total_pcu", 1.2)))
        speed_kmh = float(telemetry.get("space_mean_speed_kmh", telemetry.get("speed_v", 30.0)))
        counts = telemetry.get("active_counts", {})
        j_id = telemetry.get("junction_id", self.current_junction_id)

        if j_id and str(j_id) != str(self.current_junction_id):
            self.set_active_junction(j_id)

        pred = self.engine.process_telemetry(
            active_junction_id=self.current_junction_id,
            live_flow_per_sec=flow_sec,
            live_speed_kmh=speed_kmh,
            active_counts=counts
        )
        self.latest_prediction = pred

        # Update metric tiles
        self.tile_arrival.value_label.setText(f"{pred['travel_time_sec']} seconds")
        self.tile_extension.value_label.setText(f"+{pred['extension_sec']} seconds")
        self.tile_trigger.value_label.setText(f"Trigger in {pred['trigger_in_sec']}s")

        # Update surge banner
        if pred["is_surge"]:
            self.lbl_surge_status.setText(f"SURGE DETECTED - EXCESS FLOW {int((pred['surge_ratio'] - 1.0)*100)}% ABOVE BASELINE")
            self.lbl_surge_status.setStyleSheet(
                "background-color: #FEF3C7; color: #92400E; border: 1px solid #F59E0B; "
                "font-weight: bold; padding: 6px; border-radius: 3px;"
            )
        else:
            self.lbl_surge_status.setText("CORRIDOR FLOW NOMINAL - WITHIN CAPACITY ENVELOPE")
            self.lbl_surge_status.setStyleSheet(
                "background-color: #F1F5F9; color: #475569; border: 1px solid #CBD5E1; "
                "padding: 6px; border-radius: 3px;"
            )

        # Update radio dispatch text
        self.text_radio_message.setText(pred["radio_message"])

    def _on_transmit_signal_clicked(self):
        """Action handler for Transmit Signal button."""
        if self.latest_prediction:
            fpath = self.engine.transmit_signal_packet(self.latest_prediction)
            self.lbl_dispatch_feedback.setText(f"Signal packet transmitted to {os.path.basename(fpath)}")
            self.lbl_dispatch_feedback.setStyleSheet("color: #166534; font-weight: bold;")
            self.signal_transmitted.emit(self.latest_prediction)

    def _on_send_radio_clicked(self):
        """Action handler for Send Radio button."""
        msg = self.text_radio_message.toPlainText()
        if msg:
            fpath = self.engine.send_radio_dispatch(msg)
            self.lbl_dispatch_feedback.setText(f"Field radio message logged to {os.path.basename(fpath)}")
            self.lbl_dispatch_feedback.setStyleSheet("color: #1E3A8A; font-weight: bold;")
            self.radio_sent.emit(msg)
