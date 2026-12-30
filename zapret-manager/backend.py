"""
Zapret UI – backend logic.
Replicates all interactive actions from service.bat without launching it.
"""

import os
import re
import sys
import shutil
import subprocess
import time
import hashlib
import uuid
import winreg
from pathlib import Path

if os.name == "nt":
    import ctypes
    from ctypes import wintypes


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

def _app_data_dir() -> Path:
    """Per-user data directory (%LOCALAPPDATA%\\ZapretUI).

    v1.0.x used %LOCALAPPDATA%\\GATE — the old folder is migrated (renamed)
    once so an installed core and settings carry over.
    """
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    d = Path(base) / "ZapretUI"
    legacy = Path(base) / "GATE"
    if not d.exists() and legacy.exists():
        try:
            legacy.rename(d)
        except OSError:
            d.mkdir(parents=True, exist_ok=True)
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_zapret_dir() -> Path:
    """
    Return the zapret core directory.

    Development mode: a sibling `zapret-discord-youtube` folder next to the
    repo takes priority, so a local checkout keeps working untouched.
    Installed mode: the core downloaded on first run into
    %LOCALAPPDATA%\\ZapretUI\\core.
    """
    here = Path(__file__).resolve().parent      # zapret-manager/
    dev = here.parent / "zapret-discord-youtube"
    if (dev / "bin" / "winws2.exe").exists():
        return dev.resolve()
    return _app_data_dir() / "core"


def core_installed() -> bool:
    """True when the active core directory looks complete."""
    d = get_zapret_dir()
    return (d / "bin" / "winws2.exe").exists() and bool(next(d.glob("general*.bat"), None))


# ---------------------------------------------------------------------------
# Core download (first run): GitHub release of the zapret-discord-youtube fork
# ---------------------------------------------------------------------------

CORE_REPO = "TheSsora/zapret-discord-youtube"
CORE_DOWNLOAD_URL = (
    f"https://github.com/{CORE_REPO}/releases/latest/download/gate-core.zip"
)


