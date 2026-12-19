# app/vision_core.py
"""
SABRE Computer Vision and Anti-Blink Kalman Perception Core.
Optimized OpenVINO AVX2 vector execution with letterbox preprocessing,
class-agnostic NMS, canonical Indo-HCM normalization, 20-frame occlusion persistence,
and 5-frame sliding-window velocity smoothing.
"""
import os
import sys
import math
import collections
from typing import List, Dict, Tuple, Any, Optional

import cv2
import numpy as np
from scipy.optimize import linear_sum_assignment

try:
    import openvino as ov
    OPENVINO_AVAILABLE = True
except ImportError:
    OPENVINO_AVAILABLE = False


from app.path_resolver import resolve_path, get_base_dir

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = get_base_dir()

UVH26_MODEL_XML = resolve_path(os.path.join("weights", "uvh26_openvino", "UVH-26-MV-YOLOv11-S.xml"))
PRIMARY_MODEL_XML = UVH26_MODEL_XML if os.path.exists(UVH26_MODEL_XML) else resolve_path(os.path.join("weights", "itd_traffic_openvino_model", "itd_traffic.xml"))
AUX_MODEL_XML = resolve_path(os.path.join("yolov5", "runs", "train", "exp", "weights", "best_openvino_model", "best.xml"))
COCO_MODEL_XML = resolve_path(os.path.join("yolov5", "yolov5s_openvino_model", "yolov5s.xml"))

# 14 Bengaluru Safe City Classes from official IISc UVH-26 Dataset
UVH26_RAW_CLASSES = {
    0: "Hatchback",
    1: "Sedan",
    2: "SUV",
    3: "MUV",
    4: "Bus",
    5: "Truck",
    6: "Three-wheeler",
    7: "Two-wheeler",
    8: "LCV",
    9: "Mini-bus",
    10: "tempo-traveller",
    11: "bicycle",
    12: "Van",
    13: "Others"
}

ITD_RAW_CLASSES = {
    0: "auto",
    1: "bus",
    2: "car",
    3: "lcv",
    4: "motorcycle",
    5: "multiaxle",
    6: "tractor",
    7: "truck"
}

CANONICAL_INDO_HCM_CLASSES = ["car", "auto", "bike", "bus", "truck"]

# Official Passenger Car Unit (PCU) Equivalents per Indo-HCM Standard
INDO_HCM_PCU = {
    "car": 1.0,
    "auto": 0.5,
    "bike": 0.2,
    "bus": 3.0,
    "truck": 3.0
}


def normalize_class_name(raw_name: str) -> str:
    """
    Normalizes any raw detected label cleanly to the canonical 5 Indo-HCM classes:
    - Passenger Cars (Hatchback, Sedan, SUV, MUV, Van, Others) -> 'car' (1.0 PCU)
    - Three-Wheelers (Auto-rickshaw, Three-wheeler) -> 'auto' (0.5 PCU)
    - Two-Wheelers (Motorcycle, Scooter, Bicycle, Two-wheeler) -> 'bike' (0.2 PCU)
    - Heavy Passenger (Bus, Mini-bus, Tempo-traveller) -> 'bus' (3.0 PCU)
    - Freight / Logistics (Truck, LCV, Heavy Vehicle) -> 'truck' (3.0 PCU)
    """
    s = str(raw_name).lower().strip().replace("-", "_").replace(" ", "_")

    if s in ["car", "automobile", "taxi", "sedan", "suv", "muv", "hatchback", "van", "others"]:
        return "car"
    if s in ["auto", "autorickshaw", "auto_rickshaw", "three_wheeler", "rickshaw", "tuktuk"]:
        return "auto"
    if s in ["bike", "motorcycle", "motor_bike", "two_wheeler", "scooter", "bicycle"]:
        return "bike"
    if s in ["bus", "minibus", "mini_bus", "tempo_traveller"]:
        return "bus"
    if s in ["truck", "lorry", "heavy_vehicle", "lcv", "multiaxle", "tractor", "pickup", "trailer"]:
        return "truck"

    return "car"


