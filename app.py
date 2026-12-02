"""
JPOS Data Backup
ONLY backs up these two source folders:
  D:\\data
  D:\\data.bak

Destinations:
  Local E: (configure E:\\JPOS_Backup)
  Connected USB drives (automatic detection)
"""

import ctypes
import base64
import calendar
import hashlib
import json
import logging
import os
import shutil
import subprocess
import tempfile
import threading
import tkinter as tk
import urllib.request
import urllib.parse
from datetime import datetime, timedelta
from pathlib import Path
from tkinter import messagebox, ttk

APP_VERSION = "1.7.1"
DEFAULT_UPDATE_URL = "https://api.github.com/repos/Renld64/JPOS-Updates/releases/latest"

APP_DATA = Path(os.getenv("APPDATA", str(Path.home()))) / "JPOSDataBackup"
APP_DATA.mkdir(parents=True, exist_ok=True)
CONFIG_PATH = APP_DATA / "config.json"
LOG_PATH = APP_DATA / "backup.log"

SOURCE_FOLDERS = [Path(r"D:\data"), Path(r"D:\data.bak")]

logging.basicConfig(
    filename=LOG_PATH,
    level=logging.INFO,
    format="%(asctime)s %(levelname)s: %(message)s",
)

DEFAULTS = {
    "destinations": [r"E:\JPOS_Backup"],
    "auto_usb": True,
    "usb_folder_name": "JPOS_Backup",
    "schedule_enabled": False,
    "schedule_time": "20:00",
    "last_run_date": "",
    "filter_enabled": False,
    "filter_from": "",
    "filter_to": "",
}


def parse_filter(config):
    if not config.get("filter_enabled"):
        return None
    try:
        start = datetime.strptime(config["filter_from"], "%Y-%m-%d %H:%M")
        end = datetime.strptime(config["filter_to"], "%Y-%m-%d %H:%M")
    except (ValueError, KeyError):
        raise ValueError("Enter both dates and times as YYYY-MM-DD HH:MM.")
    if end < start:
        raise ValueError("The To date and time must be after or equal to From.")
    return start.timestamp(), (end + timedelta(minutes=1)).timestamp()


