# app/geo_locator.py
"""
SABRE Geo-Locator and Camera Auto-Zoning Engine
Manages spatial indexing of Bengaluru arterials and junctions,
converts WGS84 GPS coordinates into SUMO Cartesian coordinates,
snaps viewports to real crowdsourced CCTV surveillance viewpoints,
and automatically positions the 2D digital twin camera viewport.
"""
import os
import math
import json
from typing import Dict, Any, Tuple, Optional, List

try:
    import pyproj
    PYPROJ_AVAILABLE = True
except ImportError:
    PYPROJ_AVAILABLE = False

try:
    import traci
    TRACI_AVAILABLE = True
except ImportError:
    TRACI_AVAILABLE = False


CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(CURRENT_DIR)
CALIBRATED_VIEWPOINTS_PATH = os.path.join(
    PROJECT_DIR, "data", "osm_bengaluru", "calibrated_camera_viewpoints.json"
)

# Cached in-memory calibrated CCTV viewpoints
_CALIBRATED_VIEWPOINTS: Optional[List[Dict[str, Any]]] = None


# Bengaluru Major Junction Spatial Database
# Contains WGS84 coordinates, optimal camera headings, zoom levels, and primary route IDs.
BENGALURU_JUNCTIONS: Dict[str, Dict[str, Any]] = {
    "bengaluru_junction": {
        "name": "MG Road & Kasturba Junction",
        "lat": 12.9716,
        "lon": 77.5946,
        "heading": 45.0,
        "zoom": 650.0,
        "route_id": "route_mg_road",
        "primary_edge": "1001#0"
    },
    "silk_board": {
        "name": "Central Silk Board Intermodal Junction",
        "lat": 12.9172,
        "lon": 77.6228,
        "heading": 90.0,
        "zoom": 750.0,
        "route_id": "route_silk_board",
        "primary_edge": "2001#0"
    },
    "hebbal_flyover": {
        "name": "Hebbal Elevated Rotary Interchange",
        "lat": 13.0358,
        "lon": 77.5970,
        "heading": 30.0,
        "zoom": 800.0,
        "route_id": "route_hebbal",
        "primary_edge": "3001#0"
    },
    "tin_factory": {
        "name": "Tin Factory KR Puram Chokepoint",
        "lat": 12.9945,
        "lon": 77.6622,
        "heading": 120.0,
        "zoom": 700.0,
        "route_id": "route_tin_factory",
        "primary_edge": "4001#0"
    },
    "indiranagar_100ft": {
        "name": "Indiranagar 100 Feet Road Corridor",
        "lat": 12.9680,
        "lon": 77.6415,
        "heading": 0.0,
        "zoom": 600.0,
        "route_id": "route_indiranagar",
        "primary_edge": "5001#0"
    }
}

# Network projection offsets for Bengaluru master network
# UTM Zone 43N: projParameter = +proj=utm +zone=43 +ellps=WGS84 +datum=WGS84 +units=m +no_defs
# netOffset: -780692.29, -1427870.11
DEFAULT_NET_OFFSET_X = -780692.29
DEFAULT_NET_OFFSET_Y = -1427870.11


