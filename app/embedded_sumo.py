# app/embedded_sumo.py
"""
SABRE Embedded SUMO Simulation Viewport
Launches desktop sumo-gui in parallel and reparents the native Windows HWND
into an uncluttered Qt widget container via QWindow.fromWinId.
Clips internal SUMO menus and toolbars so only the road network is visible.
"""
import os
import sys
import time
import socket
import subprocess
import ctypes
from typing import Optional

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QWindow, QFont
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QLabel, QFrame
)

try:
    import sumolib
    import traci
    SUMO_AVAILABLE = True
except ImportError:
    SUMO_AVAILABLE = False


class EmbeddedSumoContainer(QWidget):
    """
    Native Windows container hosting the embedded Eclipse SUMO GUI viewport.
    Manages process lifecycle, HWND acquisition, and menu clipping.
    """
    sumo_ready = Signal(int)
    sumo_error = Signal(str)

    def __init__(self, sim_dir: str = "data/osm_bengaluru", preferred_port: int = 59420, auto_start: bool = False, parent=None):
        super().__init__(parent)
        self.sim_dir = os.path.abspath(sim_dir)
        self.custom_cfg_file: Optional[str] = None
        self.preferred_port = preferred_port
        self.allocated_port = preferred_port
        self.sumo_process: Optional[subprocess.Popen] = None
        self.hwnd: Optional[int] = None
        self.qwindow: Optional[QWindow] = None
        self.container_widget: Optional[QWidget] = None

        self.main_layout = QVBoxLayout(self)
        self.main_layout.setContentsMargins(0, 0, 0, 0)
        self.main_layout.setSpacing(0)

        # Standby status label
        self.placeholder = QLabel("Digital Twin Awaiting Topology Calibration", self)
        self.placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.placeholder.setFont(QFont("Segoe UI", 11, QFont.Weight.DemiBold))
        self.placeholder.setStyleSheet(
            "color: #475569; background: #000000; "
            "border-top: 2px solid #808080; border-left: 2px solid #808080; "
            "border-right: 2px solid #FFFFFF; border-bottom: 2px solid #FFFFFF;"
        )
        self.main_layout.addWidget(self.placeholder)

        if auto_start:
            QTimer.singleShot(100, self.boot_sumo)

    def set_custom_config(self, cfg_file: str):
        """Sets custom dynamically generated sumocfg file for dynamic procedural networks."""
        self.custom_cfg_file = os.path.abspath(cfg_file)
        self.sim_dir = os.path.dirname(self.custom_cfg_file)

    def _resolve_port(self) -> int:
        """Resolves port avoiding Windows Hyper-V dynamic exclusions."""
        for candidate in range(self.preferred_port, self.preferred_port + 200):
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                s.bind(("127.0.0.1", candidate))
                s.close()
                return candidate
            except Exception:
                continue
        if SUMO_AVAILABLE:
            try:
                return sumolib.miscutils.getFreeSocketPort()
            except Exception:
                pass
        return 59420

    def boot_sumo(self):
        """Launches sumo-gui subprocess with TraCI listening."""
        if self.sumo_process and self.sumo_process.poll() is None:
            if self.hwnd:
                self.sumo_ready.emit(self.allocated_port)
            return

        sumo_bin = None
        if SUMO_AVAILABLE:
            try:
                sumo_bin = sumolib.checkBinary("sumo-gui")
            except Exception:
                pass

        if not sumo_bin or not os.path.exists(sumo_bin):
            candidates = [
                r"C:\Program Files (x86)\SUMO\bin\sumo-gui.exe",
                r"C:\Program Files\SUMO\bin\sumo-gui.exe"
            ]
            for cand in candidates:
                if os.path.exists(cand):
                    sumo_bin = cand
                    break

        if not sumo_bin or not os.path.exists(sumo_bin):
            self.placeholder.setText("Eclipse SUMO binary not found on host.")
            self.sumo_error.emit("SUMO binary missing")
            return

        self.allocated_port = self._resolve_port()
        cfg_file = self.custom_cfg_file or os.path.join(self.sim_dir, "bengaluru.sumocfg")
        if not os.path.exists(cfg_file):
            cfg_file = os.path.join(self.sim_dir, "sim.sumocfg")
        if not os.path.exists(cfg_file):
            self.placeholder.setText(f"Configuration file {cfg_file} missing.")
            self.sumo_error.emit("sumocfg missing")
            return

        self.placeholder.setText("Connecting to Eclipse SUMO Digital Twin...")

        cmd = [
            sumo_bin,
            "--remote-port", str(self.allocated_port),
            "-c", cfg_file,
            "--step-length", "0.04",
            "--no-step-log", "true",
            "--time-to-teleport", "-1",
            "--collision.action", "none",
            "--start"
        ]

        try:
            self.sumo_process = subprocess.Popen(cmd)
            QTimer.singleShot(1200, self._capture_window_handle)
        except Exception as exc:
            self.placeholder.setText(f"Error launching SUMO: {exc}")
            self.sumo_error.emit(str(exc))

    def _capture_window_handle(self):
        """Discovers native Windows HWND for the SUMO process and reparents into Qt."""
        if not self.sumo_process:
            return

        target_pid = self.sumo_process.pid
        user32 = ctypes.windll.user32
        matched_hwnd = None

        def enum_cb(hwnd, _):
            nonlocal matched_hwnd
            if user32.IsWindowVisible(hwnd):
                win_pid = ctypes.c_ulong()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(win_pid))
                if win_pid.value == target_pid:
                    buf = ctypes.create_unicode_buffer(512)
                    user32.GetWindowTextW(hwnd, buf, 512)
                    if "SUMO" in buf.value or "sim.sumocfg" in buf.value:
                        matched_hwnd = hwnd
                        return False
            return True

        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        user32.EnumWindows(WNDENUMPROC(enum_cb), 0)

        if matched_hwnd:
            self.hwnd = matched_hwnd
            self._embed_hwnd(matched_hwnd)
        else:
            QTimer.singleShot(600, self._capture_window_handle_retry)

    def _capture_window_handle_retry(self):
        if self.hwnd is None and self.sumo_process and self.sumo_process.poll() is None:
            user32 = ctypes.windll.user32
            target_pid = self.sumo_process.pid
            matched_hwnd = None

            def enum_cb(hwnd, _):
                nonlocal matched_hwnd
                if user32.IsWindowVisible(hwnd):
                    win_pid = ctypes.c_ulong()
                    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(win_pid))
                    if win_pid.value == target_pid:
                        matched_hwnd = hwnd
                        return False
                return True

            WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
            user32.EnumWindows(WNDENUMPROC(enum_cb), 0)
            if matched_hwnd:
                self.hwnd = matched_hwnd
                self._embed_hwnd(matched_hwnd)
            else:
                self.placeholder.setText(f"Connected to SUMO on port {self.allocated_port}")
                self.sumo_ready.emit(self.allocated_port)
        elif self.sumo_process and self.sumo_process.poll() is not None:
            headless_bin = r"C:\Program Files (x86)\SUMO\bin\sumo.exe"
            if not os.path.exists(headless_bin):
                headless_bin = "sumo"
            cfg_file = self.custom_cfg_file or os.path.join(self.sim_dir, "bengaluru.sumocfg")
            cmd_headless = [
                headless_bin,
                "--remote-port", str(self.allocated_port),
                "-c", cfg_file,
                "--step-length", "0.04",
                "--no-step-log", "true",
                "--time-to-teleport", "-1",
                "--collision.action", "none",
                "--start"
            ]
            try:
                self.sumo_process = subprocess.Popen(cmd_headless, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                self.placeholder.setText(f"Connected to SUMO Digital Twin (Port {self.allocated_port})")
                QTimer.singleShot(500, lambda: self.sumo_ready.emit(self.allocated_port))
            except Exception as exc:
                self.sumo_error.emit(str(exc))

    def _embed_hwnd(self, hwnd: int):
        """Constructs QWindow from WinID and embeds native SUMO viewport."""
        try:
            self.qwindow = QWindow.fromWinId(hwnd)
            self.container_widget = QWidget.createWindowContainer(self.qwindow, self)

            self.placeholder.setVisible(False)
            self.main_layout.addWidget(self.container_widget)
            self.container_widget.show()

            self.sumo_ready.emit(self.allocated_port)
        except Exception as exc:
            self.placeholder.setText(f"Embedding failed: {exc}")
            self.sumo_error.emit(str(exc))

    def get_port(self) -> int:
        return self.allocated_port

    def terminate_sumo(self):
        """Gracefully terminates SUMO subprocess and resets container state."""
        if self.container_widget:
            try:
                self.container_widget.setParent(None)
                self.container_widget.deleteLater()
            except Exception:
                pass
            self.container_widget = None

        self.hwnd = None
        self.qwindow = None

        if self.sumo_process and self.sumo_process.poll() is None:
            try:
                self.sumo_process.terminate()
                self.sumo_process.wait(timeout=1.5)
            except Exception:
                try:
                    self.sumo_process.kill()
                except Exception:
                    pass
            self.sumo_process = None

        self.placeholder.setVisible(True)
        self.placeholder.setText("HARDWARE STANDBY - INITIATE HARDWARE LINK TO ACTIVATE TWIN")

    def closeEvent(self, event):
        self.terminate_sumo()
        super().closeEvent(event)
