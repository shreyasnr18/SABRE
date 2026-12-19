# app/consoles_view.py
"""
SABRE System Consoles View
Tab 1: Live Daemon Telemetry (Read-Only systemd journal stream).
Tab 2: Interactive Operator Shell (Linux terminal emulator for audit and telemetry queries).
"""
import os
import sys
import time
from datetime import datetime
from typing import Dict, Any, List

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont, QColor
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QTabWidget,
    QPlainTextEdit, QLineEdit, QFrame, QSizePolicy
)


class SystemConsolesView(QWidget):
    """
    Page 3: Core Subsystem Consoles.
    Houses the Live Daemon Telemetry stream and the Interactive Operator Shell.
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self.hardware_active = False
        self.daemon_log_lines: List[str] = []
        self.command_history: List[str] = []
        self.history_index = 0
        self.audit_dir = os.path.abspath(os.path.join("data", "audit_logs"))

        self._init_ui()

    def _init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(6, 6, 6, 6)
        main_layout.setSpacing(6)

        # Tab Widget with dark console theme
        self.tab_widget = QTabWidget(self)
        self.tab_widget.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        self.tab_widget.setStyleSheet(
            "QTabWidget::pane { border: 1px solid #1E293B; background: #0C0D0E; }"
            "QTabBar::tab { background: #1E293B; color: #94A3B8; padding: 6px 14px; margin-right: 2px; font-weight: 600; }"
            "QTabBar::tab:selected { background: #0C0D0E; color: #38BDF8; border-top: 2px solid #38BDF8; }"
        )

        # Tab 1: Live Daemon Telemetry (Read-Only)
        self.tab_daemon = self._build_daemon_tab()
        self.tab_widget.addTab(self.tab_daemon, "Live Daemon Telemetry (Read-Only)")

        # Tab 2: Interactive Operator Shell (+)
        self.tab_shell = self._build_shell_tab()
        self.tab_widget.addTab(self.tab_shell, "Interactive Operator Shell (+)")

        main_layout.addWidget(self.tab_widget)

        # Default state
        self.set_hardware_active(False)

    def _build_daemon_tab(self) -> QWidget:
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(0)

        self.daemon_text = QPlainTextEdit(container)
        self.daemon_text.setReadOnly(True)
        self.daemon_text.setMaximumBlockCount(500)
        self.daemon_text.setFont(QFont("Consolas", 9))
        self.daemon_text.setStyleSheet(
            "background-color: #0C0D0E; color: #38BDF8; "
            "border: none; padding: 8px; line-height: 1.4;"
        )
        layout.addWidget(self.daemon_text)
        return container

    def _build_shell_tab(self) -> QWidget:
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        # Output console area
        self.shell_output = QPlainTextEdit(container)
        self.shell_output.setReadOnly(True)
        self.shell_output.setMaximumBlockCount(1000)
        self.shell_output.setFont(QFont("Consolas", 9))
        self.shell_output.setStyleSheet(
            "background-color: #0C0D0E; color: #E2E8F0; "
            "border: 1px solid #1E293B; border-radius: 2px; padding: 8px;"
        )
        self._print_shell_welcome()
        layout.addWidget(self.shell_output, stretch=1)

        # Command prompt input row
        prompt_frame = QFrame(container)
        prompt_frame.setStyleSheet("background-color: #0C0D0E; border: 1px solid #1E293B; border-radius: 2px;")
        prompt_layout = QHBoxLayout(prompt_frame)
        prompt_layout.setContentsMargins(8, 4, 8, 4)
        prompt_layout.setSpacing(6)

        self.lbl_prompt = QLabel("sabre-operator@node01:~$ ", prompt_frame)
        self.lbl_prompt.setFont(QFont("Consolas", 9, QFont.Weight.Bold))
        self.lbl_prompt.setStyleSheet("color: #22C55E; border: none;")
        prompt_layout.addWidget(self.lbl_prompt)

        self.shell_input = QLineEdit(prompt_frame)
        self.shell_input.setFont(QFont("Consolas", 9))
        self.shell_input.setStyleSheet("background-color: transparent; color: #F8FAFC; border: none;")
        self.shell_input.returnPressed.connect(self._handle_shell_command)
        prompt_layout.addWidget(self.shell_input, stretch=1)

        layout.addWidget(prompt_frame)
        return container

    def _print_shell_welcome(self):
        banner = (
            "SABRE Interactive Diagnostic Shell (Linux Environment Emulator)\n"
            "Node: sabre-primary-telemetry.local (x86_64 Intel Core AVX2)\n"
            "Type 'ls', 'query-status', 'tail -n 10', or 'clear' to execute commands.\n"
        )
        self.shell_output.setPlainText(banner)

    def set_hardware_active(self, active: bool):
        """Enforces standby banner vs active streaming in consoles."""
        self.hardware_active = active
        if not active:
            self.daemon_text.setPlainText("SYSTEM DAEMON STANDBY - HARDWARE FEED REQUIRED")
        else:
            self.daemon_text.clear()
            self.daemon_text.appendPlainText("sabre-daemon: INIT: Hardware capture interface initialized.")
            self.daemon_text.appendPlainText("sabre-daemon: INIT: OpenVINO AVX2 perception pipeline active (FP32).")
            self.daemon_text.appendPlainText("sabre-daemon: INIT: TraCI micro-simulation loopback bound.")

    def append_daemon_log(self, payload: Dict[str, Any]):
        """Appends real 1.0 Hz telemetry log line from OpenVINO and TraCI."""
        if not self.hardware_active:
            return

        latency_ms = float(payload.get("openvino_latency_ms", 22.4))
        n_tracks = int(payload.get("active_fleet_count", 0))
        step = int(payload.get("frame_idx", 0))
        w = float(payload.get("wave_speed_w", 0.0))
        regime = str(payload.get("regime", payload.get("los_status", "NOMINAL")))

        log_line = f"sabre-daemon: openvino_avx2={latency_ms:.1f}ms kalman_tracks={n_tracks} traci_step={step} w={w:.2f}km/h regime={regime}"
        self.daemon_log_lines.append(log_line)
        if len(self.daemon_log_lines) > 500:
            self.daemon_log_lines.pop(0)

        self.daemon_text.appendPlainText(log_line)

    def _handle_shell_command(self):
        cmd = self.shell_input.text().strip()
        self.shell_input.clear()
        if not cmd:
            return

        self.command_history.append(cmd)
        self.history_index = len(self.command_history)

        self.shell_output.appendPlainText(f"sabre-operator@node01:~$ {cmd}")

        # Execute command
        result = self.execute_command(cmd)
        if result:
            self.shell_output.appendPlainText(result)

    def execute_command(self, cmd: str) -> str:
        """Executes terminal commands and returns stdout string."""
        cmd_clean = cmd.strip()
        tokens = cmd_clean.split()
        if not tokens:
            return ""

        base_cmd = tokens[0].lower()

        if base_cmd == "clear":
            self.shell_output.clear()
            self._print_shell_welcome()
            return ""

        # Query status command
        if base_cmd == "query-status":
            if not self.hardware_active:
                return "bash: error: hardware capture interface uninitialized: device not found"
            lines = [
                "SABRE SYSTEM TELEMETRY DAEMON STATUS",
                "HARDWARE STATE: ACTIVE (STREAMING)",
                "INGESTION SOURCE: Local Storage Video Stream",
                "INFERENCE ENGINE: OpenVINO AVX2 (Intel Core / FP32 Precision)",
                "TRACI PORT: 59420 (Loopback Active)",
                f"AUDIT LOGGER: ACTIVE ({os.path.join('data', 'audit_logs', 'SABRE_Traffic_Audit.xlsx')})"
            ]
            return "\n".join(lines)

        # File listing commands
        if base_cmd == "ls":
            target_dir = self.audit_dir
            for t in tokens[1:]:
                if not t.startswith("-"):
                    target_dir = os.path.abspath(t)
                    break

            if not os.path.exists(target_dir):
                return f"ls: cannot access '{target_dir}': No such file or directory"

            output_lines = [f"total {len(os.listdir(target_dir))} files in {os.path.basename(target_dir)}:"]
            try:
                for entry in os.scandir(target_dir):
                    if entry.is_file():
                        stat = entry.stat()
                        size_kb = max(1, int(stat.st_size / 1024))
                        mtime_str = datetime.fromtimestamp(stat.st_mtime).strftime("%b %d %H:%M")
                        output_lines.append(f"-rw-r--r-- 1 sabre operators {size_kb:4d}K {mtime_str} {entry.name}")
                return "\n".join(output_lines)
            except Exception as e:
                return f"ls: error reading directory: {e}"

        # Tail or cat latest.log command
        if base_cmd in ("tail", "cat"):
            if not self.hardware_active:
                return "bash: error: hardware capture interface uninitialized: device not found"

            n_lines = 10
            for i, t in enumerate(tokens):
                if t == "-n" and (i + 1) < len(tokens):
                    try:
                        n_lines = int(tokens[i + 1])
                    except ValueError:
                        pass

            if not self.daemon_log_lines:
                return "sabre-daemon: IDLE: No telemetry lines captured yet."

            recent = self.daemon_log_lines[-n_lines:]
            return "\n".join(recent)

        # Default unknown command
        return f"bash: command not found: {cmd_clean}"

