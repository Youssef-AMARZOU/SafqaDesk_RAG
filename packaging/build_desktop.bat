@echo off
REM Builds build\dist_desktop\SafqaDesk\SafqaDesk.exe: its own window, no console, no browser [2026-12-06]
REM Uses the Python that has pywebview + pythonnet (Edge WebView2 window). Heavy unrelated packages are excluded.
setlocal
cd /d "%~dp0.."
set ROOT=%CD%
python -m PyInstaller --noconfirm --clean --onedir --windowed --name SafqaDesk ^
  --icon "%ROOT%\packaging\safqadesk.ico" ^
  --add-data "%ROOT%\safqadesk\static;safqadesk\static" ^
  --add-data "%ROOT%\packaging\safqadesk.ico;." ^
  --paths "%ROOT%" --collect-submodules uvicorn --hidden-import safqadesk.server --collect-all webview ^
  --exclude-module IPython --exclude-module jupyter --exclude-module notebook --exclude-module matplotlib ^
  --exclude-module torch --exclude-module tensorflow --exclude-module pandas --exclude-module scipy ^
  --exclude-module sklearn --exclude-module transformers --exclude-module PyQt5 --exclude-module PyQt6 ^
  --exclude-module PySide2 --exclude-module PySide6 --exclude-module tkinter --exclude-module playwright ^
  --exclude-module pytest --exclude-module sympy --exclude-module cv2 --exclude-module gradio --exclude-module streamlit ^
  --distpath build\dist_desktop --workpath build\work_desktop --specpath build\spec_desktop ^
  packaging\desktop.py
