@echo off
cd /d "%~dp0"
python -m pip install -q flask requests
python altron_backend.py
pause
