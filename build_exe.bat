@echo off
REM Build DTF_Studio_Pro.exe (ένα αρχείο, χωρίς Python). Το exe βγαίνει στο "dist".
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"
python -m pip install --upgrade pyinstaller pillow numpy opencv-python scipy pypdf
python tests\test_backend.py || (echo ΑΠΕΤΥΧΑΝ ΤΑ TESTS & pause & exit /b 1)
python -m PyInstaller --noconfirm --clean --onefile --windowed --name DTF_Studio_Pro ^
  --icon dtf_studio.ico --add-data "dtf_studio.ico;." --add-data "README.md;." --add-data "profiles;profiles" ^
  --collect-submodules core --collect-submodules relief --collect-submodules rip_export ^
  --collect-submodules ai --collect-submodules jobflow --collect-submodules ui ^
  --exclude-module legacy --exclude-module tests ^
  app.py
echo.
echo Έτοιμο: dist\DTF_Studio_Pro.exe
pause
