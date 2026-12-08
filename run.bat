@echo off
rem Khoi dong PS5 PKG Hub va mo giao dien. Dong cua so nay (hoac Ctrl+C) de tat.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Chua co .venv. Chay: python -m venv .venv ^&^& .venv\Scripts\python -m pip install -e .
  pause
  exit /b 1
)
if not exist "config.toml" (
  echo Chua co config.toml. Copy config.example.toml thanh config.toml roi sua IP PS5.
  pause
  exit /b 1
)
set PYTHONIOENCODING=utf-8
rem Kiem tra config truoc: loi cau hinh (vd IP public) thi dung lai, khong mo trinh duyet.
.venv\Scripts\python -m ps5hub --check-config
if errorlevel 1 (
  echo.
  echo config.toml co loi - xem thong bao o tren, sua roi chay lai.
  pause
  exit /b 2
)
set UIPORT=
for /f "usebackq delims=" %%p in (`.venv\Scripts\python -c "from ps5hub.config import load_config; print(load_config().ui.port)"`) do set UIPORT=%%p
if "%UIPORT%"=="" set UIPORT=8000
start "" /b cmd /c "timeout /t 3 /nobreak >nul & start http://127.0.0.1:%UIPORT%"
.venv\Scripts\python -m ps5hub
pause