def letterbox_preprocess(
    frame: np.ndarray,
    target_size: Tuple[int, int] = (640, 640),
    fill_color: Tuple[int, int, int] = (114, 114, 114)
) -> Tuple[np.ndarray, float, Tuple[int, int]]:
    """
    Resizes image maintaining strict aspect ratio with symmetric letterbox padding.
    Returns (padded_image, scale, (pad_left, pad_top)).
    """
    orig_h, orig_w = frame.shape[:2]
    target_w, target_h = target_size

    scale = min(float(target_w) / float(orig_w), float(target_h) / float(orig_h))
    new_w = int(round(orig_w * scale))
    new_h = int(round(orig_h * scale))

    resized = cv2.resize(frame, (new_w, new_h), interpolation=cv2.INTER_LINEAR)

    pad_w = target_w - new_w
    pad_h = target_h - new_h
    pad_top = int(pad_h / 2)
    pad_bottom = pad_h - pad_top
    pad_left = int(pad_w / 2)
    pad_right = pad_w - pad_left

    padded = cv2.copyMakeBorder(
        resized, pad_top, pad_bottom, pad_left, pad_right,
        cv2.BORDER_CONSTANT, value=fill_color
    )
    return padded, scale, (pad_left, pad_top)


def unletterbox_box(
    box_xywh: List[float],
    scale: float,
    pad_left: int,
    pad_top: int,
    orig_shape: Tuple[int, int]
) -> List[int]:
    """Maps letterboxed bounding box (cx, cy, w, h) back to original frame coordinates."""
    cx, cy, bw, bh = box_xywh
    x1 = (cx - bw / 2.0 - pad_left) / scale
    y1 = (cy - bh / 2.0 - pad_top) / scale
    x2 = (cx + bw / 2.0 - pad_left) / scale
    y2 = (cy + bh / 2.0 - pad_top) / scale

    orig_h, orig_w = orig_shape
    x1 = max(0, min(orig_w - 1, int(round(x1))))
    y1 = max(0, min(orig_h - 1, int(round(y1))))
    x2 = max(0, min(orig_w - 1, int(round(x2))))
    y2 = max(0, min(orig_h - 1, int(round(y2))))
    return [x1, y1, x2, y2]


def compute_iou(box_a: List[int], box_b: List[int]) -> float:
    """Computes Intersection-over-Union between two boxes [x1, y1, x2, y2]."""
    x1 = max(box_a[0], box_b[0])
    y1 = max(box_a[1], box_b[1])
    x2 = min(box_a[2], box_b[2])
    y2 = min(box_a[3], box_b[3])

    inter_w = max(0, x2 - x1)
    inter_h = max(0, y2 - y1)
    inter_area = inter_w * inter_h

    area_a = max(0, box_a[2] - box_a[0]) * max(0, box_a[3] - box_a[0])
    area_b = max(0, box_b[2] - box_b[0]) * max(0, box_b[3] - box_b[1])
    union_area = float(area_a + area_b - inter_area)

    if union_area <= 0.0:
        return 0.0
    return inter_area / union_area


