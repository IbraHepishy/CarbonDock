@echo off
setlocal enabledelayedexpansion

set "WHEEL_DIR=%PREFIX%\share\carbondock-wheels"
set "WHEEL_ZIP=%PREFIX%\share\carbondock-wheels.zip"
set "PRUNE_SCRIPT=%PREFIX%\share\prune_prefix.py"
set "PY_EXE=%PREFIX%\python.exe"
set "PYW_EXE=%PREFIX%\pythonw.exe"
set "PIP_CMD="%PY_EXE%" -m pip"

if exist "%WHEEL_ZIP%" (
    if not exist "%WHEEL_DIR%" mkdir "%WHEEL_DIR%"
    "%PY_EXE%" -m zipfile -e "%WHEEL_ZIP%" "%WHEEL_DIR%"
)

if not exist "%PREFIX%\Library\bin" mkdir "%PREFIX%\Library\bin"
if exist "%WHEEL_DIR%\vina.exe" (
    copy /Y "%WHEEL_DIR%\vina.exe" "%PREFIX%\Library\bin\vina.exe" >nul
)
if exist "%WHEEL_DIR%\bin" (
    for %%B in ("%WHEEL_DIR%\bin\*") do (
        copy /Y "%%~fB" "%PREFIX%\Library\bin\%%~nxB" >nul
    )
)

if exist "%WHEEL_DIR%\.offline" (
    echo Installing CarbonDock, PySide6, and chemistry dependencies from bundled offline wheels...
    for %%W in ("%WHEEL_DIR%\*.whl") do (
        %PIP_CMD% install --no-index --no-deps --no-cache-dir --no-warn-script-location "%%~fW"
    )
) else (
    echo Installing CarbonDock wheel and pip dependencies...
    for %%W in ("%WHEEL_DIR%\carbondock-*.whl") do (
        %PIP_CMD% install --no-deps --no-cache-dir --no-warn-script-location "%%~fW"
    )
    %PIP_CMD% install --no-cache-dir --no-warn-script-location "PySide6-WebEngine>=6.6"
    %PIP_CMD% install --no-deps --no-cache-dir --no-warn-script-location "meeko>=0.5" "dimorphite-dl>=1.3" "loguru>=0.7.2,<0.8" "colorama>=0.3.4" "win32-setctime>=1.0.0" "pdb2pqr>=3.6" "mmcif-pdbx>=1.1.2" "propka>=3.5" "typing-extensions>=4.8" "pyKVFinder>=0.6" "tomlkit>=0.14.0" "plip>=2.3.0"
)

REM Reclaim disk space: remove temporary wheel archive, unpacked wheels, and non-runtime SDK bloat
if exist "%WHEEL_ZIP%" del /Q "%WHEEL_ZIP%"
if exist "%WHEEL_DIR%" rmdir /S /Q "%WHEEL_DIR%"
if exist "%PRUNE_SCRIPT%" (
    "%PY_EXE%" "%PRUNE_SCRIPT%" "%PREFIX%"
    del /Q "%PRUNE_SCRIPT%"
)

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
    echo     prefix / "Lib" / "site-packages" / "PySide6" / "plugins",
    echo     prefix / "Library" / "lib" / "qt6" / "plugins",
    echo     prefix / "Library" / "plugins",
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
    echo if exist "%PREFIX%\Lib\site-packages\PySide6\plugins" set "QT_PLUGIN_PATH=%PREFIX%\Lib\site-packages\PySide6\plugins;%%QT_PLUGIN_PATH%%"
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
