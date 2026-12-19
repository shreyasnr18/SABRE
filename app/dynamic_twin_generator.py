# app/dynamic_twin_generator.py
"""
SABRE Procedural Road Network Synthesizer and Dynamic 2D Digital Twin Engine.
Procedurally extracts scene geometry from uploaded video footage and compiles
tailored SUMO .net.xml networks on the fly using SUMO built-in netconvert.
"""
import os
import sys
import math
import time
import shutil
import subprocess
from typing import Tuple, Dict, Any, Optional

import cv2
import numpy as np

try:
    import sumolib
    SUMOLIB_AVAILABLE = True
except ImportError:
    SUMOLIB_AVAILABLE = False


TOPOLOGY_ONE_WAY = "ONE_WAY_CORRIDOR"
TOPOLOGY_TWO_WAY = "TWO_WAY_ARTERY"
TOPOLOGY_FOUR_WAY = "FOUR_WAY_JUNCTION"
TOPOLOGY_T_MERGE = "T_JUNCTION_MERGE"
TOPOLOGY_METRO = "ELEVATED_METRO_CORRIDOR"

ALL_TOPOLOGIES = [
    TOPOLOGY_ONE_WAY,
    TOPOLOGY_TWO_WAY,
    TOPOLOGY_FOUR_WAY,
    TOPOLOGY_T_MERGE,
    TOPOLOGY_METRO,
]


def find_netconvert_binary() -> str:
    """Discovers SUMO netconvert executable across system paths."""
    if SUMOLIB_AVAILABLE:
        try:
            nc_bin = sumolib.checkBinary("netconvert")
            if nc_bin and os.path.exists(nc_bin):
                return nc_bin
        except Exception:
            pass

    # Standard Windows and Linux installation locations
    candidates = [
        r"C:\Program Files (x86)\SUMO\bin\netconvert.exe",
        r"C:\Program Files\SUMO\bin\netconvert.exe",
        os.path.join(os.environ.get("SUMO_HOME", ""), "bin", "netconvert.exe"),
        shutil.which("netconvert") or "",
    ]
    for cand in candidates:
        if cand and os.path.exists(cand):
            return cand

    raise FileNotFoundError("SUMO netconvert binary not found on host system.")


