"""Locating external programs (ffmpeg, VLC)."""
import os
import shutil
from pathlib import Path


def refresh_path():
    """Add PATH entries saved in the Windows registry.

    A terminal opened before ffmpeg was installed keeps a stale PATH; this lets
    SubSync find a freshly installed ffmpeg without restarting the terminal.
    """
    extra = []
    try:
        import winreg
        for hive, key in ((winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
                          (winreg.HKEY_CURRENT_USER, "Environment")):
            try:
                with winreg.OpenKey(hive, key) as k:
                    extra += os.path.expandvars(winreg.QueryValueEx(k, "Path")[0]).split(os.pathsep)
            except OSError:
                pass
    except ImportError:   # not Windows
        return
    extra.append(str(Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Links"))
    current = os.environ.get("PATH", "").split(os.pathsep)
    os.environ["PATH"] = os.pathsep.join(current + [p for p in extra if p and p not in current])


def find_vlc():
    found = shutil.which("vlc")
    if found:
        return found
    try:
        import winreg
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\VideoLAN\VLC", 0,
                                    winreg.KEY_READ | view) as k:
                    path = winreg.QueryValueEx(k, "")[0]
                    if os.path.isfile(path):
                        return path
            except OSError:
                pass
    except ImportError:
        pass
    for path in (r"C:\Program Files\VideoLAN\VLC\vlc.exe", r"C:\Program Files (x86)\VideoLAN\VLC\vlc.exe",
                 "/Applications/VLC.app/Contents/MacOS/VLC"):
        if os.path.isfile(path):
            return path
    return None


def status():
    """Which dependencies are available, for the UI's status indicator."""
    refresh_path()
    try:
        import numpy  # noqa: F401
        numpy_ok = True
    except ImportError:
        numpy_ok = False
    return {"ffmpeg": bool(shutil.which("ffmpeg") and shutil.which("ffprobe")), "numpy": numpy_ok}
