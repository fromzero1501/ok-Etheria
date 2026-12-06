@echo off
rem Launch ok-Etheria with administrator rights (PostMessage needs High integrity).
set "RT=D:\SoftWare\basicSoftWare\ok-Etheria-runtime"
cd /d "%RT%"
powershell -NoProfile -Command "Start-Process -FilePath '%RT%\.venv\Scripts\pythonw.exe' -ArgumentList '%RT%\run.py','gui' -WorkingDirectory '%RT%' -Verb RunAs"
