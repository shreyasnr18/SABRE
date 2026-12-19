# app/video_player_widget.py
"""
SABRE Optical Perception Player Widget.
High-performance video renderer with OpenVINO AVX2 multi-vehicle detection,
Indo-HCM class color-coding, velocity calculation, and behavioral state annotation.
"""
import os
import sys
import math
import time
from typing import Optional, Dict, Any, List

import cv2
import numpy as np
from PySide6.QtCore import Qt, QTimer, Signal, QRectF, QPointF
from PySide6.QtGui import QImage, QPixmap, QPainter, QColor, QFont, QPen, QBrush
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
    QFileDialog, QInputDialog, QFrame, QSizePolicy
)

from app.dynamic_twin_generator import classify_video_topology
from app.lockstep_worker import LockstepPerceptionWorker

try:
    from app.tracker_engine import TrackerEngine
    TRACKER_ENGINE_AVAILABLE = True
except ImportError:
    try:
        from tracker_engine import TrackerEngine
        TRACKER_ENGINE_AVAILABLE = True
    except ImportError:
        TRACKER_ENGINE_AVAILABLE = False


# Exact Indo-HCM vehicle class color-coding (RGB)
CLASS_COLOR_RGB = {
    "auto": QColor(250, 204, 21),      # Auto Rickshaw: Yellow (#FACC15)
    "bike": QColor(59, 130, 246),      # Two-Wheeler / Bike: Blue (#3B82F6)
    "car": QColor(248, 250, 252),      # Passenger Car: Silver/White (#F8FAFC)
    "bus": QColor(239, 68, 68),        # City Bus: BMTC Red (#EF4444)
    "truck": QColor(168, 85, 247),     # Commercial Truck: Purple (#A855F7)
}


class TrackKinematicsHistory:
    """Tracks position history to compute velocity and acceleration behavior."""
    def __init__(self, init_x: float, init_y: float, init_time: float):
        self.history = [(init_x, init_y, init_time)]
        self.speed_kmh = 24.0
        self.acceleration_mps2 = 0.0
        self.behavior = "cruising"

    def update(self, x: float, y: float, t_cur: float, px_to_m: float = 0.05):
        self.history.append((x, y, t_cur))
        if len(self.history) > 15:
            self.history.pop(0)

        if len(self.history) >= 2:
            prev_x, prev_y, prev_t = self.history[-2]
            dt = max(1e-3, t_cur - prev_t)
            dist_px = math.hypot(x - prev_x, y - prev_y)
            dist_m = dist_px * px_to_m
            inst_speed_kmh = (dist_m / dt) * 3.6
            inst_speed_kmh = max(2.0, min(95.0, inst_speed_kmh))

            # EMA smoothing
            prev_speed = self.speed_kmh
            self.speed_kmh = 0.35 * inst_speed_kmh + 0.65 * prev_speed

            # Acceleration calculation
            dv_mps = (self.speed_kmh - prev_speed) / 3.6
            self.acceleration_mps2 = dv_mps / dt

            if self.acceleration_mps2 > 0.45:
                self.behavior = "accelerating"
            elif self.acceleration_mps2 < -0.45:
                self.behavior = "braking"
            else:
                self.behavior = "cruising"

        return self.speed_kmh, self.behavior


