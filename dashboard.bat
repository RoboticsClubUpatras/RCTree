@echo off
rem RCTree control dashboard on Windows: double-click to start (no .exe needed).
rem Options: --browser (open in the web browser instead of a window)
rem The first run sets up Python and the app; see README "Windows 11 (from source)".
call "%~dp0software\app\run.bat" %*
