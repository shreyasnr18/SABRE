# app/analytics_view.py
"""
SABRE Temporal Analytics View
Dual synchronized time-series plots for real-time multimodal traffic telemetry.
Graph 1: Multimodal Fleet Volume Stream (last 60 seconds).
Graph 2: Spatial Density and Kinematic Flow Regimes (dynamic LWR thresholds).
"""
import os
import sys
from typing import List, Dict, Any, Optional
from collections import deque

from PySide6.QtCore import Qt, QPointF, QRectF
from PySide6.QtGui import (
    QFont, QColor, QPainter, QPen, QBrush, QPainterPath
)
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QGroupBox, QFrame, QSizePolicy
)

from app.network_parser import parse_corridor_geometry, CorridorGeometry


class FleetVolumePlotWidget(QWidget):
    """
    Graph 1: Multimodal Fleet Volume Stream.
    Plots rolling 60-second time series of vehicle classes:
    Total (White), Cars (Cyan), Bikes (Royal Blue), Autos (Yellow),
    Buses (Bright Red), Trucks (Slate Gray).
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(200)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self.time_history = deque(maxlen=60)
        self.total_history = deque(maxlen=60)
        self.car_history = deque(maxlen=60)
        self.bike_history = deque(maxlen=60)
        self.auto_history = deque(maxlen=60)
        self.bus_history = deque(maxlen=60)
        self.truck_history = deque(maxlen=60)

    def clear(self):
        self.time_history.clear()
        self.total_history.clear()
        self.car_history.clear()
        self.bike_history.clear()
        self.auto_history.clear()
        self.bus_history.clear()
        self.truck_history.clear()
        self.update()

    def add_point(self, t_sec: float, total: int, car: int, bike: int, auto: int, bus: int, truck: int):
        self.time_history.append(float(t_sec))
        self.total_history.append(int(total))
        self.car_history.append(int(car))
        self.bike_history.append(int(bike))
        self.auto_history.append(int(auto))
        self.bus_history.append(int(bus))
        self.truck_history.append(int(truck))
        self.update()

    def get_point_count(self) -> int:
        return len(self.time_history)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        w = self.width()
        h = self.height()
        pad_l, pad_r, pad_t, pad_b = 50, 150, 24, 30
        pw = max(10, w - pad_l - pad_r)
        ph = max(10, h - pad_t - pad_b)

        # High-contrast dark viewport canvas
        painter.fillRect(0, 0, w, h, QColor("#0B132B"))

        # Frame border
        painter.setPen(QPen(QColor("#1E293B"), 1))
        painter.drawRect(0, 0, w - 1, h - 1)

        # Plot bounding area
        plot_rect = QRectF(pad_l, pad_t, pw, ph)
        painter.fillRect(plot_rect, QColor("#0F172A"))
        painter.setPen(QPen(QColor("#334155"), 1))
        painter.drawRect(plot_rect)

        # Calculate Y scale (max volume seen or min 10)
        all_vals = list(self.total_history) if self.total_history else [0]
        max_y = max(10, max(all_vals) + 2)

        # Time range: rolling 60 seconds
        if self.time_history:
            t_max = self.time_history[-1]
            t_min = max(0.0, t_max - 60.0)
        else:
            t_min, t_max = 0.0, 60.0

        t_span = max(1.0, t_max - t_min)

        def map_pt(t, y):
            sx = pad_l + ((t - t_min) / t_span) * pw
            sy = pad_t + ph - (float(y) / float(max_y)) * ph
            return QPointF(sx, sy)

        # Grid lines
        painter.setPen(QPen(QColor("#1E293B"), 1, Qt.PenStyle.DashLine))
        for step in range(1, 5):
            y_val = (max_y / 4.0) * step
            gy = pad_t + ph - (y_val / float(max_y)) * ph
            painter.drawLine(QPointF(pad_l, gy), QPointF(pad_l + pw, gy))

            painter.setFont(QFont("Segoe UI", 8))
            painter.setPen(QColor("#64748B"))
            painter.drawText(QRectF(pad_l - 45, gy - 8, 40, 16), Qt.AlignmentFlag.AlignRight, f"{int(y_val)}")
            painter.setPen(QPen(QColor("#1E293B"), 1, Qt.PenStyle.DashLine))

        for step in range(0, 5):
            t_val = t_min + (t_span / 4.0) * step
            gx = pad_l + ((t_val - t_min) / t_span) * pw
            painter.drawLine(QPointF(gx, pad_t), QPointF(gx, pad_t + ph))

            painter.setFont(QFont("Segoe UI", 8))
            painter.setPen(QColor("#64748B"))
            painter.drawText(QRectF(gx - 25, pad_t + ph + 6, 50, 16), Qt.AlignmentFlag.AlignCenter, f"{t_val:.0f}s")
            painter.setPen(QPen(QColor("#1E293B"), 1, Qt.PenStyle.DashLine))

        # Helper to draw a line series
        def draw_series(history, color, width, is_solid=True):
            if len(self.time_history) < 2:
                return
            path = QPainterPath()
            started = False
            for t, val in zip(self.time_history, history):
                pt = map_pt(t, val)
                if not started:
                    path.moveTo(pt)
                    started = True
                else:
                    path.lineTo(pt)
            pen_style = Qt.PenStyle.SolidLine if is_solid else Qt.PenStyle.DashLine
            painter.setPen(QPen(QColor(color), width, pen_style))
            painter.drawPath(path)

        # Draw series in stacked visibility order
        draw_series(self.truck_history, "#94A3B8", 1.5)  # Slate Gray
        draw_series(self.bus_history, "#EF4444", 1.5)    # Bright Red
        draw_series(self.auto_history, "#EAB308", 1.5)   # Yellow
        draw_series(self.bike_history, "#3B82F6", 1.5)   # Royal Blue
        draw_series(self.car_history, "#06B6D4", 1.5)    # Cyan
        draw_series(self.total_history, "#FFFFFF", 2.2)  # Solid White

        # Axis Titles
        painter.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
        painter.setPen(QColor("#94A3B8"))
        painter.drawText(pad_l, pad_t - 8, "FLEET COUNT (VEHICLES)")
        painter.drawText(int(pad_l + pw - 65), int(pad_t + ph + 24), "ELAPSED (s)")

        # Legend in upper-right corner
        leg_x = pad_l + pw + 12
        leg_y = pad_t + 6

        legend_items = [
            ("Total Fleet", "#FFFFFF"),
            ("Cars", "#06B6D4"),
            ("Two-Wheelers", "#3B82F6"),
            ("Auto Rickshaws", "#EAB308"),
            ("City Buses", "#EF4444"),
            ("Commercial Trucks", "#94A3B8"),
        ]

        painter.setFont(QFont("Segoe UI", 8))
        for idx, (label, color) in enumerate(legend_items):
            iy = leg_y + idx * 22
            painter.fillRect(int(leg_x), int(iy + 4), 14, 4, QColor(color))
            painter.setPen(QColor("#E2E8F0"))
            painter.drawText(int(leg_x + 20), int(iy + 11), label)

        # Current total readout
        cur_total = self.total_history[-1] if self.total_history else 0
        painter.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        painter.setPen(QColor("#38BDF8"))
        painter.drawText(int(leg_x), int(leg_y + len(legend_items) * 22 + 18), f"Active: {cur_total} veh")


class SpatialDensityPlotWidget(QWidget):
    """
    Graph 2: Spatial Density and Flow Regime.
    Synchronized 60-second timeline.
    Dynamic regime threshold zones based on K_crit and K_jam from app/network_parser.py:
    - Free-Flow Zone: 0 to 0.5 * K_crit (Subtle green)
    - Capacity Flow Zone: 0.5 * K_crit to K_crit (Subtle yellow/amber)
    - Capacity Breakdown Zone: K > K_crit (Subtle red)
    Measured Density: High-contrast Magenta/White curve.
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(200)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self.k_crit = 181.82
        self.k_jam = 363.64

        self.time_history = deque(maxlen=60)
        self.density_history = deque(maxlen=60)
        self.breakdown_active = False

    def set_corridor_geometry(self, geom: CorridorGeometry):
        self.k_crit = float(geom.k_crit)
        self.k_jam = float(geom.k_jam)
        self.update()

    def clear(self):
        self.time_history.clear()
        self.density_history.clear()
        self.breakdown_active = False
        self.update()

    def add_point(self, t_sec: float, density_k: float):
        self.time_history.append(float(t_sec))
        self.density_history.append(float(density_k))
        self.breakdown_active = float(density_k) > self.k_crit
        self.update()

    def get_point_count(self) -> int:
        return len(self.time_history)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        w = self.width()
        h = self.height()
        pad_l, pad_r, pad_t, pad_b = 50, 150, 24, 30
        pw = max(10, w - pad_l - pad_r)
        ph = max(10, h - pad_t - pad_b)

        # High-contrast dark viewport canvas
        painter.fillRect(0, 0, w, h, QColor("#0B132B"))

        # Frame border
        painter.setPen(QPen(QColor("#1E293B"), 1))
        painter.drawRect(0, 0, w - 1, h - 1)

        # Max Y bound: K_jam or max seen
        all_vals = list(self.density_history) if self.density_history else [0.0]
        max_y = max(self.k_jam, max(all_vals) * 1.1)

        # Time range: rolling 60 seconds
        if self.time_history:
            t_max = self.time_history[-1]
            t_min = max(0.0, t_max - 60.0)
        else:
            t_min, t_max = 0.0, 60.0

        t_span = max(1.0, t_max - t_min)

        def map_y(k_val):
            return pad_t + ph - (float(k_val) / float(max_y)) * ph

        def map_pt(t, k_val):
            sx = pad_l + ((t - t_min) / t_span) * pw
            sy = map_y(k_val)
            return QPointF(sx, sy)

        # 1. Background Regime Color Bands
        y_0 = pad_t + ph
        y_half_crit = map_y(0.5 * self.k_crit)
        y_crit = map_y(self.k_crit)
        y_top = pad_t

        # Free-Flow Zone: 0 to 0.5 * K_crit (Subtle green)
        painter.fillRect(QRectF(pad_l, y_half_crit, pw, y_0 - y_half_crit), QColor(22, 101, 52, 45))

        # Capacity Flow Zone: 0.5 * K_crit to K_crit (Subtle amber/yellow)
        painter.fillRect(QRectF(pad_l, y_crit, pw, y_half_crit - y_crit), QColor(202, 138, 4, 50))

        # Capacity Breakdown Zone: K > K_crit (Subtle red)
        painter.fillRect(QRectF(pad_l, y_top, pw, y_crit - y_top), QColor(220, 38, 38, 60))

        # Plot bounding border
        plot_rect = QRectF(pad_l, pad_t, pw, ph)
        painter.setPen(QPen(QColor("#334155"), 1))
        painter.drawRect(plot_rect)

        # Threshold Lines: 0.5 * K_crit and K_crit
        pen_half = QPen(QColor("#EAB308"), 1.2, Qt.PenStyle.DashLine)
        painter.setPen(pen_half)
        painter.drawLine(QPointF(pad_l, y_half_crit), QPointF(pad_l + pw, y_half_crit))

        pen_crit = QPen(QColor("#EF4444"), 1.5, Qt.PenStyle.DashLine)
        painter.setPen(pen_crit)
        painter.drawLine(QPointF(pad_l, y_crit), QPointF(pad_l + pw, y_crit))

        # Time grid lines
        painter.setPen(QPen(QColor("#1E293B"), 1, Qt.PenStyle.DashLine))
        for step in range(0, 5):
            t_val = t_min + (t_span / 4.0) * step
            gx = pad_l + ((t_val - t_min) / t_span) * pw
            painter.drawLine(QPointF(gx, pad_t), QPointF(gx, pad_t + ph))

            painter.setFont(QFont("Segoe UI", 8))
            painter.setPen(QColor("#64748B"))
            painter.drawText(QRectF(gx - 25, pad_t + ph + 6, 50, 16), Qt.AlignmentFlag.AlignCenter, f"{t_val:.0f}s")
            painter.setPen(QPen(QColor("#1E293B"), 1, Qt.PenStyle.DashLine))

        # Y-axis labels
        painter.setFont(QFont("Segoe UI", 8))
        painter.setPen(QColor("#64748B"))
        painter.drawText(QRectF(pad_l - 45, y_0 - 8, 40, 16), Qt.AlignmentFlag.AlignRight, "0")
        painter.setPen(QColor("#EAB308"))
        painter.drawText(QRectF(pad_l - 45, y_half_crit - 8, 40, 16), Qt.AlignmentFlag.AlignRight, f"{int(0.5 * self.k_crit)}")
        painter.setPen(QColor("#EF4444"))
        painter.drawText(QRectF(pad_l - 45, y_crit - 8, 40, 16), Qt.AlignmentFlag.AlignRight, f"{int(self.k_crit)}")

        # 2. Measured Density Curve: High-contrast Magenta/White
        if len(self.time_history) >= 2:
            path = QPainterPath()
            started = False
            for t, k_val in zip(self.time_history, self.density_history):
                pt = map_pt(t, k_val)
                if not started:
                    path.moveTo(pt)
                    started = True
                else:
                    path.lineTo(pt)

            # Outer glow / halo
            painter.setPen(QPen(QColor(236, 72, 153, 90), 4.0))
            painter.drawPath(path)

            # Core sharp line
            painter.setPen(QPen(QColor("#F472B6"), 2.2, Qt.PenStyle.SolidLine))
            painter.drawPath(path)

        # Axis Titles
        painter.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
        painter.setPen(QColor("#94A3B8"))
        painter.drawText(pad_l, pad_t - 8, "SPATIAL DENSITY K (VEH/KM)")
        painter.drawText(int(pad_l + pw - 65), int(pad_t + ph + 24), "ELAPSED (s)")

        # Legend and Regime Status in right panel
        leg_x = pad_l + pw + 12
        leg_y = pad_t + 6

        painter.setFont(QFont("Segoe UI", 8))
        regimes = [
            ("Breakdown Zone", "#DC2626"),
            ("Capacity Flow", "#CA8A04"),
            ("Free-Flow Zone", "#16A34A"),
            ("K_crit Threshold", "#EF4444"),
            ("Measured Density", "#F472B6"),
        ]

        for idx, (label, color) in enumerate(regimes):
            iy = leg_y + idx * 22
            painter.fillRect(int(leg_x), int(iy + 4), 14, 4, QColor(color))
            painter.setPen(QColor("#E2E8F0"))
            painter.drawText(int(leg_x + 20), int(iy + 11), label)

        # Active Density readout
        cur_k = self.density_history[-1] if self.density_history else 0.0
        painter.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        k_color = "#EF4444" if cur_k > self.k_crit else ("#EAB308" if cur_k > (0.5 * self.k_crit) else "#22C55E")
        painter.setPen(QColor(k_color))
        painter.drawText(int(leg_x), int(leg_y + len(regimes) * 22 + 18), f"Active K: {cur_k:.1f} v/km")

        # Visual alert label if active density exceeds K_crit
        if self.breakdown_active:
            alert_text = "REGIME: CAPACITY BREAKDOWN ACTIVE"
            painter.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
            banner_rect = QRectF(pad_l + 10, pad_t + 10, 310, 26)
            painter.fillRect(banner_rect, QColor(220, 38, 38, 220))
            painter.setPen(QPen(QColor("#FFFFFF"), 1.2))
            painter.drawRect(banner_rect)
            painter.setPen(QColor("#FFFFFF"))
            painter.drawText(banner_rect, Qt.AlignmentFlag.AlignCenter, alert_text)


