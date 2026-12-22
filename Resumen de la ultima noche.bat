@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PY=python
where python >nul 2>nul || set PY=py -3
title Отчёт ночи - MirageVoces
%PY% resumen_noche.py
echo.
pause