class KalmanTrackState:
    """
    Anti-Blink Kalman Track State with 20-frame occlusion tolerance
    and 5-frame sliding-window velocity smoothing.
    """
    _id_counter = 1

    def __init__(self, bbox: List[int], cls_name: str, conf: float):
        self.track_id = KalmanTrackState._id_counter
        KalmanTrackState._id_counter += 1

        self.cls_name = cls_name
        self.conf = conf
        self.time_since_update = 0
        self.hits = 1
        self.confirmed = True

        # State vector: [cx, cy, s, r, vx, vy, vs]
        x1, y1, x2, y2 = bbox
        cx = (x1 + x2) / 2.0
        cy = (y1 + y2) / 2.0
        w = max(1.0, float(x2 - x1))
        h = max(1.0, float(y2 - y1))
        s = w * h
        r = w / h

        self.state = np.array([cx, cy, s, r, 0.0, 0.0, 0.0], dtype=np.float32)

        # Covariance matrices
        self.cov = np.eye(7, dtype=np.float32) * 10.0
        self.cov[4:, 4:] *= 100.0

        # State transition matrix F (dt = 1.0)
        self.F = np.eye(7, dtype=np.float32)
        self.F[0, 4] = 1.0
        self.F[1, 5] = 1.0
        self.F[2, 6] = 1.0

        # Measurement matrix H
        self.H = np.zeros((4, 7), dtype=np.float32)
        self.H[0, 0] = 1.0
        self.H[1, 1] = 1.0
        self.H[2, 2] = 1.0
        self.H[3, 3] = 1.0

        # Process noise Q and Measurement noise R
        self.Q = np.eye(7, dtype=np.float32) * 1.0
        self.Q[4:, 4:] *= 0.5
        self.R = np.eye(4, dtype=np.float32) * 2.0

        # 5-frame sliding window for velocity smoothing
        self.velocity_window = collections.deque(maxlen=5)
        self.velocity_window.append(25.0)

        # Coordinate history
        self.last_cx = cx
        self.last_cy = cy

    def predict(self):
        """Advances state vector via Kalman transition matrix."""
        self.state = self.F @ self.state
        self.cov = self.F @ self.cov @ self.F.T + self.Q
        self.time_since_update += 1

    def update(self, bbox: List[int], conf: float, cls_name: str, px_to_m: float = 0.045, dt: float = 0.04):
        """Incorporates measurement update into Kalman state."""
        self.time_since_update = 0
        self.hits += 1
        self.conf = conf
        self.cls_name = cls_name

        x1, y1, x2, y2 = bbox
        cx = (x1 + x2) / 2.0
        cy = (y1 + y2) / 2.0
        w = max(1.0, float(x2 - x1))
        h = max(1.0, float(y2 - y1))
        s = w * h
        r = w / h
        z = np.array([cx, cy, s, r], dtype=np.float32)

        y = z - (self.H @ self.state)
        S = self.H @ self.cov @ self.H.T + self.R
        K = self.cov @ self.H.T @ np.linalg.inv(S)

        self.state = self.state + (K @ y)
        self.cov = (np.eye(7, dtype=np.float32) - (K @ self.H)) @ self.cov

        # Instantaneous velocity update
        dist_px = math.hypot(cx - self.last_cx, cy - self.last_cy)
        dist_m = dist_px * px_to_m
        inst_speed_kmh = max(2.0, min(105.0, (dist_m / max(1e-3, dt)) * 3.6))
        self.velocity_window.append(inst_speed_kmh)

        self.last_cx = cx
        self.last_cy = cy

    def get_smoothed_speed(self) -> float:
        """Returns 5-frame sliding window average velocity in km/h."""
        if not self.velocity_window:
            return 25.0
        return float(np.mean(self.velocity_window))

    def get_bbox(self) -> List[int]:
        """Recovers integer [x1, y1, x2, y2] from state [cx, cy, s, r]."""
        cx, cy, s, r = self.state[:4]
        s = max(1.0, float(s))
        r = max(0.1, min(10.0, float(r)))
        w = math.sqrt(s * r)
        h = s / max(1.0, w)

        x1 = int(round(cx - w / 2.0))
        y1 = int(round(cy - h / 2.0))
        x2 = int(round(cx + w / 2.0))
        y2 = int(round(cy + h / 2.0))
        return [max(0, x1), max(0, y1), max(0, x2), max(0, y2)]