class TemporalAnalyticsView(QWidget):
    """
    Dedicated Temporal Analytics View containing:
    1. Multimodal Fleet Volume Stream (Top Plot)
    2. Spatial Density and Flow Regime (Bottom Plot)
    Synchronized along a shared 60-second scrolling timeline.
    """
    def __init__(self, parent=None):
        super().__init__(parent)

        self.corridor_geom = parse_corridor_geometry()

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(6, 6, 6, 6)
        main_layout.setSpacing(6)

        # Group Box 1: Fleet Volume Stream
        self.gb_fleet = QGroupBox("Multimodal Fleet Volume Stream (Last 60 Seconds)", self)
        self.gb_fleet.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        layout_fleet = QVBoxLayout(self.gb_fleet)
        layout_fleet.setContentsMargins(4, 8, 4, 4)

        self.fleet_plot = FleetVolumePlotWidget(self.gb_fleet)
        layout_fleet.addWidget(self.fleet_plot)
        main_layout.addWidget(self.gb_fleet, stretch=1)

        # Group Box 2: Spatial Density and Flow Regime
        self.gb_density = QGroupBox("Spatial Density && Kinematic Flow Regimes (LWR Continuum)", self)
        self.gb_density.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        layout_density = QVBoxLayout(self.gb_density)
        layout_density.setContentsMargins(4, 8, 4, 4)

        self.density_plot = SpatialDensityPlotWidget(self.gb_density)
        self.density_plot.set_corridor_geometry(self.corridor_geom)
        layout_density.addWidget(self.density_plot)
        main_layout.addWidget(self.gb_density, stretch=1)

        self.elapsed_sec = 0.0

    def set_corridor_geometry(self, geom: CorridorGeometry):
        self.corridor_geom = geom
        self.density_plot.set_corridor_geometry(geom)

    def clear_buffers(self):
        """Clears all historical plot points and resets timeline."""
        self.elapsed_sec = 0.0
        self.fleet_plot.clear()
        self.density_plot.clear()

    def push_telemetry(self, payload: Dict[str, Any]):
        """Pushes real telemetry record into both synchronized graphs."""
        self.elapsed_sec += 1.0
        t_cur = self.elapsed_sec

        fleet_counts = payload.get("fleet_counts", {})
        total_veh = int(payload.get("active_fleet_count", 0))
        car = int(fleet_counts.get("car", 0))
        bike = int(fleet_counts.get("bike", 0))
        auto = int(fleet_counts.get("auto", 0))
        bus = int(fleet_counts.get("bus", 0))
        truck = int(fleet_counts.get("truck", 0))

        density_k = float(payload.get("density_k", 0.0))

        # Push to Graph 1
        self.fleet_plot.add_point(t_cur, total_veh, car, bike, auto, bus, truck)

        # Push to Graph 2
        self.density_plot.add_point(t_cur, density_k)

