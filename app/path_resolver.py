# app/path_resolver.py
"""
SABRE Universal Path and Resource Resolver.
Ensures seamless, robust asset discovery across local dev checkouts,
PyInstaller frozen executables, and Windows Program Files installations.
"""
import os
import sys

def get_base_dir() -> str:
    """Returns the primary application root directory."""
    if getattr(sys, "frozen", False):
        # PyInstaller extracts bundled data to _MEIPASS
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass and os.path.exists(meipass):
            return meipass
        exe_dir = os.path.dirname(sys.executable)
        internal = os.path.join(exe_dir, "_internal")
        if os.path.exists(internal):
            return internal
        return exe_dir

    # Source checkout root
    curr = os.path.dirname(os.path.abspath(__file__))
    return os.path.dirname(curr)

def resolve_path(rel_path: str) -> str:
    """
    Resolves relative path across all potential runtime locations:
    1. PyInstaller _MEIPASS bundle
    2. PyInstaller _internal subfolder
    3. Executable root directory
    4. Current source directory
    5. Fallback relative path
    """
    candidates = []
    base = get_base_dir()
    candidates.append(os.path.join(base, rel_path))

    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(sys.executable)
        candidates.append(os.path.join(exe_dir, rel_path))
        candidates.append(os.path.join(exe_dir, "_internal", rel_path))
        meipass = getattr(sys, "_MEIPASS", "")
        if meipass:
            candidates.append(os.path.join(meipass, rel_path))
            candidates.append(os.path.join(meipass, "_internal", rel_path))

    # Working directory and source tree
    candidates.append(os.path.abspath(rel_path))

    for cand in candidates:
        if os.path.exists(cand):
            return cand

    return candidates[0] if candidates else rel_path

def get_writable_user_dir() -> str:
    """
    Returns a guaranteed writable user storage directory on Windows.
    Prevents PermissionError when installed to read-only Program Files.
    """
    app_data = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or os.path.expanduser("~")
    sabre_dir = os.path.join(app_data, "SABRE")
    try:
        os.makedirs(sabre_dir, exist_ok=True)
        return sabre_dir
    except Exception:
        fallback = os.path.join(os.path.expanduser("~"), ".sabre")
        os.makedirs(fallback, exist_ok=True)
        return fallback

