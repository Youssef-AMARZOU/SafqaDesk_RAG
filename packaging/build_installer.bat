@echo off
REM Builds build\installer\SafqaDesk-Setup-<version>.exe [2026-11-30]
REM 1. clean venv with only the app's dependencies (keeps the bundle small)
REM 2. PyInstaller bundle in build\dist\SafqaDesk
REM 3. Inno Setup 6 installer in the six UN languages
setlocal
cd /d "%~dp0.."
set ROOT=%CD%

if not exist build\venv\Scripts\python.exe (
  python -m venv build\venv || exit /b 1
  build\venv\Scripts\python -m pip install -q -r requirements.txt pyinstaller==6.22.2 || exit /b 1
)

build\venv\Scripts\python -m PyInstaller --noconfirm --clean --onedir --console --name SafqaDesk ^
  --icon "%ROOT%\packaging\safqadesk.ico" ^
  --add-data "%ROOT%\safqadesk\static;safqadesk\static" ^
  --paths "%ROOT%" --collect-submodules uvicorn --hidden-import safqadesk.server ^
  --distpath build\dist --workpath build\work --specpath build packaging\launcher.py || exit /b 1

set ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe
if not exist "%ISCC%" set ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe
"%ISCC%" packaging\SafqaDesk.iss || exit /b 1
echo.
echo Installer: build\installer\SafqaDesk-Setup-0.1.0.exe
