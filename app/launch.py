"""Local interpreter check and windowless launcher. Requires only the standard library."""
import os
import subprocess
import sys
from pathlib import Path


def run(exe, args):
    if sys.version_info < (3, 10) or sys.implementation.name != "cpython":
        return 1
    root = Path(__file__).resolve().parent
    gui = Path(exe).with_name("pythonw.exe")
    if not gui.is_file():
        gui = Path(exe)
    command = [str(gui), "-I", str(root / "app.py")]
    if "--quiet" in args:
        command.append("--quiet")
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        subprocess.Popen(command, cwd=str(root), creationflags=flags)
    except OSError as exc:
        print("Could not run this interpreter:", exc)
        return 1
    return 0


if __name__ == "__main__":
    if os.name != "nt" or sys.version_info < (3, 10):
        sys.exit(1)
    try:
        import _winapi, ctypes, ssl, msvcrt, http.server
    except (ImportError, OSError):
        sys.exit(1)
    sys.exit(run(sys.executable, sys.argv[1:]))
