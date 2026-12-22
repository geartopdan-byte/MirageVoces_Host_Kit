@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Global Report - MirageVoces
echo.
echo === Starting global report generation ===
echo.
set PY=python
where python >nul 2>nul || set PY=py -3
%PY% resumen_global.py
echo.
if errorlevel 1 echo === PYTHON FAILED - see message above ===
echo === Done ===
echo.
pause