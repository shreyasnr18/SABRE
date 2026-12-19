# stream_manager.py
# Universal Multi-Source Ingestion Engine (Recorded Footage + Live Hardware/RTSP Streams)
import os
import time
import queue
import threading
import cv2

class ThreadedVideoCapture:
    """
    Dedicated background reader for live hardware webcams and network RTSP/HTTP streams.
    Continuously drains the OpenCV capture buffer into a 1-element queue to guarantee
    the computer vision pipeline always receives the newest physical frame with zero latency.
    """
    def __init__(self, source, is_device_id=False):
        self.source = source
        self.is_device_id = is_device_id
        self.q = queue.Queue(maxsize=1)
        self.running = False
        self.cap = None

        if is_device_id:
            # Prefer DirectShow on Windows for low-latency device access
            self.cap = cv2.VideoCapture(source, cv2.CAP_DSHOW)
            if not self.cap.isOpened():
                self.cap = cv2.VideoCapture(source)
        else:
            # Optimize RTSP transport for minimal buffering
            os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = "rtsp_transport;udp|buffer_size;1024000"
            self.cap = cv2.VideoCapture(source, cv2.CAP_FFMPEG)

        if not self.cap or not self.cap.isOpened():
            raise RuntimeError(f"[ThreadedVideoCapture] Failed to open live camera source: {source}")

        self.running = True
        self.thread = threading.Thread(target=self._grabber_loop, daemon=True)
        self.thread.start()

    def _grabber_loop(self):
        while self.running and self.cap.isOpened():
            ret, frame = self.cap.read()
            if not ret or frame is None:
                time.sleep(0.01)
                continue
            # Keep only the freshest frame in queue
            if not self.q.empty():
                try:
                    self.q.get_nowait()
                except queue.Empty:
                    pass
            self.q.put(frame)

    def read(self):
        try:
            frame = self.q.get(timeout=2.0)
            return True, frame
        except queue.Empty:
            return False, None

    def release(self):
        self.running = False
        if hasattr(self, "thread") and self.thread.is_alive():
            self.thread.join(timeout=1.0)
        if self.cap:
            self.cap.release()
            self.cap = None

class StreamManager:
    """
    Universal Video Ingestion Manager supporting:
      Mode 1: Recorded Video / CCTV Uploads (.mp4, .avi, .mkv) with progress tracking and loop support.
      Mode 2: Live Hardware Cameras (webcams 0, 1) and Network Streams (RTSP, HTTP, MJPEG)
              via ThreadedVideoCapture for zero-latency frame grabbing.
    """
    def __init__(self, source, loop=False):
        self.source_raw = source
        self.loop = loop
        self.is_live = False
        self.cap = None
        self.live_grabber = None
        self.frame_count = 0
        self.total_frames = 0
        self.fps = 30.0
        self.width = 1280
        self.height = 720

        self._initialize_source()

    def _initialize_source(self):
        source = self.source_raw

        # 1. Hardware device index (0, 1, or string "0", "1")
        is_device_index = False
        device_id = None
        if isinstance(source, int):
            is_device_index = True
            device_id = source
        elif isinstance(source, str) and source.strip().isdigit():
            is_device_index = True
            device_id = int(source.strip())

        if is_device_index:
            self.is_live = True
            print(f"[StreamManager] Connecting to live hardware camera index {device_id}...")
            self.live_grabber = ThreadedVideoCapture(device_id, is_device_id=True)
            self.cap = self.live_grabber.cap

        # 2. Network live stream (RTSP, HTTP, HTTPS, MJPEG)
        elif isinstance(source, str) and (
            source.startswith("rtsp://") or source.startswith("http://") or source.startswith("https://")
        ):
            self.is_live = True
            print(f"[StreamManager] Connecting to live network stream: {source}...")
            self.live_grabber = ThreadedVideoCapture(source, is_device_id=False)
            self.cap = self.live_grabber.cap

        # 3. Mode 1: Recorded Video / CCTV file (.mp4, .avi, .mkv)
        else:
            self.is_live = False
            video_path = str(source)
            if not os.path.exists(video_path):
                raise FileNotFoundError(f"[StreamManager] Recorded video file not found at: '{video_path}'")
            print(f"[StreamManager] Ingesting recorded video footage: {video_path}")
            self.cap = cv2.VideoCapture(video_path)

        if not self.cap or not self.cap.isOpened():
            raise RuntimeError(f"[StreamManager] Failed to initialize stream source: {source}")

        # Stream properties
        self.width = int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH)) or 1280
        self.height = int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) or 720
        self.fps = self.cap.get(cv2.CAP_PROP_FPS) or 30.0
        if self.fps <= 0 or self.fps > 120:
            self.fps = 30.0

        if not self.is_live:
            self.total_frames = int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT))
        else:
            self.total_frames = 0  # Infinite for live streams

        print(f"[StreamManager] Stream active: {self.width}x{self.height} @ {self.fps:.1f} FPS "
              f"({'Live Stream' if self.is_live else f'Recorded Footage, {self.total_frames} frames'})")

    def read(self):
        """
        Retrieves the next frame:
        - Mode 1: Reads sequentially from cv2.VideoCapture, optionally loops on EOF.
        - Mode 2: Grabs newest physical frame from ThreadedVideoCapture queue.
        """
        if self.is_live and self.live_grabber:
            ret, frame = self.live_grabber.read()
            if ret:
                self.frame_count += 1
            return ret, frame

        if not self.cap or not self.cap.isOpened():
            return False, None

        ret, frame = self.cap.read()
        if not ret or frame is None:
            if self.loop and self.total_frames > 0:
                self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                ret, frame = self.cap.read()
                if ret and frame is not None:
                    self.frame_count += 1
                    return True, frame
            return False, None

        self.frame_count += 1
        return True, frame

    def read_frame(self):
        return self.read()

    def get_stream_info(self):
        return self.width, self.height, self.fps, self.total_frames

    def is_opened(self):
        return self.cap is not None and self.cap.isOpened()

    def release(self):
        if self.live_grabber:
            self.live_grabber.release()
            self.live_grabber = None
        if self.cap:
            self.cap.release()
            self.cap = None
        print("[StreamManager] Stream closed cleanly.")

if __name__ == "__main__":
    test_src = "data/indian_traffic/bengaluru_junction.mp4"
    sm = StreamManager(test_src)
    ret, frame = sm.read()
    print("Test read successful:", ret, frame.shape if ret else None)
    sm.release()
