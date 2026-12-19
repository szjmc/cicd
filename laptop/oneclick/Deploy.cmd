@echo off
cd /d "%~dp0"
chcp 65001 >nul
where python >nul 2>&1
if errorlevel 1 (
  py -3 -X utf8 deploy.py %*
) else (
  python -X utf8 deploy.py %*
)
if errorlevel 1 echo Deployment incomplete. See above.
pause
