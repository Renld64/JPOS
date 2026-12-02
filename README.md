# JPOS Data Backup — VS Code Project

## Windows executable

For an installed copy, run `JPOS_Data_Backup_Setup_1.7.1.exe` from the GitHub release. Setup installs for the current Windows user, adds a Start menu shortcut and an uninstall entry, and can optionally create a desktop shortcut. Uninstall removes the app and its shortcuts while keeping backup files, settings, and logs. Settings and logs remain in `%APPDATA%\JPOSDataBackup`.

Double-click `dist\JPOS_Data_Backup.exe` to run the app. Python is not required on the target Windows PC. Copy `setup_network_share.bat` separately if you want to set up network sharing; it still needs administrator rights.

### Manual update checks

Click **Check for updates** and approve the update. The app downloads and verifies the setup installer, closes, installs the update, and reopens. Backup settings and files are retained. Updating is disabled while a backup runs.

Releases for in-app updates are published at `Renld64/JPOS-Updates`. Increase `APP_VERSION` in `app.py` and `AppVersion` in `installer.iss`, rebuild both files, and attach `JPOS_Data_Backup_Setup_<version>.exe` to a GitHub release with a matching numeric tag. Publish the standalone executable as `JPOS_Data_Backup.exe` on the source repository as well so older versions can find the transition release.

To rebuild the executable on Windows with Python installed, run:

```powershell
py -m pip install pyinstaller
py -m PyInstaller --noconfirm --clean JPOS_Data_Backup.spec
py -m PyInstaller --noconfirm --clean --distpath dist/installed JPOS_Data_Backup_Installed.spec
```

The installer uses the second, folder-based build so its runtime stays with the app instead of extracting to a temporary folder at startup. To build the installer afterwards, install Inno Setup 6 and run `ISCC.exe installer.iss`. Keep the version in `installer.iss` aligned with `APP_VERSION` in `app.py`.

## Exact backup scope

This app backs up **only** these two folders:

- `D:\data`
- `D:\data.bak`

It does not back up Local Disk C: or any other folder on D:.

## Destinations

- Local backup: `E:\JPOS_Backup` (pre-filled by default)
- USB: automatically detects most USB flash drives and creates `JPOS_Backup` on them
- You can add another destination manually in the app.

Each destination will contain:
- `data`
- `data.bak`

The app copies new and changed files, skips unchanged files, and does not delete files from the backup destination.

## Run in VS Code (Windows)

1. Extract the ZIP.
2. Open VS Code → **File → Open Folder...** → choose `JPOS_Data_Backup_VSCode`.
3. Open **Terminal → New Terminal**.
4. Run `py --version` to check Python.
5. Run `py app.py` to start the app.

No third-party Python packages are required.

## First-time setup

1. Confirm the source folders exist: `D:\data` and `D:\data.bak`.
2. Confirm Local Disk E: is available. The app is preconfigured to save to `E:\JPOS_Backup`.
3. Leave USB auto-detection enabled if you want an additional copy when a USB flash drive is connected.
4. Click **Save Settings**.
5. Click **BACK UP NOW** and check the result.

## Filter files by modification date

Optionally enable **Only back up files modified within this range** and use **Choose date & time** for From and To, or type `YYYY-MM-DD HH:MM` in the computer's local time. The full To minute is included. The filter applies to both manual and scheduled backups, and does not delete files already in a destination. Turn it off to back up all eligible files again. A filtered backup is not a complete copy of the source folders.

## Daily schedule

Tick **Enable daily automatic backup**, enter a time in 24-hour format (for example `21:30`), then save. The app must remain open and Windows must be awake at that time. For reliable unattended operation, configure Windows Task Scheduler to launch the app at sign-in.

## Important JPOS database note

If JPOS is actively writing to files in these folders, copying live database files may create an inconsistent backup. Use the JPOS application's built-in database backup/export function first if available, then ensure the exported backup is included in one of these two source folders.

Some USB hard drives are detected by Windows as fixed disks rather than removable drives. If automatic detection does not find one, add its backup folder manually under destinations.

Settings and logs are stored in `%APPDATA%\JPOSDataBackup\`.


## Access the E: backup from another Windows PC (same network)

The JPOS computer keeps writing backups to `E:\JPOS_Backup`. To make that folder visible to another PC on the same trusted home/office network:

1. On the JPOS computer, make sure the first backup has created `E:\JPOS_Backup`.
2. Set the Windows network profile to **Private** (Settings → Network & internet → Wi-Fi/Ethernet → your connected network → Network profile type → Private).
3. In Windows, turn on **Network discovery** and **File and printer sharing** (Settings → Network & internet → Advanced network settings → Advanced sharing settings).
4. Right-click `setup_network_share.bat` and choose **Run as administrator**. This creates the Windows share `JPOS_Backup` and grants other network users **read-only** access to this backup folder.
5. On the other Windows PC, press `Win + R` and enter:

   `\\YOUR-JPOS-PC-NAME\JPOS_Backup`

   Replace `YOUR-JPOS-PC-NAME` with the computer name shown on the JPOS PC by running `hostname` in Command Prompt. The app also displays the exact network path and has a **Copy network path** button.

The other PC can open/copy the `data` and `data.bak` backup folders. The share is read-only from other PCs to protect the backup from accidental changes.

**Security:** This setup grants read-only access to Everyone on the local network. Use it only on a trusted Private network, never on public Wi-Fi. For a business network with multiple users, use named Windows accounts and restrict share/NTFS permissions instead.
