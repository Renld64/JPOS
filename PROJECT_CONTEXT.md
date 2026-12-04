# JPOS project context

- Windows Tkinter app backs up user-selected files and folders to configured destinations, optionally including removable drives. `D:\data` and `D:\data.bak` are defaults, not a restriction. Daily scheduling requires the app to remain open.
- Network sharing is configured separately with `setup_network_share.bat`; review its Everyone read access before use.
- Version 1.3.1 checks the latest public `Renld64/JPOS` GitHub release manually and downloads the executable inside the app with SHA-256 verification. The user runs it or replaces the old executable manually after closing the app. The update check uses the configured GitHub repository without prompting for an address or opening a browser.
- Build on Windows using `py -m PyInstaller --noconfirm --clean JPOS_Data_Backup.spec`. The executable is in `dist`; build output is generated and the released executable is attached to GitHub release `v1.1.0`.
- The 1.2.0 build and Tkinter startup checks succeeded; the 1.1.0 live update check succeeded. The 1.1.0 build succeeded and the live GitHub update check returned version 1.1.0. A real backup and an end-to-end update installation were not verified in this session.
- Source was published on `main` in commit `2d0c160`; release: https://github.com/Renld64/JPOS/releases/tag/v1.1.0.

- Version 1.3.0 download and digest verification were tested with simulated content; live release metadata was checked.

- Version 1.3.1 removes the update address prompt; downloading and manual replacement remain unchanged.

- Inno Setup script `installer.iss` builds a per-user installer with Start menu and optional desktop shortcuts. Installer and uninstaller were tested in a temporary directory; settings remain in APPDATA. Release v1.3.1 includes both installer and standalone executable. In-app updates currently download the standalone executable and do not run the installer.

- Version 1.4.0 adds an optional file modification time filter for manual and scheduled backups. From and To use local YYYY-MM-DD HH:MM; the To minute is inclusive. Test files verified range boundaries, unchanged files, and disabled filtering.

- Version 1.4.1 displays an uninstall notice that backups, settings, and logs are kept. A temporary install/uninstall test verified backup and settings markers and a non-installed user file survived.

- Version 1.5.0 uses the public Renld64/JPOS-Updates releases for verified installer downloads and an automatic close, install, and reopen flow. The JPOS repository continues to hold source code; existing pre-1.5 versions require the transition release from their original update feed.

- Version 1.6.0 adds calendar and 24-hour time controls for both modification-range endpoints while retaining typed input and the existing settings format. Widget selection and leap-day handling were tested.

- Version 1.7.0 adds a backup-folder icon for the app and setup and a developer credit for renalddevs/arnorld. The icon is bundled from assets; the footer and date controls were checked for visibility.

- Version 1.7.1 packages the installed app as a folder with its Python runtime, avoiding PyInstaller one-file temporary extraction on startup. The standalone executable remains one-file. A folder-build startup test opened the app with an empty temp directory and created no _MEI folder. An initial reported Python DLL startup error was not independently reproduced.

- Version 1.8.0 adds configurable source files and folders and manually entered destinations, preflight validation, a tutorial, 12-hour date/time entry, a mint theme, and a transparent logo reconstructed from the provided low-resolution reference. Existing configurations keep the previous D: defaults unless changed.

- Version 1.8.1 assigns the enhanced transparent `assets/windows_app_logo.png` as the Windows application icon; the in-app header image and installer icon remain unchanged. The packaged app opened and the header asset matched the previous release.

- Version 1.9.0 searches for advertised JPOS_Backup shares on the local network using Windows browsing and WS-Discovery, and provides an editable UNC path when discovery fails. It opens the existing share; it does not configure sharing or grant write access. Discovery was simulated, not verified across two PCs.

- Version 1.10.0 defaults the optional date filter to automatic source date range: the UI calculates earliest/latest source file timestamps asynchronously, and automatic mode copies all dates including new files after the scan. Disable automatic mode for the previous manual date filter. The reported test source has modification time 2026-12-01 01:58 PM; no real backup was run.

- Version 1.11.0 adds Hourly or Daily schedule selection. Hourly runs at minute zero once per local clock hour while the app is open and Windows is awake; it does not replay missed hours. Existing enabled daily schedules migrate to Daily. Scheduled results go to status/log rather than creating hourly modal dialogs. Actual PC shutdown/resume behavior was not tested.

