# app/traffic_math.py
"""
SABRE Traffic Mathematics & Continuum Mechanics Engine.
Implements:
1. Indo-HCM Passenger Car Unit (PCU) conversions.
2. Harmonic space-mean speed and Lighthill-Whitham-Richards (LWR) kinematic wave theory.
3. 4-point planar perspective homography mapping camera pixel space (u, v) to metric corridor space (x, y).
4. Webster delay-minimization actuated signal cycle and green allocation.
5. Continuum capacity drop and mass-balance metering interlocks.
"""
import math
from typing import Dict, List, Tuple, Optional
import cv2
import numpy as np


INDO_HCM_PCU = {
    "car": 1.0,
    "auto": 0.5,
    "auto_rickshaw": 0.5,
    "autorickshaw": 0.5,
    "bike": 0.2,
    "motorcycle": 0.2,
    "two_wheeler": 0.2,
    "bus": 3.0,
    "truck": 3.0,
}


class PerspectiveHomography:
    """
    Planar 3x3 Perspective Homography Transformer.
    Maps 2D camera image coordinates (u, v) onto real-world ground-plane
    metric corridor coordinates (x, y), eliminating camera foreshortening.
    """
    def __init__(
        self,
        frame_width: int = 1280,
        frame_height: int = 720,
        road_width_m: float = 14.0,
        corridor_depth_m: float = 65.0,
        custom_src_pts: Optional[np.ndarray] = None
    ):
        self.frame_w = float(frame_width)
        self.frame_h = float(frame_height)
        self.road_w = float(road_width_m)
        self.depth_m = float(corridor_depth_m)

        if custom_src_pts is not None and len(custom_src_pts) == 4:
            src = np.array(custom_src_pts, dtype=np.float32)
        else:
            # Canonical Bengaluru pole-mounted CCTV perspective trapezoid
            # Top horizon bounds (narrow far corridor)
            # Bottom horizon bounds (wide near corridor)
            src = np.array([
                [self.frame_w * 0.28, self.frame_h * 0.24],  # Top-Left (Far)
                [self.frame_w * 0.72, self.frame_h * 0.24],  # Top-Right (Far)
                [self.frame_w * 0.95, self.frame_h * 0.92],  # Bottom-Right (Near)
                [self.frame_w * 0.05, self.frame_h * 0.92],  # Bottom-Left (Near)
            ], dtype=np.float32)

        # Destination ground plane in local metric Cartesian coordinates (meters)
        half_w = self.road_w * 0.5
        dst = np.array([
            [-half_w, self.depth_m],  # Top-Left (Far)
            [half_w, self.depth_m],   # Top-Right (Far)
            [half_w, 0.0],            # Bottom-Right (Near)
            [-half_w, 0.0],           # Bottom-Left (Near)
        ], dtype=np.float32)

        self.H = cv2.getPerspectiveTransform(src, dst)
        self.H_inv = cv2.getPerspectiveTransform(dst, src)

    def project_point(self, u: float, v: float) -> Tuple[float, float]:
        """
        Transforms pixel coordinate (u, v) into local metric corridor coordinates (lat_m, long_m).
        Returns:
            lat_m: lateral road offset in meters (-half_w to +half_w)
            long_m: longitudinal road offset in meters (0 to corridor_depth)
        """
        pt = np.array([[[float(u), float(v)]]], dtype=np.float32)
        trans = cv2.perspectiveTransform(pt, self.H)
        lat_m = float(trans[0][0][0])
        long_m = float(trans[0][0][1])
        # Clamp to reasonable corridor envelope
        lat_m = max(-self.road_w * 0.9, min(self.road_w * 0.9, lat_m))
        long_m = max(-5.0, min(self.depth_m + 15.0, long_m))
        return lat_m, long_m

    def project_to_sumo(
        self,
        u: float,
        v: float,
        center_x: float,
        center_y: float,
        heading_deg: float = 45.0
    ) -> Tuple[float, float]:
        """
        Projects camera pixel coordinate (u, v) into absolute SUMO UTM 43N Cartesian space.
        Applies ground-plane homography followed by junction azimuth rotation.
        """
        lat_m, long_m = self.project_point(u, v)
        rad = math.radians(heading_deg)

        # Rotate metric corridor vector by road azimuth
        sumo_x = center_x + lat_m * math.cos(rad) - long_m * math.sin(rad)
        sumo_y = center_y + lat_m * math.sin(rad) + long_m * math.cos(rad)
        return float(sumo_x), float(sumo_y)


def calculate_pcu_load(fleet_counts: Dict[str, int]) -> float:
    """Computes instantaneous Passenger Car Unit (PCU) load across detected vehicle classes."""
    total_pcu = 0.0
    for cls_name, count in fleet_counts.items():
        key = str(cls_name).strip().lower()
        weight = INDO_HCM_PCU.get(key, 1.0)
        total_pcu += float(count) * weight
    return total_pcu


