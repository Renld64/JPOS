"""Back up user-selected files and folders to configured destinations."""

import ctypes
import base64
import calendar
import copy
import hashlib
import ipaddress
import json
import logging
import math
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import urllib.request
import urllib.parse
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from tkinter import filedialog, ttk

APP_VERSION = "1.37.0"
DEFAULT_UPDATE_URL = "https://api.github.com/repos/Renld64/JPOS-Updates/releases/latest"

APP_DATA = Path(os.getenv("APPDATA", str(Path.home()))) / "JPOSDataBackup"
APP_DATA.mkdir(parents=True, exist_ok=True)
CONFIG_PATH = APP_DATA / "config.json"
LOG_PATH = APP_DATA / "backup.log"

SOURCE_FOLDERS = [Path(r"D:\data"), Path(r"D:\data.bak")]

logging.basicConfig(
    filename=LOG_PATH,
    encoding="utf-8",
    level=logging.INFO,
    format="%(asctime)s %(levelname)s: %(message)s",
)

DEFAULTS = {
    "sources": [r"D:\data", r"D:\data.bak"],
    "destinations": [r"E:\JPOS_Backup"],
    "destination_once": {},
    "date_window_job": {},
    "auto_usb": True,
    "usb_folder_name": "JPOS_Backup",
    "schedule_enabled": False,
    "schedule_frequency": "Daily",
    "schedule_time": "20:00",
    "schedule_window_enabled": False,
    "schedule_window_from": "08:00 AM",
    "schedule_window_to": "05:00 PM",
    "last_hourly_slot": "",
    "last_daily_slot": "",
    "last_run_date": "",
    "filter_enabled": False,
    "filter_auto": True,
    "filter_from": "",
    "filter_to": "",
    "network_access_path": "",
    "tutorial_seen_version": "",
}


def discover_network_backups():
    """Find advertised JPOS_Backup SMB shares using Windows discovery."""
    def run_net(*args):
        return subprocess.run(["net", *args], capture_output=True, text=True, errors="replace", timeout=5, creationflags=subprocess.CREATE_NO_WINDOW)

    hosts = []
    try:
        listing = run_net("view")
        if listing.returncode == 0:
            for line in listing.stdout.splitlines():
                match = re.match(r"^\s*\\\\([A-Za-z0-9_.-]+)(?:\s|$)", line)
                if match:
                    host = match.group(1)
                    if host.casefold() != os.environ.get("COMPUTERNAME", "").casefold() and host not in hosts:
                        hosts.append(host)
    except (OSError, subprocess.TimeoutExpired):
        pass
    # WS-Discovery works on many modern Windows networks without the legacy browser.
    probe = (f'<?xml version="1.0" encoding="UTF-8"?>'
             f'<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" '
             f'xmlns:a="http://schemas.xmlsoap.org/ws/2004/08/addressing" '
             f'xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery">'
             f'<s:Header><a:MessageID>urn:uuid:{uuid.uuid4()}</a:MessageID>'
             f'<a:To>urn:schemas-xmlsoap-org:ws:2005:04:discovery</a:To>'
             f'<a:Action>http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</a:Action>'
             f'</s:Header><s:Body><d:Probe/></s:Body></s:Envelope>').encode("utf-8")
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP) as sock:
            sock.settimeout(0.5)
            sock.sendto(probe, ("239.255.255.250", 3702))
            until = time.monotonic() + 3
            while time.monotonic() < until:
                try:
                    data, address = sock.recvfrom(65535)
                except socket.timeout:
                    continue
                if b"ProbeMatches" not in data:
                    continue
                address = str(ipaddress.IPv4Address(address[0]))
                if address not in hosts:
                    hosts.append(address)
    except (OSError, ValueError):
        pass
    found = []
    deadline = time.monotonic() + 20
    for host in hosts[:64]:
        if time.monotonic() >= deadline:
            break
        try:
            shares = run_net("view", "\\\\" + host)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if shares.returncode == 0 and any(re.match(r"^\s*JPOS_Backup\s+", line, re.IGNORECASE) for line in shares.stdout.splitlines()):
            found.append("\\\\" + host + "\\JPOS_Backup")
    return found


def parse_datetime(value):
    for fmt in ("%Y-%m-%d %I:%M %p", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(value.strip(), fmt)
        except ValueError:
            pass
    raise ValueError("Invalid date and time")


def display_datetime(value):
    if not value:
        return ""
    try:
        return parse_datetime(value).strftime("%Y-%m-%d %I:%M %p")
    except ValueError:
        return value


def parse_clock(value):
    for fmt in ("%I:%M %p", "%H:%M"):
        try:
            return datetime.strptime(value.strip(), fmt)
        except ValueError:
            pass
    raise ValueError("Invalid schedule time")


def hourly_schedule_due(config, now):
    """An hourly run is due once in each local clock hour."""
    slot = now.strftime("%Y-%m-%d %H")
    return (config.get("schedule_enabled") and config.get("schedule_frequency") == "Hourly"
            and config.get("last_hourly_slot") != slot)


def daily_schedule_due(config, now):
    """Daily schedules run once at the selected local minute, independently of manual runs."""
    if not config.get("schedule_enabled") or config.get("schedule_frequency") != "Daily":
        return False
    try:
        scheduled_time = parse_clock(config.get("schedule_time", "")).strftime("%H:%M")
    except ValueError:
        return False
    return now.strftime("%H:%M") == scheduled_time and config.get("last_daily_slot") != now.date().isoformat()


def within_schedule_window(config, now):
    """Limit automatic runs to the selected local clock times, including overnight windows."""
    if not config.get("schedule_window_enabled", False):
        return True
    try:
        start = parse_clock(config.get("schedule_window_from", "")).time()
        end = parse_clock(config.get("schedule_window_to", "")).time()
    except ValueError:
        return False
    current = now.time().replace(second=0, microsecond=0)
    return start <= current <= end if start <= end else current >= start or current <= end


def schedule_status(config, enabled, frequency, busy, updating, now):
    """Describe the saved schedule without implying unsaved changes are active."""
    if enabled != config.get("schedule_enabled") or frequency != config.get("schedule_frequency"):
        return "Schedule changed: click Save settings."
    if busy:
        return "Backup running..."
    if updating:
        return "Schedule paused while updating."
    if not enabled:
        return "Automatic backup is off."
    if not within_schedule_window(config, now):
        return "Outside allowed backup hours."
    if frequency == "Hourly":
        next_hour = (now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1))
        return f"Hourly active; next check {next_hour.strftime('%H:%M')}."
    return f"Daily at {display_schedule_clock(config.get('schedule_time', ''))}. Keep app open."


def display_schedule_clock(value):
    try:
        return parse_clock(value).strftime("%H:%M")
    except ValueError:
        return value


def display_clock(value):
    try:
        return parse_clock(value).strftime("%I:%M %p")
    except ValueError:
        return value


def parse_filter(config):
    if not config.get("filter_enabled"):
        return None
    if config.get("filter_auto", False):
        now = datetime.now()
        return float("-inf"), (now.replace(second=0, microsecond=0) + timedelta(minutes=1)).timestamp()
    try:
        start = parse_datetime(config["filter_from"])
        end = parse_datetime(config["filter_to"])
    except (ValueError, KeyError):
        raise ValueError("Enter both dates and times as YYYY-MM-DD hh:mm AM/PM.")
    if end < start:
        raise ValueError("The To date and time must be after or equal to From.")
    return start.timestamp(), (end + timedelta(minutes=1)).timestamp()


def source_date_range(sources):
    """Return the earliest and latest modification times of regular source files."""
    earliest = latest = None

    def include(path):
        nonlocal earliest, latest
        if path.is_symlink():
            return
        stamp = path.stat().st_mtime
        earliest = stamp if earliest is None else min(earliest, stamp)
        latest = stamp if latest is None else max(latest, stamp)

    def walk_error(exc):
        raise exc

    for raw in sources:
        source = Path(raw)
        if source.is_symlink() or source.is_junction():
            raise ValueError(f"Linked source is not supported: {source}")
        if source.is_file():
            include(source)
        elif source.is_dir():
            for root, dirs, files in os.walk(source, onerror=walk_error, followlinks=False):
                base = Path(root)
                dirs[:] = [d for d in dirs if d not in ("System Volume Information", "$RECYCLE.BIN") and not (base / d).is_symlink() and not (base / d).is_junction()]
                for name in files:
                    include(base / name)
        else:
            raise ValueError(f"Source not found: {source}")
    if earliest is None:
        return None
    return tuple(datetime.fromtimestamp(value).strftime("%Y-%m-%d %I:%M %p") for value in (earliest, latest))


def center_dialog(parent, popup):
    """Position a dialog over its owner, including nested dialogs."""
    parent.update_idletasks()
    popup.update_idletasks()
    width, height = popup.winfo_reqwidth(), popup.winfo_reqheight()
    x = parent.winfo_x() + (parent.winfo_width() - width) // 2
    y = parent.winfo_y() + (parent.winfo_height() - height) // 2
    popup.geometry(f"{width}x{height}{x:+d}{y:+d}")


def themed_dialog(title, message, parent=None, question=False, entry=False):
    """Show an app-themed modal prompt and return the user's response."""
    parent = parent or tk._default_root
    popup = tk.Toplevel(parent)
    popup.withdraw()
    popup.title(title)
    popup.transient(parent)
    popup.resizable(False, False)
    popup.configure(bg="#f3fbf5")
    frame = ttk.Frame(popup, padding=20)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text=title, font=("Segoe UI", 13, "bold"), wraplength=440).pack(anchor="w")
    ttk.Label(frame, text=message, wraplength=440, justify="left").pack(anchor="w", fill="x", pady=(10, 16))
    value = tk.StringVar(master=popup)
    field = None
    if entry:
        field = ttk.Entry(frame, textvariable=value, width=55)
        field.pack(fill="x", pady=(0, 14))
    result = [None if entry else False]
    controls = ttk.Frame(frame)
    controls.pack(fill="x")
    def finish(accepted):
        result[0] = (value.get() if accepted else None) if entry else accepted
        popup.destroy()
    if question or entry:
        ttk.Button(controls, text="No" if question else "Cancel", command=lambda: finish(False)).pack(side="right", padx=(8, 0))
    ttk.Button(controls, text="Yes" if question else "OK", style="Primary.TButton", command=lambda: finish(True)).pack(side="right")
    popup.protocol("WM_DELETE_WINDOW", lambda: finish(False))
    popup.bind("<Escape>", lambda event: finish(False))
    if entry:
        popup.bind("<Return>", lambda event: finish(True))
    previous_grab = parent.grab_current()
    center_dialog(parent, popup)
    popup.deiconify()
    popup.grab_set()
    if field is not None:
        field.focus_set()
    parent.wait_window(popup)
    if previous_grab is not None and previous_grab.winfo_exists():
        previous_grab.grab_set()
    return result[0]


class ThemedMessages:
    def showinfo(self, title, message, parent=None):
        return themed_dialog(title, message, parent)

    showerror = showinfo
    showwarning = showinfo

    def askyesno(self, title, message, parent=None):
        return themed_dialog(title, message, parent, question=True)


messagebox = ThemedMessages()


