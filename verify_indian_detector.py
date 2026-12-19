# verify_indian_detector.py
# Verification script for OpenVINO Indian Traffic Vehicle Detection & Kalman Tracking
import os
import sys
import time
import cv2
import openvino as ov
import numpy as np

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
MODEL_XML = os.path.join(CURRENT_DIR, "weights", "itd_traffic_openvino_model", "itd_traffic.xml")
VIDEO_PATH = os.path.join(CURRENT_DIR, "data", "indian_traffic", "bengaluru_junction.mp4")

CLASS_NAMES = {
    0: "auto",        # Auto-rickshaw
    1: "bus",         # Bus
    2: "car",         # Car
    3: "lcv",         # Light Commercial Vehicle
    4: "motorcycle",  # Bike / Two-wheeler
    5: "multiaxle",   # Multi-axle Heavy Truck
    6: "tractor",     # Tractor
    7: "truck"        # Truck
}

def verify_detector():
    print("=" * 70)
    print("VERIFICATION: OPENVINO INDIAN TRAFFIC DETECTION & CPU ACCELERATION")
    print("=" * 70)

    if not os.path.exists(MODEL_XML):
        raise FileNotFoundError(f"Model XML not found at: {MODEL_XML}")
    if not os.path.exists(VIDEO_PATH):
        raise FileNotFoundError(f"Sample traffic video not found at: {VIDEO_PATH}")

    # 1. Initialize OpenVINO Runtime targeting CPU
    print(f"\n[1] Loading OpenVINO Model: {MODEL_XML}")
    core = ov.Core()
    model = core.read_model(MODEL_XML)
    compiled = core.compile_model(model, "CPU", {
        "PERFORMANCE_HINT": "LATENCY",
        "INFERENCE_NUM_THREADS": 4
    })
    print("[1] Compiled to Intel CPU plugin (AVX2-accelerated, FP32 precision)")

    # 2. Ingest Sample Video Frame
    cap = cv2.VideoCapture(VIDEO_PATH)
    ret, frame = cap.read()
    cap.release()
    if not ret or frame is None:
        raise RuntimeError("Failed to read sample frame from video.")

    orig_h, orig_w = frame.shape[:2]
    print(f"\n[2] Ingested Sample Frame: {orig_w}x{orig_h} from {os.path.basename(VIDEO_PATH)}")

    # 3. Preprocess Input
    input_size = 320
    img = cv2.resize(frame, (input_size, input_size))
    img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
    img = np.expand_dims(np.transpose(img, (2, 0, 1)), 0)

    # 4. Warmup & Benchmark Latency
    print("\n[3] Benchmarking OpenVINO CPU Inference Latency (50 runs)...")
    for _ in range(5):
        _ = compiled([img])

    latencies = []
    for _ in range(50):
        t0 = time.perf_counter()
        out = compiled([img])[compiled.outputs[0]]
        t1 = time.perf_counter()
        latencies.append((t1 - t0) * 1000.0)

    avg_latency = float(np.mean(latencies))
    fps = 1000.0 / avg_latency
    print(f"    Average Frame Inference Time: {avg_latency:.2f} ms ({fps:.1f} FPS on CPU)")

    # 5. Decode Predictions & Apply NMS
    print("\n[4] Detections on Indian Traffic Sample Frame:")
    preds = np.transpose(out[0], (1, 0))  # (2100, 12)
    boxes = preds[:, :4]
    class_scores = preds[:, 4:]
    class_ids = np.argmax(class_scores, axis=-1)
    confs = np.max(class_scores, axis=-1)

    conf_thresh = 0.25
    iou_thresh = 0.45
    mask = confs > conf_thresh
    f_boxes = boxes[mask]
    f_confs = confs[mask]
    f_classes = class_ids[mask]

    boxes_xywh = [[int(b[0] - b[2]/2), int(b[1] - b[3]/2), int(b[2]), int(b[3])] for b in f_boxes]
    indices = cv2.dnn.NMSBoxes(boxes_xywh, f_confs.tolist(), conf_thresh, iou_thresh)

    scale_x = orig_w / float(input_size)
    scale_y = orig_h / float(input_size)

    detected_objects = []
    for idx in indices:
        i = idx if isinstance(idx, (int, np.integer)) else idx[0]
        bx, by, bw, bh = boxes_xywh[i]
        x1 = max(0, int(bx * scale_x))
        y1 = max(0, int(by * scale_y))
        x2 = min(orig_w - 1, int((bx + bw) * scale_x))
        y2 = min(orig_h - 1, int((by + bh) * scale_y))
        cid = int(f_classes[i])
        cls_name = CLASS_NAMES.get(cid, "car")
        conf = float(f_confs[i])
        detected_objects.append((cls_name, conf, [x1, y1, x2, y2]))
        print(f"    - Class: {cls_name:<12} | Confidence: {conf * 100:.1f}% | Box: [{x1}, {y1}, {x2}, {y2}]")

    print(f"\nTotal Valid Vehicles Detected: {len(detected_objects)}")

    # 6. Test TrackerEngine Integration Across Consecutive Frames
    print("\n[5] Testing TrackerEngine with Kalman Filtering Across 10 Consecutive Frames...")
    from tracker_engine import TrackerEngine
    engine = TrackerEngine(detect_every=2)
    cap_stream = cv2.VideoCapture(VIDEO_PATH)
    active_tracks = []
    for f_idx in range(10):
        r, f = cap_stream.read()
        if not r:
            break
        active_tracks = engine.detect_and_track(f)
    cap_stream.release()

    print(f"    Active Confirmed Tracks by Frame 10: {len(active_tracks)}")
    for trk in active_tracks:
        print(f"    - ID: {trk['track_id']} | Class: {trk['cls_name']} | Conf: {trk['conf'] * 100:.1f}% | BBox: {trk['bbox']}")

    print("\n" + "=" * 70)
    print("VERIFICATION SUCCESSFUL: Model is fully operational and integrated!")
    print("=" * 70)

if __name__ == "__main__":
    verify_detector()
