@echo off
setlocal enabledelayedexpansion

set "WHEEL_DIR=%PREFIX%\share\carbondock-wheels"
set "WHEEL_ZIP=%PREFIX%\share\carbondock-wheels.zip"
set "PY_EXE=%PREFIX%\python.exe"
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

set "LAUNCHER=%PREFIX%\Launch_CarbonDock.bat"
(
    echo @echo off
    echo set "PATH=%PREFIX%;%PREFIX%\Library\bin;%PREFIX%\Scripts;%%PATH%%"
    echo start "" "%PREFIX%\Scripts\carbondock.exe" %%*
) > "%LAUNCHER%"

echo CarbonDock installation complete. Launch with: %LAUNCHER%
endlocal
