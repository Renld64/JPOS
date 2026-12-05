import tempfile
import hashlib
import io
import os
from datetime import datetime
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
from types import SimpleNamespace
import tkinter as tk
import app


class BackupValidationTests(unittest.TestCase):
    def test_update_download_reports_progress_and_verifies_integrity(self):
        content = b"update payload" * 30000
        class Response(io.BytesIO):
            headers = {"Content-Length": str(len(content))}
            def geturl(self):
                return "https://example.com/update.exe"
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "update.exe"
            events = []
            with patch.object(app.urllib.request, "urlopen", return_value=Response(content)):
                app.download_update("https://example.com/update.exe", destination, hashlib.sha256(content).hexdigest(), lambda *args: events.append(args))
            self.assertEqual(destination.read_bytes(), content)
            self.assertEqual(events[0], (0, len(content), "downloading"))
            self.assertEqual(events[-1], (len(content), len(content), "verifying"))
            destination.write_bytes(b"original")
            with patch.object(app.urllib.request, "urlopen", return_value=Response(content)):
                with self.assertRaises(ValueError):
                    app.download_update("https://example.com/update.exe", destination, "0" * 64)
            self.assertEqual(destination.read_bytes(), b"original")

    def test_update_download_unknown_size(self):
        class Response(io.BytesIO):
            headers = {}
            def geturl(self):
                return "https://example.com/update.exe"
        with tempfile.TemporaryDirectory() as directory:
            events = []
            with patch.object(app.urllib.request, "urlopen", return_value=Response(b"abc")):
                app.download_update("https://example.com/update.exe", Path(directory) / "update.exe", hashlib.sha256(b"abc").hexdigest(), lambda *args: events.append(args))
            self.assertEqual(events[-1], (3, None, "verifying"))

    def test_times_convert_noon_midnight_and_legacy_settings(self):
        self.assertEqual(app.display_clock('00:05'), '12:05 AM')
        self.assertEqual(app.display_clock('12:05'), '12:05 PM')
        self.assertEqual(app.parse_clock('11:15 PM').hour, 23)
        self.assertEqual(app.display_datetime('2026-12-02 00:30'), '2026-12-02 12:30 AM')

    def test_file_and_folder_backup_and_preflight(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'source'
            source.mkdir()
            (source / 'nested.txt').write_text('folder data')
            single = root / 'single.txt'
            single.write_text('file data')
            destination = root / 'destination'
            destination.mkdir()
            sources = app.validate_backup_paths([str(source), str(single)], [str(destination)])
            self.assertEqual(app.copy_sources_to_target(destination, None, sources), (2, 0, 0, 0))
            self.assertEqual((destination / 'source' / 'nested.txt').read_text(), 'folder data')
            self.assertEqual((destination / 'single.txt').read_text(), 'file data')
            for sources, targets in (([], [str(destination)]), ([str(root / 'missing')], [str(destination)]), ([str(source)], [str(source / 'sub')]), ([str(source)], [str(root / 'missing-parent' / 'dest')])):
                with self.assertRaises(ValueError):
                    app.validate_backup_paths(sources, targets)

    def test_backup_log_distinguishes_new_and_updated_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source"
            source.mkdir()
            path = source / "new file.txt"
            path.write_text("initial")
            destination = root / "destination"
            with self.assertLogs(level="INFO") as log:
                self.assertEqual(app.copy_sources_to_target(destination, None, [source]), (1, 0, 0, 0))
            self.assertIn("NEW file:", log.output[0])
            self.assertIn(str(path), log.output[0])
            self.assertIn(str(destination / "source" / "new file.txt"), log.output[0])
            path.write_text("updated contents")
            with self.assertLogs(level="INFO") as log:
                self.assertEqual(app.copy_sources_to_target(destination, None, [source]), (1, 0, 0, 0))
            self.assertIn("UPDATED file:", log.output[0])
            with patch.object(app.logging, "info") as info:
                self.assertEqual(app.copy_sources_to_target(destination, None, [source]), (0, 1, 0, 0))
                info.assert_not_called()

    def test_automatic_date_range_includes_older_and_new_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'source'
            source.mkdir()
            older = source / 'old.txt'
            older.write_text('old')
            older_time = datetime(2026, 12, 1, 13, 58).timestamp()
            os.utime(older, (older_time, older_time))
            later = source / 'new.txt'
            later.write_text('new')
            later_time = datetime(2026, 12, 2, 20, 36).timestamp()
            os.utime(later, (later_time, later_time))
            start, end = app.source_date_range([str(source)])
            self.assertEqual(start, '2026-12-01 01:58 PM')
            self.assertEqual(end, '2026-12-02 08:36 PM')
            automatic = {'filter_enabled': True, 'filter_auto': True, 'filter_from': start, 'filter_to': end}
            self.assertIsNotNone(app.parse_filter(automatic))
            newest = source / 'after-scan.txt'
            newest.write_text('after scan')
            destination = root / 'destination'
            self.assertEqual(app.copy_sources_to_target(destination, app.parse_filter(automatic), [source]), (3, 0, 0, 0))
            manual = {'filter_enabled': True, 'filter_auto': False, 'filter_from': '2026-12-02 08:35 PM', 'filter_to': '2026-12-02 08:36 PM'}
            self.assertIsNotNone(app.parse_filter(manual))
            with self.assertRaises(ValueError):
                app.source_date_range([str(root / 'missing')])

    def test_hourly_schedule_runs_once_per_hour_even_if_delayed(self):
        config = {'schedule_enabled': True, 'schedule_frequency': 'Hourly', 'last_hourly_slot': ''}
        self.assertTrue(app.hourly_schedule_due(config, datetime(2026, 12, 2, 20, 0, 15)))
        self.assertTrue(app.hourly_schedule_due(config, datetime(2026, 12, 2, 20, 1)))
        config['last_hourly_slot'] = '2026-12-02 20'
        self.assertFalse(app.hourly_schedule_due(config, datetime(2026, 12, 2, 20, 0, 45)))
        self.assertTrue(app.hourly_schedule_due(config, datetime(2026, 12, 2, 21, 0)))
        config['schedule_enabled'] = False
        self.assertFalse(app.hourly_schedule_due(config, datetime(2026, 12, 2, 21, 0)))
        config.update(schedule_enabled=True, schedule_frequency='Daily')
        self.assertFalse(app.hourly_schedule_due(config, datetime(2026, 12, 2, 21, 0)))

    def test_one_time_destinations_wait_and_missed_time_is_not_replayed(self):
        ui = app.BackupApp.__new__(app.BackupApp)
        ui.config = {"destination_once": {
            "early": {"at": "2026-12-04 08:29 PM", "status": "waiting"},
            "current": {"at": "2026-12-04 08:30 PM", "status": "waiting"},
            "later": {"at": "2026-12-04 08:31 PM", "status": "waiting"},
        }}
        ui.root = Mock()
        ui.status = Mock()
        ui.busy = False
        ui.updating = False
        ui._show_destination_once = Mock()
        ui._start_destination_once = Mock()
        class FixedDateTime(datetime):
            @classmethod
            def now(cls):
                return cls(2026, 12, 4, 20, 30, 10)
        with patch.object(app, "datetime", FixedDateTime), patch.object(app, "save_config"):
            ui._destination_once_tick()
        self.assertEqual(ui.config["destination_once"]["early"]["status"], "missed")
        ui._start_destination_once.assert_called_once_with("current", ui.config["destination_once"]["current"])
        self.assertEqual(ui.config["destination_once"]["later"]["status"], "waiting")

    def test_one_time_backup_copies_only_the_due_destination(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.txt"
            source.write_text("new data", encoding="utf-8")
            first, second = Path(directory) / "first", Path(directory) / "second"
            first.mkdir()
            second.mkdir()
            ui = app.BackupApp.__new__(app.BackupApp)
            ui.config = {**app.DEFAULTS, "sources": [str(source)], "destinations": [str(first), str(second)], "filter_enabled": False,
                         "destination_once": {str(first): {"at": "2026-12-04 08:30 PM", "status": "waiting"}, str(second): {"at": "2026-12-04 08:31 PM", "status": "waiting"}}}
            ui.root = Mock()
            ui.root.after.side_effect = lambda delay, callback: callback() if delay == 0 else None
            ui.status = Mock()
            ui.busy = False
            ui.updating = False
            ui._set_backup_controls_locked = Mock()
            ui._refresh_schedule_status = Mock()
            ui._show_destination_once = Mock()
            ui._finish_backup = Mock()
            class FixedDateTime(datetime):
                current = datetime(2026, 12, 4, 20, 29, 59)
                @classmethod
                def now(cls):
                    return cls.current
            class ImmediateThread:
                def __init__(self, target, daemon):
                    self.target = target
                def start(self):
                    self.target()
            with patch.object(app, "datetime", FixedDateTime), patch.object(app, "save_config"), patch.object(app.threading, "Thread", ImmediateThread):
                ui._destination_once_tick()
                self.assertFalse((first / source.name).exists())
                FixedDateTime.current = datetime(2026, 12, 4, 20, 30, 0)
                ui._destination_once_tick()
            self.assertEqual((first / source.name).read_text(encoding="utf-8"), "new data")
            self.assertFalse((second / source.name).exists())
            self.assertEqual(ui.config["destination_once"][str(first)]["status"], "completed")

    def test_flash_destination_folder_created_without_copying(self):
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "backups"
            with patch.object(app, "get_removable_drives", return_value=[directory]):
                app.prepare_removable_destination(destination)
            self.assertTrue(destination.is_dir())
            self.assertEqual(list(destination.iterdir()), [])

    def test_apply_date_filter_preserves_schedule_and_filters_all_destinations(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            source = folder / "source"
            source.mkdir()
            inside, outside = source / "inside.txt", source / "outside.txt"
            inside.write_text("include")
            outside.write_text("exclude")
            inside_time = datetime(2026, 12, 4, 12, 30).timestamp()
            outside_time = datetime(2026, 12, 4, 14, 0).timestamp()
            os.utime(inside, (inside_time, inside_time))
            os.utime(outside, (outside_time, outside_time))
            ui = app.BackupApp.__new__(app.BackupApp)
            ui.config = {**app.DEFAULTS, "schedule_enabled": True, "schedule_time": "20:00"}
            ui.busy = ui.updating = False
            ui.date_window_mode = Mock(get=Mock(return_value=False))
            ui.filter_var = Mock(get=Mock(return_value=True))
            ui.auto_filter_var = Mock(get=Mock(return_value=False))
            ui.filter_from_var = Mock(get=Mock(return_value="2026-12-04 12:00 PM"))
            ui.filter_to_var = Mock(get=Mock(return_value="2026-12-04 01:00 PM"))
            ui.status = Mock()
            ui.root = Mock()
            with patch.object(app, "save_config"), patch.object(app.messagebox, "showinfo"):
                ui._apply_date_filter()
            self.assertEqual(ui.config["schedule_time"], "20:00")
            self.assertTrue(ui.config["schedule_enabled"])
            for name in ("first", "second"):
                target = folder / name
                app.copy_sources_to_target(target, app.parse_filter(ui.config), [source])
                self.assertTrue((target / "source" / "inside.txt").exists())
                self.assertFalse((target / "source" / "outside.txt").exists())

    def test_daily_time_ignores_manual_backup_and_runs_once(self):
        config = {"schedule_enabled": True, "schedule_frequency": "Daily", "schedule_time": "08:30 PM", "last_run_date": "2026-12-03", "last_daily_slot": ""}
        self.assertFalse(app.daily_schedule_due(config, datetime(2026, 12, 3, 20, 29)))
        self.assertTrue(app.daily_schedule_due(config, datetime(2026, 12, 3, 20, 30)))
        config["last_daily_slot"] = "2026-12-03"
        self.assertFalse(app.daily_schedule_due(config, datetime(2026, 12, 3, 20, 30, 30)))
        self.assertTrue(app.daily_schedule_due(config, datetime(2026, 12, 4, 20, 30)))

    def test_schedule_window_day_and_overnight(self):
        config = {"schedule_window_enabled": True, "schedule_window_from": "08:00 AM", "schedule_window_to": "05:00 PM"}
        self.assertTrue(app.within_schedule_window(config, datetime(2026, 12, 2, 8, 0)))
        self.assertFalse(app.within_schedule_window(config, datetime(2026, 12, 2, 17, 1)))
        config.update(schedule_window_from="10:00 PM", schedule_window_to="02:00 AM")
        self.assertTrue(app.within_schedule_window(config, datetime(2026, 12, 2, 23, 0)))
        self.assertTrue(app.within_schedule_window(config, datetime(2026, 12, 3, 1, 0)))
        self.assertFalse(app.within_schedule_window(config, datetime(2026, 12, 3, 12, 0)))
        config["schedule_window_from"] = "invalid"
        self.assertFalse(app.within_schedule_window(config, datetime(2026, 12, 3, 1, 0)))

    def test_scheduler_does_not_run_outside_allowed_hours(self):
        class FixedDateTime(datetime):
            @classmethod
            def now(cls):
                return cls(2026, 12, 2, 20, 0, 15)
        ui = app.BackupApp.__new__(app.BackupApp)
        ui.config = {"schedule_enabled": True, "schedule_frequency": "Hourly", "last_hourly_slot": "", "schedule_window_enabled": True, "schedule_window_from": "08:00 AM", "schedule_window_to": "05:00 PM"}
        ui.busy = ui.updating = False
        ui.root = Mock()
        ui._start_backup = Mock()
        with patch.object(app, "datetime", FixedDateTime):
            ui._scheduler_tick()
        ui._start_backup.assert_not_called()

    def test_scheduler_starts_only_one_hourly_attempt(self):
        class FixedDateTime(datetime):
            @classmethod
            def now(cls):
                return cls(2026, 12, 2, 20, 2, 15)
        ui = app.BackupApp.__new__(app.BackupApp)
        ui.config = {'schedule_enabled': True, 'schedule_frequency': 'Hourly', 'last_hourly_slot': ''}
        ui.busy = False
        ui.updating = False
        ui.root = Mock()
        ui._start_backup = Mock()
        ui._hourly_armed_slot = '2026-12-02 19'
        with patch.object(app, 'datetime', FixedDateTime):
            ui._scheduler_tick()
            ui._scheduler_tick()
        ui._start_backup.assert_called_once_with(hourly_slot='2026-12-02 20', scheduled=True)
        self.assertEqual(ui.root.after.call_count, 2)

    def test_hourly_status_distinguishes_unsaved_running_and_waiting(self):
        config = {"schedule_enabled": True, "schedule_frequency": "Hourly"}
        now = datetime(2026, 12, 2, 20, 15)
        self.assertIn("21:00", app.schedule_status(config, True, "Hourly", False, False, now))
        self.assertIn("running", app.schedule_status(config, True, "Hourly", True, False, now))
        self.assertIn("Save settings", app.schedule_status(config, False, "Hourly", False, False, now))
        self.assertIn("paused", app.schedule_status(config, True, "Hourly", False, True, now))

    def test_tutorial_shows_once_per_version(self):
        ui = app.BackupApp.__new__(app.BackupApp)
        ui.root = Mock()
        ui.root.state.return_value = "normal"
        ui.config = {"tutorial_seen_version": "1.11.1", "sources": ["kept"]}
        ui._show_whats_new = Mock()
        with patch.object(app, "save_config") as save:
            ui._show_version_tutorial()
            ui._show_version_tutorial()
        ui._show_whats_new.assert_called_once_with()
        save.assert_called_once_with(ui.config)
        self.assertEqual(ui.config["tutorial_seen_version"], app.APP_VERSION)
        self.assertEqual(ui.config["sources"], ["kept"])

    def test_news_opens_walkthrough_with_next_and_skip(self):
        with patch.object(app, "load_config", return_value=dict(app.DEFAULTS)), patch.object(app, "save_config"), patch.object(app.threading, "Thread"):
            root = tk.Tk()
            try:
                ui = app.BackupApp(root)
                root.geometry("880x760+80+60")
                root.update()
                ui._show_version_tutorial()
                root.update()
                news = ui.news_window
                dx = abs((news.winfo_rootx() + news.winfo_width() / 2) - (root.winfo_rootx() + root.winfo_width() / 2))
                dy = abs((news.winfo_rooty() + news.winfo_height() / 2) - (root.winfo_rooty() + root.winfo_height() / 2))
                self.assertLessEqual(dx, 2)
                self.assertLessEqual(dy, 2)
                def descendants(widget):
                    for child in widget.winfo_children():
                        yield child
                        yield from descendants(child)
                buttons = [w for w in descendants(news) if isinstance(w, app.ttk.Button)]
                next(w for w in buttons if w.cget("text") == "View tutorial").invoke()
                guide = ui.tutorial_window
                buttons = [w for w in descendants(guide) if isinstance(w, app.ttk.Button)]
                next(w for w in buttons if w.cget("text") == "Next").invoke()
                self.assertEqual(ui.tutorial_step, 1)
                next(w for w in buttons if w.cget("text") == "Skip").invoke()
                self.assertFalse(guide.winfo_exists())
            finally:
                root.destroy()

    def test_themed_confirmation_is_centered_and_restores_owner_grab(self):
        root = tk.Tk()
        try:
            root.geometry("700x500+150+100")
            owner = tk.Toplevel(root)
            owner.geometry("400x300+200+150")
            root.update()
            owner.grab_set()
            def inspect_and_accept():
                popup = next(w for w in owner.winfo_children() if isinstance(w, tk.Toplevel))
                popup.update_idletasks()
                self.assertEqual(popup.cget("bg"), "#f3fbf5")
                self.assertLessEqual(abs((popup.winfo_x() + popup.winfo_width()/2) - (owner.winfo_x() + owner.winfo_width()/2)), 2)
                self.assertLessEqual(abs((popup.winfo_y() + popup.winfo_height()/2) - (owner.winfo_y() + owner.winfo_height()/2)), 2)
                def buttons(widget):
                    for child in widget.winfo_children():
                        if isinstance(child, app.ttk.Button):
                            yield child
                        yield from buttons(child)
                next(button for button in buttons(popup) if button.cget("text") == "Yes").invoke()
            root.after(50, inspect_and_accept)
            self.assertTrue(app.messagebox.askyesno("Confirm", "Continue?", parent=owner))
            self.assertEqual(root.grab_current(), owner)
        finally:
            root.destroy()

    def test_close_hides_window_and_exit_stops_tray(self):
        ui = app.BackupApp.__new__(app.BackupApp)
        ui.root = Mock()
        ui.tray = Mock()
        ui.busy = False
        ui.updating = False
        ui._restore_window = Mock()
        ui._close()
        ui.root.withdraw.assert_called_once()
        ui.root.destroy.assert_not_called()
        ui._exit_application()
        ui.tray.stop.assert_called_once()
        ui.root.destroy.assert_called_once()

    def test_uninstall_closes_idle_app_but_waits_for_backup(self):
        ui = app.BackupApp.__new__(app.BackupApp)
        ui._shutdown = Mock()
        ui._restore_window = Mock()
        ui.status = Mock()
        ui.updating = False
        ui.busy = False
        ui._close_for_uninstall()
        ui._shutdown.assert_called_once_with()
        ui._shutdown.reset_mock()
        ui.busy = True
        ui._close_for_uninstall()
        ui._shutdown.assert_not_called()
        ui._restore_window.assert_called_once_with()
        ui.status.set.assert_called_once()

    def test_uninstall_repeated_requests_close_tray_after_backup_finishes(self):
        ui = app.BackupApp.__new__(app.BackupApp)
        ui._shutdown = Mock()
        ui._restore_window = Mock()
        ui.status = Mock()
        ui.busy = True
        ui.updating = False
        ui._close_for_uninstall()
        ui._close_for_uninstall()
        ui._restore_window.assert_called_once()
        ui._shutdown.assert_not_called()
        ui.busy = False
        ui._close_for_uninstall()
        ui._shutdown.assert_called_once()

    def test_existing_enabled_schedule_stays_daily(self):
        with tempfile.TemporaryDirectory() as directory:
            config_file = Path(directory) / 'config.json'
            config_file.write_text('{"schedule_enabled": true, "schedule_time": "08:00 PM"}')
            with patch.object(app, 'CONFIG_PATH', config_file):
                config = app.load_config()
            self.assertEqual(config['schedule_frequency'], 'Daily')
            self.assertEqual(config['schedule_time'], '08:00 PM')

    def test_network_share_discovery_and_manual_fallback(self):
        listing = SimpleNamespace(returncode=0, stdout="Server Name   Remark\n\\\\SHOP-PC   Store\n")
        share = SimpleNamespace(returncode=0, stdout="Share name  Type\nJPOS_Backup   Disk\n")
        with patch('app.subprocess.run', side_effect=[listing, share]), patch('app.socket.socket', side_effect=OSError):
            self.assertEqual(app.discover_network_backups(), [r'\\SHOP-PC\JPOS_Backup'])
        with patch('app.subprocess.run', return_value=SimpleNamespace(returncode=1, stdout='')), patch('app.socket.socket', side_effect=OSError):
            self.assertEqual(app.discover_network_backups(), [])

    def test_date_window_waits_until_from_then_starts_once(self):
        ui = app.BackupApp.__new__(app.BackupApp)
        ui.config = {"date_window_job": {"from": "2026-12-04 08:00 AM", "to": "2026-12-04 05:00 PM", "status": "waiting"}}
        ui.busy = ui.updating = False
        ui.root = Mock()
        ui.status = Mock()
        ui._start_backup = Mock()
        class FixedDateTime(datetime):
            current = datetime(2026, 12, 4, 7, 59, 59)
            @classmethod
            def now(cls): return cls.current
        with patch.object(app, "datetime", FixedDateTime), patch.object(app, "save_config"):
            ui._date_window_tick()
            ui._start_backup.assert_not_called()
            FixedDateTime.current = datetime(2026, 12, 4, 8, 0)
            ui._date_window_tick()
            ui._start_backup.assert_called_once_with(window_job=True)
            ui.config["date_window_job"].update(status="monitoring", next_check="2026-12-04T08:01:00")
            ui._date_window_tick()
            ui._start_backup.assert_called_once()

    def test_hourly_window_copies_new_files_on_next_run(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            source, target = folder / "source", folder / "backup"
            source.mkdir()
            target.mkdir()
            (source / "first.txt").write_text("first")
            ui = app.BackupApp.__new__(app.BackupApp)
            ui.config = {**app.DEFAULTS, "sources": [str(source)], "destinations": [str(target)], "auto_usb": False,
                         "date_window_job": {"from": "2026-12-04 08:00 AM", "to": "2026-12-04 05:00 PM", "status": "waiting", "frequency": "Hourly"}}
            ui.busy = ui.updating = False
            ui.root = Mock()
            ui.root.after.side_effect = lambda delay, callback: callback() if delay == 0 else None
            ui.status = Mock()
            ui._set_backup_controls_locked = Mock()
            ui._refresh_schedule_status = Mock()
            ui._finish_backup = Mock(side_effect=lambda *args, **kwargs: setattr(ui, "busy", False))
            class FixedDateTime(datetime):
                current = datetime(2026, 12, 4, 7, 59)
                @classmethod
                def now(cls): return cls.current
            class ImmediateThread:
                def __init__(self, target, args=(), daemon=None): self.target, self.args = target, args
                def start(self): self.target(*self.args)
            with patch.object(app, "datetime", FixedDateTime), patch.object(app, "save_config"), patch.object(app.threading, "Thread", ImmediateThread):
                ui._date_window_tick()
                self.assertFalse((target / "source" / "first.txt").exists())
                FixedDateTime.current = datetime(2026, 12, 4, 8, 0)
                ui._date_window_tick()
                self.assertTrue((target / "source" / "first.txt").exists())
                (source / "new.txt").write_text("new")
                FixedDateTime.current = datetime(2026, 12, 4, 8, 30)
                ui._date_window_tick()
                self.assertFalse((target / "source" / "new.txt").exists())
                FixedDateTime.current = datetime(2026, 12, 4, 9, 0)
                ui._date_window_tick()
                self.assertTrue((target / "source" / "new.txt").exists())

    def test_date_window_expires_after_to(self):
        ui = app.BackupApp.__new__(app.BackupApp)
        ui.config = {"date_window_job": {"from": "2026-12-04 08:00 AM", "to": "2026-12-04 05:00 PM", "status": "waiting"}}
        ui.busy = ui.updating = False
        ui.root = Mock()
        ui.status = Mock()
        ui._start_backup = Mock()
        class FixedDateTime(datetime):
            @classmethod
            def now(cls): return cls(2026, 12, 4, 17, 1)
        with patch.object(app, "datetime", FixedDateTime), patch.object(app, "save_config"):
            ui._date_window_tick()
        self.assertEqual(ui.config["date_window_job"]["status"], "missed")
        ui._start_backup.assert_not_called()

    def test_supporting_settings_autosave_without_starting_schedule(self):
        config = dict(app.DEFAULTS, schedule_enabled=False, schedule_frequency="Daily", schedule_time="20:00")
        with patch.object(app, "load_config", return_value=config), patch.object(app, "save_config") as save, patch.object(app.threading, "Thread"):
            root = tk.Tk()
            try:
                ui = app.BackupApp(root)
                ui.auto_usb_var.set(False)
                ui.usb_folder_var.set("MyBackups")
                ui.network_var.set(r"\\server\share")
                ui.config["sources"] = ["example"]
                ui._refresh_sources()
                ui._flush_auto_save()
                saved = save.call_args.args[0]
                self.assertFalse(saved["schedule_enabled"])
                self.assertEqual(saved["schedule_time"], "20:00")
                self.assertEqual(saved["sources"], ["example"])
                self.assertFalse(saved["auto_usb"])
                self.assertEqual(saved["usb_folder_name"], "MyBackups")
                self.assertEqual(saved["network_access_path"], r"\\server\share")
            finally:
                root.destroy()

    def test_removed_date_controls_cancel_hidden_jobs_and_keep_schedule(self):
        config = dict(app.DEFAULTS, filter_enabled=True, schedule_enabled=True, date_window_job={"status": "waiting", "from": "2026-12-04 08:00 AM", "to": "2026-12-04 05:00 PM"})
        with patch.object(app, "load_config", return_value=config), patch.object(app, "save_config") as save, patch.object(app.threading, "Thread"):
            root = tk.Tk()
            try:
                ui = app.BackupApp(root)
                self.assertFalse(ui.config["filter_enabled"])
                self.assertEqual(ui.config["date_window_job"]["status"], "cancelled")
                self.assertTrue(ui.config["schedule_enabled"])
                self.assertEqual(ui.start_schedule_btn.cget("text"), "Back up now")
                self.assertEqual(ui.stop_schedule_btn.cget("text"), "Stop backup")
                save.assert_called()
            finally:
                root.destroy()

    def test_save_schedule_stays_off_until_start_clicked(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "file.txt"
            source.write_text("test")
            destination = Path(directory) / "destination"
            destination.mkdir()
            config = dict(app.DEFAULTS, sources=[str(source)], destinations=[str(destination)], auto_usb=False, schedule_enabled=False, schedule_frequency="Hourly")
            with patch.object(app, "load_config", return_value=config), patch.object(app, "save_config"), patch.object(app.threading, "Thread"), patch.object(app.messagebox, "showinfo"):
                root = tk.Tk()
                try:
                    ui = app.BackupApp(root)
                    ui.schedule_var.set(True)
                    ui._save_schedule()
                    self.assertFalse(ui.config["schedule_enabled"])
                    self.assertFalse(ui.schedule_var.get())
                    with patch.object(ui, "_start_backup") as run:
                        ui._scheduler_tick()
                        run.assert_not_called()
                    ui._start_schedule()
                    self.assertTrue(ui.config["schedule_enabled"])
                    self.assertFalse((destination / source.name).exists())
                finally:
                    root.destroy()

    def test_download_popup_centered_over_app(self):
        with patch.object(app, "load_config", return_value=dict(app.DEFAULTS)), patch.object(app, "save_config"), patch.object(app.threading, "Thread"):
            root = tk.Tk()
            try:
                ui = app.BackupApp(root)
                root.geometry("880x760+100+50")
                root.update()
                ui._show_download_popup("9.0.0")
                popup = ui.download_popup
                root.update()
                self.assertLessEqual(abs((popup.winfo_rootx() + popup.winfo_width()/2) - (root.winfo_rootx() + root.winfo_width()/2)), 2)
                self.assertLessEqual(abs((popup.winfo_rooty() + popup.winfo_height()/2) - (root.winfo_rooty() + root.winfo_height()/2)), 2)
                ui._close_download_popup()
            finally:
                root.destroy()

    def test_automatic_update_check_silently_handles_no_update(self):
        ui = app.BackupApp.__new__(app.BackupApp)
        ui.update_btn = Mock()
        ui.backup_btn = Mock()
        ui.status = Mock()
        ui.root = Mock()
        ui.updating = True
        with patch.object(app.messagebox, "showinfo") as info:
            ui._finish_update(("1.36.0", "", False, ""), None, automatic=True)
        info.assert_not_called()
        self.assertFalse(ui.updating)

    def test_start_schedule_waits_and_validates_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "file.txt"
            source.write_text("test")
            destination = Path(directory) / "destination"
            destination.mkdir()
            config = dict(app.DEFAULTS, sources=[str(source)], destinations=[str(destination)], auto_usb=False, schedule_enabled=False, schedule_frequency="Hourly")
            with patch.object(app, "load_config", return_value=config), patch.object(app, "save_config"), patch.object(app.threading, "Thread") as thread, patch.object(app.messagebox, "showinfo"), patch.object(app.messagebox, "showerror") as error:
                root = tk.Tk()
                try:
                    ui = app.BackupApp(root)
                    ui.start_schedule_btn.invoke()
                    self.assertTrue(ui.config["schedule_enabled"])
                    self.assertTrue(ui.backup_progress.running)
                    self.assertFalse(ui.busy)
                    thread.assert_not_called()
                    self.assertFalse((destination / "file.txt").exists())
                    ui.config["sources"] = []
                    ui.config["schedule_enabled"] = False
                    ui.schedule_var.set(False)
                    ui._refresh_schedule_status()
                    ui.start_schedule_btn.invoke()
                    self.assertFalse(ui.config["schedule_enabled"])
                    self.assertFalse(ui.backup_progress.running)
                    error.assert_called_once()
                finally:
                    root.destroy()

    def test_stop_schedule_preserves_running_backup_and_prevents_future_runs(self):
        config = dict(app.DEFAULTS, schedule_enabled=True, schedule_frequency="Hourly")
        with patch.object(app, "load_config", return_value=config), patch.object(app, "save_config") as save, patch.object(app.threading, "Thread"):
            root = tk.Tk()
            try:
                ui = app.BackupApp(root)
                ui.busy = True
                ui.stop_schedule_btn.invoke()
                self.assertFalse(ui.config["schedule_enabled"])
                self.assertFalse(ui.schedule_var.get())
                self.assertTrue(ui.busy)
                self.assertTrue(ui.backup_progress.running)
                self.assertIn("current backup will finish", ui.status.get())
                self.assertFalse(save.call_args.args[0]["schedule_enabled"])
                ui.busy = False
                ui._refresh_schedule_status()
                self.assertFalse(ui.backup_progress.running)
                with patch.object(ui, "_start_backup") as run:
                    ui._scheduler_tick()
                    run.assert_not_called()
            finally:
                root.destroy()

    def test_stop_schedule_preserves_state_if_save_fails(self):
        config = dict(app.DEFAULTS, schedule_enabled=True)
        with patch.object(app, "load_config", return_value=config), patch.object(app, "save_config", side_effect=OSError("disk error")), patch.object(app.messagebox, "showerror") as error, patch.object(app.threading, "Thread"):
            root = tk.Tk()
            try:
                ui = app.BackupApp(root)
                ui.stop_schedule_btn.invoke()
                self.assertTrue(ui.config["schedule_enabled"])
                self.assertTrue(ui.schedule_var.get())
                error.assert_called_once()
            finally:
                root.destroy()

    def test_schedule_button_and_animation_follow_backup(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "file.txt"
            source.write_text("test")
            destination = Path(directory) / "destination"
            destination.mkdir()
            config = dict(app.DEFAULTS, sources=[str(source)], destinations=[str(destination)], auto_usb=False)
            with patch.object(app, "load_config", return_value=config), patch.object(app, "save_config"), patch.object(app.threading, "Thread"), patch.object(app.messagebox, "showinfo"):
                root = tk.Tk()
                try:
                    ui = app.BackupApp(root)
                    ui.schedule_backup_btn.invoke()
                    thread_before = ui.busy
                    self.assertFalse(thread_before)
                    ui._start_backup()
                    self.assertTrue(ui.busy)
                    self.assertEqual(str(ui.schedule_backup_btn["state"]), "disabled")
                    root.after(200, root.quit)
                    root.mainloop()
                    self.assertTrue(ui.backup_progress.running)
                    self.assertNotEqual(ui.backup_progress.phase, 0)
                    ui._finish_backup(["test result"], scheduled=True)
                    self.assertFalse(ui.busy)
                    self.assertEqual(str(ui.schedule_backup_btn["state"]), "normal")
                    self.assertFalse(ui.backup_progress.running)
                finally:
                    root.destroy()

    def test_controls_lock_during_backup_and_restore_exact_states(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.txt"
            source.write_text("content")
            destination = Path(directory) / "destination"
            destination.mkdir()
            config = dict(app.DEFAULTS, sources=[str(source)], destinations=[str(destination)], auto_usb=False, schedule_enabled=True, schedule_frequency="Hourly")
            with patch.object(app, "load_config", return_value=config), patch.object(app, "save_config"), patch.object(app.threading, "Thread"), patch.object(app.messagebox, "showinfo"):
                root = tk.Tk()
                try:
                    ui = app.BackupApp(root)
                    ui.find_network_btn.configure(state="disabled")
                    ui._start_backup()
                    self.assertTrue(ui.busy)
                    states = dict(ui._busy_control_states)
                    self.assertGreater(len(states), 10)
                    for widget in states:
                        self.assertEqual(str(widget.cget("state")), "disabled")
                    self.assertEqual(str(ui.stop_schedule_btn.cget("state")), "normal")
                    ui._finish_network_search([])
                    self.assertEqual(str(ui.find_network_btn.cget("state")), "disabled")
                    states[ui.find_network_btn] = "normal"
                    ui.stop_schedule_btn.invoke()
                    self.assertFalse(ui.config["schedule_enabled"])
                    self.assertTrue(ui.busy)
                    ui._finish_backup(["test"], scheduled=True)
                    for widget, state in states.items():
                        self.assertEqual(str(widget.cget("state")), state)
                    self.assertFalse(ui._busy_control_states)
                    self.assertFalse(ui.backup_progress.running)
                finally:
                    root.destroy()

    def test_invalid_inputs_do_not_start_copy(self):
        root = tk.Tk()
        try:
            ui = app.BackupApp(root)
            ui.config['sources'] = []
            ui.config['destinations'] = []
            ui.auto_usb_var.set(False)
            ui.filter_var.set(False)
            ui.schedule_var.set(False)
            with patch('app.messagebox.showerror'), patch('app.save_config'), patch('app.threading.Thread') as thread:
                ui._start_backup()
                thread.assert_not_called()
        finally:
            root.destroy()


if __name__ == '__main__':
    unittest.main()
