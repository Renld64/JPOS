# DATA BACKUPS

A Windows backup app for selected files and folders. Existing users keep their settings; the initial sources are `D:\data` and `D:\data.bak`, and the initial destination is `E:\JPOS_Backup`. These can be changed.

## Getting started

1. Install `JPOS_Data_Backup_Setup_1.37.0.exe` and open DATA BACKUPS. An animated startup screen appears when you open the app. After installation or an update, a What's new card appears with an option to open the walkthrough; use **Tutorial** to reopen it and **Next** or **Skip** to navigate.
2. Add source files or folders with **+ File**, **+ Folder**, or **Enter path**. Remove sources you do not need.
3. Add a destination folder with **Add destination** or **Enter path**. The parent folder must exist. Optional USB backup uses a folder on detected removable drives.
4. Optionally enable the modification date filter. Automatic mode displays the earliest source modification time and the current local time; it includes files modified up to the current minute, including files changed after the scan. Turn automatic mode off to enter a narrower From and To range. Use local 12-hour times with AM or PM; the entire To minute is included. A manual range applies to manual and scheduled backups and creates a partial backup.
5. Click **Save settings**, then **Back up now**. The app validates all paths and settings before it starts copying. A destination cannot overlap a source; source names must be distinct. Existing backups are never deleted by the app.

Enable automatic backup and choose **Hourly** to run once in each new hour, or **Daily** and enter a 24-hour time such as `21:30`. Click **Save schedule** to save and stop the schedule, then click **Start schedule** to validate paths and enable automatic backups; it waits for the scheduled time instead of starting a backup immediately. Use **Set hours** to optionally limit automatic runs to a local-time window; overnight windows are supported. Use **Stop schedule** to stop future automatic backups; any copy already running will finish. Manual backups run immediately regardless of the window. Keep the app open and Windows awake: nothing runs while the PC is off, asleep, or the app is closed. Missed hours are not replayed; hourly backups resume at the next hour while the app is open. Schedule and allowed-hours fields use 24-hour time; file-date fields still use AM/PM. Existing enabled daily schedules remain daily after updating. Copying an actively written database may be inconsistent; use the JPOS application's built-in export where available.

Settings and logs are stored in `%APPDATA%\JPOSDataBackup`. Uninstall closes the background app and removes its startup entry while keeping backups, settings, and logs. Wait for an active backup or update to finish before uninstalling. For network access, `setup_network_share.bat` shares `E:\JPOS_Backup` read-only with Everyone; use only on a trusted private network. The share script does not automatically follow a changed destination. On another PC, Network access looks for advertised `JPOS_Backup` shares automatically; select a detected path and click Open. If detection is unavailable or finds nothing, enter a UNC path such as `\\JPOS-PC\JPOS_Backup` manually and save settings. The share must already be configured on the source PC; discovery and opening depend on network settings and permissions. The supplied share is read-only and is intended for opening or copying backups, not receiving new backups.

## Updates

Use **Check for updates** to download and install verified releases from `Renld64/JPOS-Updates` inside the app. A popup shows download progress and verification before the app restarts. Keep backups idle while updating. The source is maintained in `Renld64/JPOS`.

## Build on Windows

```powershell
py -m pip install pyinstaller pystray pillow
py -m PyInstaller --noconfirm --clean JPOS_Data_Backup.spec
py -m PyInstaller --noconfirm --clean --distpath dist/installed JPOS_Data_Backup_Installed.spec
```

Install Inno Setup 6 and run `ISCC.exe installer.iss`. The installed build stores its runtime alongside the application rather than extracting it to a temporary folder at startup. Keep `APP_VERSION` and the installer version aligned. Release the versioned installer to the JPOS-Updates repository and the installer and standalone executable to the JPOS repository.

The Windows application icon uses the transparent reconstruction in `assets/windows_app_logo.png`. The image inside the app is unchanged.

The schedule indicator shows whether automatic backups are active, when the next hourly check is due, and when a backup is running. Save schedule changes to activate them; keep the app open and Windows awake. The result appears in the status and log.

Use **Back up now** at the bottom of the window to start a manual backup immediately. The green spiral animates while monitoring or copying; the result appears in the status and log.

The green spiral animates while an enabled schedule is being monitored and during an actual backup. The status says Copying files during a backup; check the result or log for success.

The installer starts DATA BACKUPS in the Windows notification area when the current user signs in. Closing the window keeps DATA BACKUPS running; use the tray icon to open it or choose Exit DATA BACKUPS to stop it until the next sign-in. The PC must be awake for backups. Uninstall removes the startup entry and keeps settings and backup files.

**Open log** lists successfully copied files as `NEW` or `UPDATED` with their source and destination paths. Unchanged files are counted in the summary, and failed copies are logged as errors.

While a backup is copying, editing and action controls are disabled and restored when the copy finishes. Stop schedule remains available. The window may be hidden to the notification area while the backup continues.

To schedule a **one-time backup for a destination**, select it under Backup destinations, click **Set one-time backup**, and choose a future local date and time. Each destination can have its own time; select it to see its status, or click **Cancel one-time backup**. A selected flash-drive destination folder is created when scheduled, but files are copied only when its time arrives. Keep the app running and Windows awake; missed times are marked missed and must be scheduled again. The normal hourly and daily schedule remains independent.

Under **File modification date**, enable the range, turn off automatic dates to choose From and To, then click **Apply date filter**. It applies to every destination and filters file modification dates; it does not set the time backups run. Turn the filter off and apply it to include all file dates.

For a separate date window, select **Back up new or changed files between From and To**, enter future dates and local times, choose Every minute, Hourly or Daily, and click **Set backup window**. The first backup waits for From, then repeats at the selected frequency through the end of To. Newly arrived files are copied at the next run. Use **Cancel window** to stop it. This window is independent of the normal schedule; keep DATA BACKUPS running and Windows awake. Selecting this mode turns off the file modification filter when the window is set.

DATA BACKUPS checks for updates after its window opens; when a newer version is found, a centered prompt offers to download it.
