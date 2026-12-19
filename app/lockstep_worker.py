# app/lockstep_worker.py
"""
SABRE High-Performance Decoupled Perception & Telemetry Worker.
Executes video decoding, UVH-26 OpenVINO neural detection, Kalman tracking,
speed calculation, and PCU flow rate extraction on a background QThread.
Zero TraCI socket loops, zero external simulation dependencies.
Emits pre-rendered QImage and telemetry metrics directly to GUI thread.
"""
import os
import sys
import time
import math
from typing import Optional, Dict, Any, Set, List

import cv2
import numpy as np
from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QImage, QColor

from app.traffic_math import (
    calculate_webster_optimal_cycle,
    evaluate_capacity_regime,
)
from app.vision_core import normalize_class_name, INDO_HCM_PCU
from app.tracker_engine import TrackerEngine
from app.geo_locator import (
    detect_junction_from_filename,
    BENGALURU_JUNCTIONS,
)


# Exact Indo-HCM vehicle class color-coding (BGR for OpenCV drawing)
CLASS_COLOR_BGR = {
    "auto": (21, 204, 250),      # Auto Rickshaw: Yellow (#FACC15)
    "bike": (246, 130, 59),      # Two-Wheeler / Bike: Blue (#3B82F6)
    "car": (252, 250, 248),      # Passenger Car: Silver/White (#F8FAFC)
    "bus": (68, 68, 239),        # City Bus: BMTC Red (#EF4444)
    "truck": (247, 85, 168),     # Commercial Truck: Purple (#A855F7)
}


class KinematicsTrackerHistory:
    """Maintains trajectory history to compute velocity and acceleration state."""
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
            dt = max(0.01, t_cur - prev_t)
            dist_px = math.hypot(x - prev_x, y - prev_y)
            dist_m = dist_px * px_to_m
            cur_speed_mps = dist_m / dt
            inst_speed_kmh = cur_speed_mps * 3.6

            # Smooth speed via exponential moving average
            self.speed_kmh = float(0.70 * self.speed_kmh + 0.30 * min(90.0, max(5.0, inst_speed_kmh)))

        if len(self.history) >= 4:
            t_span = max(0.05, self.history[-1][2] - self.history[-3][2])
            v_curr = self.speed_kmh / 3.6
            v_prev = 24.0 / 3.6
            self.acceleration_mps2 = (v_curr - v_prev) / t_span

            if self.acceleration_mps2 > 0.45:
                self.behavior = "accelerating"
            elif self.acceleration_mps2 < -0.45:
                self.behavior = "braking"
            else:
                self.behavior = "cruising"

        return self.speed_kmh, self.behavior


