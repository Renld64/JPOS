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
import json
import logging
import os
import shutil
import threading
import tkinter as tk
import urllib.request
import urllib.parse
import webbrowser
from datetime import datetime
from pathlib import Path
from tkinter import messagebox, simpledialog, ttk

APP_VERSION = "1.1.0"
DEFAULT_UPDATE_URL = "https://api.github.com/repos/Renld64/JPOS/releases/latest"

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
    "update_url": DEFAULT_UPDATE_URL,
}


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
        download_url = info["html_url"]
    else:
        version = info["version"]
        download_url = info["download_url"]
    if not isinstance(version, str) or not isinstance(download_url, str):
        raise ValueError("Invalid update information.")
    newer = version_tuple(version) > version_tuple(APP_VERSION)
    if urllib.parse.urlsplit(download_url).scheme.lower() != "https":
        raise ValueError("The download address must use HTTPS.")
    return version, download_url, newer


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


def copy_sources_to_target(target_base):
    target_base = Path(target_base)
    target_base.mkdir(parents=True, exist_ok=True)
    copied = skipped = errors = 0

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
                    dst_file.parent.mkdir(parents=True, exist_ok=True)
                    if dst_file.exists():
                        src_stat, dst_stat = src_file.stat(), dst_file.stat()
                        if src_stat.st_size == dst_stat.st_size and abs(src_stat.st_mtime - dst_stat.st_mtime) < 1:
                            skipped += 1
                            continue
                    shutil.copy2(src_file, dst_file)
                    copied += 1
                except Exception:
                    logging.exception("Copy failed: %s", src_file)
                    errors += 1

    return copied, skipped, errors


