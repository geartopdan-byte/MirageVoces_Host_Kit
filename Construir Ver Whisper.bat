@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Сборка Ver Whisper en vivo.exe - MirageVoces
echo.
echo === Сборка "Ver Whisper en vivo.exe" из ver_whisper_gui.py ===
echo.
set PY=python
where python >nul 2>nul || set PY=py -3
%PY% -c "import PyInstaller" 2>nul || %PY% -m pip install pyinstaller
%PY% -m PyInstaller --noconfirm --onefile --noconsole --clean --name "Ver Whisper en vivo" --distpath "dist" --workpath "build" --specpath "build" "ver_whisper_gui.py"
if exist "dist\Ver Whisper en vivo.exe" (
    copy /Y "dist\Ver Whisper en vivo.exe" "Ver Whisper en vivo.exe" >nul
    echo.
    echo === Готово: Ver Whisper en vivo.exe обновлён ===
) else (
    echo.
    echo === ОШИБКА: сборка не удалась (см. вывод выше) ===
)
echo.
pause
