# app/__init__.py
"""
SABRE Desktop Application Package
"""
import os
import sys

# Pre-load PyTorch DLLs on Windows before Qt directories are registered
try:
    import torch
except Exception:
    pass

# Suppress NumPy C-extension backward compatibility stderr notices during Qt Shiboken initialization
try:
    _null_fd = os.open(os.devnull, os.O_WRONLY)
    _old_fd = os.dup(2)
    os.dup2(_null_fd, 2)
    import PySide6
    os.dup2(_old_fd, 2)
    os.close(_null_fd)
    os.close(_old_fd)
except Exception:
    pass

