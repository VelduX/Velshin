@echo off
cd /d "%~dp0"
if not exist data\meta.json python src\sync_map.py
if not exist data\mosaic_fine_2.png python src\build_mosaic.py
start "" pythonw app.py
