@echo off
setlocal
title Mouse trace - keep this window open while testing
set "PY=D:\SoftWare\basicSoftWare\ok-Etheria-runtime\.venv\Scripts\python.exe"
set "SCRIPT=%~dp0tools\mouse_trace_watch.py"

if not exist "%PY%" (
  echo [ERROR] venv python not found:
  echo   %PY%
  echo Check that the ok-Etheria runtime is still installed.
  pause
  exit /b 1
)
if not exist "%SCRIPT%" (
  echo [ERROR] watcher script not found:
  echo   %SCRIPT%
  pause
  exit /b 1
)

echo ============================================================
echo  1) Keep this window open.
echo  2) Switch to ok-Etheria and run the 超异象狂潮 task.
echo  3) Reproduce the "click turns into a slide" moment.
echo  4) Come back here and press Ctrl+C (or just close this window).
echo ============================================================
echo.

"%PY%" -u "%SCRIPT%" %*

echo.
echo Done. Send back:
echo   - the jsonl file printed above
echo   - ok-Etheria\logs\ok-script.log
echo.
pause
