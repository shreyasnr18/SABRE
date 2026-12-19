# app/tracker_engine.py
"""
SABRE Asynchronous Dual-Rate Tracking Engine.
Decouples heavy OpenVINO AVX2 neural inference (2-3 Hz on background thread)
from ultra-fast kinematic Kalman state extrapolation (30 Hz on main thread).
Ensures 30 FPS playback on Intel Core i5-6300U CPU with low utilization.
"""
import os
import time
import threading
from typing import Optional, List, Dict, Any, Tuple

import cv2
import numpy as np

from app.vision_core import (
    VisionPerceptionCore,
    MultiVehicleTracker,
    KalmanTrackState,
    letterbox_preprocess,
    unletterbox_box,
    normalize_class_name,
    CANONICAL_INDO_HCM_CLASSES,
    PRIMARY_MODEL_XML,
    UVH26_MODEL_XML,
)


class TrackerEngine:
    """
    SABRE Multi-Vehicle Perception and Kalman Tracking Engine.
    Operates in dual-rate mode:
    - Main thread: 30 Hz sub-millisecond Kalman state extrapolation
    - Worker thread: 2 Hz OpenVINO AVX2 detection on keyframes
    """
    def __init__(
        self,
        model_path=None,
        conf_thresh: float = 0.25,
        iou_thresh: float = 0.45,
        detect_every: int = 1,
        async_mode: bool = True,
        **kwargs
    ):
        self.conf_thresh = conf_thresh
        self.iou_thresh = iou_thresh
        self.detect_every = max(1, int(detect_every))
        self.async_mode = async_mode
        self.frame_count = 0

        target_model = model_path or UVH26_MODEL_XML if (model_path or os.path.exists(UVH26_MODEL_XML)) else PRIMARY_MODEL_XML
        self.core = VisionPerceptionCore(model_path=target_model, conf_thresh=conf_thresh, nms_iou=iou_thresh)

        # Asynchronous decoupled worker state
        self._lock = threading.Lock()
        self._pending_frame: Optional[np.ndarray] = None
        self._latest_detections: Optional[Tuple[List[Dict[str, Any]], float]] = None
        self._is_worker_busy = False
        self._is_running = True
        self._last_tracks: List[Dict[str, Any]] = []

        if self.async_mode:
            self._worker_thread = threading.Thread(target=self._background_detection_loop, daemon=True)
            self._worker_thread.start()

    def _background_detection_loop(self):
        """Dedicated background thread executing OpenVINO AVX2 inference."""
        while self._is_running:
            frame_to_process = None
            with self._lock:
                if self._pending_frame is not None:
                    frame_to_process = self._pending_frame
                    self._pending_frame = None

            if frame_to_process is not None:
                try:
                    dets, lat = self.core.detect_raw(frame_to_process)
                    with self._lock:
                        self._latest_detections = (dets, lat)
                except Exception:
                    pass
                finally:
                    with self._lock:
                        self._is_worker_busy = False
            else:
                time.sleep(0.005)

    def submit_frame(self, frame: np.ndarray):
        """Submits frame to background worker if not currently busy."""
        with self._lock:
            if not self._is_worker_busy:
                self._pending_frame = frame.copy()
                self._is_worker_busy = True

    def detect_and_track(self, frame: np.ndarray) -> List[Dict[str, Any]]:
        """
        Executes on the 30 FPS playback thread:
        - If fresh detections arrived from background worker: updates Kalman tracks.
        - Otherwise: executes sub-millisecond Kalman prediction.
        """
        self.frame_count += 1

        if not self.async_mode:
            # Synchronous fallback for offline scripts
            if self.frame_count % self.detect_every == 0 or self.frame_count <= 2:
                tracks, _ = self.core.process_frame(frame)
                self._last_tracks = tracks
                return tracks
            else:
                tracks = self.core.predict_tracks()
                self._last_tracks = tracks
                return tracks

        # Asynchronous Dual-Rate Execution:
        new_dets = None
        with self._lock:
            if self._latest_detections is not None:
                new_dets, _ = self._latest_detections
                self._latest_detections = None

        if new_dets is not None:
            # Update tracks with fresh measurements
            tracks = self.core.update_tracks(new_dets)
        else:
            # Extrapolate track kinematics at 30 Hz
            tracks = self.core.predict_tracks()

        # Submit current frame to worker for next background detection
        self.submit_frame(frame)

        self._last_tracks = tracks
        return tracks

    def process_frame(self, frame: np.ndarray) -> List[Dict[str, Any]]:
        return self.detect_and_track(frame)

    def close(self):
        """Stops background detection worker."""
        self._is_running = False
