@echo off
REM Builds build\installer\SafqaDesk-Setup-<version>.exe [2026-11-30]
REM 1. PyInstaller window bundle in build\dist_desktop\SafqaDesk [2026-12-06]
REM    (packaging\build_desktop.bat: own window, no console, no browser)
REM 2. Inno Setup 6 installer in the six UN languages
setlocal
cd /d "%~dp0.."

call packaging\build_desktop.bat || exit /b 1

set ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe
if not exist "%ISCC%" set ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe
"%ISCC%" packaging\SafqaDesk.iss || exit /b 1
echo.
echo Installer: build\installer\SafqaDesk-Setup-0.1.1.exe
