@echo off
setlocal
echo This will share E:\JPOS_Backup on your PRIVATE home/office network.
echo Remote computers will have READ-ONLY access.
echo.
net session >nul 2>&1
if not "%errorlevel%"=="0" (
  echo Please right-click this file and choose "Run as administrator".
  pause
  exit /b 1
)

if not exist "E:\JPOS_Backup" mkdir "E:\JPOS_Backup"

REM Grant read-only NTFS access to Everyone for this backup folder and its contents.
icacls "E:\JPOS_Backup" /grant "*S-1-1-0:(OI)(CI)R" /T /C
if errorlevel 1 (
  echo Could not set folder permissions. Check that Local Disk E: exists.
  pause
  exit /b 1
)

REM Create or update the Windows network share.
net share JPOS_Backup /delete /y >nul 2>&1
net share JPOS_Backup="E:\JPOS_Backup" /GRANT:Everyone,READ
if errorlevel 1 (
  echo Could not create the network share.
  pause
  exit /b 1
)

echo.
echo Share created successfully.
echo On the other Windows PC, press Win+R and enter:
echo \\%COMPUTERNAME%\JPOS_Backup
echo.
echo Make sure both PCs are on the same PRIVATE network.
echo Do not use this Everyone-readable share on public or untrusted networks.
pause
