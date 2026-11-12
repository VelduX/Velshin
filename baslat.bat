@echo off
cd /d "%~dp0"
if not exist data\meta.json python sync_map.py
if not exist data\mosaic_fine_2.png python build_mosaic.py
start "" pythonw app.py