def _fetch_core_version() -> str:
    """Best-effort: fetch the latest release tag of the core repo."""
    try:
        import json
        import urllib.request
        req = urllib.request.Request(
            f"https://api.github.com/repos/{CORE_REPO}/releases/latest",
            headers={"User-Agent": "ZapretUI",
                     "Accept": "application/vnd.github+json"},
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.load(resp).get("tag_name", "")
    except Exception:
        return ""


def get_core_version() -> str:
    """Version of the installed core (empty string when unknown)."""
    try:
        return (_app_data_dir() / "version.txt").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def download_core(progress_cb=None) -> dict:
    """
    Download the latest core release zip and unpack it into
    %LOCALAPPDATA%\\ZapretUI\\core. Synchronous — call from the UI thread and use
    progress_cb(percent, status) to stay responsive.
    Returns {'ok': bool, 'output': str}.
    """
    import urllib.error
    import urllib.request
    import zipfile

    base = _app_data_dir()
    # Staging dir lives on the same volume as the core — required for the
    # fast atomic rename swap below.
    tmp_dir = base / "core-download-tmp"
    shutil.rmtree(tmp_dir, ignore_errors=True)
    tmp_dir.mkdir(parents=True, exist_ok=True)
    zip_path = tmp_dir / "gate-core.zip"
    try:
        if progress_cb:
            progress_cb(0, "Connecting to GitHub\u2026")
        req = urllib.request.Request(
            CORE_DOWNLOAD_URL,
            headers={"User-Agent": "ZapretUI"},
        )
        with urllib.request.urlopen(req, timeout=60) as resp, \
                open(zip_path, "wb") as fh:
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                fh.write(chunk)
                done += len(chunk)
                if progress_cb:
                    if total:
                        progress_cb(done * 100 // total,
                                    f"Downloading\u2026 {done // 1024} / {total // 1024} KB")
                    else:
                        progress_cb(-1, f"Downloading\u2026 {done // 1024} KB")

        # Optional integrity check: gate-core.zip.sha256 published next to
        # the zip in the release. Skipped when no checksum file exists.
        try:
            req = urllib.request.Request(
                CORE_DOWNLOAD_URL + ".sha256", headers={"User-Agent": "ZapretUI"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                expected = resp.read().decode("ascii", "replace").split()[0].lower()
            h = hashlib.sha256()
            with open(zip_path, "rb") as fh:
                for chunk in iter(lambda: fh.read(65536), b""):
                    h.update(chunk)
            if h.hexdigest().lower() != expected:
                return {"ok": False,
                        "output": "Checksum mismatch \u2014 the archive is "
                                  "corrupted or was modified. Aborting."}
        except urllib.error.HTTPError:
            pass  # No checksum published for this release — skip verification
        except (OSError, IndexError, ValueError):
            pass

        if progress_cb:
            progress_cb(100, "Extracting\u2026")
        # Unpack to a staging directory first, then swap atomically —
        # the existing core stays untouched until the new one is complete.
        stage = tmp_dir / "stage"
        with zipfile.ZipFile(zip_path) as zf:
            stage_root = str(stage.resolve()) + os.sep
            for member in zf.infolist():
                target = str((stage / member.filename).resolve())
                if not target.startswith(stage_root):
                    raise ValueError(f"Unsafe path in archive: {member.filename}")
            zf.extractall(stage)
        if not (stage / "bin" / "winws2.exe").exists():
            return {"ok": False,
                    "output": "Archive downloaded, but winws2.exe is missing "
                              "inside it \u2014 the release looks broken."}

        dest = base / "core"
        # Remove previous backups. Files inside may be locked (e.g. the
        # WinDivert driver or antivirus holds a handle) — then move the
        # stale backup aside under a unique name instead of deleting it, so
        # the swap below never collides with an existing directory.
        for stale in base.glob("core.old*"):
            shutil.rmtree(stale, ignore_errors=True)
            if stale.exists():
                try:
                    # UUID suffix: a timestamp could collide when several
                    # moves happen within the same second.
                    stale.rename(base / f"{stale.name}.{uuid.uuid4().hex[:8]}")
                except OSError:
                    pass  # leave it; its name no longer collides

        old = base / f"core.old.{uuid.uuid4().hex[:8]}"
        had_old = dest.exists()
        if had_old:
            try:
                dest.rename(old)      # same volume -> fast rename
            except OSError as e:
                return {"ok": False,
                        "output": "Could not move the current core aside "
                                  f"(is a strategy running?):\n{e}"}
        try:
            stage.rename(dest)
        except OSError:
            if had_old and not dest.exists():
                old.rename(dest)      # rollback: restore the previous core
            raise
        # Best-effort cleanup of old backups (locked leftovers stay put).
        for stale in base.glob("core.old*"):
            shutil.rmtree(stale, ignore_errors=True)

        tag = _fetch_core_version()
        try:
            (_app_data_dir() / "version.txt").write_text(tag or "latest",
                                                         encoding="utf-8")
        except OSError:
            pass
        return {"ok": True, "output": f"Core installed to {dest}"}
    except Exception as e:
        return {"ok": False, "output": str(e)}
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _bin(zapret_dir: Path) -> Path:
    return zapret_dir / "bin"


def _lists(zapret_dir: Path) -> Path:
    return zapret_dir / "lists"


def _utils(zapret_dir: Path) -> Path:
    return zapret_dir / "utils"


def _lua(zapret_dir: Path) -> Path:
    return zapret_dir / "lua"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _run(cmd: list[str], *, capture=True, timeout=30) -> subprocess.CompletedProcess:
    """Run a command and return CompletedProcess. Never raises on non-zero exit."""
    try:
        result = subprocess.run(
            cmd,
            capture_output=capture,
            text=True,
            timeout=timeout,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        return result
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(cmd, -1, "", "Timeout")
    except Exception as exc:
        return subprocess.CompletedProcess(cmd, -2, "", str(exc))


_SC_STATE_NAMES = {
    1: "STOPPED", 2: "START_PENDING", 3: "STOP_PENDING", 4: "RUNNING",
    5: "CONTINUE_PENDING", 6: "PAUSE_PENDING", 7: "PAUSED", 255: "DELETED",
}


class _SERVICE_STATUS(ctypes.Structure):
    _fields_ = [
        ("dwServiceType", wintypes.DWORD),
        ("dwCurrentState", wintypes.DWORD),
        ("dwControlsAccepted", wintypes.DWORD),
        ("dwWin32ExitCode", wintypes.DWORD),
        ("dwServiceSpecificExitCode", wintypes.DWORD),
        ("dwCheckPoint", wintypes.DWORD),
        ("dwWaitHint", wintypes.DWORD),
    ]


def _service_state(name: str) -> str | None:
    """
    Return the state string (e.g. 'RUNNING') for a Windows service,
    or None if the service does not exist.

    Uses the Win32 service API directly: locale-independent (`sc.exe`
    output labels are localized on non-English Windows) and cheaper than
    spawning a subprocess. Uses classic QueryServiceStatus (QueryServiceStatusEx
    proved unreliable here — returned ERROR_INVALID_ADDRESS 487).
    """
    advapi32 = ctypes.windll.advapi32
    kernel32 = ctypes.windll.kernel32
    # Explicit 64-bit-safe signatures — without restype the HANDLE return
    # value is truncated to int on 64-bit Windows.
    advapi32.OpenSCManagerW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR,
                                        wintypes.DWORD]
    advapi32.OpenSCManagerW.restype = wintypes.HANDLE
    advapi32.OpenServiceW.argtypes = [wintypes.HANDLE, wintypes.LPCWSTR,
                                      wintypes.DWORD]
    advapi32.OpenServiceW.restype = wintypes.HANDLE
    advapi32.QueryServiceStatus.argtypes = [wintypes.HANDLE,
                                            ctypes.POINTER(_SERVICE_STATUS)]
    advapi32.QueryServiceStatus.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    scm = advapi32.OpenSCManagerW(None, None, 0x0001)   # SC_MANAGER_CONNECT
    if not scm:
        return None
    try:
        svc = advapi32.OpenServiceW(scm, name, 0x0004)  # SERVICE_QUERY_STATUS
        if not svc:
            return None
        try:
            status = _SERVICE_STATUS()
            if advapi32.QueryServiceStatus(svc, ctypes.byref(status)):
                state = status.dwCurrentState
                return _SC_STATE_NAMES.get(state, f"STATE_{state}")
            return None
        finally:
            kernel32.CloseHandle(svc)
    finally:
        kernel32.CloseHandle(scm)


def _service_exists(name: str) -> bool:
    return _service_state(name) is not None


def _run_ps(script: str, timeout=30) -> subprocess.CompletedProcess:
    return _run(
        ["powershell", "-NoProfile", "-Command", script],
        timeout=timeout,
    )


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest().upper()


# ---------------------------------------------------------------------------
# Status helpers
# ---------------------------------------------------------------------------


def get_current_strategy() -> str:
    """Read the installed strategy name from the registry."""
    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"System\CurrentControlSet\Services\zapret",
        ) as k:
            val, _ = winreg.QueryValueEx(k, "zapret-discord-youtube")
            return val
    except OSError:
        return ""


def get_service_status() -> dict:
    """Return a dict with status of zapret, WinDivert, winws2 process."""
    zapret = _service_state("zapret") or "NOT_INSTALLED"
    windivert = _service_state("WinDivert") or "NOT_INSTALLED"
    r = _run(["tasklist", "/FI", "IMAGENAME eq winws2.exe"])
    winws2_running = "winws2.exe" in r.stdout.lower()
    return {
        "zapret": zapret,
        "windivert": windivert,
        "winws2_running": winws2_running,
        "strategy": get_current_strategy(),
    }


# ---------------------------------------------------------------------------
# TCP timestamps
# ---------------------------------------------------------------------------

def tcp_timestamps_enabled() -> bool:
    r = _run(["netsh", "interface", "tcp", "show", "global"])
    text = r.stdout.lower()
    if "timestamps" not in text:
        return False
    for line in r.stdout.splitlines():
        if "timestamps" in line.lower() and "enabled" in line.lower():
            return True
    return False


def enable_tcp_timestamps() -> bool:
    r = _run(["netsh", "interface", "tcp", "set", "global", "timestamps=enabled"])
    return r.returncode == 0


# ---------------------------------------------------------------------------
# User lists init
# ---------------------------------------------------------------------------

def ensure_user_lists(zapret_dir: Path) -> None:
    lists = _lists(zapret_dir)
    p = lists / "ipset-exclude-user.txt"
    if not p.exists():
        p.write_text("203.0.113.113/32\n", encoding="utf-8")

    p = lists / "list-general-user.txt"
    if not p.exists():
        p.write_text("# Never leave this file empty\ndomain.example.abc\n", encoding="utf-8")

    p = lists / "list-exclude-user.txt"
    if not p.exists():
        p.write_text("domain.example.abc\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# Strategy (BAT) listing
# ---------------------------------------------------------------------------

def list_strategies(zapret_dir: Path) -> list[str]:
    """Return sorted list of .bat files (excluding service*.bat).
    Empty list when the core directory does not exist."""
    if not zapret_dir.exists():
        return []
    bats = [
        f.name for f in zapret_dir.iterdir()
        if f.is_file()
        and f.suffix.lower() == ".bat"
        and not f.name.lower().startswith("service")
    ]
    # Natural sort: pad numbers
    def nat_key(s):
        return [int(c) if c.isdigit() else c for c in re.split(r"(\d+)", s)]

    return sorted(bats, key=nat_key)


# ---------------------------------------------------------------------------
# Game filter
# ---------------------------------------------------------------------------

def _settings_dir() -> Path:
    """User settings live outside the core dir so they survive core updates."""
    d = _app_data_dir() / "settings"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _migrated_setting(zapret_dir: Path, file_name: str) -> Path:
    """
    Settings path in %LOCALAPPDATA%\\ZapretUI\\settings, migrating the legacy
    location inside the core dir (utils/) on first use.
    """
    new = _settings_dir() / file_name
    if not new.exists():
        old = zapret_dir / "utils" / file_name
        if old.exists():
            try:
                new.write_text(old.read_text(encoding="utf-8", errors="replace"),
                               encoding="utf-8")
                old.unlink(missing_ok=True)
            except OSError:
                pass
    return new


def _game_flag_file(zapret_dir: Path) -> Path:
    return _migrated_setting(zapret_dir, "game_filter.enabled")


def _validate_port_range(s: str) -> bool:
    s = s.strip()
    if not s:
        return False
    for part in s.split(","):
        part = part.strip()
        m = re.fullmatch(r"(\d{1,5})(?:-(\d{1,5}))?", part)
        if not m:
            return False
        a, b = int(m.group(1)), int(m.group(2) or m.group(1))
        if a > 65535 or b > 65535 or a > b:
            return False
    return True


def get_game_filter(zapret_dir: Path) -> dict:
    flag = _game_flag_file(zapret_dir)
    result = {
        "mode": "disabled",
        "tcp_range": "1024-65535",
        "udp_range": "1024-65535",
    }
    if not flag.exists():
        return result
    for line in flag.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if "=" not in line:
            # bare key
            if line.lower() == "all":
                result["mode"] = "all"
            elif line.lower() == "tcp":
                result["mode"] = "tcp"
            elif line.lower() == "udp":
                result["mode"] = "udp"
            continue
        k, _, v = line.partition("=")
        k, v = k.strip().lower(), v.strip()
        if k == "mode":
            result["mode"] = v
        elif k == "tcp" and v and _validate_port_range(v):
            result["tcp_range"] = v
        elif k == "udp" and v and _validate_port_range(v):
            result["udp_range"] = v
    return result


def save_game_filter(zapret_dir: Path, mode: str, tcp_range: str, udp_range: str) -> None:
    flag = _game_flag_file(zapret_dir)
    if mode == "disabled":
        flag.unlink(missing_ok=True)
        return
    flag.write_text(
        f"mode={mode}\ntcp={tcp_range}\nudp={udp_range}\n",
        encoding="utf-8",
    )


# ---------------------------------------------------------------------------
# YouTube WS
# ---------------------------------------------------------------------------

YOUTUBE_WS_MODES = ["disabled", "ws-fake", "ws-disorder", "ws-disorder2"]


def _youtube_ws_file(zapret_dir: Path) -> Path:
    return _migrated_setting(zapret_dir, "youtube_ws.enabled")


def get_youtube_ws_mode(zapret_dir: Path) -> str:
    f = _youtube_ws_file(zapret_dir)
    if not f.exists():
        return "ws-disorder"
    for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.fullmatch(r"mode=([a-zA-Z][a-zA-Z0-9-]*)", line.strip())
        if m:
            return m.group(1)
    return "ws-disorder"


def save_youtube_ws_mode(zapret_dir: Path, mode: str) -> None:
    f = _youtube_ws_file(zapret_dir)
    f.write_text(f"mode={mode}\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# Check-updates switch
# ---------------------------------------------------------------------------

def _check_updates_flag(zapret_dir: Path) -> Path:
    return _migrated_setting(zapret_dir, "check_updates.enabled")


def get_check_updates(zapret_dir: Path) -> bool:
    return _check_updates_flag(zapret_dir).exists()


def set_check_updates(zapret_dir: Path, enabled: bool) -> None:
    flag = _check_updates_flag(zapret_dir)
    if enabled:
        flag.write_text("ENABLED\n", encoding="utf-8")
    else:
        flag.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Autostart (app-as-service): the app itself runs at logon and auto-starts
# the last active strategy.
#
# The app requires administrator rights (UAC manifest). An elevated exe
# started from HKCU\...\Run is NOT reliable at logon — Windows may drop the
# consent prompt and the process never launches. So autostart is implemented
# as a Task Scheduler logon task with "run with highest privileges": it
# starts elevated at logon without any UAC prompt. Legacy Run-key entries
# (v1.0.0) are migrated away on first check.
# ---------------------------------------------------------------------------

_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
# Legacy v1.0.0 Run-key value name — kept only to detect and remove it.
_RUN_VALUE_NAME = "ZapretManager"
_TASK_NAME = "ZapretUI"
# Legacy task name used by v1.0.x — migrated to _TASK_NAME on first check.
_LEGACY_TASK_NAME = "GATE"


def _autostart_command() -> str:
    """Command line the scheduled task will execute at logon."""
    if getattr(sys, "frozen", False):
        # Packaged exe (PyInstaller etc.) — just run itself
        return f'"{sys.executable}"'
    exe = Path(sys.executable)
    if exe.name.lower() == "python.exe":
        pw = exe.with_name("pythonw.exe")
        if pw.exists():
            exe = pw  # pythonw → no console window at login
    script = Path(__file__).resolve().parent / "main.py"
    return f'"{exe}" "{script}"'


# All schtasks invocations must hide their console window: some of them
# run from the 5-second status poll, and a flashing console steals focus
# from other apps every tick.
_NOCW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _task_exists() -> bool:
    try:
        r = subprocess.run(["schtasks", "/Query", "/TN", _TASK_NAME],
                           capture_output=True,
                           creationflags=_NOCW)
        return r.returncode == 0
    except OSError:
        return False


def _legacy_task_exists() -> bool:
    try:
        r = subprocess.run(["schtasks", "/Query", "/TN", _LEGACY_TASK_NAME],
                           capture_output=True,
                           creationflags=_NOCW)
        return r.returncode == 0
    except OSError:
        return False


def _delete_legacy_task() -> None:
    subprocess.run(["schtasks", "/Delete", "/F", "/TN", _LEGACY_TASK_NAME],
                   capture_output=True, creationflags=_NOCW)


def _remove_legacy_run_key() -> None:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0,
                            winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, _RUN_VALUE_NAME)
    except OSError:
        pass


def _legacy_run_key_enabled() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as key:
            value, _ = winreg.QueryValueEx(key, _RUN_VALUE_NAME)
            return bool(value)
    except OSError:
        return False


def get_autostart() -> bool:
    if _task_exists():
        return True
    # Legacy (v1.0.x): task registered under the old "GATE" name —
    # recreate it under the new name and remove the old one.
    if _legacy_task_exists():
        _delete_legacy_task()
        try:
            set_autostart(True)
            return True
        except OSError:
            return False
    # Legacy install (v1.0.0): Run key entry — migrate it to the task.
    if _legacy_run_key_enabled():
        try:
            set_autostart(True)
            return True
        except OSError:
            return False
    return False


def set_autostart(enabled: bool) -> None:
    # The Run key is obsolete in all cases — always clean it up.
    _remove_legacy_run_key()
    if enabled:
        # Wrap the command in quotes for the task and escape inner quotes
        # (\") so schtasks receives the full "exe" [args] as one token.
        escaped = _autostart_command().replace('"', '\\"')
        cmd = (f'schtasks /Create /F /TN "{_TASK_NAME}" '
               f'/TR "{escaped}" /SC ONLOGON /RL HIGHEST')
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True,
                           creationflags=_NOCW)
        if r.returncode != 0:
            detail = (r.stdout or r.stderr or "").strip()
            raise OSError(detail or f"schtasks exited with {r.returncode}")
    else:
        subprocess.run(["schtasks", "/Delete", "/F", "/TN", _TASK_NAME],
                       capture_output=True, creationflags=_NOCW)


# ---------------------------------------------------------------------------
# IPSet filter status
# ---------------------------------------------------------------------------

def get_ipset_status(zapret_dir: Path) -> str:
    """Returns 'loaded', 'none', or 'any'."""
    f = _lists(zapret_dir) / "ipset-all.txt"
    try:
        text = f.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return "any"
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    if not lines:
        return "any"
    if lines == ["203.0.113.113/32"]:
        return "none"
    return "loaded"


def toggle_ipset(zapret_dir: Path) -> str:
    """Cycle loaded→none→any→loaded. Returns new status."""
    lists = _lists(zapret_dir)
    list_file = lists / "ipset-all.txt"
    backup = lists / "ipset-all.txt.backup"
    status = get_ipset_status(zapret_dir)

    if status == "loaded":
        # → none: backup and write placeholder
        if backup.exists():
            backup.unlink()
        list_file.rename(backup)
        list_file.write_text("203.0.113.113/32\n", encoding="utf-8")
    elif status == "none":
        # → any: empty file (backup is kept for the next 'loaded')
        list_file.write_text("", encoding="utf-8")
    else:
        # any → loaded: restore backup, or fetch a fresh list so the
        # toggle never gets stuck on 'any' when no backup exists.
        if backup.exists():
            list_file.unlink(missing_ok=True)
            backup.rename(list_file)
        else:
            result = update_ipset(zapret_dir)
            if not result["ok"]:
                return "any"  # download failed, stay as-is

    return get_ipset_status(zapret_dir)


# ---------------------------------------------------------------------------
# Service install / remove
# ---------------------------------------------------------------------------

def _resolve_bat_args(zapret_dir: Path, bat_name: str, game_filter: dict, yt_mode: str) -> str | None:
    """
    Parse a strategy .bat and extract the winws2.exe arguments.
    Returns the final --chdir ... string, or None on failure.
    """
    bat_path = zapret_dir / bat_name
    try:
        lines = bat_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except Exception:
        return None

    # Build GameFilter substitution values (mirrors game_switch_status logic)
    gf = game_filter
    mode = gf["mode"]
    tcp_range = gf["tcp_range"]
    udp_range = gf["udp_range"]

    if mode == "all":
        game_filter_val = tcp_range
        game_filter_tcp = tcp_range
        game_filter_udp = udp_range
    elif mode == "tcp":
        game_filter_val = tcp_range
        game_filter_tcp = tcp_range
        game_filter_udp = "12"
    elif mode == "udp":
        game_filter_val = udp_range
        game_filter_tcp = "12"
        game_filter_udp = udp_range
    else:
        game_filter_val = "12"
        game_filter_tcp = "12"
        game_filter_udp = "12"

    # YouTube WS substitution: build YoutubeWSOptions / YoutubeWSProfile strings
    yt_map = _youtube_ws_subst(zapret_dir, yt_mode)

    args = "--chdir"
    capture = False
    for raw in lines:
        line = raw.rstrip()
        if not capture:
            if re.search(r"(?i)start\b.*winws2\.exe", line):
                # strip everything up to and including "winws2.exe"
                tail = re.split(r'(?i)winws2\.exe"?', line, maxsplit=1)
                if len(tail) < 2:
                    continue
                line = tail[1]
                capture = True
            else:
                continue

        if capture:
            # Skip blank lines inside a continued command block.
            # (cmd's `for /f` in service.bat skips them automatically;
            # without this, parsing stops at the first blank line and
            # winws2 gets almost no rules.)
            if not line.strip():
                continue
            continued = line.endswith("^")
            if continued:
                line = line[:-1]
            line = line.strip()

            # Variable substitution
            line = line.replace("%BIN%", ".\\")
            line = line.replace("%LISTS%", "..\\lists\\")
            line = line.replace("%LUA%", "..\\lua\\")
            line = line.replace("%GameFilter%", game_filter_val)
            line = line.replace("%GameFilterTCP%", game_filter_tcp)
            line = line.replace("%GameFilterUDP%", game_filter_udp)
            line = line.replace("%YoutubeWSOptions%", yt_map.get("options", ""))
            line = line.replace("%YoutubeWSProfile%", yt_map.get("profile", ""))

            if line:
                args += " " + line

            if not continued:
                break

    # Escape quotes for sc create binPath
    args = args.replace('"', '\\"')
    return args if capture else None


def _youtube_ws_subst(zapret_dir: Path, mode: str) -> dict:
    """
    Returns {'options': ..., 'profile': ...} for the given YouTube WS mode.
    Mirrors youtube_ws_status logic from service.bat.
    """
    if mode == "disabled":
        return {"options": "", "profile": ""}

    _actions_map = {
        "ws-fake": '--lua-desync=fake:blob=gz:tcp_seq=-10000:tcp_ack=-66000:ip_id=zero:repeats=5 --lua-desync=multidisorder:pos=1,midsld:ip_id=zero',
        "ws-disorder": '--lua-desync=multidisorder:pos=1,midsld-1:ip_id=zero',
        "ws-disorder2": '--lua-desync=multidisorder:pos=1,sld+2,midsld+2,endhost-3:ip_id=zero',
    }
    _extra_map = {
        "ws-fake": '--blob=gz:0x00000000',
        "ws-disorder": '',
        "ws-disorder2": '',
    }

    actions = _actions_map.get(mode, "")
    extra = _extra_map.get(mode, "")

    lua = str(zapret_dir / "lua")
    options = (
        f'--wf-tcp-empty=1 --ipcache-hostname=1 '
        f'--lua-init=@"..\\lua\\wssize-compensate.lua" --lua-init=@"..\\lua\\wssize-retry.lua"'
    )
    if extra:
        options += f" {extra}"

    profile = (
        f'--name=GooglevideoWS --filter-tcp=443 --hostlist-domains=googlevideo.com '
        f'--payload=all --in-range=-s1 --lua-desync=wssize_first_retry '
        f'--lua-desync=wssize_compensate --in-range=x --lua-desync=wssize:wsize=1:scale=1 '
        f'--payload=tls_client_hello {actions} --new'
    )
    return {"options": options, "profile": profile}


def install_service(zapret_dir: Path, bat_name: str) -> dict[str, str]:
    """
    Install (or reinstall) the zapret service using the chosen .bat strategy.
    Returns {'ok': bool, 'output': str}.
    """
    game_filter = get_game_filter(zapret_dir)
    yt_mode = get_youtube_ws_mode(zapret_dir)

    parsed_args = _resolve_bat_args(zapret_dir, bat_name, game_filter, yt_mode)
    if parsed_args is None:
        return {"ok": False, "output": f"Could not parse winws2 command from {bat_name}"}

    bin_path = str(_bin(zapret_dir)) + "\\"
    exe_path = str(_bin(zapret_dir) / "winws2.exe")

    # Enable TCP timestamps
    enable_tcp_timestamps()

    out_lines = []

    # Stop and delete existing service
    _run(["net", "stop", "zapret"])
    _run(["sc", "delete", "zapret"])

    # Create service
    bin_path_arg = f'"{exe_path}" {parsed_args}'
    r = _run([
        "sc", "create", "zapret",
        "binPath=", bin_path_arg,
        "DisplayName=", "zapret",
        "start=", "auto",
    ])
    out_lines.append(r.stdout or r.stderr or "")

    # Description
    _run(["sc", "description", "zapret", "Zapret DPI bypass software"])

    # Start
    r2 = _run(["sc", "start", "zapret"])
    out_lines.append(r2.stdout or r2.stderr or "")

    # Registry tag
    stem = Path(bat_name).stem
    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"System\CurrentControlSet\Services\zapret",
            access=winreg.KEY_SET_VALUE,
        ) as k:
            winreg.SetValueEx(k, "zapret-discord-youtube", 0, winreg.REG_SZ, stem)
    except OSError as e:
        out_lines.append(f"Registry write failed: {e}")

    success = r.returncode == 0
    return {"ok": success, "output": "\n".join(out_lines)}


def switch_strategy(zapret_dir: Path, bat_name: str) -> dict:
    """
    Switch the active strategy to `bat_name` without any prompts.

    Modes:
      - service installed & running  -> sc config binPath + restart (mode='service')
      - service installed & stopped  -> sc config only, applies on next start (mode='service')
      - no service, winws2 running   -> kill and relaunch directly (mode='direct')
      - nothing active               -> selection remembered for next start (mode='select')

    Returns {'ok': '1'/'0', 'output': str, 'mode': str}.
    """
    game_filter = get_game_filter(zapret_dir)
    yt_mode = get_youtube_ws_mode(zapret_dir)
    parsed_args = _resolve_bat_args(zapret_dir, bat_name, game_filter, yt_mode)
    if parsed_args is None:
        return {"ok": "0", "output": f"Could not parse winws2 command from {bat_name}", "mode": "select"}

    status = get_service_status()

    # --- Service mode -------------------------------------------------------
    if _service_exists("zapret"):
        enable_tcp_timestamps()
        exe_path = str(_bin(zapret_dir) / "winws2.exe")
        bin_path_arg = f'"{exe_path}" {parsed_args}'
        r = _run(["sc", "config", "zapret", "binPath=", bin_path_arg])

        # Update registry tag (stem, same as service.bat / install_service)
        stem = Path(bat_name).stem
        reg_note = ""
        try:
            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"System\CurrentControlSet\Services\zapret",
                access=winreg.KEY_SET_VALUE,
            ) as k:
                winreg.SetValueEx(k, "zapret-discord-youtube", 0, winreg.REG_SZ, stem)
        except OSError as e:
            reg_note = f"Registry write failed: {e}"

        if r.returncode != 0:
            return {"ok": "0",
                    "output": (r.stdout or r.stderr or "sc config failed") + reg_note,
                    "mode": "service"}

        # Restart only if it is actually running now
        if status.get("winws2_running") or status.get("zapret") == "RUNNING":
            _run(["net", "stop", "zapret"])
            r2 = _run(["sc", "start", "zapret"], timeout=60)
            ok = r2.returncode == 0
            return {"ok": "1" if ok else "0",
                    "output": (r2.stdout or r2.stderr or "") + reg_note,
                    "mode": "service"}
        return {"ok": "1", "output": f"Strategy updated for next start. {reg_note}".strip(),
                "mode": "service"}

    # --- Direct mode --------------------------------------------------------
    if status.get("winws2_running"):
        res = run_strategy_direct(zapret_dir, bat_name)
        res.setdefault("mode", "direct")
        return res

    # --- Nothing active: just remember the selection -------------------------
    return {"ok": "1", "output": f"{bat_name} selected (will be used on next start).",
            "mode": "select"}