def calculate_space_mean_speed(
    measured_speeds_kmh: List[float],
    speed_limit_kmh: float = 60.0,
) -> float:
    """Computes true harmonic space-mean speed from instantaneous trajectory measurements."""
    if not measured_speeds_kmh:
        return float(speed_limit_kmh)

    valid_speeds = [float(v) for v in measured_speeds_kmh if v is not None and v > 0.5]
    if not valid_speeds:
        return float(speed_limit_kmh)

    n = len(valid_speeds)
    harmonic_sum = sum(1.0 / v for v in valid_speeds)
    if harmonic_sum <= 0.0:
        return float(speed_limit_kmh)

    return float(n) / harmonic_sum


def calculate_real_density_and_flux(
    total_pcu: float,
    segment_length_m: float,
    space_mean_speed_kmh: float,
) -> Tuple[float, float]:
    """Calculates density k (PCU/km) and flux q (PCU/h) along corridor segment."""
    segment_km = max(0.001, float(segment_length_m) / 1000.0)
    density_k = float(total_pcu) / segment_km
    flux_q = density_k * float(space_mean_speed_kmh)
    return density_k, flux_q


def calculate_lwr_wave_speed(
    q_curr: float,
    q_prev: float,
    k_curr: float,
    k_prev: float,
) -> float:
    """Computes Lighthill-Whitham-Richards (LWR) shockwave speed w = delta_q / delta_k."""
    delta_k = float(k_curr) - float(k_prev)
    if abs(delta_k) < 0.01:
        return 0.0
    delta_q = float(q_curr) - float(q_prev)
    return delta_q / delta_k


def calculate_webster_optimal_cycle(
    phase_pcu_demands: List[float],
    saturation_flow_pcu_per_hr: float = 1800.0,
    lost_time_per_phase_sec: float = 4.0,
    min_cycle_sec: float = 45.0,
    max_cycle_sec: float = 120.0
) -> Tuple[float, List[float]]:
    """
    Computes Webster Delay-Minimization optimal cycle length and green splits:
    C_opt = (1.5 * L + 5) / (1 - Y)
    g_i = (y_i / Y) * (C_opt - L)
    Returns:
        optimal_cycle_sec, phase_green_splits_sec
    """
    num_phases = max(1, len(phase_pcu_demands))
    total_lost_time = float(num_phases) * float(lost_time_per_phase_sec)

    # Compute flow ratios y_i = q_i / s_i
    y_ratios = []
    for demand in phase_pcu_demands:
        # Convert instantaneous PCU queue into hourly equivalent rate
        hourly_rate = max(100.0, float(demand) * 60.0)
        y_i = min(0.45, hourly_rate / float(saturation_flow_pcu_per_hr))
        y_ratios.append(y_i)

    y_total = sum(y_ratios)
    if y_total >= 0.92:
        y_total = 0.92

    # Webster formula
    c_opt = (1.5 * total_lost_time + 5.0) / max(0.08, 1.0 - y_total)
    c_opt = max(min_cycle_sec, min(max_cycle_sec, c_opt))

    effective_green = c_opt - total_lost_time
    green_splits = []
    for y_i in y_ratios:
        g_i = max(10.0, (y_i / max(0.01, y_total)) * effective_green)
        green_splits.append(round(g_i, 1))

    return round(c_opt, 1), green_splits


def calculate_mass_balance_metering(
    current_vehicles: float,
    k_crit: float,
    segment_length_m: float,
    measured_outflow_rate_per_sec: float,
) -> float:
    """Calculates mass-balance hold seconds needed to prevent corridor breakdown."""
    segment_km = float(segment_length_m) / 1000.0
    n_crit = float(k_crit) * segment_km
    delta_n_excess = max(0.0, float(current_vehicles) - n_crit)

    if delta_n_excess <= 0.0:
        return 0.0

    safe_outflow = max(0.1, float(measured_outflow_rate_per_sec))
    t_hold = delta_n_excess / safe_outflow
    return t_hold


def evaluate_capacity_regime(density_k: float, k_crit: float) -> str:
    """Classifies corridor flow regime based on continuum density."""
    k = float(density_k)
    kc = float(k_crit)
    if k < (0.5 * kc):
        return "FREE_FLOW"
    elif k <= kc:
        return "CAPACITY_FLOW"
    elif k <= (1.5 * kc):
        return "CAPACITY_DROP_ACTIVE"
    else:
        return "GRIDLOCK"


def calculate_recovery_times(hold_sec: float) -> Tuple[float, float]:
    """Calculates recovery minutes under active metering vs unmitigated congestion."""
    h = max(0.0, float(hold_sec))
    metered_min = max(1.0, round((h * 1.5) / 60.0, 1))
    unmitigated_min = max(4.0, round(metered_min * 4.0, 1))
    return metered_min, unmitigated_min