class MultiVehicleTracker:
    """
    Pure-Python Kalman-IoU Tracker with 20-frame state persistence.
    Associates detections across consecutive frames using Hungarian IoU matching.
    """
    def __init__(self, max_age: int = 20, min_hits: int = 1, iou_thresh: float = 0.25):
        self.max_age = max_age
        self.min_hits = min_hits
        self.iou_thresh = iou_thresh
        self.tracks: Dict[int, KalmanTrackState] = {}

    def update(self, detections: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        # 1. Predict next state for all active tracks
        for trk in self.tracks.values():
            trk.predict()

        det_boxes = [d["bbox"] for d in detections]
        track_ids = list(self.tracks.keys())
        track_boxes = [self.tracks[tid].get_bbox() for tid in track_ids]

        matched_indices = []
        unmatched_dets = list(range(len(detections)))
        unmatched_tracks = list(range(len(track_ids)))

        # 2. Hungarian IoU matching
        if det_boxes and track_boxes:
            cost_matrix = np.zeros((len(det_boxes), len(track_boxes)), dtype=np.float32)
            for d_idx, d_box in enumerate(det_boxes):
                for t_idx, t_box in enumerate(track_boxes):
                    cost_matrix[d_idx, t_idx] = 1.0 - compute_iou(d_box, t_box)

            row_ind, col_ind = linear_sum_assignment(cost_matrix)
            for r, c in zip(row_ind, col_ind):
                if cost_matrix[r, c] < (1.0 - self.iou_thresh):
                    matched_indices.append((r, c))
                    if r in unmatched_dets:
                        unmatched_dets.remove(r)
                    if c in unmatched_tracks:
                        unmatched_tracks.remove(c)

        # 3. Update matched tracks
        for d_idx, t_idx in matched_indices:
            tid = track_ids[t_idx]
            det = detections[d_idx]
            self.tracks[tid].update(det["bbox"], det["conf"], det["cls_name"])

        # 4. Initialize new tracks for unmatched detections
        for d_idx in unmatched_dets:
            det = detections[d_idx]
            new_trk = KalmanTrackState(det["bbox"], det["cls_name"], det["conf"])
            self.tracks[new_trk.track_id] = new_trk

        # 5. Prune tracks that exceeded max_age (20 frames)
        stale_ids = [tid for tid, trk in self.tracks.items() if trk.time_since_update > self.max_age]
        for s_id in stale_ids:
            del self.tracks[s_id]

        # 6. Gather active confirmed tracks
        results = []
        for trk in self.tracks.values():
            if trk.time_since_update <= self.max_age:
                smoothed_speed = trk.get_smoothed_speed()
                results.append({
                    "track_id": trk.track_id,
                    "bbox": trk.get_bbox(),
                    "cls_name": trk.cls_name,
                    "conf": trk.conf,
                    "pcu": INDO_HCM_PCU.get(trk.cls_name, 1.0),
                    "speed_kmh": round(smoothed_speed, 1),
                    "is_interpolated": (trk.time_since_update > 0),
                    "time_since_update": trk.time_since_update
                })

        return results

    def predict_only(self) -> List[Dict[str, Any]]:
        """
        Advances all Kalman filters by one time step without measurement update.
        Enables 30 Hz sub-millisecond kinematic extrapolation on intermediate frames.
        """
        for trk in self.tracks.values():
            trk.predict()

        # Prune stale tracks exceeding max_age
        stale_ids = [tid for tid, trk in self.tracks.items() if trk.time_since_update > self.max_age]
        for s_id in stale_ids:
            del self.tracks[s_id]

        results = []
        for trk in self.tracks.values():
            if trk.time_since_update <= self.max_age:
                smoothed_speed = trk.get_smoothed_speed()
                results.append({
                    "track_id": trk.track_id,
                    "bbox": trk.get_bbox(),
                    "cls_name": trk.cls_name,
                    "conf": trk.conf,
                    "pcu": INDO_HCM_PCU.get(trk.cls_name, 1.0),
                    "speed_kmh": round(smoothed_speed, 1),
                    "is_interpolated": True,
                    "time_since_update": trk.time_since_update
                })
        return results


class VisionPerceptionCore:
    """
    High-Performance OpenVINO AVX2 Vision Perception Core.
    Executes letterbox preprocessing (640x640), OpenVINO inference,
    class-agnostic NMS, canonical Indo-HCM normalization, and anti-blink Kalman tracking.
    """
    def __init__(
        self,
        model_path: str = PRIMARY_MODEL_XML,
        conf_thresh: float = 0.25,
        nms_iou: float = 0.45,
        target_size: Tuple[int, int] = (640, 640)
    ):
        self.conf_thresh = float(conf_thresh)
        self.nms_iou = float(nms_iou)
        self.target_size = target_size
        self.tracker = MultiVehicleTracker(max_age=20, iou_thresh=0.25)
        self.compiled_model = None
        self.output_layer = None
        self.inference_latencies: List[float] = []

        if OPENVINO_AVAILABLE and os.path.exists(model_path):
            try:
                core = ov.Core()
                model = core.read_model(model_path)
                self.compiled_model = core.compile_model(model, "CPU", {
                    "PERFORMANCE_HINT": "LATENCY",
                    "INFERENCE_NUM_THREADS": 4
                })
                self.output_layer = self.compiled_model.outputs[0]
            except Exception as exc:
                self.compiled_model = None

    def detect_raw(self, frame_bgr: np.ndarray) -> Tuple[List[Dict[str, Any]], float]:
        """
        Executes OpenVINO AVX2 neural inference and NMS box filtering on frame.
        Decoupled from tracking to enable asynchronous background worker execution.
        """
        orig_h, orig_w = frame_bgr.shape[:2]
        if self.compiled_model is None:
            return [], 0.0

        # 1. Letterbox Preprocessing (640x640)
        padded, scale, (pad_left, pad_top) = letterbox_preprocess(
            frame_bgr, target_size=self.target_size
        )

        # 2. Convert to RGB, Normalize to [0.0, 1.0], and format to NCHW layout
        rgb_img = cv2.cvtColor(padded, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
        nchw_blob = np.expand_dims(np.transpose(rgb_img, (2, 0, 1)), axis=0)

        # 3. OpenVINO AVX2 Inference
        t_infer_0 = cv2.getTickCount()
        raw_out = self.compiled_model([nchw_blob])[self.output_layer]
        t_infer_1 = cv2.getTickCount()
        latency_ms = (t_infer_1 - t_infer_0) / cv2.getTickFrequency() * 1000.0
        self.inference_latencies.append(latency_ms)

        # 4. Decode YOLO Head Output: [1, 4 + C, 8400] -> (8400, 4 + C)
        preds = np.transpose(raw_out[0], (1, 0))
        boxes = preds[:, :4]
        scores = preds[:, 4:]
        num_classes = scores.shape[1]
        max_scores = np.max(scores, axis=-1)
        cls_ids = np.argmax(scores, axis=-1)

        mask = max_scores > self.conf_thresh
        f_boxes = boxes[mask]
        f_scores = max_scores[mask]
        f_cls = cls_ids[mask]

        # 5. Convert to original image coordinates for NMS
        boxes_xywh = []
        raw_dets = []
        for b, score, cid in zip(f_boxes, f_scores, f_cls):
            cx, cy, bw, bh = b
            x1 = (cx - bw / 2.0 - pad_left) / scale
            y1 = (cy - bh / 2.0 - pad_top) / scale
            x2 = (cx + bw / 2.0 - pad_left) / scale
            y2 = (cy + bh / 2.0 - pad_top) / scale

            x1 = max(0, min(orig_w - 1, int(round(x1))))
            y1 = max(0, min(orig_h - 1, int(round(y1))))
            x2 = max(0, min(orig_w - 1, int(round(x2))))
            y2 = max(0, min(orig_h - 1, int(round(y2))))

            w_box = max(1, x2 - x1)
            h_box = max(1, y2 - y1)

            # Filter out spurious boxes covering > 60% of frame
            if (w_box * h_box) / float(orig_w * orig_h) > 0.60:
                continue

            if num_classes == 14:
                raw_cls = UVH26_RAW_CLASSES.get(int(cid), "car")
            elif num_classes == 8:
                raw_cls = ITD_RAW_CLASSES.get(int(cid), "car")
            else:
                raw_cls = "car"

            canon_cls = normalize_class_name(raw_cls)
            pcu_val = INDO_HCM_PCU.get(canon_cls, 1.0)

            boxes_xywh.append([x1, y1, w_box, h_box])
            raw_dets.append({
                "bbox": [x1, y1, x2, y2],
                "conf": float(score),
                "cls_name": canon_cls,
                "raw_cls": raw_cls,
                "pcu": pcu_val
            })

        # 6. Class-Agnostic NMS Filtering (removes duplicate boxes across different labels)
        filtered_dets = []
        if boxes_xywh:
            scores_list = [d["conf"] for d in raw_dets]
            indices = cv2.dnn.NMSBoxes(boxes_xywh, scores_list, self.conf_thresh, self.nms_iou)
            for idx in indices:
                i = idx if isinstance(idx, (int, np.integer)) else idx[0]
                filtered_dets.append(raw_dets[i])

        return filtered_dets, latency_ms

    def update_tracks(self, detections: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Updates Kalman tracker with measured detections via Hungarian association."""
        return self.tracker.update(detections)

    def predict_tracks(self) -> List[Dict[str, Any]]:
        """Advances active Kalman tracks without measurements (30 Hz kinematic extrapolation)."""
        return self.tracker.predict_only()

    def process_frame(self, frame_bgr: np.ndarray) -> Tuple[List[Dict[str, Any]], float]:
        """
        Executes end-to-end perception pipeline on input frame.
        Retains full synchronous compatibility for offline verification scripts.
        """
        filtered_dets, latency_ms = self.detect_raw(frame_bgr)
        tracks = self.update_tracks(filtered_dets)
        return tracks, latency_ms

    def get_average_latency_ms(self) -> float:
        """Returns average inference latency over processed frames."""
        if not self.inference_latencies:
            return 0.0
        return float(np.mean(self.inference_latencies))