def remove_services() -> dict[str, str]:
    """Stop and remove zapret + WinDivert services, kill winws2.exe."""
    out_lines = []

    if _service_exists("zapret"):
        r = _run(["net", "stop", "zapret"])
        out_lines.append(r.stdout)
        r = _run(["sc", "delete", "zapret"])
        out_lines.append(r.stdout)
    else:
        out_lines.append('Service "zapret" is not installed.')

    # Kill winws processes
    r = _run(["tasklist"])
    if "winws" in r.stdout.lower():
        _run(["taskkill", "/IM", "winws.exe", "/IM", "winws2.exe", "/F"])
        out_lines.append("Killed winws2.exe")

    # WinDivert
    if _service_exists("WinDivert"):
        _run(["net", "stop", "WinDivert"])
        r = _run(["sc", "delete", "WinDivert"])
        out_lines.append(r.stdout)

    _run(["net", "stop", "WinDivert14"])
    _run(["sc", "delete", "WinDivert14"])

    return {"ok": True, "output": "\n".join(out_lines)}


# ---------------------------------------------------------------------------
# IPSet update
# ---------------------------------------------------------------------------

def start_service() -> dict[str, str]:
    """Start the zapret Windows service."""
    if not _service_exists("zapret"):
        return {"ok": "0", "output": "Service 'zapret' is not installed."}
    r = _run(["sc", "start", "zapret"], timeout=60)
    out = ((r.stdout or "") + (r.stderr or "")).strip()
    return {"ok": "1" if r.returncode == 0 else "0", "output": out}


