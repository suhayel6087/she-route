@echo off
echo Starting SHE-Route...
cd /d "%~dp0she-route"
python -m streamlit run app.py
pause

