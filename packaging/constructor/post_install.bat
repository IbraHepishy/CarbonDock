@echo off
setlocal enabledelayedexpansion

set "WHEEL_DIR=%PREFIX%\share\carbondock-wheels"
set "WHEEL_ZIP=%PREFIX%\share\carbondock-wheels.zip"
set "PY_EXE=%PREFIX%\python.exe"
set "PYW_EXE=%PREFIX%\pythonw.exe"
set "PIP_CMD="%PY_EXE%" -m pip"

if exist "%WHEEL_ZIP%" (
    if not exist "%WHEEL_DIR%" mkdir "%WHEEL_DIR%"
    "%PY_EXE%" -m zipfile -e "%WHEEL_ZIP%" "%WHEEL_DIR%"
)

if exist "%WHEEL_DIR%\vina.exe" (
    if not exist "%PREFIX%\Library\bin" mkdir "%PREFIX%\Library\bin"
    copy /Y "%WHEEL_DIR%\vina.exe" "%PREFIX%\Library\bin\vina.exe" >nul
)

set "CARBONDOCK_WHL="
for %%F in ("%WHEEL_DIR%\carbondock-*.whl") do (
    set "CARBONDOCK_WHL=%%~fF"
)

if exist "%WHEEL_DIR%\.offline" (
    echo Installing CarbonDock and pip dependencies from bundled offline wheels...
    if defined CARBONDOCK_WHL (
        %PIP_CMD% install --no-index --find-links "%WHEEL_DIR%" --no-warn-script-location "%CARBONDOCK_WHL%"
    )
    %PIP_CMD% install --no-index --find-links "%WHEEL_DIR%" --no-warn-script-location "meeko>=0.5" "dimorphite-dl>=1.3" "pdb2pqr>=3.6" "pyKVFinder>=0.6" "plip>=2.3.0"
) else (
    echo Installing CarbonDock wheel and pip dependencies...
    if defined CARBONDOCK_WHL (
        %PIP_CMD% install --no-deps --no-warn-script-location "%CARBONDOCK_WHL%"
    )
    %PIP_CMD% install --no-warn-script-location "meeko>=0.5" "dimorphite-dl>=1.3" "pdb2pqr>=3.6" "pyKVFinder>=0.6" "plip>=2.3.0"
)

if exist "%WHEEL_ZIP%" del /Q "%WHEEL_ZIP%"

REM Ensure Windows .ico exists at prefix root (fallback to installed package data)
set "ICON_FILE=%PREFIX%\carbondock_icon.ico"
if not exist "%ICON_FILE%" (
    if exist "%PREFIX%\Lib\site-packages\carbondock\data\carbondock_icon.ico" (
        copy /Y "%PREFIX%\Lib\site-packages\carbondock\data\carbondock_icon.ico" "%ICON_FILE%" >nul
    )
)

REM Write windowless launcher script launch_carbondock.pyw (sets DLL paths & QT_PLUGIN_PATH)
set "LAUNCHER_PYW=%PREFIX%\launch_carbondock.pyw"
(
    echo import os
    echo import sys
    echo from pathlib import Path
    echo.
    echo prefix = Path(__file__^).resolve(^).parent
    echo os.environ.setdefault("CONDA_PREFIX", str(prefix^)^)
    echo dll_dirs = [prefix, prefix / "Library" / "bin", prefix / "Scripts"]
    echo existing_path = os.environ.get("PATH", ""^)
    echo prepend = [str(d^) for d in dll_dirs if d.is_dir(^)]
    echo if prepend:
    echo     os.environ["PATH"] = os.pathsep.join(prepend + ([existing_path] if existing_path else []^)^)
    echo if hasattr(os, "add_dll_directory"^):
    echo     for d in dll_dirs:
    echo         if d.is_dir(^):
    echo             try:
    echo                 os.add_dll_directory(str(d^)^)
    echo             except OSError:
    echo                 pass
    echo qt_dirs = [
    echo     prefix / "Library" / "lib" / "qt6" / "plugins",
    echo     prefix / "Library" / "plugins",
    echo     prefix / "Lib" / "site-packages" / "PySide6" / "plugins",
    echo ]
    echo qt_existing = [str(d^) for d in qt_dirs if d.is_dir(^)]
    echo if qt_existing:
    echo     cur_qt = os.environ.get("QT_PLUGIN_PATH", ""^)
    echo     os.environ["QT_PLUGIN_PATH"] = os.pathsep.join(qt_existing + ([cur_qt] if cur_qt else []^)^)
    echo.
    echo from carbondock.__main__ import main
    echo.
    echo raise SystemExit(main(^)^)
) > "%LAUNCHER_PYW%"