def stop_service() -> dict[str, str]:
    """Stop the zapret Windows service and the WinDivert driver service."""
    if not _service_exists("zapret"):
        return {"ok": "0", "output": "Service 'zapret' is not installed."}
    r = _run(["sc", "stop", "zapret"], timeout=60)
    out = ((r.stdout or "") + (r.stderr or "")).strip()
    ok = r.returncode == 0

    wd_ok, wd_msg = _stop_windivert_service()
    if wd_msg:
        out = f"{out}\n{wd_msg}" if out else wd_msg
    ok = ok and wd_ok
    return {"ok": "1" if ok else "0", "output": out}


def run_strategy_direct(zapret_dir: Path, bat_name: str) -> dict[str, str]:
    """
    Run the chosen strategy directly as a standalone winws2.exe process,
    without installing a Windows service. Used when the user declines
    service installation.
    """
    exe = _bin(zapret_dir) / "winws2.exe"
    if not exe.exists():
        return {"ok": "0", "output": f"{exe} not found."}

    game_filter = get_game_filter(zapret_dir)
    yt_mode = get_youtube_ws_mode(zapret_dir)
    parsed_args = _resolve_bat_args(zapret_dir, bat_name, game_filter, yt_mode)
    if parsed_args is None:
        return {"ok": "0", "output": f"Could not parse winws2 command from {bat_name}"}

    enable_tcp_timestamps()

    # Kill leftover direct process (only safe when no service exists,
    # otherwise we would kill the service's own winws2).
    if not _service_exists("zapret"):
        _run(["taskkill", "/IM", "winws2.exe", "/F"])

    # Make sure the WinDivert driver service is startable before launching
    # (a marked-for-deletion leftover fails with 1058 — the stop->start bug).
    wd_ok, wd_msg = _ensure_windivert_for_launch(zapret_dir)
    if not wd_ok:
        return {"ok": "0", "output": wd_msg}

    # Unescape quotes for direct CreateProcess (they were escaped for sc binPath)
    args = parsed_args.replace('\\"', '"')
    cmd = f'"{exe}" {args}'

    # Capture winws2 output to a log file for diagnostics
    log_path = _app_data_dir() / "winws2_direct.log"
    try:
        log_file = open(log_path, "w", encoding="utf-8", errors="replace")
    except OSError:
        log_file = None
    try:
        subprocess.Popen(
            cmd,
            cwd=str(_bin(zapret_dir)),
            stdout=log_file if log_file else subprocess.DEVNULL,
            stderr=subprocess.STDOUT if log_file else subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except OSError as e:
        if log_file:
            log_file.close()
        return {"ok": "0", "output": f"Failed to start winws2.exe: {e}"}

    # Give it a moment and verify the process is alive
    time.sleep(1.5)
    r = _run(["tasklist", "/FI", "IMAGENAME eq winws2.exe"])
    if "winws2.exe" in r.stdout.lower():
        set_last_direct_strategy(bat_name)
        return {"ok": "1", "output": f"{bat_name} started directly (no service). Log: {log_path.name}"}

    # Process died — surface the captured output to help debugging
    tail = ""
    if log_file:
        try:
            log_file.close()
            content = log_path.read_text(encoding="utf-8", errors="replace").strip()
            if content:
                tail = ": " + content[-300:]
        except OSError:
            pass
    wd_state = _service_state("WinDivert") or "not installed"
    return {"ok": "0", "output": f"winws2.exe exited immediately{tail} "
            f"(WinDivert: {wd_state}) — check the strategy arguments."}


_LAST_DIRECT_FILE = _app_data_dir() / "last_direct.txt"


def set_last_direct_strategy(bat_name: str) -> None:
    """Remember which strategy was last started directly (survives app restart)."""
    try:
        _LAST_DIRECT_FILE.write_text(bat_name, encoding="utf-8")
    except OSError:
        pass


def get_last_direct_strategy() -> str:
    try:
        return _LAST_DIRECT_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _ensure_windivert_for_launch(zapret_dir: Path) -> tuple[bool, str]:
    """Make sure the WinDivert driver service is usable before winws2 launches.

    Upstream WinDivert.dll ALWAYS marks the service for deletion right after
    a successful StartService — both when it creates the service itself and
    when it finds an existing one (the 'exists' path jumps into the same
    start-and-mark block). A service that is marked AND STOPPED can no
    longer be started: StartService fails with 1058 ("The service cannot be
    started, either because it is disabled or because it has no enabled
    devices associated with it."), and `sc qc` reports it as START_TYPE 4
    DISABLED. The mark lifts only when Windows releases the service (stopped
    + all handles closed) — sometimes minutes later; that was the stop->start
    bug. A marked but RUNNING service is fine: StartService then returns
    ERROR_SERVICE_ALREADY_RUNNING, which the DLL accepts as success WITHOUT
    re-marking.

    Strategy (agreed 'option A'): keep the driver loaded between strategy
    runs — the power button only kills winws2.exe (see stop_strategy_direct).
    This function then has three states to cope with:

      RUNNING  -> leave alone; winws2 attaches to the already loaded driver
                  (the normal, instant path)
      absent   -> pre-create the service (same binPath the DLL would use:
                  WinDivert64.sys from the core's bin folder) so the DLL
                  finds it ready
      STOPPED  -> rare leftover (e.g. after a core update, which must unload
                  the driver to replace WinDivert64.sys). Try to start it;
                  if it is marked-for-deletion (sc config -> 1072) or simply
                  won't start, delete it, wait (bounded) for Windows to
                  release it and pre-create it again"""
    state = _service_state("WinDivert")
    if state == "RUNNING":
        return True, ""
    if state is None:
        return _create_windivert_service(zapret_dir)

    # Present but not running: try to make it startable.
    cfg = _run(["sc", "config", "WinDivert", "start=", "demand"], timeout=30)
    if cfg.returncode == 0:
        # 1056 = already running — a benign race, treat as success.
        if _run(["sc", "start", "WinDivert"], timeout=60).returncode in (0, 1056):
            return True, ""

    # Marked for deletion, broken binPath or otherwise stuck: remove it and
    # wait for the SCM to finish releasing it, then recreate from scratch.
    _run(["sc", "delete", "WinDivert"], timeout=30)
    deadline = time.time() + 25.0
    while time.time() < deadline:
        if _service_state("WinDivert") is None:
            return _create_windivert_service(zapret_dir)
        time.sleep(1.0)
    return False, ("WinDivert driver is still being released by another "
                   "process and cannot be reset right now. Wait a few "
                   "seconds and try starting the strategy again.")


def _create_windivert_service(zapret_dir: Path) -> tuple[bool, str]:
    """Pre-create the WinDivert driver service (demand start).

    Uses the same binPath the WinDivert.dll would pick on a fresh install
    (the WinDivert64.sys sitting next to winws2.exe), so winws2 finds a
    ready service and the launch path is deterministic (missing driver file
    is reported here with a clear message instead of failing inside winws2).
    Uses the service API directly to avoid sc.exe quoting pitfalls."""
    sys_file = _bin(zapret_dir) / "WinDivert64.sys"
    if not sys_file.exists():
        alt = _bin(zapret_dir) / "WinDivert.sys"
        sys_file = alt if alt.exists() else sys_file
        if not sys_file.exists():
            return False, ("WinDivert64.sys is missing from the core. "
                           "Reinstall the core via Tools \u2192 Reinstall Core.")
    advapi32 = ctypes.windll.advapi32
    advapi32.OpenSCManagerW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR,
                                        wintypes.DWORD]
    advapi32.OpenSCManagerW.restype = wintypes.HANDLE
    advapi32.CreateServiceW.argtypes = [
        wintypes.HANDLE, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
        wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.LPCWSTR,
        wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD), wintypes.LPCWSTR,
        wintypes.LPCWSTR, wintypes.LPCWSTR,
    ]  # 13 params: hSCManager, name, display, access, type, start, error,
        # binPath, loadOrderGroup, lpdwTagId(LPDWORD), dependencies,
        # serviceStartName, password
    advapi32.CreateServiceW.restype = wintypes.HANDLE
    kernel32 = ctypes.windll.kernel32
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.GetLastError.restype = wintypes.DWORD
    scm = advapi32.OpenSCManagerW(None, None, 0x0002)  # SC_MANAGER_CREATE_SERVICE
    if not scm:
        return False, (f"Cannot open the service control manager "
                       f"(error {kernel32.GetLastError()}).")
    try:
        svc = advapi32.CreateServiceW(
            scm, "WinDivert", "WinDivert", 0x000F01FF,  # SERVICE_ALL_ACCESS
            1,    # SERVICE_KERNEL_DRIVER
            3,    # SERVICE_DEMAND_START
            1,    # SERVICE_ERROR_NORMAL
            str(sys_file), None, None, None, None, None)
        if svc:
            kernel32.CloseHandle(svc)
            return True, ""
        err = kernel32.GetLastError()
        if err == 1073:  # ERROR_SERVICE_EXISTS — another process won the race
            return True, ""
        return False, f"Failed to create the WinDivert service (error {err})."
    finally:
        kernel32.CloseHandle(scm)


