# JPOS project context

- Windows Tkinter app backs up only `D:\data` and `D:\data.bak` to configured destinations, optionally including removable drives. Daily scheduling requires the app to remain open.
- Network sharing is configured separately with `setup_network_share.bat`; review its Everyone read access before use.
- Version 1.2.0 has a refreshed card-based interface and checks the latest public `Renld64/JPOS` GitHub release manually. It opens the release page; the user downloads and replaces the executable manually. The update URL can be changed in the app.
- Build on Windows using `py -m PyInstaller --noconfirm --clean JPOS_Data_Backup.spec`. The executable is in `dist`; build output is generated and the released executable is attached to GitHub release `v1.1.0`.
- The 1.2.0 build and Tkinter startup checks succeeded; the 1.1.0 live update check succeeded. The 1.1.0 build succeeded and the live GitHub update check returned version 1.1.0. A real backup and an end-to-end update installation were not verified in this session.
- Source was published on `main` in commit `2d0c160`; release: https://github.com/Renld64/JPOS/releases/tag/v1.1.0.