def classify_video_topology(video_path: str, max_frames: int = 40) -> Tuple[str, int, Dict[str, Any]]:
    """
    Analyzes initial optical frames and trajectory motion vectors to classify scene geometry:
    - ONE_WAY_CORRIDOR: Unidirectional flow across 1 to 3 lanes.
    - TWO_WAY_ARTERY: Opposing directional trajectories separated by a median.
    - FOUR_WAY_JUNCTION: Cross-directional intersecting trajectories.
    - T_JUNCTION_MERGE: Main corridor with merging slip-road.
    - ELEVATED_METRO_CORRIDOR: Dual carriageway with central metro pillars.
    """
    if not os.path.exists(video_path):
        return TOPOLOGY_T_MERGE, 2, {"error": "Video file not found", "confidence": 0.5}

    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        return TOPOLOGY_T_MERGE, 2, {"error": "Failed to open video", "confidence": 0.5}

    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 1280)
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 720)
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 100)

    # Fast downsampled optical flow at 480x270 to ensure instant loading (< 0.1s even on 4K footage)
    sample_w, sample_h = 480, 270
    frames = []
    max_samples = min(15, total_frames)
    for _ in range(max_samples):
        ret, frame = cap.read()
        if not ret or frame is None:
            break
        small = cv2.resize(frame, (sample_w, sample_h), interpolation=cv2.INTER_NEAREST)
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        frames.append(gray)
    cap.release()

    if len(frames) < 3:
        return TOPOLOGY_T_MERGE, 2, {"frames_analyzed": len(frames), "confidence": 0.5}

    # Extract Good Features to Track on the first downscaled frame
    pts0 = cv2.goodFeaturesToTrack(
        frames[0], maxCorners=120, qualityLevel=0.02, minDistance=8
    )

    if pts0 is None or len(pts0) < 10:
        return TOPOLOGY_T_MERGE, 2, {"features_count": 0, "confidence": 0.6}

    # Track feature displacements over sampled frames
    tracked_vectors = []
    p_curr = pts0
    prev_gray = frames[0]

    step_interval = max(1, int(len(frames) / 8))
    for f_idx in range(step_interval, len(frames), step_interval):
        cur_gray = frames[f_idx]
        p_next, st, _ = cv2.calcOpticalFlowPyrLK(
            prev_gray, cur_gray, p_curr, None, winSize=(21, 21), maxLevel=3
        )
        if p_next is not None and st is not None:
            good_prev = p_curr[st == 1]
            good_next = p_next[st == 1]
            for pt_a, pt_b in zip(good_prev, good_next):
                dx = pt_b[0] - pt_a[0]
                dy = pt_b[1] - pt_a[1]
                dist = math.hypot(dx, dy)
                if 2.0 < dist < 120.0:
                    tracked_vectors.append({
                        "x": float(pt_a[0]),
                        "y": float(pt_a[1]),
                        "dx": float(dx),
                        "dy": float(dy),
                        "angle": math.degrees(math.atan2(dy, dx)),
                        "speed": float(dist),
                    })
            p_curr = good_next.reshape(-1, 1, 2)
            prev_gray = cur_gray

    if len(tracked_vectors) < 10:
        return TOPOLOGY_T_MERGE, 2, {"vector_count": len(tracked_vectors), "confidence": 0.6}

    # Geometric vector distribution analysis
    dx_vals = [v["dx"] for v in tracked_vectors]
    dy_vals = [v["dy"] for v in tracked_vectors]
    x_coords = [v["x"] for v in tracked_vectors]
    y_coords = [v["y"] for v in tracked_vectors]

    mean_dx = float(np.mean(dx_vals))
    mean_dy = float(np.mean(dy_vals))
    std_dx = float(np.std(dx_vals))
    std_dy = float(np.std(dy_vals))

    # Test 1: Cross-directional intersection (FOUR_WAY_JUNCTION)
    # Significant horizontal motion (dx) AND significant vertical motion (dy)
    horizontal_count = sum(1 for v in tracked_vectors if abs(v["dx"]) > 2.0 * abs(v["dy"]))
    vertical_count = sum(1 for v in tracked_vectors if abs(v["dy"]) > 1.8 * abs(v["dx"]))
    is_four_way = (horizontal_count > 0.20 * len(tracked_vectors) and
                   vertical_count > 0.25 * len(tracked_vectors))

    # Test 2: Opposing directional flow (TWO_WAY_ARTERY vs ELEVATED_METRO_CORRIDOR)
    positive_dy = sum(1 for v in tracked_vectors if v["dy"] > 2.5)
    negative_dy = sum(1 for v in tracked_vectors if v["dy"] < -2.5)
    is_bi_directional = (positive_dy > 0.20 * len(tracked_vectors) and
                         negative_dy > 0.20 * len(tracked_vectors))

    # Check for central median barrier or pillar structure (ELEVATED_METRO_CORRIDOR)
    mid_x_low = width * 0.42
    mid_x_high = width * 0.58
    center_vectors = sum(1 for v in tracked_vectors if mid_x_low <= v["x"] <= mid_x_high)
    is_metro_median = is_bi_directional and (center_vectors < 0.10 * len(tracked_vectors))

    # Test 3: Side slip-road merge (T_JUNCTION_MERGE)
    # Primary vertical corridor with a cluster of diagonal trajectories merging in
    diagonal_merge_count = sum(
        1 for v in tracked_vectors
        if 20.0 < abs(v["angle"]) < 70.0 and v["x"] > width * 0.50
    )
    is_t_junction = (diagonal_merge_count > 0.12 * len(tracked_vectors) and
                     not is_four_way and not is_bi_directional)

    # Classify topology
    if is_four_way:
        topology = TOPOLOGY_FOUR_WAY
    elif is_metro_median:
        topology = TOPOLOGY_METRO
    elif is_bi_directional:
        topology = TOPOLOGY_TWO_WAY
    elif is_t_junction:
        topology = TOPOLOGY_T_MERGE
    else:
        topology = TOPOLOGY_ONE_WAY

    # Estimate lane count based on lateral spread of motion across road width
    road_x_span = max(x_coords) - min(x_coords)
    lane_width_est_px = width * 0.16
    detected_lanes = max(1, min(4, int(round(road_x_span / max(1.0, lane_width_est_px)))))

    # Default to 2 lanes for standard urban Bengaluru arterial corridors
    if detected_lanes < 2 and topology in [TOPOLOGY_T_MERGE, TOPOLOGY_METRO, TOPOLOGY_TWO_WAY]:
        detected_lanes = 2

    metadata = {
        "video_path": video_path,
        "width": width,
        "height": height,
        "fps": fps,
        "total_frames": total_frames,
        "vectors_analyzed": len(tracked_vectors),
        "mean_dx": round(mean_dx, 2),
        "mean_dy": round(mean_dy, 2),
        "std_dx": round(std_dx, 2),
        "std_dy": round(std_dy, 2),
        "detected_lanes": detected_lanes,
        "topology_type": topology,
    }

    return topology, detected_lanes, metadata