def _stop_windivert_service() -> tuple[bool, str]:
    """Unload the WinDivert driver (net stop), leaving the service installed.

    Used ONLY where the driver file itself must be unlocked — i.e. before
    replacing core files (stop_for_core_update) and in the legacy service
    mode (stop_service). Normal strategy stop does NOT call this (see
    stop_strategy_direct): stopping leaves the DLL-marked service in a
    stopped state that Windows may take minutes to release, blocking the
    next launch with 1058. _ensure_windivert_for_launch copes with that
    state if it ever occurs."""
    if _service_state("WinDivert") is None:
        return True, ""
    _run(["net", "stop", "WinDivert"], timeout=60)
    # Confirm the driver actually unloaded (it may take a moment).
    deadline = time.time() + 10.0
    while time.time() < deadline:
        if _service_state("WinDivert") != "RUNNING":
            return True, "WinDivert stopped"
        time.sleep(0.5)
    return False, "WinDivert could not be stopped (still running)"


def stop_strategy_direct() -> dict[str, str]:
    """Stop a directly-run winws2.exe process.

    The WinDivert driver service is deliberately LEFT RUNNING. WinDivert.dll
    marks the service for deletion right after starting it, and a marked
    service cannot be started again until Windows fully releases it (this
    can take minutes) — that was the stop->start bug (error 1058). A loaded
    but idle driver costs nothing: it filters nothing without an open handle,
    and the next launch attaches to it instantly (StartService returns
    ERROR_SERVICE_ALREADY_RUNNING, which the DLL treats as success without
    re-marking). The service entry itself disappears on reboot.
    """
    # Idempotent: nothing running is already the desired state.
    probe = _run(["tasklist", "/FI", "IMAGENAME eq winws2.exe"])
    if "winws2.exe" not in (probe.stdout or "").lower():
        return {"ok": "1", "output": ""}
    r = _run(["taskkill", "/IM", "winws2.exe", "/F"])
    out = ((r.stdout or "") + (r.stderr or "")).strip()
    ok = r.returncode == 0
    return {"ok": "1" if ok else "0", "output": out}


