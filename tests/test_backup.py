import tempfile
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