def load_calibrated_viewpoints() -> List[Dict[str, Any]]:
    """Loads and caches the calibrated CCTV surveillance viewpoints from disk."""
    global _CALIBRATED_VIEWPOINTS
    if _CALIBRATED_VIEWPOINTS is None:
        if os.path.exists(CALIBRATED_VIEWPOINTS_PATH):
            try:
                with open(CALIBRATED_VIEWPOINTS_PATH, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    _CALIBRATED_VIEWPOINTS = data.get("viewpoints", [])
            except Exception:
                _CALIBRATED_VIEWPOINTS = []
        else:
            _CALIBRATED_VIEWPOINTS = []
    return _CALIBRATED_VIEWPOINTS


def get_nearest_cctv_viewpoint(lat: float, lon: float, max_dist_m: float = 2500.0) -> Optional[Dict[str, Any]]:
    """
    Finds the nearest calibrated CCTV surveillance viewpoint to a given GPS coordinate (lat, lon).
    Returns the calibrated camera record containing sumo_x, sumo_y, optimal_heading, default_zoom,
    nearest_edge_id, and proximity distance in meters.
    """
    viewpoints = load_calibrated_viewpoints()
    if not viewpoints:
        return None

    best_vp = None
    best_dist = float("inf")

    lat_rad = math.radians(lat)
    for vp in viewpoints:
        v_lat = vp.get("lat", 0.0)
        v_lon = vp.get("lon", 0.0)

        d_lat = math.radians(v_lat - lat)
        d_lon = math.radians(v_lon - lon)

        a = (math.sin(d_lat * 0.5) ** 2
             + math.cos(lat_rad) * math.cos(math.radians(v_lat)) * (math.sin(d_lon * 0.5) ** 2))
        c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
        dist_m = 6371000.0 * c

        if dist_m < best_dist:
            best_dist = dist_m
            best_vp = vp

    if best_vp is not None and best_dist <= max_dist_m:
        res = dict(best_vp)
        res["proximity_distance_m"] = round(best_dist, 1)
        return res
    return best_vp


def detect_junction_from_filename(filename: str) -> str:
    """
    Infers the junction identifier from video footage filename or path.
    Uses CityNetworkGraph adaptive landmark detection for Bengaluru corridors.
    """
    try:
        from app.city_graph import CityNetworkGraph
        g = CityNetworkGraph()
        return g.detect_corridor_from_video(filename)
    except Exception:
        clean_name = os.path.basename(filename).lower()
        if "silk" in clean_name or "board" in clean_name:
            return "203"
        if "hebbal" in clean_name:
            return "303"
        if "tin" in clean_name or "factory" in clean_name:
            return "403"
        if "indiranagar" in clean_name or "100ft" in clean_name:
            return "503"
        return "103"


def project_geo_to_cartesian(lon: float, lat: float, traci_conn=None) -> Tuple[float, float]:
    """
    Converts WGS84 GPS coordinates (lon, lat) to SUMO Cartesian coordinates (x, y).
    Uses TraCI simulation.convertGeo if a live TraCI connection is provided.
    Falls back to pyproj UTM Zone 43N projection with network offset.
    """
    if traci_conn is not None:
        try:
            x, y = traci_conn.simulation.convertGeo(lon, lat, fromGeo=True)
            return float(x), float(y)
        except Exception:
            pass

    if PYPROJ_AVAILABLE:
        try:
            p_utm = pyproj.Proj(proj="utm", zone=43, ellps="WGS84", datum="WGS84")
            utm_x, utm_y = p_utm(lon, lat)
            cart_x = utm_x + DEFAULT_NET_OFFSET_X
            cart_y = utm_y + DEFAULT_NET_OFFSET_Y
            return float(cart_x), float(cart_y)
        except Exception:
            pass

    # Analytical UTM 43N forward projection fallback
    lon0 = 75.0
    k0 = 0.9996
    a = 6378137.0
    f = 1.0 / 298.257223563
    e2 = 2.0 * f - f * f

    lat_rad = math.radians(lat)
    lon_rad = math.radians(lon)
    lon0_rad = math.radians(lon0)

    n_val = a / math.sqrt(1.0 - e2 * math.sin(lat_rad) ** 2)
    t = math.tan(lat_rad) ** 2
    c = (e2 / (1.0 - e2)) * (math.cos(lat_rad) ** 2)
    delta_lon = lon_rad - lon0_rad

    m = a * ((1.0 - e2 / 4.0 - 3.0 * e2 ** 2 / 64.0 - 5.0 * e2 ** 3 / 256.0) * lat_rad
             - (3.0 * e2 / 8.0 + 3.0 * e2 ** 2 / 32.0 + 45.0 * e2 ** 3 / 1024.0) * math.sin(2.0 * lat_rad)
             + (15.0 * e2 ** 2 / 256.0 + 45.0 * e2 ** 3 / 1024.0) * math.sin(4.0 * lat_rad)
             - (35.0 * e2 ** 3 / 3072.0) * math.sin(6.0 * lat_rad))

    x_utm = 500000.0 + k0 * n_val * (delta_lon * math.cos(lat_rad)
             + (delta_lon ** 3 * math.cos(lat_rad) ** 3 / 6.0) * (1.0 - t + c))
    y_utm = k0 * (m + n_val * math.tan(lat_rad) * (delta_lon ** 2 * (math.cos(lat_rad) ** 2) / 2.0))

    return float(x_utm + DEFAULT_NET_OFFSET_X), float(y_utm + DEFAULT_NET_OFFSET_Y)


def auto_zone_camera(junction_id: str, traci_conn, view_id: str = "View #0") -> Dict[str, Any]:
    """
    Positions and aligns the SUMO GUI viewport directly over the target junction or nearest CCTV camera:
    - Queries WGS84 junction coordinates.
    - Resolves nearest calibrated real-world CCTV camera viewpoint.
    - Sets offset (center), zoom level, and camera angle in TraCI.
    Returns the resolved camera parameters.
    """
    junction_data = BENGALURU_JUNCTIONS.get(junction_id, BENGALURU_JUNCTIONS["bengaluru_junction"])
    lon = junction_data["lon"]
    lat = junction_data["lat"]
    heading = junction_data["heading"]
    zoom = junction_data["zoom"]

    target_x, target_y = project_geo_to_cartesian(lon, lat, traci_conn=traci_conn)

    # Check for calibrated CCTV surveillance viewpoint
    cctv_snap = get_nearest_cctv_viewpoint(lat, lon, max_dist_m=500.0)
    snapped_cctv_id = None
    if cctv_snap is not None:
        target_x = float(cctv_snap["sumo_x"])
        target_y = float(cctv_snap["sumo_y"])
        heading = float(cctv_snap["optimal_heading"])
        zoom = float(cctv_snap["default_zoom"])
        snapped_cctv_id = cctv_snap["camera_id"]

    if traci_conn is not None:
        try:
            target_zoom = max(1400.0, float(zoom) * 2.0)
            traci_conn.gui.setOffset(view_id, target_x, target_y)
            traci_conn.gui.setZoom(view_id, target_zoom)
            traci_conn.gui.setAngle(view_id, heading)
        except Exception as exc:
            print(f"Warning: Camera auto-zoning command failed on {view_id}: {exc}")

    return {
        "junction_id": junction_id,
        "name": junction_data.get("name", junction_id),
        "target_x": target_x,
        "target_y": target_y,
        "zoom": zoom,
        "heading": heading,
        "snapped_cctv_id": snapped_cctv_id,
        "cctv_details": cctv_snap,
        "route_id": junction_data.get("route_id", "route_main"),
        "primary_edge": junction_data.get("primary_edge", "1001#0")
    }