def stop_for_core_update() -> dict[str, str]:
    """Force-stop any running zapret strategy before replacing the core,
    so core files (winws2.exe, WinDivert64.sys) are not locked."""
    msgs = []
    ok = True

    state = _service_state("zapret")
    if state in ("RUNNING", "START_PENDING", "STOP_PENDING", "PAUSED"):
        r = _run(["net", "stop", "zapret"], timeout=60)
        if r.returncode == 0:
            msgs.append("zapret service stopped")
        else:
            ok = False
            msgs.append(f"Failed to stop the zapret service: "
                        f"{(r.stderr or r.stdout or '').strip()}")

    if get_service_status().get("winws2_running"):
        r = _run(["taskkill", "/IM", "winws2.exe", "/F"])
        if r.returncode == 0:
            msgs.append("winws2.exe stopped")
        else:
            ok = False
            msgs.append("Failed to stop winws2.exe")

    wd_ok, wd_msg = _stop_windivert_service()
    if wd_msg:
        msgs.append(wd_msg)
    if not wd_ok:
        ok = False

    if not msgs:
        msgs.append("Nothing was running.")
    return {"ok": ok, "output": "; ".join(msgs)}


def update_ipset(zapret_dir: Path, progress_cb=None) -> dict[str, str]:
    url = f"https://raw.githubusercontent.com/{CORE_REPO}/main/.service/ipset-service.txt"
    out = str(_lists(zapret_dir) / "ipset-all.txt")

    if progress_cb:
        progress_cb("Downloading ipset-all.txt…")

    # Try curl first
    curl = shutil.which("curl")
    if curl:
        r = _run([curl, "--ssl-revoke-best-effort", "-L", "-f", "-o", out, url], timeout=60)
        if r.returncode == 0:
            return {"ok": True, "output": "IPSet updated successfully."}

    # Fallback: PowerShell
    ps = (
        f"$res = Invoke-WebRequest -Uri '{url}' -TimeoutSec 30 -UseBasicParsing; "
        f"if ($res.StatusCode -eq 200) {{ $res.Content | Out-File -FilePath '{out}' -Encoding UTF8 }} else {{ exit 1 }}"
    )
    r = _run_ps(ps, timeout=60)
    if r.returncode == 0:
        return {"ok": True, "output": "IPSet updated successfully."}
    return {"ok": False, "output": r.stderr or "Download failed."}


# ---------------------------------------------------------------------------
# Hosts update
# ---------------------------------------------------------------------------

def update_hosts(zapret_dir: Path, progress_cb=None) -> dict:
    """
    Returns {'ok': bool, 'needs_update': bool, 'temp_file': str, 'output': str}.
    When needs_update=True the caller should open notepad + explorer.
    """
    url = f"https://raw.githubusercontent.com/{CORE_REPO}/main/.service/hosts"
    import tempfile, random
    cache_buster = str(random.randint(100000, 999999))
    req_url = f"{url}?t={cache_buster}"

    temp_file = os.path.join(tempfile.gettempdir(), "zapret_hosts.txt")
    if progress_cb:
        progress_cb("Downloading hosts file…")

    curl = shutil.which("curl")
    if curl:
        r = _run([curl, "-L", "-s", "-f", "-o", temp_file, req_url], timeout=30)
    else:
        ps = (
            f"$res = Invoke-WebRequest -Uri '{req_url}' -TimeoutSec 10 -UseBasicParsing; "
            f"if ($res.StatusCode -eq 200) {{ $res.Content | Out-File -FilePath '{temp_file}' -Encoding UTF8 }}"
        )
        r = _run_ps(ps, timeout=30)

    if not os.path.exists(temp_file):
        return {"ok": False, "needs_update": False, "temp_file": "", "output": "Failed to download hosts file."}

    with open(temp_file, encoding="utf-8", errors="replace") as fh:
        repo_lines = [l.rstrip() for l in fh if l.strip()]

    if not repo_lines:
        return {"ok": False, "needs_update": False, "temp_file": "", "output": "Downloaded hosts file is empty."}

    hosts_path = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), r"System32\drivers\etc\hosts")
    try:
        hosts_text = Path(hosts_path).read_text(encoding="utf-8", errors="replace")
    except Exception:
        hosts_text = ""

    needs = repo_lines[0] not in hosts_text or repo_lines[-1] not in hosts_text
    return {
        "ok": True,
        "needs_update": needs,
        "temp_file": temp_file,
        "hosts_path": hosts_path,
        "output": "Up to date." if not needs else "Hosts file needs updating.",
    }


