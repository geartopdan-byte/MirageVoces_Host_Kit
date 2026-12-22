@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Бенчмарк скорости Whisper
echo.
echo === Бенчмарк скорости Whisper ===
echo.
set PY=python
where python >nul 2>nul || set PY=py -3
%PY% "Speed.py"
echo.
echo === Готово ===
echo.
pause