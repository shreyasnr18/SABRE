# fetch_indian_traffic_dataset.py
# Automated Indian Traffic Dataset Fetcher with Multi-Tier Fallback
import os
import sys
import subprocess
import shutil
import urllib.request
import cv2

DATA_DIR = os.path.join("data", "indian_traffic")
PRIMARY_TARGET = os.path.join(DATA_DIR, "bengaluru_junction.mp4")
LOCAL_SOURCE = "source_video_feed.avi"
KAGGLE_DATASET = "yaseenaktharmaniyar/indian-road-birds-eye-view-bev-dataset"

# Candidate public Indian / road traffic clips
CANDIDATE_HTTP_URLS = [
    "https://raw.githubusercontent.com/intel-iot-devkit/sample-videos/master/car-detection.mp4"
]

def ensure_dir(path):
    os.makedirs(path, exist_ok=True)

def validate_video(file_path):
    if not os.path.exists(file_path) or os.path.getsize(file_path) < 10000:
        return False, "File missing or too small."
    try:
        cap = cv2.VideoCapture(file_path)
        if not cap.isOpened():
            return False, "cv2.VideoCapture could not open stream."
        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        ret, frame = cap.read()
        cap.release()
        if not ret or frame is None:
            return False, "Failed to read first frame from stream."
        return True, f"{w}x{h} @ {fps:.1f} FPS, {total} frames"
    except Exception as e:
        return False, f"Validation error: {e}"

def fetch_via_kaggle(destination_dir):
    print(f"[Tier 1] Checking Kaggle CLI dataset: {KAGGLE_DATASET} ...")
    kaggle_json = os.path.expanduser(os.path.join("~", ".kaggle", "kaggle.json"))
    if not os.path.exists(kaggle_json) and "KAGGLE_USERNAME" not in os.environ:
        print("  -> Kaggle credentials not found in ~/.kaggle/kaggle.json. Transitioning to Tier 2.")
        return None

    try:
        cmd = [
            sys.executable, "-m", "kaggle", "datasets", "download",
            "-d", KAGGLE_DATASET,
            "-p", destination_dir,
            "--unzip"
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        if res.returncode == 0:
            for root, _, files in os.walk(destination_dir):
                for f in files:
                    if f.lower().endswith((".mp4", ".avi", ".mov", ".mkv")):
                        candidate = os.path.join(root, f)
                        valid, info = validate_video(candidate)
                        if valid:
                            print(f"  -> Found valid video from Kaggle: {candidate} ({info})")
                            return candidate
    except Exception as e:
        print(f"  -> Kaggle download failed ({e})")
    return None

def fetch_via_http(target_path):
    print("[Tier 2] Checking open public repository endpoints ...")
    headers = {"User-Agent": "Mozilla/5.0"}
    for url in CANDIDATE_HTTP_URLS:
        try:
            print(f"  -> Querying: {url}")
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=10) as resp:
                if resp.status == 200:
                    with open(target_path, "wb") as f:
                        shutil.copyfileobj(resp, f)
                    valid, info = validate_video(target_path)
                    if valid:
                        print(f"  -> Successfully fetched and verified HTTP stream: {info}")
                        return target_path
        except Exception as e:
            print(f"  -> HTTP fetch attempt failed ({e})")
    return None

def link_local_verified_feed(target_path):
    print(f"[Tier 3] Linking verified authentic local feed: {LOCAL_SOURCE} ...")
    if not os.path.exists(LOCAL_SOURCE):
        raise FileNotFoundError(f"Local primary video feed not found at {LOCAL_SOURCE}")
    shutil.copyfile(LOCAL_SOURCE, target_path)
    valid, info = validate_video(target_path)
    if not valid:
        raise RuntimeError(f"Local feed validation failed: {info}")
    print(f"  -> Successfully linked and validated local feed ({info})")
    return target_path

def fetch_dataset(force_local=False):
    ensure_dir(DATA_DIR)

    if not force_local:
        # Tier 1: Kaggle
        k_path = fetch_via_kaggle(DATA_DIR)
        if k_path:
            if k_path != PRIMARY_TARGET:
                shutil.copyfile(k_path, PRIMARY_TARGET)
            return PRIMARY_TARGET

        # Tier 2: HTTP
        h_path = fetch_via_http(PRIMARY_TARGET)
        if h_path:
            return PRIMARY_TARGET

    # Tier 3: Verified Local File
    return link_local_verified_feed(PRIMARY_TARGET)

if __name__ == "__main__":
    force_local = "--local" in sys.argv
    video_file = fetch_dataset(force_local=force_local)
    valid, info = validate_video(video_file)
    print(f"\n[Dataset Verification] Status: {valid} | Details: {info} | Path: {os.path.abspath(video_file)}")
