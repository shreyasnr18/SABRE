# app/audit_view.py
"""
SABRE Audit Database View
Date-Wise Archive Tree, live Microsoft Excel inspection grid,
and one-click native desktop spreadsheet launcher.
"""
import os
import sys
from datetime import datetime
from typing import Dict, Any, List, Optional

import openpyxl
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont, QKeySequence, QAction
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QGroupBox, QSplitter, QTableWidget, QTableWidgetItem,
    QHeaderView, QTreeWidget, QTreeWidgetItem, QFrame, QMessageBox,
    QSizePolicy
)

from app.excel_logger import ExcelAuditLogger


class AuditDatabaseView(QWidget):
    """
    Page 4: Audit Database View.
    Split-pane interface hosting the Date-Wise Archive Tree on the left
    and the Live Session Audit Table on the right.
    """
    excel_launch_requested = Signal(str)

    def __init__(self, excel_logger: Optional[ExcelAuditLogger] = None, parent=None):
        super().__init__(parent)
        self.excel_logger = excel_logger or ExcelAuditLogger()
        self.audit_dir = os.path.abspath(os.path.join("data", "audit_logs"))
        self.selected_file_path = self.excel_logger.file_path
        self.hardware_active = False

        self._init_ui()
        self.refresh_file_list()
        self.load_file(self.selected_file_path)

    def _init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(6, 6, 6, 6)
        main_layout.setSpacing(6)

        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        splitter.setChildrenCollapsible(False)

        # Left Panel: Date-Wise Archive Tree
        left_panel = self._build_archive_tree_panel()
        splitter.addWidget(left_panel)

        # Right Panel: Live Session Audit Table
        right_panel = self._build_audit_table_panel()
        splitter.addWidget(right_panel)

        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 8)

        main_layout.addWidget(splitter)

    def _build_archive_tree_panel(self) -> QGroupBox:
        gb = QGroupBox("Date-Wise Archive Logs", self)
        gb.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        gb.setFixedWidth(280)

        layout = QVBoxLayout(gb)
        layout.setContentsMargins(6, 8, 6, 6)
        layout.setSpacing(6)

        self.tree_archive = QTreeWidget(gb)
        self.tree_archive.setHeaderLabels(["Audit Workbook", "Size"])
        self.tree_archive.setColumnWidth(0, 190)
        self.tree_archive.setColumnWidth(1, 60)
        self.tree_archive.setFont(QFont("Segoe UI", 9))
        self.tree_archive.itemClicked.connect(self._on_tree_item_clicked)
        layout.addWidget(self.tree_archive, stretch=1)

        btn_refresh_files = QPushButton("Scan Audit Directory", gb)
        btn_refresh_files.setFont(QFont("Segoe UI", 9))
        btn_refresh_files.clicked.connect(self.refresh_file_list)
        layout.addWidget(btn_refresh_files)

        return gb

    def _build_audit_table_panel(self) -> QGroupBox:
        gb = QGroupBox("Live Session Telemetry && Government Audit Records", self)
        gb.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))

        layout = QVBoxLayout(gb)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        # Top Action Bar
        action_bar = QHBoxLayout()
        action_bar.setContentsMargins(0, 0, 0, 0)
        action_bar.setSpacing(8)

        self.btn_open_excel = QPushButton("Open in Microsoft Excel", gb)
        self.btn_open_excel.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        self.btn_open_excel.setShortcut(QKeySequence("Ctrl+E"))
        self.btn_open_excel.clicked.connect(self.open_selected_in_excel)
        action_bar.addWidget(self.btn_open_excel)

        self.btn_refresh = QPushButton("Refresh Grid", gb)
        self.btn_refresh.setFont(QFont("Segoe UI", 9))
        self.btn_refresh.clicked.connect(lambda: self.load_file(self.selected_file_path))
        action_bar.addWidget(self.btn_refresh)

        self.btn_finalize = QPushButton("Finalize EOD Session", gb)
        self.btn_finalize.setFont(QFont("Segoe UI", 9))
        self.btn_finalize.clicked.connect(self._handle_finalize_session)
        action_bar.addWidget(self.btn_finalize)

        action_bar.addStretch()

        self.lbl_active_target = QLabel(f"Target: {os.path.basename(self.selected_file_path)}", gb)
        self.lbl_active_target.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
        self.lbl_active_target.setStyleSheet("color: #475569;")
        action_bar.addWidget(self.lbl_active_target)

        layout.addLayout(action_bar)

        # Central Table Widget
        self.audit_table = QTableWidget(0, 10, gb)
        headers = [
            "Timestamp (IST)", "Corridor ID", "Fleet Count", "Density K (v/km)",
            "Speed V (km/h)", "Flux Q (v/h)", "Wave w (km/h)", "TTG (s)",
            "Regime / LOS", "Action Interlock"
        ]
        self.audit_table.setHorizontalHeaderLabels(headers)
        self.audit_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.audit_table.horizontalHeader().setStretchLastSection(True)
        self.audit_table.verticalHeader().setVisible(False)
        self.audit_table.setAlternatingRowColors(True)
        self.audit_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.audit_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.audit_table.setFont(QFont("Segoe UI", 9))

        col_widths = [135, 175, 75, 95, 95, 95, 95, 65, 90, 140]
        for idx, width in enumerate(col_widths):
            self.audit_table.setColumnWidth(idx, width)

        layout.addWidget(self.audit_table, stretch=1)

        # Bottom Status Bar Frame
        status_frame = QFrame(gb)
        status_frame.setStyleSheet("background-color: #F8FAFC; border: 1px solid #CBD5E1; border-radius: 2px;")
        status_layout = QHBoxLayout(status_frame)
        status_layout.setContentsMargins(8, 4, 8, 4)

        self.lbl_status_path = QLabel(f"File: {self.selected_file_path}", status_frame)
        self.lbl_status_path.setFont(QFont("Segoe UI", 8))
        self.lbl_status_path.setStyleSheet("color: #334155; border: none;")
        status_layout.addWidget(self.lbl_status_path)

        status_layout.addStretch()

        self.lbl_status_stats = QLabel("Records: 0 rows  |  Size: 0 KB", status_frame)
        self.lbl_status_stats.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
        self.lbl_status_stats.setStyleSheet("color: #1E293B; border: none;")
        status_layout.addWidget(self.lbl_status_stats)

        layout.addWidget(status_frame)
        return gb

    def refresh_file_list(self):
        """Scans data/audit_logs/ for all real Excel workbooks on disk."""
        self.tree_archive.clear()
        if not os.path.exists(self.audit_dir):
            os.makedirs(self.audit_dir, exist_ok=True)

        found_items = []
        try:
            for entry in os.scandir(self.audit_dir):
                if entry.is_file() and entry.name.lower().endswith((".xlsx", ".csv")):
                    stat = entry.stat()
                    size_kb = max(1, int(stat.st_size / 1024))
                    item = QTreeWidgetItem([entry.name, f"{size_kb} KB"])
                    item.setData(0, Qt.ItemDataRole.UserRole, entry.path)
                    self.tree_archive.addTopLevelItem(item)
                    found_items.append(entry.path)
        except Exception:
            pass

        # Select first item if present
        if self.tree_archive.topLevelItemCount() > 0:
            self.tree_archive.setCurrentItem(self.tree_archive.topLevelItem(0))

    def _on_tree_item_clicked(self, item: QTreeWidgetItem, column: int):
        fpath = item.data(0, Qt.ItemDataRole.UserRole)
        if fpath and os.path.exists(fpath):
            self.load_file(fpath)

    def load_file(self, file_path: str):
        """Loads records from disk workbook into the preview table."""
        if not os.path.exists(file_path):
            return

        self.selected_file_path = file_path
        self.lbl_active_target.setText(f"Target: {os.path.basename(file_path)}")
        self.lbl_status_path.setText(f"File: {file_path}")

        try:
            wb = openpyxl.load_workbook(file_path, read_only=True)
            ws = wb["Traffic Audit Log"] if "Traffic Audit Log" in wb.sheetnames else wb.active
            rows = list(ws.iter_rows(values_only=True))
            wb.close()

            data_rows = rows[1:] if len(rows) > 1 else []
            display_rows = data_rows[-30:] if len(data_rows) > 30 else data_rows

            self.audit_table.setRowCount(0)
            for r_idx, r_vals in enumerate(display_rows):
                self.audit_table.insertRow(r_idx)
                for c_idx in range(min(10, len(r_vals))):
                    val = r_vals[c_idx]
                    val_str = str(val) if val is not None else ""
                    item = QTableWidgetItem(val_str)
                    if c_idx in (2, 3, 4, 5, 6, 7):
                        item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    else:
                        item.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
                    self.audit_table.setItem(r_idx, c_idx, item)

            size_kb = max(1, int(os.path.getsize(file_path) / 1024))
            self.lbl_status_stats.setText(f"Records: {len(data_rows)} rows  |  Size: {size_kb} KB")
            self.audit_table.scrollToBottom()
        except Exception:
            pass

    def append_recent_row(self, p: Dict[str, Any]):
        """Live session append without disk re-reading."""
        table = self.audit_table
        r = table.rowCount()
        table.insertRow(r)

        items = [
            p.get("timestamp_ist", ""),
            p.get("corridor_id", ""),
            str(p.get("active_fleet_count", 0)),
            f"{p.get('density_k', 0.0):.1f}",
            f"{p.get('speed_v', 0.0):.1f}",
            f"{int(p.get('flux_q', 0.0))}",
            f"{p.get('wave_speed_w', 0.0):.1f}",
            f"{p.get('ttg_sec', 0.0):.1f}",
            str(p.get("los_status", p.get("regime", "NOMINAL"))),
            p.get("action_interlock", "NOMINAL")
        ]

        for c, text in enumerate(items):
            item = QTableWidgetItem(text)
            if c in (2, 3, 4, 5, 6, 7):
                item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            else:
                item.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            table.setItem(r, c, item)

        if table.rowCount() > 30:
            table.removeRow(0)

        table.scrollToBottom()

        # Update stats
        if os.path.exists(self.selected_file_path):
            size_kb = max(1, int(os.path.getsize(self.selected_file_path) / 1024))
            self.lbl_status_stats.setText(f"Records: {table.rowCount()} live rows  |  Size: {size_kb} KB")

    def open_selected_in_excel(self) -> bool:
        """Invokes Microsoft Excel on the active audit workbook."""
        if not os.path.exists(self.selected_file_path):
            return False
        try:
            os.startfile(self.selected_file_path)
            self.excel_launch_requested.emit(self.selected_file_path)
            return True
        except Exception as e:
            QMessageBox.warning(self, "Microsoft Excel Launch", f"Failed to launch Excel:\n{e}")
            return False

    def _handle_finalize_session(self):
        archive_path = self.excel_logger.finalize_eod_session()
        if archive_path:
            self.refresh_file_list()
            QMessageBox.information(
                self, "EOD Session Finalized",
                f"Session successfully archived to:\n{os.path.basename(archive_path)}"
            )

    def set_hardware_active(self, active: bool):
        self.hardware_active = active
        if active:
            self.refresh_file_list()
            self.load_file(self.excel_logger.file_path)

