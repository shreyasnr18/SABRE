# export_indian_traffic_openvino.py
# One-time export script: Converts Indian Traffic YOLOv8 model to OpenVINO IR (FP32 precision) for Intel CPU
import os
import sys
from ultralytics import YOLO

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
WEIGHTS_PATH = os.path.join(CURRENT_DIR, "weights", "itd_traffic.pt")

if not os.path.exists(WEIGHTS_PATH):
    raise FileNotFoundError(f"Weights file not found at: {WEIGHTS_PATH}")

print(f"[Export] Loading YOLO model from {WEIGHTS_PATH}...")
model = YOLO(WEIGHTS_PATH)
print(f"[Export] Detected model classes: {model.names}")

# Export to OpenVINO format with FP32 precision (half=False)
print("[Export] Exporting to OpenVINO IR format (FP32 precision)...")
export_path = model.export(
    format="openvino",
    half=False,       # FP32 precision as required
    imgsz=320,        # Optimized input size for real-time CPU throughput
    device="cpu"
)

print(f"[Export] OpenVINO export complete! Output directory/file: {export_path}")

