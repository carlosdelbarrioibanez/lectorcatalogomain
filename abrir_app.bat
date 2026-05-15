@echo off
cd /d "%~dp0"
start "Extractor Catalogos" python app.py
start http://127.0.0.1:8765