- Version 1.11.1 fixes clipped date help and network controls at default/minimum window size by reducing layout padding. UI geometry and screenshots were checked at 980x760 and 880x760 on the current display; elevated display scaling was not verified. It also includes the 1.11.0 hourly schedule.

- Version 1.12.0 opens the backup tutorial once on the first launch of each installed version, preserving existing settings, and replaces checked checkbox X marks with green check indicators. Nine unit tests passed and the Tk interface was instantiated on Windows. Installer build and update publication are handled separately.

- Version 1.13.0 adds a schedule status showing saved hourly activity and the next hourly check, unsaved changes, and an active backup. Manual backup remains available. Ten unit tests and a Windows Tk UI check passed; real shutdown and full hourly runtime were not tested.

- Version 1.14.0 adds a Back up now button to the schedule panel and an indeterminate animated activity bar during manual or scheduled backups. Both backup buttons are disabled during a run. Eleven tests passed, including a UI animation lifecycle test; controls were checked at 880x760. The bar indicates activity, not percent complete.

- Version 1.15.0 displays the live PC local time, changes automatic file-date filtering to the oldest source through the current minute, and separates file date filtering from optional Set hours restrictions for automatic backups. Daytime and overnight windows are inclusive to the minute; manual backups bypass the window. Existing installs default to unrestricted hours. Thirteen tests passed and the schedule dialog and 880x760 layout were checked; real long-running schedules were not tested.

- Version 1.16.0 replaces the tutorial message with an animated seven-step guide whose first screen describes recent changes. It opens automatically once after each version change and can be reopened from Tutorial. Tested animation and all navigation steps in the Windows Tk UI; future releases must update the What is new text.

- Version 1.17.0 animates the schedule status while monitoring and changes it to animated Copying files text while a backup runs. The separate progress bar remains active during copying. Verified actual Tk status changes on Windows; animation only indicates activity, not a successful copy.

- Version 1.18.0 replaces the schedule panel's immediate backup button with Save schedule, defaults new configurations to Daily, and tracks daily scheduled attempts separately from manual backup results. Scheduled jobs use saved settings instead of saving unsaved form edits. Tested a real temporary manual copy followed by a scheduled daily copy at a simulated time, plus 14 unit tests. Existing frequency settings are preserved.

- Version 1.19.0 uses 24-hour input for daily schedule and allowed hours while migrating existing AM/PM settings on display. Hourly scheduling now checks once per new local clock hour even after a delayed timer tick, without replaying time when the app was closed; enabling or starting waits for the next hour. Verified two actual temporary copies across simulated hours after changing the source, including delayed ticks, and ran 14 tests. Existing frequencies and optional hour restrictions remain unchanged.

- Version 1.20.0 adds per-user Windows sign-in startup via an Inno Setup Run entry, a notification-area icon with Open and Exit actions, close-to-tray behavior, and per-session single-instance activation. Scheduled validation errors are logged rather than opening a hidden dialog. Pystray and Pillow are runtime build dependencies. Verified real tray hide/restore, packaged background startup and duplicate launch, and an hourly temporary-file copy while hidden. The installer compiled; an actual Windows sign-in and installed upgrade/uninstall were not tested. Exit from the tray is required before a manual installer if it cannot close the background app.

- Version 1.21.0 replaces the schedule progress bar with a green rotating round-ended ring inspired by Loading UI's ring. It rotates while the saved schedule is monitored or files are copying, and is muted while idle. Status text distinguishes monitoring from copying; the ring does not indicate success. Fifteen tests and a real Tk animation and minimum-size visibility check passed.

- Version 1.22.0 changes the green schedule loading indicator from a ring to an eight-dot animated spiral inspired by Loading UI. It animates during scheduled monitoring or copying and is muted when idle; status text describes activity. Fifteen tests and an actual Tk animation/minimum-window check passed.

- Version 1.23.0 enlarges the spiral from 24 to 30 pixels, uses larger dots, and increases green contrast in active and idle states. Idle remains static; animation means monitoring or copying, not successful backup. Fifteen tests passed and the real Windows window was visually checked at normal and minimum sizes.

- Version 1.24.0 adds a Start schedule button which checks source/destination paths, enables and saves the selected automatic schedule, and starts the green monitoring indicator without immediately copying. Save schedule and the separate Back up now remain available. Invalid paths do not activate it. Sixteen tests passed and all schedule/network controls were checked against ancestor clipping at 880x760.