REM Update Launch_CarbonDock.bat to invoke pythonw.exe + launch_carbondock.pyw
set "LAUNCHER=%PREFIX%\Launch_CarbonDock.bat"
(
    echo @echo off
    echo set "CONDA_PREFIX=%PREFIX%"
    echo set "PATH=%PREFIX%;%PREFIX%\Library\bin;%PREFIX%\Scripts;%%PATH%%"
    echo if exist "%PREFIX%\Library\lib\qt6\plugins" set "QT_PLUGIN_PATH=%PREFIX%\Library\lib\qt6\plugins;%%QT_PLUGIN_PATH%%"
    echo if exist "%PREFIX%\Library\plugins" set "QT_PLUGIN_PATH=%PREFIX%\Library\plugins;%%QT_PLUGIN_PATH%%"
    echo start "" "%PYW_EXE%" "%LAUNCHER_PYW%" %%*
) > "%LAUNCHER%"

REM Create Start Menu and Desktop shortcuts via PowerShell using env vars (safe for spaces/special chars)
set "CDOCK_TARGET=%PYW_EXE%"
set "CDOCK_LAUNCHER=%LAUNCHER_PYW%"
set "CDOCK_ICON=%ICON_FILE%"
set "CDOCK_SHORTCUTS=%PREFIX%\carbondock_shortcuts.txt"
set "CDOCK_ALLUSERS=%ALLUSERS%"
if not exist "%PYW_EXE%" set "CDOCK_TARGET=%PY_EXE%"

powershell.exe -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ErrorActionPreference = 'Stop';" ^
  "try {" ^
  "  $ws = New-Object -ComObject WScript.Shell;" ^
  "  $created = @();" ^
  "  $useAll = ($env:CDOCK_ALLUSERS -eq '1');" ^
  "  $progRoot = $ws.SpecialFolders('Programs');" ^
  "  $deskRoot = $ws.SpecialFolders('Desktop');" ^
  "  if ($useAll) {" ^
  "    try {" ^
  "      $ap = $ws.SpecialFolders('AllUsersPrograms');" ^
  "      $ad = $ws.SpecialFolders('AllUsersDesktop');" ^
  "      if ($ap -and $ad) { $testDir = Join-Path $ap 'CarbonDock'; New-Item -ItemType Directory -Force -Path $testDir | Out-Null; $progRoot = $ap; $deskRoot = $ad }" ^
  "    } catch { }" ^
  "  }" ^
  "  $menuDir = Join-Path $progRoot 'CarbonDock';" ^
  "  New-Item -ItemType Directory -Force -Path $menuDir | Out-Null;" ^
  "  $targets = @((Join-Path $menuDir 'CarbonDock.lnk'), (Join-Path $deskRoot 'CarbonDock.lnk'));" ^
  "  foreach ($lnkPath in $targets) {" ^
  "    $sc = $ws.CreateShortcut($lnkPath);" ^
  "    $sc.TargetPath = $env:CDOCK_TARGET;" ^
  "    $sc.Arguments = '\"' + $env:CDOCK_LAUNCHER + '\"';" ^
  "    $sc.WorkingDirectory = $env:USERPROFILE;" ^
  "    $sc.Description = 'CarbonDock - Local-First Medicinal Chemistry Docking and Analysis Workbench';" ^
  "    if (Test-Path $env:CDOCK_ICON) { $sc.IconLocation = $env:CDOCK_ICON + ',0' };" ^
  "    $sc.Save();" ^
  "    $created += $lnkPath;" ^
  "  }" ^
  "  Set-Content -Path $env:CDOCK_SHORTCUTS -Value $created -Encoding UTF8;" ^
  "  Write-Host 'Created Start Menu and Desktop shortcuts for CarbonDock.'" ^
  "} catch {" ^
  "  Write-Warning ('Could not create shortcuts: ' + $_.Exception.Message)" ^
  "}"

REM Register .cdock file association & icon under HKCU (no admin rights required)
reg.exe add "HKCU\Software\Classes\.cdock" /ve /t REG_SZ /d "CarbonDock.Project" /f >nul 2>&1
reg.exe add "HKCU\Software\Classes\CarbonDock.Project" /ve /t REG_SZ /d "CarbonDock Project" /f >nul 2>&1
if exist "%ICON_FILE%" (
    reg.exe add "HKCU\Software\Classes\CarbonDock.Project\DefaultIcon" /ve /t REG_SZ /d "\"%ICON_FILE%\",0" /f >nul 2>&1
)
reg.exe add "HKCU\Software\Classes\CarbonDock.Project\shell\open\command" /ve /t REG_SZ /d "\"%CDOCK_TARGET%\" \"%LAUNCHER_PYW%\" \"%%1\"" /f >nul 2>&1

echo CarbonDock installation complete. Launch from Start Menu, Desktop, or: %LAUNCHER%
endlocal
exit /b 0
