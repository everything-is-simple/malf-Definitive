@echo off
REM Nightly resume of the left-eye 60-day history rebuild (3 workers).
REM Registered 2026-12-07, active until 2026-12-11. Safe to run twice: the driver locks.
cd /d I:\malf-Definitive
if not exist data\processed\history\rebuild_logs mkdir data\processed\history\rebuild_logs
set TLOG=data\processed\history\rebuild_logs\resume_task.log
echo [%date% %time%] START rebuild resume >> %TLOG%
".venv\Scripts\python.exe" lab\rebuild_history.py --avoid 19:00-21:30 >> %TLOG% 2>&1
echo [%date% %time%] EXIT %errorlevel% >> %TLOG%