class DateTimePicker(tk.Toplevel):
    """Calendar and 12-hour time picker for a date-time StringVar."""

    def __init__(self, parent, variable):
        super().__init__(parent)
        self.title("Choose date and time")
        self.resizable(False, False)
        self.transient(parent)
        self.variable = variable
        try:
            selected = parse_datetime(variable.get())
        except ValueError:
            selected = datetime.now().replace(second=0, microsecond=0)
        self.selected = selected
        self.year, self.month = selected.year, selected.month
        self.hour = tk.StringVar(value=selected.strftime("%I"))
        self.period = tk.StringVar(value=selected.strftime("%p"))
        self.minute = tk.StringVar(value=f"{selected.minute:02d}")
        outer = ttk.Frame(self, padding=14)
        outer.pack(fill="both", expand=True)
        nav = ttk.Frame(outer)
        nav.pack(fill="x")
        ttk.Button(nav, text="‹", width=3, command=lambda: self._move_month(-1)).pack(side="left")
        self.month_label = ttk.Label(nav, anchor="center", font=("Segoe UI", 11, "bold"))
        self.month_label.pack(side="left", fill="x", expand=True)
        ttk.Button(nav, text="›", width=3, command=lambda: self._move_month(1)).pack(side="right")
        self.calendar_frame = ttk.Frame(outer)
        self.calendar_frame.pack(pady=8)
        time_row = ttk.Frame(outer)
        time_row.pack(pady=(4, 10))
        ttk.Label(time_row, text="Time (12-hour)").pack(side="left", padx=(0, 10))
        ttk.Spinbox(time_row, from_=1, to=12, wrap=True, width=3, format="%02.0f", textvariable=self.hour).pack(side="left")
        ttk.Label(time_row, text=":").pack(side="left")
        ttk.Spinbox(time_row, from_=0, to=59, wrap=True, width=3, format="%02.0f", textvariable=self.minute).pack(side="left")
        ttk.Combobox(time_row, textvariable=self.period, values=("AM", "PM"), state="readonly", width=4).pack(side="left", padx=(6, 0))
        controls = ttk.Frame(outer)
        controls.pack(fill="x")
        ttk.Button(controls, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(controls, text="Use date and time", style="Primary.TButton", command=self._apply).pack(side="right", padx=(0, 8))
        self._draw_calendar()
        center_dialog(parent, self)
        self.grab_set()

    def _move_month(self, delta):
        index = self.year * 12 + self.month - 1 + delta
        year, month = divmod(index, 12)
        if 1 <= year <= 9999:
            self.year, self.month = year, month + 1
            self._draw_calendar()

    def _select_day(self, day):
        self.selected = self.selected.replace(year=self.year, month=self.month, day=day)
        self._draw_calendar()

    def _draw_calendar(self):
        self.month_label.configure(text=f"{calendar.month_name[self.month]} {self.year}")
        for widget in self.calendar_frame.winfo_children():
            widget.destroy()
        for column, label in enumerate(("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")):
            ttk.Label(self.calendar_frame, text=label, anchor="center", width=4).grid(row=0, column=column, pady=(0, 4))
        for row, week in enumerate(calendar.monthcalendar(self.year, self.month), start=1):
            for column, day in enumerate(week):
                if day:
                    selected = (self.selected.year, self.selected.month, self.selected.day) == (self.year, self.month, day)
                    ttk.Button(self.calendar_frame, text=str(day), width=3, style="Primary.TButton" if selected else "TButton", command=lambda d=day: self._select_day(d)).grid(row=row, column=column, padx=1, pady=1)

    def _apply(self):
        try:
            hour, minute = int(self.hour.get()), int(self.minute.get())
            if not 1 <= hour <= 12 or not 0 <= minute <= 59 or self.period.get() not in ("AM", "PM"):
                raise ValueError
        except ValueError:
            messagebox.showerror("Invalid time", "Enter an hour from 1 to 12, a minute from 00 to 59, and AM or PM.", parent=self)
            return
        self.variable.set(self.selected.replace(hour=(hour % 12) + (12 if self.period.get() == "PM" else 0), minute=minute).strftime("%Y-%m-%d %I:%M %p"))
        self.destroy()


def version_tuple(value):
    parts = value.split(".")
    if not 1 <= len(parts) <= 4 or any(not p.isascii() or not p.isdigit() or len(p) > 9 for p in parts):
        raise ValueError("Version must contain one to four numeric components.")
    return tuple(int(p) for p in parts) + (0,) * (4 - len(parts))


def check_update(url):
    if urllib.parse.urlsplit(url).scheme.lower() != "https":
        raise ValueError("The update address must use HTTPS.")
    request = urllib.request.Request(url, headers={"User-Agent": "JPOS-Data-Backup/" + APP_VERSION})
    with urllib.request.urlopen(request, timeout=15) as response:
        if urllib.parse.urlsplit(response.geturl()).scheme.lower() != "https":
            raise ValueError("The update address redirected to an insecure connection.")
        data = response.read(65537)
    if len(data) > 65536:
        raise ValueError("The update information is too large.")
    info = json.loads(data.decode("utf-8"))
    if "tag_name" in info:
        version = info["tag_name"].removeprefix("v")
        assets = [asset for asset in info.get("assets", []) if asset.get("name") == f"JPOS_Data_Backup_Setup_{version}.exe"]
        if len(assets) != 1:
            raise ValueError("The release does not contain the matching DATA BACKUPS setup installer.")
        download_url = assets[0]["browser_download_url"]
        digest = assets[0].get("digest")
    else:
        version = info["version"]
        download_url = info["download_url"]
        digest = info.get("digest")
    if not isinstance(version, str) or not isinstance(download_url, str):
        raise ValueError("Invalid update information.")
    newer = version_tuple(version) > version_tuple(APP_VERSION)
    if urllib.parse.urlsplit(download_url).scheme.lower() != "https":
        raise ValueError("The download address must use HTTPS.")
    if not isinstance(digest, str) or not digest.startswith("sha256:") or len(digest) != 71 or any(c not in "0123456789abcdef" for c in digest[7:]):
        raise ValueError("The update must provide a valid SHA-256 digest.")
    return version, download_url, newer, digest[7:]


def download_update(url, destination, expected_digest, progress=None):
    request = urllib.request.Request(url, headers={"User-Agent": "JPOS-Data-Backup/" + APP_VERSION})
    fd, temp_name = tempfile.mkstemp(prefix="jpos-update-", suffix=".download", dir=str(Path(destination).parent))
    temp = Path(temp_name)
    digest = hashlib.sha256()
    try:
        with os.fdopen(fd, "wb") as output, urllib.request.urlopen(request, timeout=30) as response:
            if urllib.parse.urlsplit(response.geturl()).scheme.lower() != "https":
                raise ValueError("The download redirected to an insecure connection.")
            try:
                size = int(response.headers.get("Content-Length", ""))
                if size <= 0:
                    size = None
            except (ValueError, TypeError):
                size = None
            total = 0
            if progress:
                progress(total, size, "downloading")
            while chunk := response.read(256 * 1024):
                total += len(chunk)
                if total > 200 * 1024 * 1024:
                    raise ValueError("The update download is too large.")
                digest.update(chunk)
                output.write(chunk)
                if progress:
                    progress(total, size, "downloading")
        if progress:
            progress(total, size, "verifying")
        if digest.hexdigest() != expected_digest:
            raise ValueError("The downloaded update failed its integrity check.")
        os.replace(temp, destination)
    finally:
        if temp.exists():
            temp.unlink()


def launch_update_installer(path):
    safe_path = str(path).replace("'", "''")
    script = f"""
Wait-Process -Id {os.getpid()} -ErrorAction SilentlyContinue
Start-Sleep -Seconds 2
try {{
    $setup = Start-Process -FilePath '{safe_path}' -ArgumentList '/VERYSILENT','/NORESTART','/CLOSEAPPLICATIONS' -Wait -PassThru
    if ($setup.ExitCode -ne 0) {{ throw "Setup failed (exit $($setup.ExitCode))." }}
    $item = Get-ItemProperty -LiteralPath 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\{{E68D0F8C-8D37-40E7-B2BA-7A63F2DA86F7}}_is1'
    Start-Process -FilePath (Join-Path $item.InstallLocation 'JPOS_Data_Backup.exe')
}} catch {{
    Add-Type -AssemblyName PresentationFramework
    [System.Windows.MessageBox]::Show("Update could not be completed: $($_.Exception.Message)`nRun the downloaded setup from: {safe_path}", 'DATA BACKUPS Update') | Out-Null
}}
"""
    encoded = base64.b64encode(script.encode("utf-16le")).decode("ascii")
    subprocess.Popen(["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded], creationflags=subprocess.CREATE_NO_WINDOW)


def load_config():
    if CONFIG_PATH.exists():
        try:
            saved = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if "schedule_frequency" not in saved and saved.get("schedule_enabled"):
                saved["schedule_frequency"] = "Daily"
            return {**copy.deepcopy(DEFAULTS), **saved}
        except Exception:
            logging.exception("Could not load settings")
    return copy.deepcopy(DEFAULTS)


def save_config(config):
    CONFIG_PATH.write_text(json.dumps(config, indent=2), encoding="utf-8")


def get_removable_drives():
    """Find Windows drives reported as removable (usually USB flash drives)."""
    if os.name != "nt":
        return []
    drives = []
    bitmask = ctypes.windll.kernel32.GetLogicalDrives()
    for code in range(ord("A"), ord("Z") + 1):
        if bitmask & (1 << (code - ord("A"))):
            root = f"{chr(code)}:\\"
            if ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(root)) == 2:
                drives.append(root)
    return drives


def prepare_removable_destination(target):
    """Create a selected removable-drive folder without copying any files."""
    target_path = Path(target).resolve()
    roots = [Path(drive).resolve() for drive in get_removable_drives()]
    if any(target_path == root or root in target_path.parents for root in roots):
        target_path.mkdir(parents=True, exist_ok=True)


def validate_backup_paths(sources, targets):
    if not sources:
        raise ValueError("Add at least one source file or folder.")
    if not targets:
        raise ValueError("Add an existing destination folder or connect a USB drive.")
    resolved_sources = []
    names = set()
    for raw in sources:
        source = Path(raw)
        if not source.is_absolute() or not source.exists() or not (source.is_file() or source.is_dir()):
            raise ValueError(f"Source does not exist or is not an absolute path: {raw}")
        if source.is_symlink() or source.is_junction():
            raise ValueError(f"Symbolic link or junction sources are not supported: {raw}")
        source = source.resolve()
        name = os.path.normcase(source.name)
        if not name or name in names:
            raise ValueError(f"Sources need distinct file or folder names: {raw}")
        names.add(name)
        resolved_sources.append(source)
    for raw in targets:
        target = Path(raw)
        if not target.is_absolute():
            raise ValueError(f"Destination must be an absolute path: {raw}")
        target = target.resolve()
        if target.exists() and not target.is_dir():
            raise ValueError(f"Destination is not a folder: {raw}")
        if not target.exists() and not target.parent.is_dir():
            raise ValueError(f"Destination parent folder does not exist: {raw}")
        for source in resolved_sources:
            output = (target / source.name).resolve()
            if target == source or source in target.parents or output == source or output in source.parents:
                raise ValueError(f"Source and destination overlap: {source} and {target}")
    return resolved_sources


def copy_sources_to_target(target_base, modified_range=None, sources=None):
    target_base = Path(target_base)
    target_base.mkdir(parents=True, exist_ok=True)
    copied = skipped = errors = filtered = 0
    def copy_file(src_file, dst_file):
        nonlocal copied, skipped, errors, filtered
        try:
            if src_file.is_symlink():
                raise OSError("Symbolic links are not copied")
            if not dst_file.resolve().is_relative_to(target_base.resolve()):
                raise OSError("Destination link points outside the backup folder")
            src_stat = src_file.stat()
            if modified_range and not (modified_range[0] <= src_stat.st_mtime < modified_range[1]):
                filtered += 1
                return
            existed = dst_file.exists()
            if existed:
                dst_stat = dst_file.stat()
                if src_stat.st_size == dst_stat.st_size and abs(src_stat.st_mtime - dst_stat.st_mtime) < 1:
                    skipped += 1
                    return
            dst_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_file, dst_file)
            copied += 1
            logging.info("%s file: %s -> %s", "UPDATED" if existed else "NEW", src_file, dst_file)
        except Exception:
            logging.exception("Copy failed: %s", src_file)
            errors += 1
    for source in sources if sources is not None else SOURCE_FOLDERS:
        source = Path(source)
        if source.is_file():
            copy_file(source, target_base / source.name)
        elif source.is_dir():
            def onerror(exc):
                nonlocal errors
                errors += 1
                logging.error("Could not read source directory: %s", exc)
            for root, dirs, filenames in os.walk(source, onerror=onerror, followlinks=False):
                root_path = Path(root)
                for name in dirs:
                    path = root_path / name
                    if path.is_symlink() or path.is_junction():
                        logging.error("Skipping linked directory: %s", path)
                        errors += 1
                dirs[:] = [d for d in dirs if d not in ("System Volume Information", "$RECYCLE.BIN") and not (root_path / d).is_symlink() and not (root_path / d).is_junction()]
                for filename in filenames:
                    src = root_path / filename
                    copy_file(src, target_base / source.name / root_path.relative_to(source) / filename)
        else:
            logging.error("Source no longer exists: %s", source)
            errors += 1
    return copied, skipped, errors, filtered


class SpiralIndicator(tk.Canvas):
    """Eight staggered green dots inspired by Loading UI's spiral."""

    def __init__(self, parent):
        super().__init__(parent, width=30, height=30, bg="#f3fbf5", highlightthickness=0, borderwidth=0)
        self.running = False
        self.phase = 0
        self.timer = None
        self._draw()

    def _draw(self):
        self.delete("all")
        background = (243, 251, 245)
        green = (8, 125, 84)
        for index in range(8):
            radians = 2 * math.pi * index / 8
            x, y = 15 + 9 * math.cos(radians), 15 + 9 * math.sin(radians)
            if self.running:
                position = (self.phase / 30 - index / 8) % 1
                strength = 0.5 + 0.5 * (1 - math.cos(2 * math.pi * position)) / 2
            else:
                strength = 0.7
            radius = 1.4 + 1.65 * strength
            rgb = tuple(round(bg + (fg - bg) * strength) for bg, fg in zip(background, green))
            color = "#%02x%02x%02x" % rgb
            self.create_oval(x - radius, y - radius, x + radius, y + radius, fill=color, outline=color)

    def _tick(self):
        if self.running:
            self.phase = (self.phase + 1) % 30
            self._draw()
            self.timer = self.after(50, self._tick)

    def start(self):
        if not self.running:
            self.running = True
            self._draw()
            self.timer = self.after(50, self._tick)

    def stop(self):
        if self.running:
            self.running = False
            if self.timer is not None:
                self.after_cancel(self.timer)
                self.timer = None
            self.phase = 0
            self._draw()


class StartupSplash(tk.Toplevel):
    """Brief animated startup panel for interactive launches."""

    def __init__(self, root):
        super().__init__(root)
        self.overrideredirect(True)
        self.configure(bg="#f3fbf5", highlightbackground="#188c77", highlightthickness=1)
        panel = tk.Frame(self, bg="#f3fbf5", padx=48, pady=28)
        panel.pack(fill="both", expand=True)
        tk.Label(panel, text="DATA BACKUPS", bg="#f3fbf5", fg="#173e3b", font=("Segoe UI", 19, "bold")).pack()
        tk.Label(panel, text="Starting your backup workspace", bg="#f3fbf5", fg="#567d70", font=("Segoe UI", 10)).pack(pady=(5, 14))
        self.spinner = SpiralIndicator(panel)
        self.spinner.pack()
        self.spinner.start()
        self.update_idletasks()
        x = max(0, (self.winfo_screenwidth() - self.winfo_reqwidth()) // 2)
        y = max(0, (self.winfo_screenheight() - self.winfo_reqheight()) // 2)
        self.geometry(f"+{x}+{y}")

    def close(self):
        self.spinner.stop()
        self.destroy()


class BackupApp:
    def __init__(self, root):
        self.root = root
        self.root.title("DATA BACKUPS")
        self.root.geometry("980x760")
        self.root.minsize(880, 760)
        self.app_icon = tk.PhotoImage(file=str(Path(__file__).resolve().parent / "assets" / "jpos_icon.png"))
        self.root.iconbitmap(str(Path(__file__).resolve().parent / "assets" / "windows_app.ico"))
        self.config = load_config()
        for job in self.config.get("destination_once", {}).values():
            if job.get("status") == "running":
                job["status"] = "interrupted"
        self.busy = False
        self._uninstall_waiting = False
        self._busy_control_states = {}
        self.updating = False
        self.schedule_animation_frame = 0
        self._hourly_armed_slot = datetime.now().strftime("%Y-%m-%d %H")
        self._build_ui()
        self._refresh_destinations()
        self._refresh_sources()
        self.auto_usb_var.set(self.config["auto_usb"])
        self.usb_folder_var.set(self.config["usb_folder_name"])
        self.schedule_var.set(self.config["schedule_enabled"])
        self.frequency_var.set(self.config["schedule_frequency"])
        self.time_var.set(display_schedule_clock(self.config["schedule_time"]))
        self._update_schedule_mode()
        self.filter_var.set(self.config["filter_enabled"])
        self.auto_filter_var.set(self.config["filter_auto"])
        self.filter_from_var.set(display_datetime(self.config["filter_from"]))
        self.filter_to_var.set(display_datetime(self.config["filter_to"]))
        self.network_var.set(self.config.get("network_access_path", ""))
        self.auto_date_generation = 0
        self._update_date_mode()
        self._clock_tick()
        self._animate_schedule_status()
        self.root.after(1000, self._show_version_tutorial)
        self.root.after(2500, self._startup_update_check)
        self.root.after(15000, self._scheduler_tick)
        self.root.after(1000, self._destination_once_tick)
        self.root.after(1000, self._date_window_tick)
        self.root.after(500, self._find_network_backups)
        self.root.protocol("WM_DELETE_WINDOW", self._close)

    def _build_ui(self):
        bg, card, ink, muted, accent = "#d4ebdd", "#f3fbf5", "#173e3b", "#567d70", "#188c77"
        self.root.configure(bg=bg)
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TFrame", background=bg)
        style.configure("Card.TFrame", background=card)
        style.configure("TLabel", background=bg, foreground=ink, font=("Segoe UI", 10))
        style.configure("Card.TLabel", background=card, foreground=ink, font=("Segoe UI", 10))
        style.configure("Muted.TLabel", background=card, foreground=muted, font=("Segoe UI", 9))
        style.configure("Heading.TLabel", background=card, foreground=ink, font=("Segoe UI", 12, "bold"))
        style.configure("TButton", font=("Segoe UI", 9, "bold"), padding=(12, 5), background="#e9eef7", foreground=ink, borderwidth=0)
        style.map("TButton", background=[("active", "#dbe6f5"), ("disabled", "#edf1f6")])
        style.configure("Primary.TButton", background=accent, foreground="white", padding=(18, 10))
        style.map("Primary.TButton", background=[("active", "#117461"), ("disabled", "#94a3b8")], foreground=[("disabled", "white")])
        assets = Path(__file__).resolve().parent / "assets"
        self.check_off = tk.PhotoImage(file=str(assets / "check_off.png"))
        self.check_on = tk.PhotoImage(file=str(assets / "check_on.png"))
        style.element_create("GreenCheck.indicator", "image", self.check_off, ("selected", self.check_on), sticky="w")
        style.layout("Card.TCheckbutton", [("Checkbutton.padding", {"sticky": "nswe", "children": [("GreenCheck.indicator", {"side": "left", "sticky": ""}), ("Checkbutton.focus", {"side": "left", "sticky": "w", "children": [("Checkbutton.label", {"sticky": "nswe"})]})]})])
        style.configure("Start.TButton", background=accent, foreground="white", padding=(12, 5))
        style.map("Start.TButton", background=[("disabled", "#94a3b8"), ("active", "#117461")], foreground=[("disabled", "white")])
        style.configure("Stop.TButton", background="#c74747", foreground="white", padding=(12, 5))
        style.map("Stop.TButton", background=[("disabled", "#b3b8bd"), ("active", "#a73636")], foreground=[("disabled", "white")])
        style.configure("Card.TCheckbutton", background=card, foreground=ink, font=("Segoe UI", 10))
        style.map("Card.TCheckbutton", background=[("active", card)])
        style.configure("TEntry", padding=5, fieldbackground="#f6f8fc", bordercolor="#d7e0ed")

        main = ttk.Frame(self.root, padding=(24, 12))
        main.pack(fill="both", expand=True)
        header = ttk.Frame(main)
        header.pack(fill="x", pady=(0, 8))
        self.header_icon = self.app_icon.subsample(4, 4)
        ttk.Label(header, image=self.header_icon).pack(side="left", padx=(0, 14))
        self.live_clock = tk.StringVar()
        ttk.Label(header, textvariable=self.live_clock, foreground=muted, font=("Segoe UI", 9)).pack(side="right", anchor="n")
        header_text = ttk.Frame(header)
        header_text.pack(side="left", fill="x", expand=True)
        ttk.Label(header_text, text="DATA BACKUPS", font=("Segoe UI", 23, "bold")).pack(anchor="w")
        ttk.Label(header_text, text="Keep your essential data protected and accessible.", foreground=muted).pack(anchor="w")

        footer = ttk.Frame(main)
        footer.pack(side="bottom", fill="x")
        content = ttk.Frame(main)
        content.pack(fill="both", expand=True)
        content.columnconfigure(0, weight=3, uniform="columns")
        content.columnconfigure(1, weight=2, uniform="columns")
        content.rowconfigure(1, weight=1)

        def panel(parent, title, subtitle, row, column, sticky="nsew", padx=(0, 0), pady=(0, 8)):
            frame = ttk.Frame(parent, style="Card.TFrame", padding=12)
            frame.grid(row=row, column=column, sticky=sticky, padx=padx, pady=pady)
            ttk.Label(frame, text=title, style="Heading.TLabel").pack(anchor="w")
            ttk.Label(frame, text=subtitle, style="Muted.TLabel", wraplength=390).pack(anchor="w", pady=(2, 5))
            return frame

        src = panel(content, "Backup sources", "Choose files or folders to copy.", 0, 0, padx=(0, 12))
        self.source_list = tk.Listbox(src, height=2, selectmode=tk.EXTENDED, relief="flat", font=("Segoe UI", 9))
        self.source_list.pack(fill="x")
        source_buttons = ttk.Frame(src, style="Card.TFrame")
        source_buttons.pack(fill="x", pady=(4, 0))
        ttk.Button(source_buttons, text="+ File", command=self._add_source_files).pack(side="left")
        ttk.Button(source_buttons, text="+ Folder", command=self._add_source_folder).pack(side="left", padx=4)
        ttk.Button(source_buttons, text="Enter path", command=self._add_source_manual).pack(side="left")
        ttk.Button(source_buttons, text="Remove", command=self._remove_sources).pack(side="left", padx=4)
        dest = panel(content, "Backup destinations", "Choose where your backup copies are saved.", 1, 0, padx=(0, 12))
        self.dest_list = tk.Listbox(dest, height=1, selectmode=tk.EXTENDED, bg="#f6f8fc", fg=ink, selectbackground=accent, selectforeground="white", relief="flat", highlightthickness=1, highlightbackground="#e1e8f2", font=("Segoe UI", 10), activestyle="none")
        self.dest_list.pack(fill="x")
        buttons = ttk.Frame(dest, style="Card.TFrame")
        buttons.pack(fill="x", pady=(5, 0))
        ttk.Button(buttons, text="+ Add destination", command=self._add_destination).pack(side="left")
        ttk.Button(buttons, text="Remove selected", command=self._remove_destinations).pack(side="left", padx=8)
        ttk.Button(buttons, text="Enter path", command=self._add_destination_manual).pack(side="left")
        once_actions = ttk.Frame(dest, style="Card.TFrame")
        once_actions.pack(fill="x", pady=(5, 0))
        ttk.Button(once_actions, text="Set one-time backup", command=self._set_destination_once).pack(side="left")
        ttk.Button(once_actions, text="Cancel one-time backup", command=self._cancel_destination_once).pack(side="left", padx=(5, 0))
        self.destination_once_status = tk.StringVar(value="Select a destination to see its one-time backup.")
        ttk.Label(dest, textvariable=self.destination_once_status, style="Muted.TLabel", wraplength=460).pack(anchor="w")
        self.dest_list.bind("<<ListboxSelect>>", lambda event: self._show_destination_once())
        ttk.Separator(dest).pack(fill="x", pady=6)
        ttk.Label(dest, text="File modification date", style="Heading.TLabel").pack(anchor="w")
        self.filter_var = tk.BooleanVar()
        self.auto_filter_var = tk.BooleanVar()
        self.date_window_mode = tk.BooleanVar(value=False)
        self.date_window_frequency = tk.StringVar(value="Hourly")
        self.filter_from_var = tk.StringVar()
        self.filter_to_var = tk.StringVar()
        ttk.Checkbutton(dest, text="Only back up files modified within this range", variable=self.filter_var, style="Card.TCheckbutton", command=self._update_date_mode).pack(anchor="w", pady=(4, 2))
        self.auto_filter_check = ttk.Checkbutton(dest, text="From oldest file to current time", variable=self.auto_filter_var, style="Card.TCheckbutton", command=self._update_date_mode)
        self.auto_filter_check.pack(anchor="w")
        ttk.Checkbutton(dest, text="Back up new or changed files between From and To", variable=self.date_window_mode, style="Card.TCheckbutton", command=self._update_date_mode).pack(anchor="w")
        self.date_widgets = []
        for label, variable in (("From", self.filter_from_var), ("To", self.filter_to_var)):
            range_row = ttk.Frame(dest, style="Card.TFrame")
            range_row.pack(fill="x", pady=(4, 0))
            ttk.Label(range_row, text=label, width=5, style="Card.TLabel").pack(side="left")
            entry = ttk.Entry(range_row, textvariable=variable, width=22)
            entry.pack(side="left", padx=(0, 8))
            button = ttk.Button(range_row, text="Choose date & time", command=lambda v=variable: DateTimePicker(self.root, v))
            button.pack(side="left")
            self.date_widgets.append((entry, button))
        self.date_help = ttk.Label(dest, text="Filter file dates, or schedule backups using From and To.", style="Muted.TLabel", wraplength=460)
        self.date_help.pack(anchor="w", fill="x", pady=(3, 0))
        date_actions = ttk.Frame(dest, style="Card.TFrame")
        date_actions.pack(anchor="w", pady=(4, 0))
        ttk.Button(date_actions, text="Apply date filter", command=self._apply_date_filter).pack(side="left")
        ttk.Button(date_actions, text="Set backup window", command=self._set_date_window).pack(side="left", padx=(5, 0))
        ttk.Button(date_actions, text="Cancel window", command=self._cancel_date_window).pack(side="left", padx=(5, 0))
        ttk.Combobox(date_actions, textvariable=self.date_window_frequency, values=("Every minute", "Hourly", "Daily"), state="readonly", width=10).pack(side="left", padx=(5, 0))

        usb = panel(content, "USB backup", "Automatically include connected removable drives.", 0, 1)
        self.auto_usb_var = tk.BooleanVar()
        self.usb_folder_var = tk.StringVar()
        ttk.Checkbutton(usb, text="Enable USB backup", variable=self.auto_usb_var, style="Card.TCheckbutton").pack(anchor="w")
        usb_row = ttk.Frame(usb, style="Card.TFrame")
        usb_row.pack(fill="x", pady=(9, 0))
        ttk.Label(usb_row, text="Folder name", style="Card.TLabel").pack(side="left")
        ttk.Entry(usb_row, textvariable=self.usb_folder_var, width=18).pack(side="right")

        right = ttk.Frame(content, style="Card.TFrame", padding=12)
        right.grid(row=1, column=1, sticky="nsew", pady=(0, 8))
        ttk.Label(right, text="Backup schedule", style="Heading.TLabel").pack(anchor="w")
        self.schedule_status = tk.StringVar(value="Automatic backup is off.")
        ttk.Label(right, textvariable=self.schedule_status, style="Muted.TLabel", wraplength=275).pack(anchor="w", pady=(3, 10))
        self.schedule_var = tk.BooleanVar()
        self.frequency_var = tk.StringVar(value="Hourly")
        self.time_var = tk.StringVar()
        ttk.Checkbutton(right, text="Enable automatic backup", variable=self.schedule_var, style="Card.TCheckbutton", command=self._refresh_schedule_status).pack(anchor="w")
        frequency_row = ttk.Frame(right, style="Card.TFrame")
        frequency_row.pack(fill="x", pady=(7, 0))
        ttk.Label(frequency_row, text="Frequency", style="Card.TLabel").pack(side="left")
        frequency = ttk.Combobox(frequency_row, textvariable=self.frequency_var, values=("Hourly", "Daily"), state="readonly", width=10)
        frequency.pack(side="right")
        frequency.bind("<<ComboboxSelected>>", lambda event: self._update_schedule_mode())
        time_row = ttk.Frame(right, style="Card.TFrame")
        time_row.pack(fill="x", pady=(9, 0))
        ttk.Label(time_row, text="Daily time (24-hour)", style="Card.TLabel").pack(side="left")
        self.schedule_time_entry = ttk.Entry(time_row, textvariable=self.time_var, width=12)
        self.schedule_time_entry.pack(side="right")
        schedule_actions = ttk.Frame(right, style="Card.TFrame")
        schedule_actions.pack(fill="x", pady=(5, 0))
        self.schedule_backup_btn = ttk.Button(schedule_actions, text="Save schedule", command=self._save_schedule)
        self.schedule_backup_btn.pack(side="left")
        ttk.Button(schedule_actions, text="Set hours", command=self._configure_schedule_window).pack(side="left", padx=(5, 0))
        start_row = ttk.Frame(right, style="Card.TFrame")
        start_row.pack(fill="x", pady=(4, 0))
        self.start_schedule_btn = ttk.Button(start_row, text="Start schedule", style="Start.TButton", command=self._start_schedule)
        self.start_schedule_btn.pack(side="left")
        self.stop_schedule_btn = ttk.Button(start_row, text="Stop schedule", style="Stop.TButton", command=self._stop_schedule)
        self.stop_schedule_btn.pack(side="left", padx=(5, 0))
        self.backup_progress = SpiralIndicator(start_row)
        self.backup_progress.pack(side="left", padx=(8, 0))
        ttk.Separator(right).pack(fill="x", pady=4)
        ttk.Label(right, text="Network access", style="Heading.TLabel").pack(anchor="w")
        self.network_status = tk.StringVar(value="Looking for shared backups...")
        ttk.Label(right, textvariable=self.network_status, style="Muted.TLabel", wraplength=275).pack(anchor="w", pady=(3, 6))
        self.network_var = tk.StringVar()
        self.network_paths = ttk.Combobox(right, textvariable=self.network_var, width=30)
        self.network_paths.pack(fill="x")
        ttk.Label(right, text="Enter a network path if detection fails.", style="Muted.TLabel").pack(anchor="w", pady=(3, 0))
        network_actions = ttk.Frame(right, style="Card.TFrame")
        network_actions.pack(anchor="w", pady=(6, 0))
        self.find_network_btn = ttk.Button(network_actions, text="Find backups", command=self._find_network_backups)
        self.find_network_btn.pack(side="left")
        ttk.Button(network_actions, text="Open", command=self._open_network_backup).pack(side="left", padx=(5, 0))

        actions = ttk.Frame(footer)
        actions.pack(fill="x", pady=(4, 8))
        self.backup_btn = ttk.Button(actions, text="Back up now", style="Primary.TButton", command=self._start_backup)
        self.backup_btn.pack(side="left")
        ttk.Button(actions, text="Save settings", command=self._save_settings).pack(side="left", padx=(8, 0))
        ttk.Button(actions, text="Open log", command=self._open_log).pack(side="left", padx=(8, 0))
        ttk.Button(actions, text="Tutorial", command=self._show_tutorial).pack(side="left", padx=(8, 0))
        self.update_btn = ttk.Button(actions, text="Check for updates", command=self._check_updates)
        self.update_btn.pack(side="right")
        self.status = tk.StringVar(value="Ready to back up your data.")
        ttk.Label(footer, textvariable=self.status, foreground=muted, wraplength=880).pack(anchor="w")
        footer_info = ttk.Frame(footer)
        footer_info.pack(fill="x", pady=(5, 0))
        self.version_label = ttk.Label(footer_info, text=f"Version {APP_VERSION}", foreground=muted, font=("Segoe UI", 9))
        self.version_label.pack(side="left")
        self.credit = ttk.Label(footer_info, text="Developed by renalddevs/arnorld", foreground=muted, font=("Segoe UI", 9))
        self.credit.pack(side="right")

    def _clock_tick(self):
        now = datetime.now()
        self.live_clock.set(now.strftime("Local time: %Y-%m-%d %I:%M:%S %p"))
        if self.filter_var.get() and self.auto_filter_var.get() and not self.date_window_mode.get():
            self.filter_to_var.set(now.strftime("%Y-%m-%d %I:%M %p"))
        self.root.after(1000, self._clock_tick)

    def _configure_schedule_window(self):
        dialog = tk.Toplevel(self.root)
        dialog.title("Automatic backup hours")
        dialog.transient(self.root)
        dialog.resizable(False, False)
        dialog.grab_set()
        frame = ttk.Frame(dialog, padding=16)
        frame.pack(fill="both", expand=True)
        enabled = tk.BooleanVar(value=self.config.get("schedule_window_enabled", False))
        start = tk.StringVar(value=display_schedule_clock(self.config.get("schedule_window_from", "08:00 AM")))
        end = tk.StringVar(value=display_schedule_clock(self.config.get("schedule_window_to", "05:00 PM")))
        ttk.Checkbutton(frame, text="Limit automatic backups to these hours", variable=enabled).grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(frame, text="From (24-hour)").grid(row=1, column=0, sticky="w", pady=5)
        ttk.Entry(frame, textvariable=start, width=16).grid(row=1, column=1, pady=5)
        ttk.Label(frame, text="To (24-hour)").grid(row=2, column=0, sticky="w", pady=5)
        ttk.Entry(frame, textvariable=end, width=16).grid(row=2, column=1, pady=5)
        ttk.Label(frame, text="Uses this PC's local time. Manual backups can run anytime.", wraplength=350).grid(row=3, column=0, columnspan=2, sticky="w", pady=5)

        def save_hours():
            try:
                from_time = datetime.strptime(start.get().strip(), "%H:%M").strftime("%H:%M")
                to_time = datetime.strptime(end.get().strip(), "%H:%M").strftime("%H:%M")
            except ValueError:
                messagebox.showerror("Invalid time", "Enter 24-hour times such as 08:00 and 17:00.", parent=dialog)
                return
            self.config.update(schedule_window_enabled=enabled.get(), schedule_window_from=from_time, schedule_window_to=to_time)
            save_config(self.config)
            self._refresh_schedule_status()
            dialog.destroy()

        ttk.Button(frame, text="Save hours", style="Primary.TButton", command=save_hours).grid(row=4, column=0, columnspan=2, pady=(8, 0))
        center_dialog(self.root, dialog)

    def _update_schedule_mode(self):
        self.schedule_time_entry.configure(state="normal" if self.frequency_var.get() == "Daily" else "disabled")
        self._refresh_schedule_status()

    def _refresh_schedule_status(self):
        message = schedule_status(self.config, self.schedule_var.get(), self.frequency_var.get(), self.busy, self.updating, datetime.now())
        if self.busy:
            message = "Copying files" + "." * (self.schedule_animation_frame % 4)
        elif (self.config.get("schedule_enabled") and self.schedule_var.get()
              and self.frequency_var.get() == self.config.get("schedule_frequency") and not self.updating):
            message += " " + ("[O]" if self.schedule_animation_frame % 2 else "[o]")
        self.schedule_status.set(message)
        if self.busy or (self.config.get("schedule_enabled") and not self.updating):
            self.backup_progress.start()
        else:
            self.backup_progress.stop()

    def _animate_schedule_status(self):
        self.schedule_animation_frame += 1
        self._refresh_schedule_status()
        self.root.after(500, self._animate_schedule_status)

    def _refresh_sources(self):
        self.source_list.delete(0, tk.END)
        for item in self.config["sources"]:
            self.source_list.insert(tk.END, item)
        if hasattr(self, "auto_date_generation"):
            self._update_date_mode()

    def _update_date_mode(self):
        window_mode = self.date_window_mode.get()
        enabled = self.filter_var.get() or window_mode
        automatic = enabled and not window_mode and self.auto_filter_var.get()
        self.auto_filter_check.configure(state="normal" if enabled and not window_mode else "disabled")
        for entry, button in self.date_widgets:
            entry.configure(state="disabled" if not enabled else "readonly" if automatic else "normal")
            button.configure(state="normal" if enabled and not automatic else "disabled")
        self.date_help.configure(text="Backups use the selected frequency between From and To." if window_mode else "Filter file dates, or schedule backups using From and To.")
        self.auto_date_generation += 1
        if not automatic:
            return
        generation = self.auto_date_generation
        sources = tuple(self.config["sources"])
        self.status.set("Finding dates of selected files...")
        threading.Thread(target=self._scan_source_dates, args=(generation, sources), daemon=True).start()

    def _scan_source_dates(self, generation, sources):
        try:
            result = source_date_range(sources)
            error = None
        except (OSError, ValueError, OverflowError) as exc:
            result, error = None, str(exc)
        try:
            self.root.after(0, lambda: self._finish_source_dates(generation, result, error))
        except (RuntimeError, tk.TclError):
            pass

    def _finish_source_dates(self, generation, result, error):
        if generation != self.auto_date_generation or self.date_window_mode.get() or not (self.filter_var.get() and self.auto_filter_var.get()):
            return
        self.filter_from_var.set(result[0] if result else "")
        self.filter_to_var.set(datetime.now().strftime("%Y-%m-%d %I:%M %p"))
        if error:
            self.status.set("Could not calculate dates. Check the selected sources.")
        elif result:
            self.status.set("Automatically including files up to the current time.")
        else:
            self.status.set("No source files found; check your sources.")

    def _add_source_files(self):
        for path in filedialog.askopenfilenames(title="Choose files to back up", parent=self.root):
            if path not in self.config["sources"]:
                self.config["sources"].append(path)
        self._refresh_sources()

    def _add_source_folder(self):
        path = filedialog.askdirectory(title="Choose source folder", parent=self.root)
        if path and path not in self.config["sources"]:
            self.config["sources"].append(path)
        self._refresh_sources()

    def _add_source_manual(self):
        path = themed_dialog("Source path", "Enter the full path to a file or folder:", parent=self.root, entry=True)
        if path and path.strip() not in self.config["sources"]:
            self.config["sources"].append(path.strip())
            self._refresh_sources()

    def _remove_sources(self):
        for i in reversed(self.source_list.curselection()):
            del self.config["sources"][i]
        self._refresh_sources()

    def _add_destination_manual(self):
        path = themed_dialog("Destination path", "Enter the full path to a destination folder:", parent=self.root, entry=True)
        if path and path.strip() not in self.config["destinations"]:
            self.config["destinations"].append(path.strip())
            self._refresh_destinations()

    def _show_tutorial(self):
        existing = getattr(self, "tutorial_window", None)
        if existing is not None and existing.winfo_exists():
            existing.lift()
            existing.focus_force()
            return
        guide = self.tutorial_window = tk.Toplevel(self.root)
        guide.title("Backup walkthrough")
        guide.transient(self.root)
        guide.resizable(False, False)
        frame = ttk.Frame(guide, padding=20)
        frame.pack(fill="both", expand=True)
        heading = tk.StringVar()
        description = tk.StringVar()
        counter = tk.StringVar()
        ttk.Label(frame, textvariable=heading, font=("Segoe UI", 15, "bold"), wraplength=440).pack(anchor="w")
        ttk.Label(frame, textvariable=counter, foreground="#567d70").pack(anchor="w", pady=(4, 8))
        ttk.Label(frame, textvariable=description, wraplength=440, justify="left").pack(anchor="w", fill="x", pady=(0, 12))
        progress = ttk.Progressbar(frame, mode="indeterminate", length=440)
        progress.pack(fill="x", pady=(0, 12))
        progress.start(70)
        controls = ttk.Frame(frame)
        controls.pack(fill="x")
        steps = [
            ("1. Choose your sources", "Use + File, + Folder, or Enter path under Backup sources to choose what to copy."),
            ("2. Choose a destination", "Add a destination folder or enable USB backup. You can enter a path manually."),
            ("3. Choose file dates", "The file modification date controls filter which files are copied. Leave the filter off to include all dates, or choose automatic or manual dates."),
            ("4. Set an automatic schedule", "Choose Hourly or Daily. For Daily, enter a 24-hour time such as 21:30. Click Start schedule. Use Stop schedule to pause future runs. Set hours can limit when automatic runs are allowed."),
            ("5. Start or check a backup", "Back up now runs immediately. The green spiral animates while monitoring or copying; the status says when files are being copied. Closing the window keeps DATA BACKUPS running in the notification area. Keep Windows awake for scheduled runs."),
            ("6. Network and updates", "Find shared backups or enter a network path manually. Use Check for updates to install the latest release inside DATA BACKUPS."),
        ]
        self.tutorial_step = 0
        previous = ttk.Button(controls, text="Back")
        previous.pack(side="left")
        skip = ttk.Button(controls, text="Skip", command=guide.destroy)
        skip.pack(side="right", padx=(8, 0))
        following = ttk.Button(controls, text="Next")
        following.pack(side="right")

        def render():
            title, body = steps[self.tutorial_step]
            heading.set(title)
            description.set(body)
            counter.set(f"Step {self.tutorial_step + 1} of {len(steps)}")
            previous.configure(state="normal" if self.tutorial_step else "disabled")
            following.configure(text="Finish" if self.tutorial_step == len(steps) - 1 else "Next")

        def back():
            self.tutorial_step -= 1
            render()

        def next_step():
            if self.tutorial_step == len(steps) - 1:
                guide.destroy()
            else:
                self.tutorial_step += 1
                render()

        previous.configure(command=back)
        following.configure(command=next_step)
        render()
        center_dialog(self.root, guide)

    def _show_whats_new(self):
        existing = getattr(self, "news_window", None)
        if existing is not None and existing.winfo_exists():
            existing.lift()
            return
        popup = self.news_window = tk.Toplevel(self.root)
        popup.withdraw()
        popup.title("What's new")
        popup.transient(self.root)
        popup.resizable(False, False)
        popup.configure(bg="white")
        banner = tk.Canvas(popup, width=460, height=110, highlightthickness=0, bg="#117461")
        banner.pack(fill="x")
        for index in range(46):
            amount = index / 45
            color = "#%02x%02x%02x" % (round(17 + 25 * amount), round(116 + 55 * amount), round(97 + 35 * amount))
            banner.create_rectangle(index * 10, 0, index * 10 + 10, 110, fill=color, outline=color)
        self.news_icon = self.app_icon.subsample(6, 6)
        banner.create_image(46, 55, image=self.news_icon)
        banner.create_text(82, 30, text="WHAT'S NEW", fill="#e2f7eb", anchor="w", font=("Segoe UI", 9, "bold"))
        banner.create_text(82, 57, text=f"DATA BACKUPS {APP_VERSION}", fill="white", anchor="w", font=("Segoe UI", 16, "bold"))
        banner.create_text(82, 82, text="Your update is ready", fill="#e2f7eb", anchor="w", font=("Segoe UI", 9))
        body = tk.Frame(popup, bg="white", padx=24, pady=18)
        body.pack(fill="both", expand=True)
        tk.Label(body, text="Here's what changed in this update:", bg="white", fg="#567d70", font=("Segoe UI", 10)).pack(anchor="w", pady=(0, 10))
        for text in ("Save a schedule first, then use Start schedule to activate it.", "Set a From and To backup window with its own frequency."):
            row = tk.Frame(body, bg="white")
            row.pack(fill="x", pady=5)
            tk.Label(row, text="\u2713", bg="white", fg="#188c77", font=("Segoe UI", 12, "bold")).pack(side="left", anchor="n", padx=(0, 10))
            tk.Label(row, text=text, bg="white", fg="#173e3b", font=("Segoe UI", 10), wraplength=370, justify="left").pack(side="left", anchor="w")
        controls = tk.Frame(popup, bg="white", padx=24, pady=16)
        controls.pack(fill="x")
        def open_guide():
            popup.destroy()
            self._show_tutorial()
        ttk.Button(controls, text="View tutorial", command=open_guide).pack(side="left")
        ttk.Button(controls, text="Got it", style="Start.TButton", command=popup.destroy).pack(side="right")
        self._center_dialog(popup)
        popup.deiconify()
        popup.grab_set()

    def _center_dialog(self, popup):
        center_dialog(self.root, popup)

    def _show_version_tutorial(self):
        if self.root.state() == "withdrawn":
            return
        if self.config.get("tutorial_seen_version") == APP_VERSION:
            return
        self._show_whats_new()
        self.config["tutorial_seen_version"] = APP_VERSION
        try:
            save_config(self.config)
        except OSError:
            logging.exception("Could not save tutorial version")

    def _find_network_backups(self):
        if getattr(self, "network_searching", False):
            return
        self.network_searching = True
        self.find_network_btn.configure(state="disabled")
        self.network_status.set("Looking for shared backups...")
        threading.Thread(target=self._network_worker, daemon=True).start()

    def _network_worker(self):
        try:
            paths = discover_network_backups()
            self.root.after(0, lambda: self._finish_network_search(paths))
        except (OSError, subprocess.TimeoutExpired):
            self.root.after(0, lambda: self._finish_network_search([]))

    def _finish_network_search(self, paths):
        self.network_searching = False
        if self.busy:
            self._busy_control_states[self.find_network_btn] = "normal"
        else:
            self.find_network_btn.configure(state="normal")
        self.network_paths.configure(values=paths)
        if paths:
            if not self.network_var.get().strip():
                self.network_var.set(paths[0])
            self.network_status.set(f"Found {len(paths)} shared backup folder(s). Select one to open.")
        else:
            self.network_status.set("No shared backup detected. Configure the path manually below.")

    def _open_network_backup(self):
        path = self.network_var.get().strip()
        if not path.startswith("\\\\") or len(path.strip("\\").split("\\")) < 2:
            messagebox.showerror("Network path needed", "Enter a network share path, for example \\\\JPOS-PC\\JPOS_Backup.", parent=self.root)
            return
        try:
            os.startfile(path)
        except OSError as exc:
            messagebox.showerror("Cannot open network backup", f"Could not open {path}. Check the shared folder, connection, and access permissions.\n\n{exc}", parent=self.root)

    def _refresh_destinations(self):
        self.dest_list.delete(0, tk.END)
        for item in self.config["destinations"]:
            self.dest_list.insert(tk.END, item)

    def _add_destination(self):
        path = filedialog.askdirectory(title="Choose backup destination", parent=self.root)
        if path and path not in self.config["destinations"]:
            self.config["destinations"].append(path)
            self._refresh_destinations()

    def _selected_destination(self):
        selected = self.dest_list.curselection()
        if len(selected) != 1:
            messagebox.showinfo("Select a destination", "Select one destination first.", parent=self.root)
            return None
        return self.config["destinations"][selected[0]]

    def _show_destination_once(self):
        selected = self.dest_list.curselection()
        if len(selected) != 1:
            self.destination_once_status.set("Select a destination to see its one-time backup.")
            return
        target = self.config["destinations"][selected[0]]
        job = self.config.get("destination_once", {}).get(target)
        self.destination_once_status.set(
            f"One-time: {job['at']} ({job['status']})" if job else "No one-time backup for this destination.")

    def _set_destination_once(self):
        target = self._selected_destination()
        if target is None:
            return
        try:
            validate_backup_paths(self.config["sources"], [target])
        except (ValueError, OSError) as exc:
            messagebox.showerror("Backup requirements not met", str(exc), parent=self.root)
            return
        dialog = tk.Toplevel(self.root)
        dialog.withdraw()
        dialog.title("One-time destination backup")
        dialog.transient(self.root)
        dialog.resizable(False, False)
        frame = ttk.Frame(dialog, padding=18)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="One-time backup", font=("Segoe UI", 13, "bold")).pack(anchor="w")
        ttk.Label(frame, text=f"Destination: {target}", wraplength=440).pack(anchor="w", pady=(8, 4))
        ttk.Label(frame, text="Choose a future date and local time. The app must be running and Windows awake.", wraplength=440).pack(anchor="w", pady=(0, 8))
        when = tk.StringVar(value=(datetime.now() + timedelta(minutes=1)).strftime("%Y-%m-%d %I:%M %p"))
        row = ttk.Frame(frame)
        row.pack(fill="x")
        ttk.Entry(row, textvariable=when, width=23).pack(side="left")
        def choose():
            picker = DateTimePicker(dialog, when)
            dialog.wait_window(picker)
            if dialog.winfo_exists():
                dialog.grab_set()
        ttk.Button(row, text="Choose date & time", command=choose).pack(side="left", padx=(8, 0))
        controls = ttk.Frame(frame)
        controls.pack(fill="x", pady=(12, 0))
        def save():
            try:
                chosen = datetime.strptime(when.get().strip(), "%Y-%m-%d %I:%M %p")
                if chosen <= datetime.now():
                    raise ValueError
            except ValueError:
                messagebox.showerror("Invalid backup time", "Enter a future local date and time in YYYY-MM-DD hh:mm AM/PM format.", parent=dialog)
                return
            try:
                prepare_removable_destination(target)
            except OSError as exc:
                messagebox.showerror("Could not create flash-drive folder", str(exc), parent=dialog)
                return
            jobs = dict(self.config.get("destination_once", {}))
            jobs[target] = {"at": chosen.strftime("%Y-%m-%d %I:%M %p"), "status": "waiting"}
            new_config = {**self.config, "destination_once": jobs}
            try:
                save_config(new_config)
            except OSError as exc:
                messagebox.showerror("Could not save backup", str(exc), parent=dialog)
                return
            self.config = new_config
            self._show_destination_once()
            self.status.set(f"One-time backup waiting for {jobs[target]['at']}: {target}")
            dialog.destroy()
        ttk.Button(controls, text="Cancel", command=dialog.destroy).pack(side="right")
        ttk.Button(controls, text="Set backup time", style="Primary.TButton", command=save).pack(side="right", padx=(0, 8))
        center_dialog(self.root, dialog)
        dialog.deiconify()
        dialog.grab_set()

    def _cancel_destination_once(self):
        target = self._selected_destination()
        if target is None:
            return
        jobs = dict(self.config.get("destination_once", {}))
        if target not in jobs:
            return
        del jobs[target]
        new_config = {**self.config, "destination_once": jobs}
        try:
            save_config(new_config)
        except OSError as exc:
            messagebox.showerror("Could not cancel backup", str(exc), parent=self.root)
            return
        self.config = new_config
        self._show_destination_once()
        self.status.set(f"One-time backup cancelled: {target}")

    def _destination_once_tick(self):
        try:
            now = datetime.now()
            for target, job in list(self.config.get("destination_once", {}).items()):
                if job.get("status") != "waiting":
                    continue
                try:
                    when = datetime.strptime(job["at"], "%Y-%m-%d %I:%M %p")
                except (KeyError, ValueError, TypeError):
                    continue
                if now < when:
                    continue
                if now >= when + timedelta(minutes=1):
                    job["status"] = "missed"
                    save_config(self.config)
                    self.status.set(f"One-time backup missed; choose a new time: {target}")
                    self._show_destination_once()
                elif not self.busy and not self.updating:
                    self._start_destination_once(target, job)
                    break
        except Exception:
            logging.exception("Could not check one-time destination backups")
        finally:
            self.root.after(1000, self._destination_once_tick)

    def _start_destination_once(self, target, job):
        try:
            sources = validate_backup_paths(self.config["sources"], [target])
            modified_range = parse_filter(self.config)
        except (ValueError, OSError) as exc:
            job["status"] = "failed"
            save_config(self.config)
            self.status.set(f"One-time backup could not start: {exc}")
            self._show_destination_once()
            return
        job["status"] = "running"
        save_config(self.config)
        self.busy = True
        self._set_backup_controls_locked(True)
        self._refresh_schedule_status()
        self._show_destination_once()
        self.status.set(f"One-time backup running: {target}")
        def worker():
            try:
                copied, skipped, errors, filtered = copy_sources_to_target(target, modified_range, sources)
                result = f"{target}: {copied} copied, {skipped} unchanged, {filtered} outside date range, {errors} errors"
                outcome = "failed" if errors else "completed"
                logging.info("One-time backup to %s: %s", target, result)
            except Exception as exc:
                logging.exception("One-time backup failed: %s", target)
                result, outcome = f"{target}: FAILED ({exc})", "failed"
            self.root.after(0, lambda: finish(result, outcome))
        def finish(result, outcome):
            job["status"] = outcome
            self._finish_backup([result], scheduled=True)
            self._show_destination_once()
        threading.Thread(target=worker, daemon=True).start()

    def _remove_destinations(self):
        for i in reversed(self.dest_list.curselection()):
            target = self.config["destinations"][i]
            self.config.get("destination_once", {}).pop(target, None)
            del self.config["destinations"][i]
        self._refresh_destinations()
        self._show_destination_once()

    def _apply_date_filter(self):
        """Save the file-date filter independently of the backup schedule."""
        if self.busy or self.updating:
            return
        if self.date_window_mode.get():
            messagebox.showinfo("Backup window mode", "Click Set backup window to schedule these dates.", parent=self.root)
            return
        new = {**self.config,
               "filter_enabled": self.filter_var.get(),
               "filter_auto": self.auto_filter_var.get(),
               "filter_from": self.filter_from_var.get().strip(),
               "filter_to": self.filter_to_var.get().strip()}
        try:
            if new["filter_enabled"] and not new["filter_auto"]:
                datetime.strptime(new["filter_from"], "%Y-%m-%d %I:%M %p")
                datetime.strptime(new["filter_to"], "%Y-%m-%d %I:%M %p")
            parse_filter(new)
        except ValueError:
            messagebox.showerror("Invalid date range", "Use YYYY-MM-DD hh:mm AM/PM and ensure From is not after To.", parent=self.root)
            return
        try:
            save_config(new)
        except OSError as exc:
            messagebox.showerror("Could not apply date filter", str(exc), parent=self.root)
            return
        self.config = new
        message = "Date filter applied to all backup destinations." if new["filter_enabled"] else "Date filter off; all file dates are included."
        self.status.set(message)
        messagebox.showinfo("Date filter applied", message, parent=self.root)

    def _set_date_window(self):
        if not self.date_window_mode.get():
            messagebox.showinfo("Backup window mode", "Select the From and To backup window option first.", parent=self.root)
            return
        try:
            start = datetime.strptime(self.filter_from_var.get().strip(), "%Y-%m-%d %I:%M %p")
            end = datetime.strptime(self.filter_to_var.get().strip(), "%Y-%m-%d %I:%M %p")
            if start <= datetime.now() or end < start:
                raise ValueError
            targets = list(self.config["destinations"])
            if self.auto_usb_var.get():
                targets.extend(str(Path(drive) / (self.usb_folder_var.get().strip() or "JPOS_Backup")) for drive in get_removable_drives())
            validate_backup_paths(self.config["sources"], targets)
            for target in targets:
                prepare_removable_destination(target)
        except (ValueError, OSError) as exc:
            messagebox.showerror("Invalid backup window", f"Choose a future From time and a To time at or after From, and check your sources and destinations.\n\n{exc}", parent=self.root)
            return
        new = {**self.config, "filter_enabled": False, "date_window_job": {
            "from": start.strftime("%Y-%m-%d %I:%M %p"), "to": end.strftime("%Y-%m-%d %I:%M %p"), "frequency": self.date_window_frequency.get(), "status": "waiting"}}
        try:
            save_config(new)
        except OSError as exc:
            messagebox.showerror("Could not save backup window", str(exc), parent=self.root)
            return
        self.config = new
        self.filter_var.set(False)
        self.status.set(f"{new['date_window_job']['frequency']} backup window waits until {new['date_window_job']['from']}; ends {new['date_window_job']['to']}.")
        messagebox.showinfo("Backup window set", self.status.get(), parent=self.root)

    def _cancel_date_window(self):
        job = self.config.get("date_window_job", {})
        if job.get("status") not in ("waiting", "monitoring"):
            messagebox.showinfo("Backup window", "There is no active backup window to cancel.", parent=self.root)
            return
        new = {**self.config, "date_window_job": {**job, "status": "cancelled"}}
        try:
            save_config(new)
        except OSError as exc:
            messagebox.showerror("Could not cancel backup window", str(exc), parent=self.root)
            return
        self.config = new
        self.status.set("Backup window cancelled.")

    def _date_window_tick(self):
        try:
            job = self.config.get("date_window_job", {})
            if job.get("status") not in ("waiting", "monitoring"):
                return
            now = datetime.now()
            start = datetime.strptime(job["from"], "%Y-%m-%d %I:%M %p")
            end = datetime.strptime(job["to"], "%Y-%m-%d %I:%M %p") + timedelta(minutes=1)
            if now >= end:
                job["status"] = "finished" if job["status"] == "monitoring" else "missed"
                save_config(self.config)
                self.status.set("Backup window finished." if job["status"] == "finished" else "Backup window missed. Set a new window.")
            elif now >= start and not self.busy and not self.updating:
                next_check = datetime.fromisoformat(job["next_check"]) if job.get("next_check") else start
                if now >= next_check:
                    self._start_backup(window_job=True)
        except Exception:
            logging.exception("Could not check one-time backup window")
        finally:
            self.root.after(1000, self._date_window_tick)

    def _collect(self):
        return {
            **self.config,
            "auto_usb": self.auto_usb_var.get(),
            "usb_folder_name": self.usb_folder_var.get().strip() or "JPOS_Backup",
            "schedule_enabled": self.schedule_var.get(),
            "schedule_frequency": self.frequency_var.get(),
            "schedule_time": self.time_var.get().strip(),
            "filter_enabled": False if self.date_window_mode.get() else self.filter_var.get(),
            "filter_auto": self.auto_filter_var.get(),
            "filter_from": self.config.get("filter_from", "") if self.date_window_mode.get() else self.filter_from_var.get().strip(),
            "filter_to": self.config.get("filter_to", "") if self.date_window_mode.get() else self.filter_to_var.get().strip(),
            "network_access_path": self.network_var.get().strip(),
        }

    def _save_settings(self, show=True, schedule_enabled=None):
        new = self._collect()
        new["schedule_enabled"] = self.config.get("schedule_enabled", False) if schedule_enabled is None else schedule_enabled
        try:
            if new["filter_enabled"] and not new["filter_auto"]:
                datetime.strptime(new["filter_from"], "%Y-%m-%d %I:%M %p")
                datetime.strptime(new["filter_to"], "%Y-%m-%d %I:%M %p")
            parse_filter(new)
        except ValueError as exc:
            messagebox.showerror("Invalid date range", "Use YYYY-MM-DD hh:mm AM/PM and ensure From is not after To.")
            return False
        if new["schedule_frequency"] not in ("Hourly", "Daily"):
            messagebox.showerror("Invalid schedule", "Choose Hourly or Daily.")
            return False
        if new["schedule_frequency"] == "Daily":
            try:
                datetime.strptime(new["schedule_time"], "%H:%M")
            except ValueError:
                messagebox.showerror("Invalid time", "Enter a 24-hour time, for example 21:30.")
                return False
        if new["auto_usb"] and (not new["usb_folder_name"] or new["usb_folder_name"] in (".", "..") or any(ch in new["usb_folder_name"] for ch in '<>:"/\\|?*')):
            messagebox.showerror("Invalid USB folder", "Enter a folder name without slashes or special characters.")
            return False
        old_schedule = (self.config.get("schedule_enabled"), self.config.get("schedule_frequency"))
        self.config = new
        if (new["schedule_enabled"], new["schedule_frequency"]) != old_schedule and new["schedule_enabled"] and new["schedule_frequency"] == "Hourly":
            self._hourly_armed_slot = datetime.now().strftime("%Y-%m-%d %H")
        save_config(self.config)
        self._refresh_schedule_status()
        if show:
            messagebox.showinfo("Saved", "Settings saved.")
        return True

    def _save_schedule(self):
        if self._save_settings(show=False, schedule_enabled=False):
            self.schedule_var.set(False)
            self._refresh_schedule_status()
            message = "Schedule saved and stopped. Click Start schedule to activate it."
            self.status.set(message)
            messagebox.showinfo("Schedule saved", message, parent=self.root)

    def _start_schedule(self):
        if self.busy or self.updating:
            return
        targets = list(self.config["destinations"])
        if self.auto_usb_var.get():
            targets.extend(str(Path(drive) / (self.usb_folder_var.get().strip() or "JPOS_Backup")) for drive in get_removable_drives())
        try:
            validate_backup_paths(self.config["sources"], targets)
        except (ValueError, OSError) as exc:
            messagebox.showerror("Backup requirements not met", str(exc), parent=self.root)
            return
        previous = self.schedule_var.get()
        self.schedule_var.set(True)
        if not self._save_settings(show=False, schedule_enabled=True):
            self.schedule_var.set(previous)
            self._refresh_schedule_status()
            return
        if self.config["schedule_frequency"] == "Daily":
            message = f"Daily schedule started. Next backup is at {display_schedule_clock(self.config['schedule_time'])}, within any allowed hours."
        else:
            message = "Hourly schedule started. The first backup is due in the next hour, within any allowed hours."
        self.status.set(message)
        messagebox.showinfo("Schedule started", message, parent=self.root)

    def _stop_schedule(self):
        new_config = {**self.config, "schedule_enabled": False}
        try:
            save_config(new_config)
        except OSError as exc:
            messagebox.showerror("Could not stop schedule", str(exc), parent=self.root)
            return
        self.config = new_config
        self.schedule_var.set(False)
        self._refresh_schedule_status()
        if self.busy:
            self.status.set("Schedule stopped. The current backup will finish.")
        else:
            self.status.set("Automatic backup schedule stopped.")

    def _set_backup_controls_locked(self, locked):
        if locked:
            self._busy_control_states = {}
            control_types = (ttk.Button, ttk.Checkbutton, ttk.Radiobutton, ttk.Entry,
                             tk.Button, tk.Checkbutton, tk.Radiobutton, tk.Entry, tk.Listbox, tk.Text, tk.Spinbox)

            def visit(parent):
                for widget in parent.winfo_children():
                    if isinstance(widget, control_types) and widget is not self.stop_schedule_btn:
                        try:
                            self._busy_control_states[widget] = str(widget.cget("state"))
                            widget.configure(state="disabled")
                        except tk.TclError:
                            pass
                    visit(widget)

            visit(self.root)
        else:
            for widget, state in self._busy_control_states.items():
                try:
                    if widget.winfo_exists():
                        widget.configure(state=state)
                except tk.TclError:
                    pass
            self._busy_control_states = {}

    def _start_backup(self, hourly_slot=None, scheduled=False, window_job=False):
        if self.busy or self.updating:
            return
        if not scheduled and not window_job and not self._save_settings(show=False):
            return
        if scheduled and (not self.config["schedule_enabled"] or self.config["schedule_frequency"] != ("Hourly" if hourly_slot else "Daily")):
            return
        targets = list(self.config["destinations"])
        if self.config["auto_usb"]:
            targets.extend(str(Path(drive) / self.config["usb_folder_name"]) for drive in get_removable_drives())

        unique, seen = [], set()
        for target in targets:
            key = os.path.normcase(os.path.abspath(target))
            if key not in seen:
                seen.add(key)
                unique.append(target)
        try:
            sources = validate_backup_paths(self.config["sources"], unique)
        except (ValueError, OSError) as exc:
            if scheduled or window_job:
                if window_job:
                    self.config["date_window_job"]["status"] = "failed"
                    save_config(self.config)
                logging.error("Scheduled backup requirements not met: %s", exc)
                self.status.set(f"Scheduled backup could not start: {exc}")
            else:
                messagebox.showerror("Backup requirements not met", str(exc), parent=self.root)
            return

        if window_job:
            job = self.config["date_window_job"]
            interval = {"Every minute": timedelta(minutes=1), "Hourly": timedelta(hours=1), "Daily": timedelta(days=1)}.get(job.get("frequency"), timedelta(hours=1))
            job.update(status="monitoring", next_check=(datetime.now() + interval).isoformat())
            save_config(self.config)
        elif hourly_slot:
            self.config["last_hourly_slot"] = hourly_slot
            save_config(self.config)
        elif scheduled:
            self.config["last_daily_slot"] = datetime.now().date().isoformat()
            save_config(self.config)
        self.busy = True
        self._set_backup_controls_locked(True)
        self._refresh_schedule_status()
        self.status.set("Backup running... Controls are locked until it finishes.")
        threading.Thread(target=self._backup_worker, args=(unique, parse_filter(self.config), sources, scheduled or window_job, window_job), daemon=True).start()

    def _backup_worker(self, targets, modified_range, sources, scheduled=False, window_job=False):
        logging.info("Starting %s backup", "scheduled" if scheduled else "manual")
        results = []
        for target in targets:
            try:
                copied, skipped, errors, filtered = copy_sources_to_target(target, modified_range, sources)
                results.append(f"{target}: {copied} copied, {skipped} unchanged, {filtered} outside date range, {errors} errors")
                logging.info("Backup to %s: copied=%s skipped=%s outside_date_range=%s errors=%s", target, copied, skipped, filtered, errors)
            except Exception as exc:
                logging.exception("Destination failed: %s", target)
                results.append(f"{target}: FAILED ({exc})")
        self.root.after(0, lambda: self._finish_window_backup(results) if window_job else self._finish_backup(results, scheduled))

    def _finish_window_backup(self, results):
        self._finish_backup(results, scheduled=True)

    def _finish_backup(self, results, scheduled=False):
        self.busy = False
        self._set_backup_controls_locked(False)
        self._refresh_schedule_status()
        summary = "Backup finished. " + " | ".join(results)
        self.status.set(summary)
        self.config["last_run_date"] = datetime.now().date().isoformat()
        save_config(self.config)
        if not scheduled:
            messagebox.showinfo("Backup result", summary)

    def _scheduler_tick(self):
        try:
            if self.config.get("schedule_enabled") and not self.busy and not self.updating and within_schedule_window(self.config, datetime.now()):
                now = datetime.now()
                slot = now.strftime("%Y-%m-%d %H")
                if (hourly_schedule_due(self.config, now) and slot != getattr(self, "_hourly_armed_slot", slot)
                        and getattr(self, "_last_hourly_attempt", "") != slot):
                    self._last_hourly_attempt = slot
                    self._start_backup(hourly_slot=slot, scheduled=True)
                elif daily_schedule_due(self.config, now) and getattr(self, "_last_daily_attempt", "") != now.date().isoformat():
                    self._last_daily_attempt = now.date().isoformat()
                    self._start_backup(scheduled=True)
        finally:
            if hasattr(self, "schedule_status"):
                self._refresh_schedule_status()
            self.root.after(15000, self._scheduler_tick)

    def _open_log(self):
        if not LOG_PATH.exists():
            LOG_PATH.write_text("No backup activity yet.", encoding="utf-8")
        os.startfile(str(LOG_PATH))

    def _startup_update_check(self):
        if self.root.state() != "normal" or self.root.grab_current() or self.busy or self.updating:
            self.root.after(5000, self._startup_update_check)
            return
        self._check_updates(automatic=True)

    def _check_updates(self, automatic=False):
        if self.busy:
            messagebox.showinfo("Backup running", "Wait until the backup finishes before updating.", parent=self.root)
            return
        self.updating = True
        self.backup_btn.configure(state="disabled")
        self.update_btn.configure(state="disabled")
        self.status.set("Checking for updates...")
        threading.Thread(target=self._update_worker, args=(DEFAULT_UPDATE_URL, automatic), daemon=True).start()

    def _update_worker(self, url, automatic=False):
        try:
            result = check_update(url)
            self.root.after(0, lambda: self._finish_update(result, None, automatic))
        except Exception as exc:
            logging.exception("Update check failed")
            error = str(exc)
            self.root.after(0, lambda: self._finish_update(None, error, automatic))

    def _finish_update(self, result, error, automatic=False):
        self.update_btn.configure(state="normal")
        self.status.set("Update check finished.")
        if error:
            self.updating = False
            self.backup_btn.configure(state="normal")
            if not automatic:
                messagebox.showerror("Update check failed", error, parent=self.root)
        elif result[2]:
            if messagebox.askyesno("Update available", f"Version {result[0]} is available (current: {APP_VERSION}). Download and install it now? The app will close and reopen.", parent=self.root):
                destination = str(APP_DATA / f"update-{result[0]}.exe")
                self.update_btn.configure(state="disabled")
                self.status.set("Downloading update...")
                self._show_download_popup(result[0])
                threading.Thread(target=self._download_worker, args=(result[1], destination, result[3]), daemon=True).start()
            else:
                self.updating = False
                self.backup_btn.configure(state="normal")
        else:
            self.updating = False
            self.backup_btn.configure(state="normal")
            if not automatic:
                messagebox.showinfo("No update available", f"You have version {APP_VERSION}. Latest version: {result[0]}.", parent=self.root)

    def _show_download_popup(self, version):
        popup = self.download_popup = tk.Toplevel(self.root)
        popup.withdraw()
        popup.title("Downloading update")
        popup.transient(self.root)
        popup.resizable(False, False)
        popup.protocol("WM_DELETE_WINDOW", lambda: None)
        frame = ttk.Frame(popup, padding=20)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text=f"Downloading DATA BACKUPS {version}", font=("Segoe UI", 13, "bold")).pack(anchor="w")
        self.download_text = tk.StringVar(value="Connecting to the update server...")
        ttk.Label(frame, textvariable=self.download_text, wraplength=390).pack(anchor="w", pady=(8, 10))
        self.download_progress = ttk.Progressbar(frame, mode="indeterminate", length=380)
        self.download_progress.pack(fill="x")
        self.download_progress.start(80)
        ttk.Label(frame, text="DATA BACKUPS will restart after the download is verified.", wraplength=390).pack(anchor="w", pady=(10, 0))
        self._center_dialog(popup)
        popup.deiconify()
        popup.grab_set()
        popup.update_idletasks()

    def _set_download_progress(self, received, size, stage):
        popup = getattr(self, "download_popup", None)
        if not popup or not popup.winfo_exists():
            return
        if stage == "verifying":
            self.download_progress.stop()
            self.download_progress.configure(mode="indeterminate")
            self.download_progress.start(80)
            self.download_text.set("Download complete. Verifying the update...")
        elif size:
            self.download_progress.stop()
            self.download_progress.configure(mode="determinate", maximum=size, value=min(received, size))
            percent = min(100, int(received * 100 / size))
            self.download_text.set(f"Downloading: {percent}% ({received / 1048576:.1f} of {size / 1048576:.1f} MB)")
        else:
            if str(self.download_progress.cget("mode")) != "indeterminate":
                self.download_progress.configure(mode="indeterminate")
                self.download_progress.start(80)
            self.download_text.set(f"Downloading: {received / 1048576:.1f} MB received (total size unavailable)")

    def _close_download_popup(self):
        popup = getattr(self, "download_popup", None)
        if popup and popup.winfo_exists():
            self.download_progress.stop()
            popup.destroy()
        self.download_popup = None

    def _download_worker(self, url, destination, digest):
        try:
            def progress(received, size, stage):
                self.root.after(0, lambda: self._set_download_progress(received, size, stage))
            download_update(url, destination, digest, progress)
            self.root.after(0, lambda: self._finish_download(destination, None))
        except Exception as exc:
            logging.exception("Update download failed")
            error = str(exc)
            self.root.after(0, lambda: self._finish_download(None, error))

    def _finish_download(self, destination, error):
        self.update_btn.configure(state="normal")
        if error:
            self._close_download_popup()
            self.updating = False
            self.backup_btn.configure(state="normal")
            self.status.set("Update download failed.")
            messagebox.showerror("Update download failed", error, parent=self.root)
        else:
            try:
                self.download_text.set("Verified. Starting the installer and restarting DATA BACKUPS...")
                self.root.update_idletasks()
                launch_update_installer(destination)
            except OSError as exc:
                self._close_download_popup()
                self.updating = False
                self.backup_btn.configure(state="normal")
                messagebox.showerror("Update failed", str(exc), parent=self.root)
                return
            self._shutdown()

    def _install_tray(self):
        import pystray
        from PIL import Image

        def show(icon, item):
            self.root.after(0, self._restore_window)

        def quit_app(icon, item):
            self.root.after(0, self._exit_application)

        image = Image.open(Path(__file__).resolve().parent / "assets" / "windows_app.ico")
        self.tray = pystray.Icon("JPOSDataBackup", image, "DATA BACKUPS",
                                 pystray.Menu(pystray.MenuItem("Open DATA BACKUPS", show, default=True),
                                              pystray.MenuItem("Exit DATA BACKUPS", quit_app)))
        self.tray.run_detached()

    def _restore_window(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        if not self.busy and not self.updating:
            self._show_version_tutorial()

    def _shutdown(self):
        tray = getattr(self, "tray", None)
        if tray:
            tray.stop()
        self.root.destroy()

    def _exit_application(self):
        self._restore_window()
        if self.updating:
            messagebox.showinfo("Update in progress", "Wait for the update check or download to finish.", parent=self.root)
            return
        if self.busy:
            messagebox.showinfo("Backup running", "Wait for the backup to finish before exiting.", parent=self.root)
            return
        self._shutdown()

    def _close_for_uninstall(self):
        if self.busy or self.updating:
            if not getattr(self, "_uninstall_waiting", False):
                self._uninstall_waiting = True
                self._restore_window()
                self.status.set("Uninstall is waiting for the current backup or update to finish.")
            return
        self._shutdown()

    def _close(self):
        if getattr(self, "tray", None):
            self.root.withdraw()
        else:
            # Keep the scheduler accessible if the notification area cannot be initialized.
            self.root.iconify()


class SingleInstance:
    """Wake the existing per-user Windows instance instead of starting another scheduler."""

    def __init__(self):
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p)
        kernel.CreateMutexW.restype = ctypes.c_void_p
        kernel.CreateEventW.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_wchar_p)
        kernel.CreateEventW.restype = ctypes.c_void_p
        kernel.SetEvent.argtypes = (ctypes.c_void_p,)
        kernel.WaitForSingleObject.argtypes = (ctypes.c_void_p, ctypes.c_ulong)
        kernel.CloseHandle.argtypes = (ctypes.c_void_p,)
        self.kernel = kernel
        self.mutex = kernel.CreateMutexW(None, False, "Local\\JPOSDataBackup.Instance")
        if not self.mutex:
            raise ctypes.WinError(ctypes.get_last_error())
        self.already_running = ctypes.get_last_error() == 183
        self.event = kernel.CreateEventW(None, False, False, "Local\\JPOSDataBackup.ShowWindow")
        if not self.event:
            kernel.CloseHandle(self.mutex)
            raise ctypes.WinError(ctypes.get_last_error())
        self.uninstall_event = kernel.CreateEventW(None, False, False, "Local\\JPOSDataBackup.Uninstall")
        if not self.uninstall_event:
            kernel.CloseHandle(self.event)
            kernel.CloseHandle(self.mutex)
            raise ctypes.WinError(ctypes.get_last_error())
        self.stopping = threading.Event()

    def activate_existing(self):
        self.kernel.SetEvent(self.event)

    def listen(self, app):
        def worker():
            while not self.stopping.is_set():
                if self.kernel.WaitForSingleObject(self.uninstall_event, 0) == 0:
                    try:
                        app.root.after(0, app._close_for_uninstall)
                    except (RuntimeError, tk.TclError):
                        break
                if self.kernel.WaitForSingleObject(self.event, 250) == 0 and not self.stopping.is_set():
                    try:
                        app.root.after(0, app._restore_window)
                    except (RuntimeError, tk.TclError):
                        break
        threading.Thread(target=worker, daemon=True).start()

    def close(self):
        self.stopping.set()
        self.kernel.SetEvent(self.event)
        # The process closes the handles after its listener thread exits.


if __name__ == "__main__":
    instance = SingleInstance()
    if instance.already_running:
        instance.activate_existing()
        instance.close()
        sys.exit(0)
    root = tk.Tk()
    background = "--background" in sys.argv
    root.withdraw()
    splash = None if background else StartupSplash(root)
    root.update()
    try:
        ttk.Style().theme_use("vista")
    except tk.TclError:
        pass
    app = BackupApp(root)
    try:
        app._install_tray()
    except Exception:
        logging.exception("Could not initialize the notification area icon")
        if background:
            root.deiconify()
            messagebox.showwarning("DATA BACKUPS notification area", "The notification icon could not start. DATA BACKUPS will remain open so you can access it.", parent=root)
    if splash:
        def finish_startup():
            splash.close()
            root.deiconify()
            root.lift()
            app._show_version_tutorial()
        root.after(1200, finish_startup)
    instance.listen(app)
    try:
        root.mainloop()
    finally:
        instance.close()
