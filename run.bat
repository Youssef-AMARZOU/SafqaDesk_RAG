@echo off
REM SafqaDesk MVP - starts the local server on 127.0.0.1:8765 and opens the browser.
REM Optional AI synthesis (Ollama example):
REM   set SAFQA_LLM_BASE_URL=http://localhost:11434/v1
REM   set SAFQA_LLM_MODEL=qwen2.5:7b
REM Tender files are stored in %USERPROFILE%\SafqaDesk_Dossiers unless SAFQA_HOME is set.
cd /d "%~dp0"
python -m safqadesk.server %*