class DateTimePicker(tk.Toplevel):
    """Calendar and 24-hour time picker for a date-time StringVar."""

    def __init__(self, parent, variable):
        super().__init__(parent)
        self.title("Choose date and time")
        self.resizable(False, False)
        self.transient(parent)
        self.variable = variable
        try:
            selected = datetime.strptime(variable.get(), "%Y-%m-%d %H:%M")
        except ValueError:
            selected = datetime.now().replace(second=0, microsecond=0)
        self.selected = selected
        self.year, self.month = selected.year, selected.month
        self.hour = tk.StringVar(value=f"{selected.hour:02d}")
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
        ttk.Label(time_row, text="Time (24-hour)").pack(side="left", padx=(0, 10))
        ttk.Spinbox(time_row, from_=0, to=23, wrap=True, width=3, format="%02.0f", textvariable=self.hour).pack(side="left")
        ttk.Label(time_row, text=":").pack(side="left")
        ttk.Spinbox(time_row, from_=0, to=59, wrap=True, width=3, format="%02.0f", textvariable=self.minute).pack(side="left")
        controls = ttk.Frame(outer)
        controls.pack(fill="x")
        ttk.Button(controls, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(controls, text="Use date and time", style="Primary.TButton", command=self._apply).pack(side="right", padx=(0, 8))
        self._draw_calendar()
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
            if not 0 <= hour <= 23 or not 0 <= minute <= 59:
                raise ValueError
        except ValueError:
            messagebox.showerror("Invalid time", "Enter an hour from 00 to 23 and minute from 00 to 59.", parent=self)
            return
        self.variable.set(self.selected.replace(hour=hour, minute=minute).strftime("%Y-%m-%d %H:%M"))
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
            raise ValueError("The release does not contain the matching JPOS setup installer.")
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


def download_update(url, destination, expected_digest):
    request = urllib.request.Request(url, headers={"User-Agent": "JPOS-Data-Backup/" + APP_VERSION})
    fd, temp_name = tempfile.mkstemp(prefix="jpos-update-", suffix=".download", dir=str(Path(destination).parent))
    temp = Path(temp_name)
    digest = hashlib.sha256()
    try:
        with os.fdopen(fd, "wb") as output, urllib.request.urlopen(request, timeout=30) as response:
            if urllib.parse.urlsplit(response.geturl()).scheme.lower() != "https":
                raise ValueError("The download redirected to an insecure connection.")
            total = 0
            while chunk := response.read(1024 * 1024):
                total += len(chunk)
                if total > 200 * 1024 * 1024:
                    raise ValueError("The update download is too large.")
                digest.update(chunk)
                output.write(chunk)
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
    [System.Windows.MessageBox]::Show("Update could not be completed: $($_.Exception.Message)`nRun the downloaded setup from: {safe_path}", 'JPOS Update') | Out-Null
}}
"""
    encoded = base64.b64encode(script.encode("utf-16le")).decode("ascii")
    subprocess.Popen(["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded], creationflags=subprocess.CREATE_NO_WINDOW)


def load_config():
    if CONFIG_PATH.exists():
        try:
            return {**DEFAULTS, **json.loads(CONFIG_PATH.read_text(encoding="utf-8"))}
        except Exception:
            logging.exception("Could not load settings")
    return DEFAULTS.copy()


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


def copy_sources_to_target(target_base, modified_range=None):
    target_base = Path(target_base)
    target_base.mkdir(parents=True, exist_ok=True)
    copied = skipped = errors = filtered = 0

    for source in SOURCE_FOLDERS:
        if not source.is_dir():
            logging.error("Required source folder is missing: %s", source)
            errors += 1
            continue

        target_root = target_base / source.name
        for root, dirs, filenames in os.walk(source):
            root_path = Path(root)
            dirs[:] = [d for d in dirs if d not in ("System Volume Information", "$RECYCLE.BIN")]
            relative = root_path.relative_to(source)

            for filename in filenames:
                src_file = root_path / filename
                dst_file = target_root / relative / filename
                try:
                    src_stat = src_file.stat()
                    if modified_range and not (modified_range[0] <= src_stat.st_mtime < modified_range[1]):
                        filtered += 1
                        continue
                    if dst_file.exists():
                        dst_stat = dst_file.stat()
                        if src_stat.st_size == dst_stat.st_size and abs(src_stat.st_mtime - dst_stat.st_mtime) < 1:
                            skipped += 1
                            continue
                    dst_file.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src_file, dst_file)
                    copied += 1
                except Exception:
                    logging.exception("Copy failed: %s", src_file)
                    errors += 1

    return copied, skipped, errors, filtered


class BackupApp:
    def __init__(self, root):
        self.root = root
        self.root.title("JPOS Data Backup — D:\\data + D:\\data.bak")
        self.root.geometry("980x760")
        self.root.minsize(880, 760)
        self.app_icon = tk.PhotoImage(file=str(Path(__file__).resolve().parent / "assets" / "jpos_icon.png"))
        self.root.iconphoto(True, self.app_icon)
        self.config = load_config()
        self.busy = False
        self.updating = False
        self._build_ui()
        self._refresh_destinations()
        self.auto_usb_var.set(self.config["auto_usb"])
        self.usb_folder_var.set(self.config["usb_folder_name"])
        self.schedule_var.set(self.config["schedule_enabled"])
        self.time_var.set(self.config["schedule_time"])
        self.filter_var.set(self.config["filter_enabled"])
        self.filter_from_var.set(self.config["filter_from"])
        self.filter_to_var.set(self.config["filter_to"])
        self.root.after(15000, self._scheduler_tick)
        self.root.protocol("WM_DELETE_WINDOW", self._close)

    def _build_ui(self):
        bg, card, ink, muted, accent = "#f2f5fa", "#ffffff", "#17263d", "#61718a", "#2563eb"
        self.root.configure(bg=bg)
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TFrame", background=bg)
        style.configure("Card.TFrame", background=card)
        style.configure("TLabel", background=bg, foreground=ink, font=("Segoe UI", 10))
        style.configure("Card.TLabel", background=card, foreground=ink, font=("Segoe UI", 10))
        style.configure("Muted.TLabel", background=card, foreground=muted, font=("Segoe UI", 9))
        style.configure("Heading.TLabel", background=card, foreground=ink, font=("Segoe UI", 12, "bold"))
        style.configure("TButton", font=("Segoe UI", 9, "bold"), padding=(12, 8), background="#e9eef7", foreground=ink, borderwidth=0)
        style.map("TButton", background=[("active", "#dbe6f5"), ("disabled", "#edf1f6")])
        style.configure("Primary.TButton", background=accent, foreground="white", padding=(18, 10))
        style.map("Primary.TButton", background=[("active", "#1d4ed8"), ("disabled", "#94a3b8")], foreground=[("disabled", "white")])
        style.configure("Card.TCheckbutton", background=card, foreground=ink, font=("Segoe UI", 10))
        style.map("Card.TCheckbutton", background=[("active", card)])
        style.configure("TEntry", padding=5, fieldbackground="#f6f8fc", bordercolor="#d7e0ed")

        main = ttk.Frame(self.root, padding=(24, 20))
        main.pack(fill="both", expand=True)
        header = ttk.Frame(main)
        header.pack(fill="x", pady=(0, 16))
        self.header_icon = self.app_icon.subsample(4, 4)
        ttk.Label(header, image=self.header_icon).pack(side="left", padx=(0, 14))
        header_text = ttk.Frame(header)
        header_text.pack(side="left", fill="x", expand=True)
        ttk.Label(header_text, text="JPOS", foreground=accent, font=("Segoe UI", 10, "bold")).pack(anchor="w")
        ttk.Label(header_text, text="Data Backup", font=("Segoe UI", 23, "bold")).pack(anchor="w")
        ttk.Label(header_text, text="Keep your essential JPOS data protected and accessible.", foreground=muted).pack(anchor="w")

        footer = ttk.Frame(main)
        footer.pack(side="bottom", fill="x")
        content = ttk.Frame(main)
        content.pack(fill="both", expand=True)
        content.columnconfigure(0, weight=3, uniform="columns")
        content.columnconfigure(1, weight=2, uniform="columns")
        content.rowconfigure(1, weight=1)

        def panel(parent, title, subtitle, row, column, sticky="nsew", padx=(0, 0), pady=(0, 12)):
            frame = ttk.Frame(parent, style="Card.TFrame", padding=16)
            frame.grid(row=row, column=column, sticky=sticky, padx=padx, pady=pady)
            ttk.Label(frame, text=title, style="Heading.TLabel").pack(anchor="w")
            ttk.Label(frame, text=subtitle, style="Muted.TLabel", wraplength=390).pack(anchor="w", pady=(3, 10))
            return frame

        src = panel(content, "Protected folders", "Only these two folders are included in every backup.", 0, 0, padx=(0, 12))
        ttk.Label(src, text="D:\\data     D:\\data.bak", style="Card.TLabel", font=("Consolas", 11, "bold")).pack(anchor="w")
        dest = panel(content, "Backup destinations", "Choose where your backup copies are saved.", 1, 0, padx=(0, 12))
        self.dest_list = tk.Listbox(dest, height=2, selectmode=tk.EXTENDED, bg="#f6f8fc", fg=ink, selectbackground=accent, selectforeground="white", relief="flat", highlightthickness=1, highlightbackground="#e1e8f2", font=("Segoe UI", 10), activestyle="none")
        self.dest_list.pack(fill="x")
        buttons = ttk.Frame(dest, style="Card.TFrame")
        buttons.pack(fill="x", pady=(10, 0))
        ttk.Button(buttons, text="+ Add destination", command=self._add_destination).pack(side="left")
        ttk.Button(buttons, text="Remove selected", command=self._remove_destinations).pack(side="left", padx=8)
        ttk.Separator(dest).pack(fill="x", pady=10)
        ttk.Label(dest, text="File modification date", style="Heading.TLabel").pack(anchor="w")
        self.filter_var = tk.BooleanVar()
        self.filter_from_var = tk.StringVar()
        self.filter_to_var = tk.StringVar()
        ttk.Checkbutton(dest, text="Only back up files modified within this range", variable=self.filter_var, style="Card.TCheckbutton").pack(anchor="w", pady=(4, 2))
        for label, variable in (("From", self.filter_from_var), ("To", self.filter_to_var)):
            range_row = ttk.Frame(dest, style="Card.TFrame")
            range_row.pack(fill="x", pady=(4, 0))
            ttk.Label(range_row, text=label, width=5, style="Card.TLabel").pack(side="left")
            ttk.Entry(range_row, textvariable=variable, width=18).pack(side="left", padx=(0, 8))
            ttk.Button(range_row, text="Choose date & time", command=lambda v=variable: DateTimePicker(self.root, v)).pack(side="left")
        ttk.Label(dest, text="YYYY-MM-DD HH:MM, local time; includes the entire To minute.", style="Muted.TLabel").pack(anchor="w", pady=(5, 0))

        usb = panel(content, "USB backup", "Automatically include connected removable drives.", 0, 1)
        self.auto_usb_var = tk.BooleanVar()
        self.usb_folder_var = tk.StringVar()
        ttk.Checkbutton(usb, text="Enable USB backup", variable=self.auto_usb_var, style="Card.TCheckbutton").pack(anchor="w")
        usb_row = ttk.Frame(usb, style="Card.TFrame")
        usb_row.pack(fill="x", pady=(9, 0))
        ttk.Label(usb_row, text="Folder name", style="Card.TLabel").pack(side="left")
        ttk.Entry(usb_row, textvariable=self.usb_folder_var, width=18).pack(side="right")

        right = ttk.Frame(content, style="Card.TFrame", padding=16)
        right.grid(row=1, column=1, sticky="nsew", pady=(0, 12))
        ttk.Label(right, text="Daily schedule", style="Heading.TLabel").pack(anchor="w")
        ttk.Label(right, text="Keep this app open and Windows awake.", style="Muted.TLabel").pack(anchor="w", pady=(3, 10))
        self.schedule_var = tk.BooleanVar()
        self.time_var = tk.StringVar()
        ttk.Checkbutton(right, text="Enable automatic backup", variable=self.schedule_var, style="Card.TCheckbutton").pack(anchor="w")
        time_row = ttk.Frame(right, style="Card.TFrame")
        time_row.pack(fill="x", pady=(9, 0))
        ttk.Label(time_row, text="Time (24-hour)", style="Card.TLabel").pack(side="left")
        ttk.Entry(time_row, textvariable=self.time_var, width=8).pack(side="right")
        ttk.Separator(right).pack(fill="x", pady=15)
        ttk.Label(right, text="Network access", style="Heading.TLabel").pack(anchor="w")
        ttk.Label(right, text="Run the network setup script as administrator first.", style="Muted.TLabel", wraplength=270).pack(anchor="w", pady=(3, 8))
        network_path = rf"\\{os.environ.get('COMPUTERNAME', 'JPOS-PC')}\JPOS_Backup"
        ttk.Label(right, text=network_path, style="Card.TLabel", font=("Consolas", 9)).pack(anchor="w")
        ttk.Button(right, text="Copy network path", command=lambda: (self.root.clipboard_clear(), self.root.clipboard_append(network_path), self.status.set("Network path copied."))).pack(anchor="w", pady=(8, 0))

        actions = ttk.Frame(footer)
        actions.pack(fill="x", pady=(4, 8))
        self.backup_btn = ttk.Button(actions, text="Back up now", style="Primary.TButton", command=self._start_backup)
        self.backup_btn.pack(side="left")
        ttk.Button(actions, text="Save settings", command=self._save_settings).pack(side="left", padx=(8, 0))
        ttk.Button(actions, text="Open log", command=self._open_log).pack(side="left", padx=(8, 0))
        self.update_btn = ttk.Button(actions, text="Check for updates", command=self._check_updates)
        self.update_btn.pack(side="right")
        self.status = tk.StringVar(value="Ready to back up your JPOS data.")
        ttk.Label(footer, textvariable=self.status, foreground=muted, wraplength=880).pack(anchor="w")
        self.credit = ttk.Label(footer, text="Developed by renalddevs/arnorld", foreground=muted, font=("Segoe UI", 9))
        self.credit.pack(anchor="e", pady=(5, 0))

    def _refresh_destinations(self):
        self.dest_list.delete(0, tk.END)
        for item in self.config["destinations"]:
            self.dest_list.insert(tk.END, item)

    def _add_destination(self):
        path = tk.filedialog.askdirectory(title="Choose backup destination")
        if path and path not in self.config["destinations"]:
            self.config["destinations"].append(path)
            self._refresh_destinations()

    def _remove_destinations(self):
        for i in reversed(self.dest_list.curselection()):
            del self.config["destinations"][i]
        self._refresh_destinations()

    def _collect(self):
        return {
            **self.config,
            "auto_usb": self.auto_usb_var.get(),
            "usb_folder_name": self.usb_folder_var.get().strip() or "JPOS_Backup",
            "schedule_enabled": self.schedule_var.get(),
            "schedule_time": self.time_var.get().strip(),
            "filter_enabled": self.filter_var.get(),
            "filter_from": self.filter_from_var.get().strip(),
            "filter_to": self.filter_to_var.get().strip(),
        }

    def _save_settings(self, show=True):
        new = self._collect()
        try:
            parse_filter(new)
        except ValueError as exc:
            messagebox.showerror("Invalid date range", str(exc))
            return False
        if new["schedule_enabled"]:
            try:
                datetime.strptime(new["schedule_time"], "%H:%M")
            except ValueError:
                messagebox.showerror("Invalid time", "Enter time as HH:MM, for example 21:30.")
                return False
        self.config = new
        save_config(self.config)
        if show:
            messagebox.showinfo("Saved", "Settings saved.")
        return True

    def _start_backup(self):
        if self.busy or self.updating or not self._save_settings(show=False):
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
        if not unique:
            messagebox.showwarning("No destination", "Add E:\\JPOS_Backup or connect a USB drive.")
            return

        self.busy = True
        self.backup_btn.configure(state="disabled")
        self.status.set("Backup running...")
        threading.Thread(target=self._backup_worker, args=(unique, parse_filter(self.config)), daemon=True).start()

    def _backup_worker(self, targets, modified_range):
        results = []
        for target in targets:
            try:
                copied, skipped, errors, filtered = copy_sources_to_target(target, modified_range)
                results.append(f"{target}: {copied} copied, {skipped} unchanged, {filtered} outside date range, {errors} errors")
                logging.info("Backup to %s: copied=%s skipped=%s errors=%s", target, copied, skipped, errors)
            except Exception as exc:
                logging.exception("Destination failed: %s", target)
                results.append(f"{target}: FAILED ({exc})")
        self.root.after(0, lambda: self._finish_backup(results))

    def _finish_backup(self, results):
        self.busy = False
        self.backup_btn.configure(state="normal")
        summary = "Backup finished. " + " | ".join(results)
        self.status.set(summary)
        self.config["last_run_date"] = datetime.now().date().isoformat()
        save_config(self.config)
        messagebox.showinfo("Backup result", summary)

    def _scheduler_tick(self):
        try:
            if self.config.get("schedule_enabled") and not self.busy:
                now = datetime.now()
                if now.strftime("%H:%M") == self.config.get("schedule_time") and self.config.get("last_run_date") != now.date().isoformat():
                    self._start_backup()
        finally:
            self.root.after(15000, self._scheduler_tick)

    def _open_log(self):
        if not LOG_PATH.exists():
            LOG_PATH.write_text("No backup activity yet.", encoding="utf-8")
        os.startfile(str(LOG_PATH))

    def _check_updates(self):
        if self.busy:
            messagebox.showinfo("Backup running", "Wait until the backup finishes before updating.", parent=self.root)
            return
        self.updating = True
        self.backup_btn.configure(state="disabled")
        self.update_btn.configure(state="disabled")
        self.status.set("Checking for updates...")
        threading.Thread(target=self._update_worker, args=(DEFAULT_UPDATE_URL,), daemon=True).start()

    def _update_worker(self, url):
        try:
            result = check_update(url)
            self.root.after(0, lambda: self._finish_update(result, None))
        except Exception as exc:
            logging.exception("Update check failed")
            error = str(exc)
            self.root.after(0, lambda: self._finish_update(None, error))

    def _finish_update(self, result, error):
        self.update_btn.configure(state="normal")
        self.status.set("Update check finished.")
        if error:
            self.updating = False
            self.backup_btn.configure(state="normal")
            messagebox.showerror("Update check failed", error, parent=self.root)
        elif result[2]:
            if messagebox.askyesno("Update available", f"Version {result[0]} is available (current: {APP_VERSION}). Download and install it now? The app will close and reopen.", parent=self.root):
                destination = str(APP_DATA / f"update-{result[0]}.exe")
                self.update_btn.configure(state="disabled")
                self.status.set("Downloading update...")
                threading.Thread(target=self._download_worker, args=(result[1], destination, result[3]), daemon=True).start()
            else:
                self.updating = False
                self.backup_btn.configure(state="normal")
        else:
            self.updating = False
            self.backup_btn.configure(state="normal")
            messagebox.showinfo("No update available", f"You have version {APP_VERSION}. Latest version: {result[0]}.", parent=self.root)

    def _download_worker(self, url, destination, digest):
        try:
            download_update(url, destination, digest)
            self.root.after(0, lambda: self._finish_download(destination, None))
        except Exception as exc:
            logging.exception("Update download failed")
            error = str(exc)
            self.root.after(0, lambda: self._finish_download(None, error))

    def _finish_download(self, destination, error):
        self.update_btn.configure(state="normal")
        if error:
            self.updating = False
            self.backup_btn.configure(state="normal")
            self.status.set("Update download failed.")
            messagebox.showerror("Update download failed", error, parent=self.root)
        else:
            try:
                launch_update_installer(destination)
            except OSError as exc:
                self.updating = False
                self.backup_btn.configure(state="normal")
                messagebox.showerror("Update failed", str(exc), parent=self.root)
                return
            self.root.destroy()

    def _close(self):
        if self.updating:
            messagebox.showinfo("Update in progress", "Wait for the update check or download to finish.", parent=self.root)
            return
        if self.busy and not messagebox.askyesno("Backup running", "A backup is running. Close anyway?"):
            return
        self.root.destroy()


if __name__ == "__main__":
    # filedialog is imported here to keep the UI imports together.
    from tkinter import filedialog
    tk.filedialog = filedialog
    root = tk.Tk()
    try:
        ttk.Style().theme_use("vista")
    except tk.TclError:
        pass
    BackupApp(root)
    root.mainloop()
