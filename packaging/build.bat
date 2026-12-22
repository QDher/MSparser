@echo off
rem Build the Windows application. Run from the repository root:  packaging\build.bat
rem Requires Python 3.10+ on the PATH; Inno Setup 6 for the installer (optional).
rem Result: dist\MSparser\MSparser.exe and, with Inno Setup, dist\release\MSparser-Setup-windows-x64-dev.exe
python -m venv .build-venv || exit /b 1
call .build-venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install ".[ui,app]" || exit /b 1
python packaging\make_icon.py build\icon || exit /b 1
pyinstaller --noconfirm packaging\msparser.spec || exit /b 1
set ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe
if exist "%ISCC%" ("%ISCC%" packaging\windows\MSparser.iss) else (echo Inno Setup not found: installer not made)
echo.
echo Built: dist\MSparser\MSparser.exe
