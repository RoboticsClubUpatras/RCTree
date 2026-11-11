@echo off
rem RCTree control app from source on Windows (no executable, no admin rights).
rem   run.bat              dashboard window + tray icon
rem   run.bat --browser    in the web browser instead of a window
rem First run: uses an installed Python 3.10+ if there is one; otherwise it
rem fetches "uv" (a single portable exe, into .tools here), which downloads a
rem private Python into your user profile - nothing is installed system-wide
rem and no admin rights are needed. Then it creates .venv here and installs
rem the app (a few minutes). Later runs start right away and reinstall only
rem when pyproject.toml changed.
setlocal EnableExtensions
cd /d "%~dp0"

if exist .venv\Scripts\python.exe goto :installed

rem ---- an installed Python (3.12 preferred: every dependency has wheels) ----
set "PY="
for %%V in (3.12 3.11 3.13 3.10) do (
  if not defined PY (
    py -%%V -c "import sys" >nul 2>&1 && set "PY=py -%%V"
  )
)
if not defined PY (
  python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 && set "PY=python"
)
if defined PY (
  echo First run: setting up the RCTree app with %PY% ^(one time, a few minutes^)...
  %PY% -m venv .venv || goto :failed
  .venv\Scripts\python -m pip install --upgrade pip || goto :failed
  goto :installed
)

rem ---- no Python: portable uv + a private Python, no admin rights needed ----
echo No Python found: setting up a private one with uv ^(one time, a few minutes^)...
set "UV=%~dp0.tools\uv\uv.exe"
if not exist "%UV%" (
  set "UVZIP=uv-x86_64-pc-windows-msvc.zip"
  if /i "%PROCESSOR_ARCHITECTURE%"=="ARM64" set "UVZIP=uv-aarch64-pc-windows-msvc.zip"
  call :getuv || goto :nouv
)
"%UV%" venv .venv --python 3.12 || goto :failed
"%UV%" pip install --python .venv\Scripts\python.exe pip || goto :failed

:installed
rem (re)install when the dependencies changed
.venv\Scripts\python -c "import os,sys; sys.exit(0 if os.path.exists('.venv/.installed') and os.path.getmtime('.venv/.installed') >= os.path.getmtime('pyproject.toml') else 1)"
if errorlevel 1 (
  echo Installing the app and its dependencies...
  .venv\Scripts\python -m pip install -e . || goto :failed
  type nul > .venv\.installed
)

rem start minimised: closing the dashboard window keeps RCTree in the tray;
rem quit it from the tray menu (closing this console also stops it)
start "RCTree" /min .venv\Scripts\python.exe -m rctree_app %*
exit /b 0

:getuv
if not exist .tools mkdir .tools
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ErrorActionPreference='Stop'; [Net.ServicePointManager]::SecurityProtocol='Tls12';" ^
  "Invoke-WebRequest 'https://github.com/astral-sh/uv/releases/latest/download/%UVZIP%' -OutFile '.tools\uv.zip';" ^
  "Expand-Archive '.tools\uv.zip' '.tools\uv' -Force; Remove-Item '.tools\uv.zip'"
if not exist "%UV%" exit /b 1
exit /b 0

:nouv
echo.
echo Could not download uv (no internet, or blocked by your company's policy).
echo Options without admin rights:
echo   - use the packaged app instead: unzip RCTree-windows.zip, run RCTree.exe
echo   - install Python 3.12 from https://www.python.org/downloads/windows/
echo     choosing "Install for current user" (untick "for all users"),
echo     then run %~nx0 again
pause
exit /b 1

:failed
echo.
echo Setup failed (see the messages above). Delete the .venv folder and try again.
pause
exit /b 1