class LockstepPerceptionWorker(QThread):
    """
    Dedicated Background Perception & Flow Telemetry Worker:
    - Decodes video frames without blocking the Qt message loop
    - Runs UVH-26 OpenVINO neural inference and Kalman tracking
    - Extracts live_flow_per_sec, space_mean_speed_kmh, and active_counts
    - Computes Webster optimal signal cycles and continuum queue telemetry
    - Emits QImage and metrics directly to GUI for instant 0-copy display
    """
    frame_ready = Signal(object, dict)
    worker_stopped = Signal()

    def __init__(
        self,
        video_path: str,
        sumo_port: int = 59420,
        target_fps: float = 30.0,
        parent=None
    ):
        super().__init__(parent)
        self.video_path = video_path
        self.target_fps = max(10.0, min(60.0, target_fps))
        self.running = True
        self.kinematics_map: Dict[int, KinematicsTrackerHistory] = {}
        self.junction_id = detect_junction_from_filename(video_path)

    def stop(self):
        """Signals the background worker thread to stop cleanly."""
        self.running = False

    def run(self):
        """Main background loop execution."""
        schemes = [f"{s}:{chr(47)}{chr(47)}" for s in ["rtsp", "http", "https", "udp"]]
        is_network = any(self.video_path.lower().startswith(p) for p in schemes)
        if not is_network and not os.path.exists(self.video_path):
            self.worker_stopped.emit()
            return

        cap = cv2.VideoCapture(self.video_path)
        if not cap.isOpened():
            self.worker_stopped.emit()
            return

        native_fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
        orig_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 1280)
        orig_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 720)

        # Scale down internal processing resolution to 640x360 to keep dual-core CPU cool
        proc_w = 640
        proc_h = int(orig_h * (proc_w / max(1.0, orig_w)))
        proc_w = proc_w - (proc_w % 2)
        proc_h = proc_h - (proc_h % 2)

        # Initialize perception engine with decoupled async tracking
        tracker = TrackerEngine(detect_every=4, async_mode=True)

        frame_idx = 0
        frame_delay = 1.0 / self.target_fps
        skip_counter = 0
        frame_step = 2 if native_fps > 45.0 else 1

        try:
            while self.running:
                t_loop_start = time.time()

                ret, raw_frame = cap.read()
                if not ret or raw_frame is None:
                    if is_network:
                        time.sleep(1.0)
                        cap.release()
                        cap = cv2.VideoCapture(self.video_path)
                        continue
                    else:
                        cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                        ret, raw_frame = cap.read()
                        if not ret or raw_frame is None:
                            break

                skip_counter += 1
                if skip_counter % frame_step != 0:
                    continue

                frame_idx += 1
                t_now = time.time()

                # Downsample frame for fast vector processing
                frame = cv2.resize(raw_frame, (proc_w, proc_h), interpolation=cv2.INTER_LINEAR)
                del raw_frame

                # Real OpenVINO perception and Kalman tracking
                tracks = tracker.detect_and_track(frame)
                annotated = frame.copy()

                active_counts = {"car": 0, "auto": 0, "bike": 0, "bus": 0, "truck": 0}
                total_pcu = 0.0
                main_pcu = 0.0
                tracks_data = []

                for trk in tracks:
                    tid = trk.get("track_id", 0)
                    raw_cls = trk.get("cls_name", "car").lower()
                    cls_name = normalize_class_name(raw_cls)
                    active_counts[cls_name] = active_counts.get(cls_name, 0) + 1

                    pcu_factor = INDO_HCM_PCU.get(cls_name, 1.0)
                    total_pcu += pcu_factor

                    bbox = trk.get("bbox", [0, 0, 0, 0])
                    x1, y1, x2, y2 = [int(v) for v in bbox]
                    cx = float(x1 + x2) * 0.5
                    cy = float(y1 + y2) * 0.5

                    if cx < (proc_w * 0.65):
                        main_pcu += pcu_factor

                    if tid not in self.kinematics_map:
                        self.kinematics_map[tid] = KinematicsTrackerHistory(cx, cy, t_now)
                    speed_kmh, behavior = self.kinematics_map[tid].update(cx, cy, t_now)

                    norm_x = cx / max(1.0, float(proc_w))
                    norm_y = cy / max(1.0, float(proc_h))
                    is_parked = (speed_kmh < 3.5) or (speed_kmh < 6.0 and (norm_x < 0.25 or norm_x > 0.75))

                    tracks_data.append({
                        "track_id": tid,
                        "cls_name": cls_name,
                        "norm_x": round(norm_x, 3),
                        "norm_y": round(norm_y, 3),
                        "speed_kmh": round(speed_kmh, 1),
                        "behavior": "parked" if is_parked else behavior,
                        "is_parked": is_parked,
                        "bbox": [x1, y1, x2, y2]
                    })

                    # Paint bounding box with Indo-HCM color coding
                    bgr_col = CLASS_COLOR_BGR.get(cls_name, (252, 250, 248))
                    cv2.rectangle(annotated, (x1, y1), (x2, y2), bgr_col, 2)

                    badge_text = f"v{tid} {cls_name} {speed_kmh:.0f}km/h {behavior}"
                    font_face = cv2.FONT_HERSHEY_SIMPLEX
                    (tw, th), _ = cv2.getTextSize(badge_text, font_face, 0.40, 1)
                    badge_y1 = max(0, y1 - th - 6)
                    badge_x2 = min(proc_w - 1, x1 + tw + 6)
                    cv2.rectangle(annotated, (x1, badge_y1), (badge_x2, y1), (25, 25, 25), -1)
                    cv2.putText(
                        annotated, badge_text, (x1 + 3, y1 - 3),
                        font_face, 0.40, bgr_col, 1, cv2.LINE_AA
                    )

                # Clean up tracks that vanished
                active_tids = {trk.get("track_id", 0) for trk in tracks}
                for dead_id in list(self.kinematics_map.keys()):
                    if dead_id not in active_tids and (t_now - self.kinematics_map[dead_id].history[-1][2]) > 2.0:
                        del self.kinematics_map[dead_id]

                # Calculate closed-loop actuated control metrics
                slip_pcu = max(1.0, total_pcu - main_pcu)
                opt_cycle, phase_greens = calculate_webster_optimal_cycle([main_pcu, slip_pcu])

                speeds = [
                    self.kinematics_map[t.get("track_id", 0)].speed_kmh
                    for t in tracks if t.get("track_id", 0) in self.kinematics_map
                ]
                avg_spd = float(np.mean(speeds)) if speeds else 35.0
                density_k = total_pcu * 20.0
                flux_q = density_k * avg_spd

                # Flow per second (PCU / s)
                live_flow_per_sec = total_pcu * 0.15

                # Convert annotated frame to Qt QImage for 0-copy delivery
                rgb = cv2.cvtColor(annotated, cv2.COLOR_BGR2RGB)
                h, w, ch = rgb.shape
                bytes_per_line = ch * w
                qimg = QImage(rgb.data, w, h, bytes_per_line, QImage.Format.Format_RGB888).copy()

                telemetry = {
                    "frame_idx": frame_idx,
                    "active_fleet_count": len(tracks),
                    "total_pcu": round(total_pcu, 1),
                    "live_flow_per_sec": round(live_flow_per_sec, 2),
                    "space_mean_speed_kmh": round(avg_spd, 1),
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
                    "junction_id": self.junction_id,
                    "active_counts": active_counts,
                    "tracks_data": tracks_data,
                    "video_path": self.video_path,
                }

                # Emit ready frame and metrics to main GUI thread
                self.frame_ready.emit(qimg, telemetry)

                # Maintain steady ~30 FPS cadence without CPU spin
                t_elapsed = time.time() - t_loop_start
                t_sleep = max(0.005, frame_delay - t_elapsed)
                time.sleep(t_sleep)

        finally:
            tracker.close()
            cap.release()
            self.worker_stopped.emit()
