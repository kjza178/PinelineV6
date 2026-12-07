@echo off
rem Antigravity SRT Review Bridge (ban «chi tra cau sua»). Chay tren may co agy.
rem Pineline o MAY KHAC: set BRIDGE_HOST=0.0.0.0 (va nen dat BRIDGE_API_KEY) truoc khi chay.
title Antigravity SRT Review Bridge (8787)
cd /d "%~dp0"
set PYTHONUTF8=1
python server.py
pause
