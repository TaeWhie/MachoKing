@echo off
setlocal

cd /d "%~dp0"

python -m PyInstaller --noconfirm --clean --windowed --onefile --name AutoSettlement --add-data "DATA;DATA" settlement_ui.py

echo.
echo Build complete.
echo EXE: dist\AutoSettlement.exe

endlocal