def compute_homography_matrix(
    topology_type: str, img_w: int = 1280, img_h: int = 720
) -> np.ndarray:
    """
    Computes 3x3 planar perspective homography matrix mapping image pixel
    coordinates (x, y) to metric SUMO road network coordinates (X, Y).
    """
    w = float(img_w)
    h = float(img_h)

    # Perspective camera trapezoid on image plane
    src_pts = np.float32([
        [w * 0.25, h * 0.20],  # Top-left (horizon)
        [w * 0.75, h * 0.20],  # Top-right (horizon)
        [w * 0.92, h * 0.95],  # Bottom-right (foreground)
        [w * 0.08, h * 0.95],  # Bottom-left (foreground)
    ])

    if topology_type == TOPOLOGY_FOUR_WAY:
        # 4-way cross intersection: centered at (0, 0)
        dst_pts = np.float32([
            [-15.0, 45.0],
            [15.0, 45.0],
            [18.0, -45.0],
            [-18.0, -45.0],
        ])
    elif topology_type == TOPOLOGY_METRO:
        # Elevated metro corridor: dual carriageway with 3m median
        dst_pts = np.float32([
            [-10.0, 85.0],
            [10.0, 85.0],
            [12.0, -15.0],
            [-12.0, -15.0],
        ])
    elif topology_type == TOPOLOGY_TWO_WAY:
        # Two-way artery
        dst_pts = np.float32([
            [-8.0, 85.0],
            [8.0, 85.0],
            [9.0, -15.0],
            [-9.0, -15.0],
        ])
    elif topology_type == TOPOLOGY_T_MERGE:
        # T-junction with right slip-road
        dst_pts = np.float32([
            [-3.5, 85.0],
            [12.0, 85.0],
            [22.0, -15.0],
            [-3.5, -15.0],
        ])
    else:
        # One-way corridor
        dst_pts = np.float32([
            [-4.0, 85.0],
            [4.0, 85.0],
            [5.0, -15.0],
            [-5.0, -15.0],
        ])

    matrix, _ = cv2.findHomography(src_pts, dst_pts)
    return matrix