# ---------------------------------------------------------------------------
# Version check
# ---------------------------------------------------------------------------

def check_updates() -> dict:
    """
    Compare the installed core version with the latest release of the fork
    CORE_REPO is the repo Zapret UI (CORE_REPO).
    """
    local = get_core_version()
    remote = _fetch_core_version()
    if not remote:
        return {"ok": False, "output": "Failed to fetch version info."}
    up_to_date = bool(local) and local == remote
    return {
        "ok": True,
        "local": local or "unknown",
        "remote": remote,
        "up_to_date": up_to_date,
        "release_url": f"https://github.com/{CORE_REPO}/releases/tag/{remote}",
        "download_url": f"https://github.com/{CORE_REPO}/releases/latest",
    }


# ---------------------------------------------------------------------------
# App self-update (the app itself, from TheSsora/ZapretUI releases)
# ---------------------------------------------------------------------------

APP_REPO = "TheSsora/ZapretUI"
# Bump together with every release. Used as the "local" version.
APP_VERSION = "1.1.0"


def is_frozen() -> bool:
    """True when running as a packaged exe (PyInstaller), False in dev mode."""
    return bool(getattr(sys, "frozen", False))


def _version_tuple(v: str) -> tuple:
    """'v1.2.3' / '1.2.3-beta' -> (1, 2, 3). Non-numeric parts ignored."""
    parts = []
    for p in v.lstrip("vV").split("-")[0].split("."):
        try:
            parts.append(int(p))
        except ValueError:
            break
    return tuple(parts)


def check_app_update() -> dict:
    """Compare APP_VERSION with the latest release on GitHub."""
    import json
    import urllib.request
    try:
        req = urllib.request.Request(
            f"https://api.github.com/repos/{APP_REPO}/releases/latest",
            headers={"User-Agent": "ZapretUI",
                     "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.load(resp)
    except Exception:
        return {"ok": False, "output": "Failed to fetch version info."}

    remote = (data.get("tag_name") or "").lstrip("vV")
    if not remote:
        return {"ok": False, "output": "Latest release has no version tag."}

    download_url = ""
    for asset in data.get("assets") or []:
        name = asset.get("name", "").lower()
        if name in ("zapretui.exe", "gate.exe"):  # gate.exe: legacy v1.0.x releases
            download_url = asset.get("browser_download_url", "")
            break

    return {
        "ok": True,
        "frozen": is_frozen(),
        "local": APP_VERSION,
        "remote": remote,
        "up_to_date": _version_tuple(APP_VERSION) >= _version_tuple(remote),
        "download_url": download_url,
        "release_url": f"https://github.com/{APP_REPO}/releases/tag/{data.get('tag_name')}",
        "notes": data.get("body") or "",
    }


def download_app_update(download_url: str, progress_cb=None) -> dict:
    """
    Download the new exe next to the running one (as <name>.exe.new).
    Returns {'ok': bool, 'path': str, 'output': str}. Synchronous.
    """
    import urllib.request

    if not is_frozen():
        return {"ok": False, "path": "",
                "output": "Self-update is only available in the packaged "
                          "exe (not in dev mode)."}
    if not download_url:
        return {"ok": False, "path": "",
                "output": "The latest release has no app asset (ZapretUI.exe)."}

    target = Path(str(Path(sys.executable)) + ".new")
    try:
        req = urllib.request.Request(download_url,
                                     headers={"User-Agent": "ZapretUI"})
        with urllib.request.urlopen(req, timeout=60) as resp, \
                open(target, "wb") as fh:
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                fh.write(chunk)
                done += len(chunk)
                if progress_cb:
                    if total:
                        progress_cb(done * 100 // total,
                                    f"Downloading\u2026 {done // 1024} / "
                                    f"{total // 1024} KB")
                    else:
                        progress_cb(-1,
                                    f"Downloading\u2026 {done // 1024} KB")
        if target.stat().st_size == 0:
            target.unlink(missing_ok=True)
            return {"ok": False, "path": "",
                    "output": "Downloaded file is empty."}
        return {"ok": True, "path": str(target), "output": "Download complete."}
    except Exception as e:
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass
        return {"ok": False, "path": "", "output": str(e)}


def apply_app_update(new_exe: str) -> dict:
    """
    Swap the running exe with the downloaded one.
    Windows allows renaming a running executable, so:
      Current exe -> exe.old,  new exe -> exe (same name).
    The .old file is removed on the next start (see cleanup_old_update).
    """
    current = Path(sys.executable)
    old = Path(str(current) + ".old")
    new = Path(new_exe)
    try:
        old.unlink(missing_ok=True)
        current.rename(old)          # works while the exe is running
        new.rename(current)          # same directory -> atomic rename
    except OSError as e:
        # Try to roll back if the first rename succeeded but the second failed.
        try:
            if old.exists() and not current.exists():
                old.rename(current)
        except OSError:
            pass
        return {"ok": False,
                "output": f"Could not replace the executable:\n{e}\n\n"
                          "You can download the new version manually and "
                          "run it over the old one."}
    return {"ok": True, "output": "Update applied."}


def restart_app() -> None:
    """Launch the (updated) executable and quit the current instance.

    PYINSTALLER_RESET_ENVIRONMENT=1 forces the new instance to start as a
    fresh top-level onefile process. Without it, the new exe inherits
    this process' internal _PYI_* runtime environment (stale temp dir with
    the old launcher's PID baked into its name). Since the app runs elevated,
    PyInstaller then enforces its onefile parent-process security check
    and fails with "Security validation failure: invalid originating
    onefile parent process (PID not found!)" because the old launcher is
    already gone. See bootloader/src/pyi_main.c + pyi_security.c upstream.
    """
    env = dict(os.environ)
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    subprocess.Popen([sys.executable], env=env)
    os._exit(0)


def cleanup_old_update() -> None:
    """Remove a leftover .old exe from a previous self-update (on start)."""
    if not is_frozen():
        return
    old = Path(str(Path(sys.executable)) + ".old")
    try:
        old.unlink(missing_ok=True)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Diagnostics
# ---------------------------------------------------------------------------

def run_diagnostics(zapret_dir: Path) -> list[dict]:
    """
    Returns a list of {'label': str, 'status': 'ok'|'warn'|'error', 'detail': str}.
    """
    results = []

    def add(label, status, detail=""):
        results.append({"label": label, "status": status, "detail": detail})

    # BFE
    if _service_state("BFE") == "RUNNING":
        add("Base Filtering Engine", "ok")
    else:
        add("Base Filtering Engine", "error", "BFE is not running — required for zapret")

    # Proxy
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Internet Settings",
        ) as k:
            val, _ = winreg.QueryValueEx(k, "ProxyEnable")
            proxy_enabled = bool(val)
    except OSError:
        proxy_enabled = False

    if proxy_enabled:
        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Internet Settings",
            ) as k:
                srv, _ = winreg.QueryValueEx(k, "ProxyServer")
        except OSError:
            srv = "unknown"
        add("System proxy", "warn", f"Proxy is enabled: {srv} — disable if not needed")
    else:
        add("System proxy", "ok")

    # TCP timestamps
    if tcp_timestamps_enabled():
        add("TCP timestamps", "ok")
    else:
        ok = enable_tcp_timestamps()
        if ok:
            add("TCP timestamps", "ok", "Was disabled; enabled automatically")
        else:
            add("TCP timestamps", "error", "Could not enable TCP timestamps")

    # Adguard
    r = _run(["tasklist", "/FI", "IMAGENAME eq AdguardSvc.exe"])
    if "AdguardSvc.exe" in r.stdout:
        add("Adguard", "error", "Adguard running — may conflict with Discord")
    else:
        add("Adguard", "ok")

    # Killer services
    r = _run(["sc", "query"])
    sc_all = r.stdout
    if "killer" in sc_all.lower():
        add("Killer services", "error", "Killer services conflict with zapret")
    else:
        add("Killer services", "ok")

    # Intel Connectivity
    if "intel" in sc_all.lower() and "connectivity" in sc_all.lower():
        add("Intel Connectivity", "error", "Intel Connectivity Network Service conflicts with zapret")
    else:
        add("Intel Connectivity", "ok")

    # Check Point
    if "tracsvr" in sc_all.lower() or "epwd" in sc_all.lower():
        add("Check Point", "error", "Check Point services conflict with zapret")
    else:
        add("Check Point", "ok")

    # SmartByte
    if "smartbyte" in sc_all.lower():
        add("SmartByte", "error", "SmartByte conflicts with zapret — disable via services.msc")
    else:
        add("SmartByte", "ok")

    # Cyrillic path
    zpath = str(zapret_dir)
    has_cyrillic = bool(re.search(r"[а-яёА-ЯЁ]", zpath))
    if has_cyrillic:
        add("Cyrillic path", "warn", f"Path has Cyrillic characters: {zpath}")
    else:
        add("Cyrillic path", "ok")

    # OneDrive
    onedrive = os.environ.get("OneDrive", "")
    if onedrive and onedrive.lower() in str(zapret_dir).lower():
        add("OneDrive", "error", "zapret is inside a OneDrive folder — may cause issues")
    else:
        add("OneDrive", "ok")

    # WinDivert64.sys
    sys_files = list(_bin(zapret_dir).glob("*.sys"))
    if not sys_files:
        add("WinDivert64.sys", "error", "File not found in bin/")
    else:
        add("WinDivert64.sys", "ok")

    # VPN services
    vpn_found = [line.split(":")[1].strip() for line in sc_all.splitlines()
                 if "vpn" in line.lower() or "happservice" in line.lower()]
    if vpn_found:
        add("VPN services", "warn", f"VPN services found: {', '.join(vpn_found)} — disable while using zapret")
    else:
        add("VPN services", "ok")

    # Secure DNS
    ps = (
        "Get-ChildItem -Recurse -Path 'HKLM:System\\CurrentControlSet\\Services\\Dnscache\\InterfaceSpecificParameters\\' "
        "| Get-ItemProperty | Where-Object { $_.DohFlags -gt 0 } | Measure-Object | Select-Object -ExpandProperty Count"
    )
    r = _run_ps(ps)
    try:
        doh_count = int(r.stdout.strip())
    except Exception:
        doh_count = 0
    if doh_count > 0:
        add("Secure DNS", "ok")
    else:
        add("Secure DNS", "warn", "No encrypted DNS configured — recommended for best bypass")

    # Hosts file YouTube entries
    hosts_path = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), r"System32\drivers\etc\hosts")
    try:
        hosts_text = Path(hosts_path).read_text(encoding="utf-8", errors="replace")
        if "youtube.com" in hosts_text.lower() or "youtu.be" in hosts_text.lower():
            add("Hosts file", "warn", "hosts file has youtube.com / youtu.be entries — may block YouTube")
        else:
            add("Hosts file", "ok")
    except Exception:
        add("Hosts file", "warn", "Could not read hosts file")

    # WinDivert conflict
    winws_r = _run(["tasklist", "/FI", "IMAGENAME eq winws2.exe"])
    winws_running = "winws2.exe" in winws_r.stdout.lower()
    wd_state = _service_state("WinDivert")
    if not winws_running and wd_state in ("RUNNING", "STOP_PENDING"):
        add("WinDivert conflict", "warn", "winws2.exe not running but WinDivert is active — run Remove Services")
    else:
        add("WinDivert conflict", "ok")

    # Conflicting bypass services
    conflicting = ["GoodbyeDPI", "discordfix_zapret", "winws1", "winws2"]
    found_conflicts = [s for s in conflicting if _service_exists(s)]
    if found_conflicts:
        add("Conflicting bypasses", "error", f"Found: {', '.join(found_conflicts)}")
    else:
        add("Conflicting bypasses", "ok")

    return results


