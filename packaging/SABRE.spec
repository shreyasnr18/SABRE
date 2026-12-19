# packaging/SABRE.spec
# -*- mode: python ; coding: utf-8 -*-
# PyInstaller specification for SABRE Standalone Desktop Suite
# Generates windowed executable SABRE.exe with zero terminal display.

import os
import sys
from PyInstaller.utils.hooks import collect_data_files, collect_submodules, collect_dynamic_libs

block_cipher = None

BASE_DIR = os.path.abspath(os.path.join(SPECPATH, ".."))

datas = [
    (os.path.join(BASE_DIR, "sumo_sim"), "sumo_sim"),
    (os.path.join(BASE_DIR, "weights", "itd_traffic_openvino_model"), os.path.join("weights", "itd_traffic_openvino_model")),
    (os.path.join(BASE_DIR, "weights", "uvh26_openvino"), os.path.join("weights", "uvh26_openvino")),
    (os.path.join(BASE_DIR, "data", "auth.db"), "data"),
    (os.path.join(BASE_DIR, "data", "indian_traffic"), os.path.join("data", "indian_traffic")),
    (os.path.join(BASE_DIR, "configs"), "configs"),
    (os.path.join(BASE_DIR, "app"), "app"),
]

binaries = []

try:
    binaries += collect_dynamic_libs("openvino")
except Exception:
    pass

hiddenimports = [
    "PySide6.QtCore",
    "PySide6.QtGui",
    "PySide6.QtWidgets",
    "openvino",
    "openvino.runtime",
    "app.path_resolver",
    "app.traffic_math",
    "app.city_graph",
    "app.geo_locator",
    "app.network_telemetry_server",
    "app.benchmark_view",
    "app.video_player_widget",
    "app.lockstep_worker",
    "app.tracker_engine",
    "app.vision_core",
    "app.auth_manager",
    "app.boot_splash",
    "app.login_dialog",
    "app.main_workstation",
    "app.network_parser",
    "app.analytics_view",
    "app.audit_view",
    "app.classic_theme",
    "app.consoles_view",
    "app.corridor_carousel",
    "app.corridor_engine",
    "app.corridor_simulation_deck",
    "app.dispatch_view",
    "app.dynamic_twin_generator",
    "app.embedded_sumo",
    "app.excel_logger",
    "app.twin_sync_deck",
    "app.ui_corridor_panel",
    "pyotp",
    "sqlite3",
    "paho.mqtt",
    "paho.mqtt.client",
    "scipy",
    "scipy.optimize",
    "cv2",
    "numpy",
]

a = Analysis(
    [os.path.join(BASE_DIR, "run_workstation.pyw")],
    pathex=[BASE_DIR],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["torch", "torchvision", "torchaudio", "tkinter", "matplotlib", "IPython", "notebook"],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="SABRE",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="SABRE",
)