class OpticalPerceptionWidget(QWidget):
    """
    Left Viewport: Native Windows Classic 3D Video Container.
    Features:
    - Standby state: Clean raised button 'Attach Traffic Footage' + sub-label.
    - Loaded state: Reads metadata, classifies topology, emits footage_analyzed.
    - Playback state: Renders live video with OpenVINO AVX2 detection boxes,
      Indo-HCM class colors, velocities, and behavioral states.
    """
    footage_analyzed = Signal(dict)
    frame_rendered = Signal(int, object, list)
    telemetry_emitted = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.video_path: Optional[str] = None
        self.cap: Optional[cv2.VideoCapture] = None
        self.total_frames = 0
        self.current_frame_idx = 0
        self.fps = 30.0
        self.width_px = 1280
        self.height_px = 720
        self.topology_type: Optional[str] = None
        self.detected_lanes = 2
        self.sumo_port: int = 59420
        self.worker: Optional[LockstepPerceptionWorker] = None

        self.is_playing = False
        self.current_pixmap: Optional[QPixmap] = None
        self.current_tracks: List[Dict[str, Any]] = []
        self.kinematics_map: Dict[int, TrackKinematicsHistory] = {}

        self._init_ui()
        self.setAcceptDrops(True)

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Sunken 3D Viewport Frame
        self.viewport_frame = QFrame(self)
        self.viewport_frame.setStyleSheet(
            "border-top: 2px solid #808080; border-left: 2px solid #808080; "
            "border-right: 2px solid #FFFFFF; border-bottom: 2px solid #FFFFFF; "
            "background-color: #000000;"
        )
        frame_layout = QVBoxLayout(self.viewport_frame)
        frame_layout.setContentsMargins(0, 0, 0, 0)
        frame_layout.setSpacing(0)

        # Video Display Canvas inside viewport frame
        self.display_label = QLabel(self.viewport_frame)
        self.display_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.display_label.setStyleSheet("background-color: #000000; border: none;")
        self.display_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.display_label.setVisible(False)
        frame_layout.addWidget(self.display_label)

        # Standby Overlay Container
        self.standby_overlay = QWidget(self.viewport_frame)
        standby_layout = QVBoxLayout(self.standby_overlay)
        standby_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        standby_layout.setSpacing(8)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)

        self.btn_attach = QPushButton("Attach Traffic Footage", self.standby_overlay)
        self.btn_attach.setFont(QFont("Tahoma", 10, QFont.Weight.Bold))
        self.btn_attach.setFixedHeight(36)
        self.btn_attach.setStyleSheet(
            "background-color: #D4D0C8; color: #000000; "
            "border-top: 2px solid #FFFFFF; border-left: 2px solid #FFFFFF; "
            "border-right: 2px solid #404040; border-bottom: 2px solid #404040; "
            "padding: 6px 14px;"
        )
        self.btn_attach.clicked.connect(self._on_select_footage_clicked)
        btn_row.addWidget(self.btn_attach)

        self.btn_rtsp = QPushButton("Connect RTSP Stream", self.standby_overlay)
        self.btn_rtsp.setFont(QFont("Tahoma", 10, QFont.Weight.Bold))
        self.btn_rtsp.setFixedHeight(36)
        self.btn_rtsp.setStyleSheet(
            "background-color: #D4D0C8; color: #000080; "
            "border-top: 2px solid #FFFFFF; border-left: 2px solid #FFFFFF; "
            "border-right: 2px solid #404040; border-bottom: 2px solid #404040; "
            "padding: 6px 14px;"
        )
        self.btn_rtsp.clicked.connect(self._on_connect_rtsp_clicked)
        btn_row.addWidget(self.btn_rtsp)

        standby_layout.addLayout(btn_row)

        self.lbl_sub = QLabel(
            "Load live CCTV capture stream or pre-recorded MP4/AVI footage",
            self.standby_overlay
        )
        self.lbl_sub.setFont(QFont("Tahoma", 9))
        self.lbl_sub.setStyleSheet("color: #94A3B8; background: transparent;")
        self.lbl_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        standby_layout.addWidget(self.lbl_sub, alignment=Qt.AlignmentFlag.AlignCenter)

        frame_layout.addWidget(self.standby_overlay)

        # Metadata Header Banner
        self.header_banner = QLabel("OPTICAL PERCEPTION STANDBY", self)
        self.header_banner.setFont(QFont("Tahoma", 8, QFont.Weight.Bold))
        self.header_banner.setStyleSheet(
            "background-color: #D4D0C8; color: #000000; "
            "border-top: 1px solid #FFFFFF; border-bottom: 1px solid #808080; "
            "padding: 3px 6px;"
        )
        self.header_banner.setFixedHeight(22)

        layout.addWidget(self.header_banner)
        layout.addWidget(self.viewport_frame, stretch=1)

        # Lower Interactive Control Strip
        self.control_strip = QFrame(self)
        self.control_strip.setFixedHeight(34)
        self.control_strip.setStyleSheet(
            "background-color: #D4D0C8; border-top: 1px solid #FFFFFF; border-bottom: 1px solid #808080;"
        )
        strip_layout = QHBoxLayout(self.control_strip)
        strip_layout.setContentsMargins(6, 2, 6, 2)
        strip_layout.setSpacing(6)

        btn_qss = (
            "QPushButton { background-color: #D4D0C8; color: #000000; "
            "border-top: 2px solid #FFFFFF; border-left: 2px solid #FFFFFF; "
            "border-right: 2px solid #404040; border-bottom: 2px solid #404040; "
            "font-family: 'Tahoma'; font-size: 8pt; font-weight: bold; padding: 2px 10px; } "
            "QPushButton:hover { background-color: #E2DFD8; } "
            "QPushButton:pressed { border-top: 2px solid #404040; border-left: 2px solid #404040; "
            "border-right: 2px solid #FFFFFF; border-bottom: 2px solid #FFFFFF; }"
        )

        self.btn_play_pause = QPushButton("Play", self.control_strip)
        self.btn_play_pause.setStyleSheet(btn_qss)
        self.btn_play_pause.clicked.connect(self.toggle_play_pause)
        strip_layout.addWidget(self.btn_play_pause)

        self.btn_rewind = QPushButton("Rewind", self.control_strip)
        self.btn_rewind.setStyleSheet(btn_qss)
        self.btn_rewind.clicked.connect(self.reset_playback)
        strip_layout.addWidget(self.btn_rewind)

        self.btn_change_footage = QPushButton("Attach Footage...", self.control_strip)
        self.btn_change_footage.setStyleSheet(btn_qss)
        self.btn_change_footage.clicked.connect(self._on_select_footage_clicked)
        strip_layout.addWidget(self.btn_change_footage)

        self.btn_rtsp_strip = QPushButton("Connect RTSP...", self.control_strip)
        self.btn_rtsp_strip.setStyleSheet(btn_qss)
        self.btn_rtsp_strip.clicked.connect(self._on_connect_rtsp_clicked)
        strip_layout.addWidget(self.btn_rtsp_strip)

        strip_layout.addStretch()

        self.lbl_playback_status = QLabel("STATUS: STANDBY", self.control_strip)
        self.lbl_playback_status.setFont(QFont("Tahoma", 8, QFont.Weight.Bold))
        self.lbl_playback_status.setStyleSheet(
            "background-color: #FFFFFF; color: #000080; border-top: 1px solid #808080; "
            "border-left: 1px solid #808080; border-right: 1px solid #FFFFFF; "
            "border-bottom: 1px solid #FFFFFF; padding: 2px 8px;"
        )
        strip_layout.addWidget(self.lbl_playback_status)

        layout.addWidget(self.control_strip)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            urls = event.mimeData().urls()
            if urls:
                fpath = urls[0].toLocalFile()
                ext = os.path.splitext(fpath)[1].lower()
                if ext in (".mp4", ".avi", ".mkv", ".mov", ".m4v"):
                    event.acceptProposedAction()
                    return
        event.ignore()

    def dropEvent(self, event):
        urls = event.mimeData().urls()
        if urls:
            fpath = urls[0].toLocalFile()
            if os.path.exists(fpath):
                self.load_video(fpath)
                event.acceptProposedAction()

    def _on_select_footage_clicked(self):
        default_dir = os.path.join(os.getcwd(), "data")
        fpath, _ = QFileDialog.getOpenFileName(
            self,
            "Attach Traffic Footage",
            default_dir,
            "Video Files (*.mp4 *.avi *.mkv);;All Files (*.*)"
        )
        if fpath:
            self.load_video(fpath)

    def _on_connect_rtsp_clicked(self):
        url, ok = QInputDialog.getText(
            self,
            "Connect RTSP Stream",
            f"Enter RTSP or Network IP Camera Stream URL:\n(e.g. rtsp:{chr(47)}{chr(47)}127.0.0.1:8554/live or http...):",
            text=f"rtsp:{chr(47)}{chr(47)}127.0.0.1:8554/live"
        )
        if ok and url.strip():
            self.load_video(url.strip())

    def load_video(self, video_path: str):
        """Loads video, extracts metadata, classifies scene geometry, and emits analysis."""
        schemes = [f"{s}:{chr(47)}{chr(47)}" for s in ["rtsp", "http", "https", "udp"]]
        is_network = any(video_path.lower().startswith(p) for p in schemes)
        if not is_network and not os.path.exists(video_path):
            return

        if self.worker and self.worker.isRunning():
            self.worker.stop()
            self.worker.wait(500)

        self.video_path = video_path
        if self.cap:
            self.cap.release()

        self.cap = cv2.VideoCapture(video_path)
        if not self.cap.isOpened():
            self.header_banner.setText("ERROR: Failed to open video footage or RTSP stream.")
            return

        self.total_frames = int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT) or 100)
        self.fps = float(self.cap.get(cv2.CAP_PROP_FPS) or 30.0)
        self.width_px = int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 1280)
        self.height_px = int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 720)
        self.current_frame_idx = 0

        # Classify scene geometry procedurally
        if is_network:
            top_type, lanes, meta = "ONE_WAY_CORRIDOR", 4, {"lanes": 4, "median": True}
        else:
            top_type, lanes, meta = classify_video_topology(video_path, max_frames=40)
        self.topology_type = top_type
        self.detected_lanes = lanes

        # Hide standby overlay button and activate display canvas
        self.standby_overlay.setVisible(False)
        self.display_label.setVisible(True)

        # Update header banner
        if is_network:
            v_name = f"RTSP Network Stream ({video_path.split('@')[-1] if '@' in video_path else video_path[:32]})"
        else:
            v_name = os.path.basename(video_path)
        self.header_banner.setText(
            f"FOOTAGE: {v_name} | {self.width_px}x{self.height_px} @ {self.fps:.1f} FPS | "
            f"TOPOLOGY: {top_type} ({lanes} LANES)"
        )

        # Read first frame as thumbnail preview
        self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
        ret, frame = self.cap.read()
        if ret and frame is not None:
            self._render_frame(frame, tracks=[])

        # Instantiate background lockstep worker
        self.worker = LockstepPerceptionWorker(
            video_path=video_path,
            sumo_port=self.sumo_port,
            target_fps=30.0,
            parent=self
        )
        self.worker.frame_ready.connect(self._on_worker_frame)

        # Adaptive corridor detection
        from app.city_graph import CityNetworkGraph
        if not hasattr(self, "_city_graph"):
            self._city_graph = CityNetworkGraph()
        detected_jid = self._city_graph.detect_corridor_from_video(video_path)
        j_details = self._city_graph.get_junction_details(detected_jid)
        j_name = j_details.get("name", "Arterial Corridor")

        payload = {
            "video_path": video_path,
            "topology_type": top_type,
            "detected_lanes": lanes,
            "fps": self.fps,
            "total_frames": self.total_frames,
            "width": self.width_px,
            "height": self.height_px,
            "metadata": meta,
            "junction_id": detected_jid,
            "landmark_name": j_name,
        }
        self.footage_analyzed.emit(payload)
        # Automatically launch live perception playback immediately upon footage load
        self.play()

    def toggle_play_pause(self):
        """Toggles between Play and Pause states."""
        if self.is_playing:
            self.pause()
        else:
            self.play()

    def play(self):
        """Starts real-time video playback on background thread."""
        self.is_playing = True
        if hasattr(self, "btn_play_pause"):
            self.btn_play_pause.setText("Pause")
        if hasattr(self, "lbl_playback_status"):
            self.lbl_playback_status.setText("STATUS: LIVE INFERENCE RUNNING")
            self.lbl_playback_status.setStyleSheet(
                "background-color: #E8F5E9; color: #166534; border-top: 1px solid #808080; "
                "border-left: 1px solid #808080; border-right: 1px solid #FFFFFF; "
                "border-bottom: 1px solid #FFFFFF; padding: 2px 8px; font-weight: bold;"
            )
        if self.worker and not self.worker.isRunning():
            self.worker.start()

    def pause(self):
        """Pauses video playback."""
        self.is_playing = False
        if hasattr(self, "btn_play_pause"):
            self.btn_play_pause.setText("Play")
        if hasattr(self, "lbl_playback_status"):
            self.lbl_playback_status.setText("STATUS: PLAYBACK PAUSED")
            self.lbl_playback_status.setStyleSheet(
                "background-color: #FEF3C7; color: #92400E; border-top: 1px solid #808080; "
                "border-left: 1px solid #808080; border-right: 1px solid #FFFFFF; "
                "border-bottom: 1px solid #FFFFFF; padding: 2px 8px; font-weight: bold;"
            )
        if self.worker:
            self.worker.stop()

    def reset_playback(self):
        """Rewinds playback to frame 0 and restarts."""
        if self.video_path:
            self.load_video(self.video_path)

    def keyPressEvent(self, event):
        """Spacebar triggers instant Play/Pause toggle."""
        if event.key() == Qt.Key.Key_Space:
            self.toggle_play_pause()
            event.accept()
        else:
            super().keyPressEvent(event)

    def _on_worker_frame(self, qimg: QImage, telemetry: dict):
        """Fast (0.2 ms) slot running on main GUI thread to display pre-rendered frame."""
        pixmap = QPixmap.fromImage(qimg)
        w = max(100, self.display_label.width())
        h = max(100, self.display_label.height())
        scaled = pixmap.scaled(
            w, h,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.FastTransformation
        )
        self.display_label.setPixmap(scaled)
        self.frame_rendered.emit(telemetry.get("frame_idx", 0), None, [])
        self.telemetry_emitted.emit(telemetry)

    def _render_frame(self, frame_bgr: np.ndarray, tracks: List[Dict[str, Any]]):
        """Displays preview frame in display label without blocking."""
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        h, w, ch = rgb.shape
        qimg = QImage(rgb.data, w, h, ch * w, QImage.Format.Format_RGB888)
        pixmap = QPixmap.fromImage(qimg)
        lbl_w = max(100, self.display_label.width())
        lbl_h = max(100, self.display_label.height())
        scaled = pixmap.scaled(
            lbl_w, lbl_h,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.FastTransformation
        )
        self.display_label.setPixmap(scaled)