def remove_conflicting_services() -> dict[str, str]:
    """Remove known conflicting bypass services."""
    targets = ["GoodbyeDPI", "discordfix_zapret", "winws1", "winws2"]
    out = []
    for s in targets:
        if _service_exists(s):
            _run(["net", "stop", s])
            r = _run(["sc", "delete", s])
            out.append(f"Removed {s}: {r.stdout.strip()}")
    _run(["net", "stop", "WinDivert"])
    _run(["sc", "delete", "WinDivert"])
    _run(["net", "stop", "WinDivert14"])
    _run(["sc", "delete", "WinDivert14"])
    return {"ok": True, "output": "\n".join(out) or "No conflicting services found."}


def clear_discord_cache() -> dict[str, str]:
    """Close Discord variants and clear their cache folders."""
    apps = [
        ("Discord.exe", "Discord", os.path.join(os.environ.get("APPDATA", ""), "discord")),
        ("DiscordPTB.exe", "Discord PTB", os.path.join(os.environ.get("APPDATA", ""), "discordptb")),
        ("DiscordCanary.exe", "Discord Canary", os.path.join(os.environ.get("APPDATA", ""), "discordcanary")),
        ("DiscordDevelopment.exe", "Discord Dev", os.path.join(os.environ.get("APPDATA", ""), "discorddevelopment")),
    ]
    out = []
    found_any = False
    for exe, name, path in apps:
        if not os.path.isdir(path):
            continue
        found_any = True
        # Kill process
        r = _run(["tasklist", "/FI", f"IMAGENAME eq {exe}"])
        if exe.lower() in r.stdout.lower():
            kr = _run(["taskkill", "/IM", exe, "/F"])
            out.append(f"Closed {name}: {'OK' if kr.returncode == 0 else 'failed'}")

        for cache_dir in ["Cache", "Code Cache", "GPUCache"]:
            d = os.path.join(path, cache_dir)
            if os.path.isdir(d):
                try:
                    shutil.rmtree(d, ignore_errors=True)
                    out.append(f"Deleted {d}")
                except Exception as e:
                    out.append(f"Failed to delete {d}: {e}")

    if not found_any:
        out.append("No Discord installations found.")
    return {"ok": True, "output": "\n".join(out)}


# ---------------------------------------------------------------------------
# Replace active fakes
# ---------------------------------------------------------------------------

def list_bin_fakes(zapret_dir: Path) -> dict:
    """
    Returns {
      'discord_hash': str|None,
      'game_hash': str|None,
      'fakes': [{'name': str, 'path': str, 'hash': str}]
    }.
    """
    bin_dir = _bin(zapret_dir)
    discord_active = bin_dir / "ACTIVE_DISCORD_UDP.bin"
    game_active = bin_dir / "ACTIVE_GAME_UDP.bin"

    discord_hash = _file_sha256(discord_active) if discord_active.exists() else None
    game_hash = _file_sha256(game_active) if game_active.exists() else None

    fakes = []
    for f in sorted(bin_dir.glob("*.bin")):
        if f.stem.startswith("ACTIVE_"):
            continue
        fakes.append({"name": f.stem, "path": str(f), "hash": _file_sha256(f)})

    return {"discord_hash": discord_hash, "game_hash": game_hash, "fakes": fakes}


def replace_active_fake(zapret_dir: Path, target: str, source_name: str) -> dict[str, str]:
    """
    target: 'discord' or 'game'
    source_name: basename without extension
    """
    bin_dir = _bin(zapret_dir)
    active = bin_dir / ("ACTIVE_DISCORD_UDP.bin" if target == "discord" else "ACTIVE_GAME_UDP.bin")
    source = bin_dir / f"{source_name}.bin"
    if not source.exists():
        return {"ok": False, "output": f"Source file not found: {source}"}
    try:
        shutil.copy2(str(source), str(active))
        return {"ok": True, "output": f"Replaced {active.name} with {source_name}.bin"}
    except Exception as e:
        return {"ok": False, "output": str(e)}


# ---------------------------------------------------------------------------
# Run tests
# ---------------------------------------------------------------------------

def run_tests(zapret_dir: Path) -> dict[str, str]:
    """Launch the PowerShell test script in a new window."""
    ps_script = str(_utils(zapret_dir) / "test zapret.ps1")
    try:
        subprocess.Popen(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps_script],
            creationflags=subprocess.CREATE_NEW_CONSOLE,
        )
        return {"ok": True, "output": "Tests started in a new window."}
    except Exception as e:
        return {"ok": False, "output": str(e)}
