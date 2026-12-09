@echo off
rem Dong goi PS5PKGHub.exe (1 file, khong cua so den). Ket qua: dist\PS5PKGHub.exe
rem Chi can internet luc cai thu vien build (pip). Ban than app KHONG goi ra internet.
cd /d "%~dp0.."
if not exist ".venv\Scripts\python.exe" (
  echo Chua co .venv. Chay: python -m venv .venv ^&^& .venv\Scripts\python -m pip install -r requirements.txt -e .
  pause
  exit /b 1
)
.venv\Scripts\python -m pip install -q -r requirements.txt -e . || goto :fail
if not exist "packaging\ps5hub.ico" .venv\Scripts\python packaging\make_icon.py || goto :fail
.venv\Scripts\python -m PyInstaller --noconfirm --clean --distpath dist --workpath build packaging\ps5hub.spec || goto :fail
echo.
echo Xong: dist\PS5PKGHub.exe
exit /b 0
:fail
echo Build loi.
pause
exit /b 1