class BackupApp:
    def __init__(self, root):
        self.root = root
        self.root.title("JPOS Data Backup — D:\\data + D:\\data.bak")
        self.root.geometry("790x620")
        self.root.minsize(700, 560)
        self.config = load_config()
        self.busy = False
        self._build_ui()
        self._refresh_destinations()
        self.auto_usb_var.set(self.config["auto_usb"])
        self.usb_folder_var.set(self.config["usb_folder_name"])
        self.schedule_var.set(self.config["schedule_enabled"])
        self.time_var.set(self.config["schedule_time"])
        self.root.after(15000, self._scheduler_tick)
        self.root.protocol("WM_DELETE_WINDOW", self._close)

    def _build_ui(self):
        main = ttk.Frame(self.root, padding=14)
        main.pack(fill="both", expand=True)

        ttk.Label(main, text="JPOS Data Backup", font=("Segoe UI", 19, "bold")).pack(anchor="w")
        ttk.Label(main, text="Source folders are fixed: only D:\\data and D:\\data.bak.").pack(anchor="w", pady=(0, 10))

        src = ttk.LabelFrame(main, text="SOURCE — backup these two folders only", padding=10)
        src.pack(fill="x")
        ttk.Label(src, text=r"D:\data", font=("Segoe UI", 11, "bold")).pack(anchor="w")
        ttk.Label(src, text=r"D:\data.bak", font=("Segoe UI", 11, "bold")).pack(anchor="w")
        ttk.Label(src, text="Local Disk C: and all other folders on D: are excluded.", foreground="gray").pack(anchor="w", pady=(5, 0))

        dest = ttk.LabelFrame(main, text="BACKUP DESTINATIONS", padding=8)
        dest.pack(fill="both", expand=True, pady=9)
        self.dest_list = tk.Listbox(dest, height=5, selectmode=tk.EXTENDED)
        self.dest_list.pack(side="left", fill="both", expand=True)
        buttons = ttk.Frame(dest)
        buttons.pack(side="left", fill="y", padx=(8, 0))
        ttk.Button(buttons, text="Add destination...", command=self._add_destination).pack(fill="x", pady=3)
        ttk.Button(buttons, text="Remove selected", command=self._remove_destinations).pack(fill="x", pady=3)
        ttk.Label(dest, text=r"Default: E:\JPOS_Backup").pack(anchor="w", padx=(8, 0))

        usb = ttk.LabelFrame(main, text="USB BACKUP", padding=8)
        usb.pack(fill="x")
        self.auto_usb_var = tk.BooleanVar()
        self.usb_folder_var = tk.StringVar()
        ttk.Checkbutton(usb, text="Automatically back up to detected USB flash drives", variable=self.auto_usb_var).grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(usb, text="Folder name on USB:").grid(row=1, column=0, sticky="w", pady=(6, 0))
        ttk.Entry(usb, textvariable=self.usb_folder_var, width=25).grid(row=1, column=1, sticky="w", pady=(6, 0))
        ttk.Label(usb, text="USB hard drives may need to be added manually above.", foreground="gray").grid(row=2, column=0, columnspan=2, sticky="w", pady=(4, 0))

        schedule = ttk.LabelFrame(main, text="AUTOMATIC DAILY BACKUP", padding=8)
        schedule.pack(fill="x", pady=9)
        self.schedule_var = tk.BooleanVar()
        self.time_var = tk.StringVar()
        ttk.Checkbutton(schedule, text="Enable daily automatic backup", variable=self.schedule_var).grid(row=0, column=0, sticky="w")
        ttk.Label(schedule, text="Time (24-hour HH:MM):").grid(row=0, column=1, padx=(15, 5))
        ttk.Entry(schedule, textvariable=self.time_var, width=9).grid(row=0, column=2, sticky="w")
        ttk.Label(schedule, text="Keep this app open and Windows awake at the scheduled time.").grid(row=1, column=0, columnspan=3, sticky="w", pady=(5, 0))

        actions = ttk.Frame(main)
        actions.pack(fill="x", pady=(8, 4))
        self.backup_btn = ttk.Button(actions, text="BACK UP NOW", command=self._start_backup)
        self.backup_btn.pack(side="left")
        ttk.Button(actions, text="Save Settings", command=self._save_settings).pack(side="left", padx=7)
        ttk.Button(actions, text="Open Log", command=self._open_log).pack(side="left")
        self.update_btn = ttk.Button(actions, text="Check for updates", command=self._check_updates)
        self.update_btn.pack(side="left", padx=7)
        self.status = tk.StringVar(value="Ready. Only D:\\data and D:\\data.bak will be backed up.")
        ttk.Label(main, textvariable=self.status, wraplength=750).pack(anchor="w", pady=(5, 0))
        network_path = rf"\\{os.environ.get('COMPUTERNAME', 'JPOS-PC')}\\JPOS_Backup"
        net = ttk.LabelFrame(main, text="ACCESS FROM ANOTHER WINDOWS PC", padding=8)
        net.pack(fill="x", pady=(7, 0))
        ttk.Label(net, text="After running setup_network_share.bat as Administrator, open this path on the other PC:").pack(anchor="w")
        ttk.Label(net, text=network_path, font=("Consolas", 11, "bold")).pack(anchor="w", pady=(3, 2))
        ttk.Button(net, text="Copy network path", command=lambda: (self.root.clipboard_clear(), self.root.clipboard_append(network_path), self.status.set("Network path copied."))).pack(anchor="w")
        ttk.Label(main, text=f"Settings/log: {APP_DATA}", foreground="gray").pack(anchor="w", pady=(7, 0))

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
        }

    def _save_settings(self, show=True):
        new = self._collect()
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
        if self.busy or not self._save_settings(show=False):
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
        threading.Thread(target=self._backup_worker, args=(unique,), daemon=True).start()

    def _backup_worker(self, targets):
        results = []
        for target in targets:
            try:
                copied, skipped, errors = copy_sources_to_target(target)
                results.append(f"{target}: {copied} copied, {skipped} unchanged, {errors} errors")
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
        url = simpledialog.askstring("Check for updates", "HTTPS address of the JPOS update information:", initialvalue=self.config.get("update_url", ""), parent=self.root)
        if not url:
            return
        url = url.strip()
        if urllib.parse.urlsplit(url).scheme.lower() != "https":
            messagebox.showerror("Update address", "Enter an HTTPS address.", parent=self.root)
            return
        self.config["update_url"] = url
        save_config(self.config)
        self.update_btn.configure(state="disabled")
        self.status.set("Checking for updates...")
        threading.Thread(target=self._update_worker, args=(url,), daemon=True).start()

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
            messagebox.showerror("Update check failed", error, parent=self.root)
        elif result[2]:
            if messagebox.askyesno("Update available", f"Version {result[0]} is available (installed: {APP_VERSION}). Open the download page?", parent=self.root):
                webbrowser.open(result[1])
        else:
            messagebox.showinfo("No update available", f"You have version {APP_VERSION}. Latest version: {result[0]}.", parent=self.root)

    def _close(self):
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
