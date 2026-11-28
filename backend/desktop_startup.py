"""Desktop mode startup wrapper.

Python 3.8+ restricts DLL search paths for security. Native C/C++
extension modules (.pyd files) can't find their runtime DLLs unless
the directories are explicitly registered BEFORE any native import.

This script handles that, then starts uvicorn.
"""
import os
import sys

# Ensure the backend directory is on sys.path so "import app" works.
# Embedded Python with ._pth files does NOT auto-add the script's directory.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

if sys.platform == "win32":
    python_dir = os.path.dirname(sys.executable)

    # Register the Python exe directory for DLL search so C/C++ extensions
    # can find vcruntime140.dll, MSVCP140.dll, python312.dll, etc.
    if hasattr(os, "add_dll_directory"):
        os.add_dll_directory(python_dir)

    # Also pre-load critical DLLs into the process. Once loaded, subsequent
    # LoadLibrary calls for the same DLL reuse the in-memory copy.
    import ctypes
    for dll_name in ["python312.dll", "python3.dll", "vcruntime140.dll",
                     "vcruntime140_1.dll", "MSVCP140.dll"]:
        dll_path = os.path.join(python_dir, dll_name)
        if os.path.exists(dll_path):
            try:
                ctypes.WinDLL(dll_path)
            except Exception:
                pass

import uvicorn

port = int(os.environ.get("BACKEND_PORT", "8000"))
uvicorn.run("app.main:app", host="127.0.0.1", port=port)
