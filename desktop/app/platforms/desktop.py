"""Native desktop actions. Callers validate paths and Spotify URIs first."""
import os
from pathlib import Path
import shutil
import subprocess
import sys


def open_target(target: str) -> bool:
    if sys.platform == "win32":
        os.startfile(target)
        return True
    command = shutil.which("open" if sys.platform == "darwin" else "xdg-open")
    if not command:
        return False
    return subprocess.run([command, target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                          timeout=12, check=False).returncode == 0


def pick_folder():
    """False means unsupported and None means cancelled."""
    if os.getenv("ASSISTANT_TESTING") == "1":
        return False
    if sys.platform == "darwin":
        args = ["osascript", "-e", "POSIX path of (choose folder)"]
    elif sys.platform.startswith("linux") and shutil.which("kdialog"):
        args = ["kdialog", "--getexistingdirectory", str(Path.home())]
    elif sys.platform.startswith("linux") and shutil.which("zenity"):
        args = ["zenity", "--file-selection", "--directory"]
    else:
        return False
    try:
        result = subprocess.run(args, text=True, capture_output=True)
    except OSError:
        return False
    return result.stdout.rstrip("\n") if result.returncode == 0 else None