def build_network_spec(topology_type: str, detected_lanes: int = 2) -> Dict[str, str]:
    """
    Procedurally constructs XML declarations for:
    - dynamic.nod.xml (nodes)
    - dynamic.edg.xml (edges)
    - dynamic.typ.xml (types)
    - dynamic.rou.xml (vehicle types and routes)
    """
    lanes = max(1, min(4, int(detected_lanes)))

    typ_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<types>\n'
        '    <type id="urban.motorway" priority="3" numLanes="3" speed="30.0" friction="0.85"/>\n'
        '    <type id="urban.arterial" priority="2" numLanes="2" speed="22.22" friction="0.80"/>\n'
        '    <type id="urban.slip" priority="1" numLanes="1" speed="16.67" friction="0.75"/>\n'
        '    <type id="urban.local" priority="1" numLanes="1" speed="13.89" friction="0.70"/>\n'
        '</types>\n'
    )

    if topology_type == TOPOLOGY_FOUR_WAY:
        nod_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<nodes>\n'
            '    <node id="node_center" x="0.0" y="0.0" type="traffic_light"/>\n'
            '    <node id="node_south" x="0.0" y="-60.0" type="priority"/>\n'
            '    <node id="node_north" x="0.0" y="60.0" type="priority"/>\n'
            '    <node id="node_west" x="-60.0" y="0.0" type="priority"/>\n'
            '    <node id="node_east" x="60.0" y="0.0" type="priority"/>\n'
            '</nodes>\n'
        )
        edg_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<edges>\n'
            f'    <edge id="edge_s_in" from="node_south" to="node_center" priority="2" numLanes="{lanes}" speed="20.0" width="3.25"/>\n'
            f'    <edge id="edge_s_out" from="node_center" to="node_south" priority="2" numLanes="{lanes}" speed="20.0" width="3.25"/>\n'
            f'    <edge id="edge_n_in" from="node_north" to="node_center" priority="2" numLanes="{lanes}" speed="20.0" width="3.25"/>\n'
            f'    <edge id="edge_n_out" from="node_center" to="node_north" priority="2" numLanes="{lanes}" speed="20.0" width="3.25"/>\n'
            f'    <edge id="edge_w_in" from="node_west" to="node_center" priority="2" numLanes="{lanes}" speed="20.0" width="3.25"/>\n'
            f'    <edge id="edge_w_out" from="node_center" to="node_west" priority="2" numLanes="{lanes}" speed="20.0" width="3.25"/>\n'
            f'    <edge id="edge_e_in" from="node_east" to="node_center" priority="2" numLanes="{lanes}" speed="20.0" width="3.25"/>\n'
            f'    <edge id="edge_e_out" from="node_center" to="node_east" priority="2" numLanes="{lanes}" speed="20.0" width="3.25"/>\n'
            '</edges>\n'
        )
        rou_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<routes>\n'
            '    <vType id="auto" length="2.8" width="1.3" maxSpeed="13.9" accel="1.8" decel="3.5" minGap="0.8" color="1,1,0" vClass="delivery"/>\n'
            '    <vType id="bike" length="1.9" width="0.8" maxSpeed="16.6" accel="2.5" decel="4.5" minGap="0.5" color="0,0.5,1" vClass="motorcycle"/>\n'
            '    <vType id="car" length="4.5" width="1.8" maxSpeed="20.0" accel="2.2" decel="4.0" minGap="1.0" color="0.9,0.9,0.9" vClass="passenger"/>\n'
            '    <vType id="bus" length="11.5" width="2.6" maxSpeed="13.0" accel="1.2" decel="2.2" minGap="1.5" color="1,0,0" vClass="bus"/>\n'
            '    <vType id="truck" length="9.5" width="2.5" maxSpeed="12.0" accel="1.0" decel="2.0" minGap="1.5" color="0.7,0.3,0.9" vClass="truck"/>\n'
            '    <route id="route_sn" edges="edge_s_in edge_n_out"/>\n'
            '    <route id="route_ns" edges="edge_n_in edge_s_out"/>\n'
            '    <route id="route_we" edges="edge_w_in edge_e_out"/>\n'
            '    <route id="route_ew" edges="edge_e_in edge_w_out"/>\n'
            '</routes>\n'
        )

    elif topology_type == TOPOLOGY_METRO:
        nod_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<nodes>\n'
            '    <node id="node_nb_start" x="4.5" y="-30.0" type="priority"/>\n'
            '    <node id="node_nb_end" x="4.5" y="90.0" type="priority"/>\n'
            '    <node id="node_sb_start" x="-4.5" y="90.0" type="priority"/>\n'
            '    <node id="node_sb_end" x="-4.5" y="-30.0" type="priority"/>\n'
            '</nodes>\n'
        )
        edg_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<edges>\n'
            f'    <edge id="edge_metro_nb" from="node_nb_start" to="node_nb_end" priority="2" numLanes="{lanes}" speed="22.22" width="3.25"/>\n'
            f'    <edge id="edge_metro_sb" from="node_sb_start" to="node_sb_end" priority="2" numLanes="{lanes}" speed="22.22" width="3.25"/>\n'
            '</edges>\n'
        )
        rou_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<routes>\n'
            '    <vType id="auto" length="2.8" width="1.3" maxSpeed="13.9" accel="1.8" decel="3.5" minGap="0.8" color="1,1,0" vClass="delivery"/>\n'
            '    <vType id="bike" length="1.9" width="0.8" maxSpeed="16.6" accel="2.5" decel="4.5" minGap="0.5" color="0,0.5,1" vClass="motorcycle"/>\n'
            '    <vType id="car" length="4.5" width="1.8" maxSpeed="20.0" accel="2.2" decel="4.0" minGap="1.0" color="0.9,0.9,0.9" vClass="passenger"/>\n'
            '    <vType id="bus" length="11.5" width="2.6" maxSpeed="13.0" accel="1.2" decel="2.2" minGap="1.5" color="1,0,0" vClass="bus"/>\n'
            '    <vType id="truck" length="9.5" width="2.5" maxSpeed="12.0" accel="1.0" decel="2.0" minGap="1.5" color="0.7,0.3,0.9" vClass="truck"/>\n'
            '    <route id="route_nb" edges="edge_metro_nb"/>\n'
            '    <route id="route_sb" edges="edge_metro_sb"/>\n'
            '</routes>\n'
        )

    elif topology_type == TOPOLOGY_TWO_WAY:
        nod_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<nodes>\n'
            '    <node id="node_nb_start" x="3.25" y="-30.0" type="priority"/>\n'
            '    <node id="node_nb_end" x="3.25" y="90.0" type="priority"/>\n'
            '    <node id="node_sb_start" x="-3.25" y="90.0" type="priority"/>\n'
            '    <node id="node_sb_end" x="-3.25" y="-30.0" type="priority"/>\n'
            '</nodes>\n'
        )
        edg_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<edges>\n'
            f'    <edge id="edge_northbound" from="node_nb_start" to="node_nb_end" priority="2" numLanes="{lanes}" speed="25.0" width="3.25"/>\n'
            f'    <edge id="edge_southbound" from="node_sb_start" to="node_sb_end" priority="2" numLanes="{lanes}" speed="25.0" width="3.25"/>\n'
            '</edges>\n'
        )
        rou_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<routes>\n'
            '    <vType id="auto" length="2.8" width="1.3" maxSpeed="13.9" accel="1.8" decel="3.5" minGap="0.8" color="1,1,0" vClass="delivery"/>\n'
            '    <vType id="bike" length="1.9" width="0.8" maxSpeed="16.6" accel="2.5" decel="4.5" minGap="0.5" color="0,0.5,1" vClass="motorcycle"/>\n'
            '    <vType id="car" length="4.5" width="1.8" maxSpeed="20.0" accel="2.2" decel="4.0" minGap="1.0" color="0.9,0.9,0.9" vClass="passenger"/>\n'
            '    <vType id="bus" length="11.5" width="2.6" maxSpeed="13.0" accel="1.2" decel="2.2" minGap="1.5" color="1,0,0" vClass="bus"/>\n'
            '    <vType id="truck" length="9.5" width="2.5" maxSpeed="12.0" accel="1.0" decel="2.0" minGap="1.5" color="0.7,0.3,0.9" vClass="truck"/>\n'
            '    <route id="route_nb" edges="edge_northbound"/>\n'
            '    <route id="route_sb" edges="edge_southbound"/>\n'
            '</routes>\n'
        )

    elif topology_type == TOPOLOGY_T_MERGE:
        nod_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<nodes>\n'
            '    <node id="node_start" x="0.0" y="-30.0" type="priority"/>\n'
            '    <node id="node_split" x="0.0" y="35.0" type="priority"/>\n'
            '    <node id="node_end" x="0.0" y="95.0" type="priority"/>\n'
            '    <node id="node_slip" x="25.0" y="60.0" type="priority"/>\n'
            '</nodes>\n'
        )
        edg_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<edges>\n'
            f'    <edge id="edge_main_in" from="node_start" to="node_split" priority="2" numLanes="{lanes}" speed="30.0" width="3.25"/>\n'
            f'    <edge id="edge_main_out" from="node_split" to="node_end" priority="2" numLanes="{lanes}" speed="30.0" width="3.25"/>\n'
            '    <edge id="edge_slip" from="node_split" to="node_slip" priority="1" numLanes="1" speed="20.0" width="3.25" shape="0.0,35.0 7.0,40.0 15.0,48.0 25.0,60.0"/>\n'
            '</edges>\n'
        )
        rou_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<routes>\n'
            '    <vType id="auto" length="2.8" width="1.3" maxSpeed="13.9" accel="1.8" decel="3.5" minGap="0.8" color="1,1,0" vClass="delivery"/>\n'
            '    <vType id="bike" length="1.9" width="0.8" maxSpeed="16.6" accel="2.5" decel="4.5" minGap="0.5" color="0,0.5,1" vClass="motorcycle"/>\n'
            '    <vType id="car" length="4.5" width="1.8" maxSpeed="20.0" accel="2.2" decel="4.0" minGap="1.0" color="0.9,0.9,0.9" vClass="passenger"/>\n'
            '    <vType id="bus" length="11.5" width="2.6" maxSpeed="13.0" accel="1.2" decel="2.2" minGap="1.5" color="1,0,0" vClass="bus"/>\n'
            '    <vType id="truck" length="9.5" width="2.5" maxSpeed="12.0" accel="1.0" decel="2.0" minGap="1.5" color="0.7,0.3,0.9" vClass="truck"/>\n'
            '    <route id="route_main" edges="edge_main_in edge_main_out"/>\n'
            '    <route id="route_slip" edges="edge_main_in edge_slip"/>\n'
            '</routes>\n'
        )

    else:
        # Default ONE_WAY_CORRIDOR
        nod_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<nodes>\n'
            '    <node id="node_start" x="0.0" y="-30.0" type="priority"/>\n'
            '    <node id="node_end" x="0.0" y="90.0" type="priority"/>\n'
            '</nodes>\n'
        )
        edg_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<edges>\n'
            f'    <edge id="edge_corridor" from="node_start" to="node_end" priority="2" numLanes="{lanes}" speed="30.0" width="3.25"/>\n'
            '</edges>\n'
        )
        rou_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<routes>\n'
            '    <vType id="auto" length="2.8" width="1.3" maxSpeed="13.9" accel="1.8" decel="3.5" minGap="0.8" color="1,1,0" vClass="delivery"/>\n'
            '    <vType id="bike" length="1.9" width="0.8" maxSpeed="16.6" accel="2.5" decel="4.5" minGap="0.5" color="0,0.5,1" vClass="motorcycle"/>\n'
            '    <vType id="car" length="4.5" width="1.8" maxSpeed="20.0" accel="2.2" decel="4.0" minGap="1.0" color="0.9,0.9,0.9" vClass="passenger"/>\n'
            '    <vType id="bus" length="11.5" width="2.6" maxSpeed="13.0" accel="1.2" decel="2.2" minGap="1.5" color="1,0,0" vClass="bus"/>\n'
            '    <vType id="truck" length="9.5" width="2.5" maxSpeed="12.0" accel="1.0" decel="2.0" minGap="1.5" color="0.7,0.3,0.9" vClass="truck"/>\n'
            '    <route id="route_main" edges="edge_corridor"/>\n'
            '</routes>\n'
        )

    return {
        "nod": nod_xml,
        "edg": edg_xml,
        "typ": typ_xml,
        "rou": rou_xml,
    }


