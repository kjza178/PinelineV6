@echo off
REM Thu am thanh thuc te tren 1 job (2026-12-02): xuat cac ban nghe A/B + so do vao scratch\audio_ab\<job>.
REM Dung: scripts\audio_ab_test.bat D:\...\work\<job> [--start 600] [--dur 120]
setlocal
cd /d "%~dp0.."
call scripts\pick_python.bat
"%PY%" scripts\audio_ab_test.py %*
if not errorlevel 1 if exist "scratch\audio_ab" explorer "scratch\audio_ab"
endlocal
