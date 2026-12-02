import tempfile
import os
from datetime import datetime
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
import tkinter as tk
import app


class BackupValidationTests(unittest.TestCase):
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
            self.assertIsNone(app.parse_filter(automatic))
            newest = source / 'after-scan.txt'
            newest.write_text('after scan')
            destination = root / 'destination'
            self.assertEqual(app.copy_sources_to_target(destination, app.parse_filter(automatic), [source]), (3, 0, 0, 0))
            manual = {'filter_enabled': True, 'filter_auto': False, 'filter_from': '2026-12-02 08:35 PM', 'filter_to': '2026-12-02 08:36 PM'}
            self.assertIsNotNone(app.parse_filter(manual))
            with self.assertRaises(ValueError):
                app.source_date_range([str(root / 'missing')])

    def test_network_share_discovery_and_manual_fallback(self):
        listing = SimpleNamespace(returncode=0, stdout="Server Name   Remark\n\\\\SHOP-PC   Store\n")
        share = SimpleNamespace(returncode=0, stdout="Share name  Type\nJPOS_Backup   Disk\n")
        with patch('app.subprocess.run', side_effect=[listing, share]), patch('app.socket.socket', side_effect=OSError):
            self.assertEqual(app.discover_network_backups(), [r'\\SHOP-PC\JPOS_Backup'])
        with patch('app.subprocess.run', return_value=SimpleNamespace(returncode=1, stdout='')), patch('app.socket.socket', side_effect=OSError):
            self.assertEqual(app.discover_network_backups(), [])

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