def generate_sumo_network(
    topology_type: str,
    detected_lanes: int = 2,
    output_dir: str = "data/generated_nets",
    prefix: str = "dynamic"
) -> Tuple[str, str, np.ndarray]:
    """
    Synthesizes matching XML sources and compiles target .net.xml via netconvert in sub-2.0s.
    Returns (target_net_path, target_sumocfg_path, homography_matrix).
    """
    os.makedirs(output_dir, exist_ok=True)
    nc_bin = find_netconvert_binary()

    spec = build_network_spec(topology_type, detected_lanes)

    nod_path = os.path.join(output_dir, f"{prefix}.nod.xml")
    edg_path = os.path.join(output_dir, f"{prefix}.edg.xml")
    typ_path = os.path.join(output_dir, f"{prefix}.typ.xml")
    rou_path = os.path.join(output_dir, f"{prefix}.rou.xml")
    net_path = os.path.join(output_dir, f"{prefix}.net.xml")
    cfg_path = os.path.join(output_dir, f"{prefix}.sumocfg")
    gui_settings_src = os.path.join("sumo_sim", "gui-settings.xml")
    gui_settings_dst = os.path.join(output_dir, "gui-settings.xml")

    with open(nod_path, "w", encoding="utf-8") as f:
        f.write(spec["nod"])
    with open(edg_path, "w", encoding="utf-8") as f:
        f.write(spec["edg"])
    with open(typ_path, "w", encoding="utf-8") as f:
        f.write(spec["typ"])
    with open(rou_path, "w", encoding="utf-8") as f:
        f.write(spec["rou"])

    # Copy gui-settings.xml if present
    if os.path.exists(gui_settings_src):
        try:
            shutil.copyfile(gui_settings_src, gui_settings_dst)
        except Exception:
            pass

    # Compile network using netconvert
    t0 = time.time()
    cmd = [
        nc_bin,
        f"--node-files={nod_path}",
        f"--edge-files={edg_path}",
        f"--type-files={typ_path}",
        "-o", net_path,
        "--no-turnarounds",
        "--junctions.corner-detail=5",
    ]

    result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    dt = time.time() - t0

    if not os.path.exists(net_path):
        raise RuntimeError(f"netconvert failed to create {net_path}: {result.stderr}")

    # Generate sumocfg linking the compiled network
    cfg_content = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<configuration>\n'
        '    <input>\n'
        f'        <net-file value="{os.path.basename(net_path)}"/>\n'
        f'        <route-files value="{os.path.basename(rou_path)}"/>\n'
        '    </input>\n'
        '    <time>\n'
        '        <begin value="0"/>\n'
        '        <end value="100000"/>\n'
        '        <step-length value="0.04"/>\n'
        '    </time>\n'
        '    <processing>\n'
        '        <collision.action value="none"/>\n'
        '        <time-to-teleport value="-1"/>\n'
        '    </processing>\n'
        '    <gui_only>\n'
        '        <gui-settings-file value="gui-settings.xml"/>\n'
        '        <start value="true"/>\n'
        '        <quit-on-end value="true"/>\n'
        '    </gui_only>\n'
        '</configuration>\n'
    )
    with open(cfg_path, "w", encoding="utf-8") as f:
        f.write(cfg_content)

    homography_matrix = compute_homography_matrix(topology_type)

    return os.path.abspath(net_path), os.path.abspath(cfg_path), homography_matrix

