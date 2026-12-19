# app/excel_logger.py
"""
SABRE Live Microsoft Excel Audit Engine
Maintains real-time official traffic audit workbook: data/audit_logs/SABRE_Traffic_Audit.xlsx.
Directly opens in Microsoft Excel via native Windows association.
"""
import os
import sys
import time
import threading
from typing import Dict, Any, Optional
from datetime import datetime

import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

from typing import Optional
from app.path_resolver import get_writable_user_dir, resolve_path

class ExcelAuditLogger:
    """
    Thread-safe Excel telemetry and incident audit logger for SABRE.
    Maintains official government traffic log with standardized column definitions.
    """
    HEADERS = [
        "Timestamp (IST)",
        "Corridor ID",
        "Active Fleet Count",
        "Density K (veh/km)",
        "Space-Mean Speed V (km/h)",
        "Traffic Flux Q (veh/h)",
        "LWR Wave Speed w (km/h)",
        "TTG (s)",
        "LOS Status",
        "Action Interlock"
    ]

    def __init__(self, log_path: Optional[str] = None):
        if log_path is None:
            user_dir = get_writable_user_dir()
            self.file_path = os.path.join(user_dir, "audit_logs", "SABRE_Traffic_Audit.xlsx")
        else:
            self.file_path = os.path.abspath(log_path)
        self.lock = threading.Lock()
        try:
            os.makedirs(os.path.dirname(self.file_path), exist_ok=True)
            self._ensure_workbook()
        except Exception:
            pass

    def _ensure_workbook(self):
        """Initializes Excel workbook with styled headers if not existing."""
        with self.lock:
            if not os.path.exists(self.file_path):
                wb = openpyxl.Workbook()
                ws = wb.active
                ws.title = "Traffic Audit Log"

                header_font = Font(name="Segoe UI", size=10, bold=True, color="FFFFFF")
                header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
                header_align = Alignment(horizontal="center", vertical="center", wrap_text=True)

                thin_border = Border(
                    left=Side(style="thin", color="CBD5E1"),
                    right=Side(style="thin", color="CBD5E1"),
                    top=Side(style="thin", color="CBD5E1"),
                    bottom=Side(style="thin", color="CBD5E1")
                )

                ws.append(self.HEADERS)
                ws.row_dimensions[1].height = 28

                for col_idx in range(1, len(self.HEADERS) + 1):
                    cell = ws.cell(row=1, column=col_idx)
                    cell.font = header_font
                    cell.fill = header_fill
                    cell.alignment = header_align
                    cell.border = thin_border

                col_widths = [22, 26, 18, 20, 24, 22, 24, 14, 16, 32]
                for idx, w in enumerate(col_widths, start=1):
                    ws.column_dimensions[get_column_letter(idx)].width = w

                wb.save(self.file_path)

    def log_telemetry_row(
        self,
        corridor_id: str,
        fleet_count: int,
        density_k: float,
        speed_v: float,
        flux_q: float,
        wave_speed_w: float,
        ttg_sec: float,
        los_status: str,
        action_interlock: str = "NOMINAL"
    ) -> bool:
        """Appends verified telemetry record to the active audit spreadsheet."""
        with self.lock:
            try:
                now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                wb = openpyxl.load_workbook(self.file_path)
                ws = wb["Traffic Audit Log"]

                data_font = Font(name="Segoe UI", size=9)
                data_align_center = Alignment(horizontal="center", vertical="center")
                data_align_right = Alignment(horizontal="right", vertical="center")
                data_align_left = Alignment(horizontal="left", vertical="center")

                thin_border = Border(
                    left=Side(style="thin", color="E2E8F0"),
                    right=Side(style="thin", color="E2E8F0"),
                    top=Side(style="thin", color="E2E8F0"),
                    bottom=Side(style="thin", color="E2E8F0")
                )

                row_idx = ws.max_row + 1
                row_vals = [
                    now_str,
                    corridor_id,
                    fleet_count,
                    round(density_k, 2),
                    round(speed_v, 2),
                    round(flux_q, 1),
                    round(wave_speed_w, 2),
                    round(ttg_sec, 1) if ttg_sec < 999 else "NONE",
                    los_status,
                    action_interlock
                ]
                ws.append(row_vals)
                ws.row_dimensions[row_idx].height = 20

                for col_idx in range(1, len(row_vals) + 1):
                    cell = ws.cell(row=row_idx, column=col_idx)
                    cell.font = data_font
                    cell.border = thin_border
                    if col_idx in [1, 2, 9]:
                        cell.alignment = data_align_center
                    elif col_idx in [3, 4, 5, 6, 7, 8]:
                        cell.alignment = data_align_right
                    else:
                        cell.alignment = data_align_left

                wb.save(self.file_path)
                return True
            except Exception:
                return False

    def open_in_excel(self) -> bool:
        """Launches the official spreadsheet directly inside Microsoft Excel via Windows shell."""
        if not os.path.exists(self.file_path):
            self._ensure_workbook()
        try:
            os.startfile(self.file_path)
            return True, "Launched successfully"
        except Exception as e:
            return False, str(e)

    def read_recent_rows(self, max_rows: int = 30):
        """Reads the last N telemetry records from disk."""
        with self.lock:
            if not os.path.exists(self.file_path):
                return []
            try:
                wb = openpyxl.load_workbook(self.file_path, read_only=True)
                ws = wb["Traffic Audit Log"] if "Traffic Audit Log" in wb.sheetnames else wb.active
                rows = list(ws.iter_rows(values_only=True))
                wb.close()
                if len(rows) <= 1:
                    return []
                data_rows = rows[1:]
                return data_rows[-max_rows:]
            except Exception:
                return []

    def finalize_eod_session(self) -> str:
        """Archives current audit file with date stamp."""
        with self.lock:
            date_str = datetime.now().strftime("%Y_%m_%d")
            archive_name = f"SABRE_Audit_{date_str}.xlsx"
            archive_path = os.path.join(os.path.dirname(self.file_path), archive_name)
            try:
                if os.path.exists(self.file_path):
                    import shutil
                    shutil.copy2(self.file_path, archive_path)
                return archive_path
            except Exception:
                return ""

