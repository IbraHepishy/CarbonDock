@echo off
setlocal enabledelayedexpansion

REM Remove recorded Start Menu and Desktop shortcuts
set "SHORTCUTS_FILE=%PREFIX%\carbondock_shortcuts.txt"
if exist "%SHORTCUTS_FILE%" (
    for /f "usebackq delims=" %%L in ("%SHORTCUTS_FILE%") do (
        if exist "%%~L" del /F /Q "%%~L" >nul 2>&1
        for %%D in ("%%~dpL.") do (
            if /I "%%~nxD"=="CarbonDock" rmdir "%%~fD" >nul 2>&1
        )
    )
    del /F /Q "%SHORTCUTS_FILE%" >nul 2>&1
)

REM Fallback cleanup for standard per-user shortcut paths
if exist "%APPDATA%\Microsoft\Windows\Start Menu\Programs\CarbonDock\CarbonDock.lnk" (
    del /F /Q "%APPDATA%\Microsoft\Windows\Start Menu\Programs\CarbonDock\CarbonDock.lnk" >nul 2>&1
)
if exist "%APPDATA%\Microsoft\Windows\Start Menu\Programs\CarbonDock" (
    rmdir "%APPDATA%\Microsoft\Windows\Start Menu\Programs\CarbonDock" >nul 2>&1
)
if exist "%USERPROFILE%\Desktop\CarbonDock.lnk" (
    del /F /Q "%USERPROFILE%\Desktop\CarbonDock.lnk" >nul 2>&1
)

REM Remove launcher and copied icon files created by post_install.bat
if exist "%PREFIX%\launch_carbondock.pyw" del /F /Q "%PREFIX%\launch_carbondock.pyw" >nul 2>&1
if exist "%PREFIX%\Launch_CarbonDock.bat" del /F /Q "%PREFIX%\Launch_CarbonDock.bat" >nul 2>&1

REM Remove per-user .cdock file association
reg.exe delete "HKCU\Software\Classes\.cdock" /f >nul 2>&1
reg.exe delete "HKCU\Software\Classes\CarbonDock.Project" /f >nul 2>&1

endlocal
exit /b 0
