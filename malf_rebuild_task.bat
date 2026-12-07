@echo off
REM Nightly resume of the left-eye 60-day history rebuild.
REM Registered 2026-12-07, active until 2026-12-11. Safe to run twice: the driver locks.
REM 2026-12-07 evening: 2 workers instead of 3 -- one worker holds >4 GB RSS and the
REM machine's free commit was ~8.6 GB, so 3 parallel caused one hard crash (0xC0000005)
REM and one bogus per-symbol IndexError. 2 workers keeps it inside memory.
cd /d I:\malf-Definitive
if not exist data\processed\history\rebuild_logs mkdir data\processed\history\rebuild_logs
set TLOG=data\processed\history\rebuild_logs\resume_task.log
echo [%date% %time%] START rebuild resume >> %TLOG%
".venv\Scripts\python.exe" lab\rebuild_history.py --workers 2 --avoid 19:00-21:30 >> %TLOG% 2>&1
echo [%date% %time%] EXIT %errorlevel% >> %TLOG%
