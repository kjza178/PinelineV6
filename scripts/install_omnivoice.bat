@echo off
REM Chuan bi OmniVoice cho long tieng Viet + ANH (2026-11-30): dung lai / tao venv, tai san model
REM (splendor1811/omnivoice-vietnamese + k2-fsa/OmniVoice), doc thu 1 cau tieng Anh, ghi pineline.config.json.
REM Tuy chon: --cuda cu126 (driver cu) / --cpu / --upgrade / --models en / --no-test / --env D:\omnivoice_env
setlocal
cd /d "%~dp0.."
call scripts\pick_python.bat
"%PY%" scripts\install\install_omnivoice.py %*
echo.
echo Kiem tra: "%PY%" scripts\check_env.py
endlocal
