import os
import xml.etree.ElementTree as ET
from dataclasses import dataclass


@dataclass
class CorridorGeometry:
    edge_id: str
    length_m: float
    num_lanes: int
    speed_limit_mps: float
    speed_limit_kmh: float
    veh_length_m: float
    min_gap_m: float
    k_jam: float
    k_crit: float
    q_cap: float


from typing import Optional
from app.path_resolver import resolve_path

def parse_corridor_geometry(
    network_xml_path: Optional[str] = None,
    edge_id: str = "edge_main_in",
    routes_xml_path: Optional[str] = None,
) -> CorridorGeometry:
    if network_xml_path is None:
        network_xml_path = resolve_path(os.path.join("sumo_sim", "network.net.xml"))

    if routes_xml_path is None:
        routes_xml_path = resolve_path(os.path.join("sumo_sim", "routes.rou.xml"))

    default_geometry = CorridorGeometry(
        edge_id=edge_id or "edge_main_in",
        length_m=500.0,
        num_lanes=3,
        speed_limit_mps=13.88,
        speed_limit_kmh=50.0,
        veh_length_m=4.5,
        min_gap_m=2.5,
        k_jam=140.0,
        k_crit=45.0,
        q_cap=1800.0
    )

    if not os.path.exists(network_xml_path):
        return default_geometry

    try:
        tree = ET.parse(network_xml_path)
        root = tree.getroot()
    except Exception:
        return default_geometry

    selected_edge = None
    for edge in root.findall("edge"):
        eid = edge.get("id", "")
        if eid.startswith(":"):
            continue
        if edge_id and eid == edge_id:
            selected_edge = edge
            break
        if selected_edge is None and not edge_id:
            selected_edge = edge

    if selected_edge is None:
        for edge in root.findall("edge"):
            eid = edge.get("id", "")
            if not eid.startswith(":"):
                selected_edge = edge
                break

    if selected_edge is None:
        raise ValueError(f"No valid non-internal edge found in {network_xml_path}")

    target_edge_id = selected_edge.get("id", "unknown")
    lanes = selected_edge.findall("lane")
    num_lanes = len(lanes)
    if num_lanes == 0:
        raise ValueError(f"Edge {target_edge_id} has zero lanes.")

    primary_lane = lanes[0]
    length_m = float(primary_lane.get("length", "0.0"))
    speed_limit_mps = float(primary_lane.get("speed", "30.0"))
    speed_limit_kmh = speed_limit_mps * 3.6

    veh_length_m = 4.5
    min_gap_m = 1.0

    if routes_xml_path and os.path.exists(routes_xml_path):
        try:
            rtree = ET.parse(routes_xml_path)
            rroot = rtree.getroot()
            for vt in rroot.findall("vType"):
                vid = vt.get("id", "")
                if vid in ("car", "vehicle"):
                    veh_length_m = float(vt.get("length", str(veh_length_m)))
                    min_gap_m = float(vt.get("minGap", str(min_gap_m)))
                    break
        except Exception:
            pass

    unit_space = veh_length_m + min_gap_m
    k_jam = (float(num_lanes) / max(1.0, unit_space)) * 1000.0
    k_crit = k_jam / 2.0
    q_cap = k_crit * speed_limit_kmh

    return CorridorGeometry(
        edge_id=target_edge_id,
        length_m=length_m,
        num_lanes=num_lanes,
        speed_limit_mps=speed_limit_mps,
        speed_limit_kmh=speed_limit_kmh,
        veh_length_m=veh_length_m,
        min_gap_m=min_gap_m,
        k_jam=k_jam,
        k_crit=k_crit,
        q_cap=q_cap,
    )