- Version 1.25.0 adds an update download popup with byte/percentage progress when Content-Length is available, an indeterminate fallback when it is not, and verification/install status before restart. Download integrity and temporary-file protections remain in place. Eighteen tests passed, including download progress and digest failure; the Tk popup was tested with simulated progress. The popup first appears when updating from 1.25.0 or newer, not while installing 1.25.0 from an older version.

- Version 1.26.0 adds Stop schedule beside Start schedule. It saves automatic backup as disabled without validating unrelated unsaved fields, prevents future scheduled runs, and lets any current copy finish; the green indicator continues while copying. A failed settings save keeps the prior schedule active. Twenty tests and a minimum-window layout check passed.

- Version 1.27.0 writes one UTF-8 log entry for every successfully copied file, labeled NEW or UPDATED with source and destination. Unchanged files remain counted only; failed copies remain errors. Each run identifies manual/scheduled and summary includes date-filtered count. Twenty-one tests passed, including actual temporary new, updated and unchanged files.

- Version 1.28.0 changes displayed product name and installer publisher to DATA BACKUPS, including window, tray, installer, tutorial, update messages, and Windows executable version metadata. Legacy executable and installer asset names, AppId, data/settings paths, startup key, backup and network share names, and update repository remain unchanged for existing upgrades and data. This changes publisher metadata only, not digital signing. Twenty-one tests and a Tk title/header check passed.

- Version 1.29.0 styles Start schedule green and Stop schedule red, locks edit and action controls during backup, preserves previous widget states including readonly/disabled, and keeps Stop schedule available to prevent later runs while the current copy completes. Controls unlock only when copying finishes; tray exit is blocked during copying while hiding remains available. A pending network discovery cannot re-enable its button during a backup. Twenty-two tests and minimum-size layout checks passed.

- Version 1.30.0 displays the current APP_VERSION in the bottom-left of the app window beside the developer credit. Twenty-two tests and a minimum-size Tk visibility/layout check passed.

- Version 1.31.0 adds a named uninstall shutdown signal for the tray process and an uninstaller preflight that waits for it to close; an active backup or update is not interrupted. The existing HKCU startup entry is removed by uninstall as before and backups/settings are kept. Verified the packaged background process exits upon receiving the signal, no orphan process/startup entry remained from the user's previous uninstall, installer compiled, and 23 tests passed. A full isolated install/uninstall test was blocked by automatic approval review; it was not performed.

- Version 1.32.0 centers the update download popup over the application window before displaying it. Checked the real Windows Tk popup at two window positions and confirmed progress updates; 23 existing tests passed.

- Version 1.32.0 also adds an animated startup splash for interactive opens (not background sign-in), a centered green What is new card inspired by the reference, and a walkthrough with Next, Back and Skip. The update download popup remains centered. Verified startup spinner, centered windows, tutorial navigation and 24 tests using Windows Tk; packaged launch was not repeated while the user's installed app was running.

- Version 1.33.0 centers and themes app-owned alerts, confirmations, path prompts, date picker, schedule-hours dialog and walkthrough. Native Windows file and folder choosers use their system appearance.

- Version 1.34.0 adds independent one-time dates per destination; selected removable-drive folders are created when scheduled and remain empty until due. Existing hourly/daily scheduler is unchanged. A missed time is marked missed, not replayed.

- Version 1.35.0 retries the uninstall shutdown signal while waiting, allowing a running backup to finish before the tray app exits. Existing backups, settings and logs are retained.

- Version 1.36.0 adds Apply date filter for all destinations, independently saving file modification date settings without changing the existing schedule.

- Version 1.37.0 checks for updates on opening, separates Save schedule from Start schedule, and adds a separate From-To backup window that repeats at the chosen frequency to copy new or changed files. Setting the window disables the file modification filter; the normal schedule stays independent.

- Version 1.38.0 removes the file-date section, disables hidden prior date filters and cancels date-window jobs, and renames schedule buttons without changing their behavior. The recurring schedule is preserved.

- Version 1.39.0 removes the bottom Back up now and Save settings buttons and makes scheduled backup the main workflow. Sources, destinations, USB and network settings save automatically; schedule edits still require Save schedule and the renamed Back up now button to start.
