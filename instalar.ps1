# =========================================================================
# Установщик кита хоста MirageVoces (faster-whisper)
# Запускается через INSTALAR.bat. Всё автоматически, без вопросов.
# =========================================================================
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$kit = $PSScriptRoot
$Host.UI.RawUI.WindowTitle = "MirageVoces - автоматическая установка"

function Paso($t) { Write-Host "`n== $t ==" -ForegroundColor Cyan }
function Bien($t) { Write-Host "   OK  $t" -ForegroundColor Green }
function Ojo($t) { Write-Host "   !!  $t" -ForegroundColor Yellow }
function Mal($t) { Write-Host "   XX  $t" -ForegroundColor Red }
function Info($t) { Write-Host "   $t" -ForegroundColor Gray }

# --- Проверки самого кита: установка не должна зависеть от конкретной машины ---
$necesarios = @("config.json", "requirements.txt", "mirage_vivo.py", "mirage_voces.py",
                "apodos.txt", "diccionario.txt", "plugin\MirageVoces.Anfitrion.dll")
$falta = @($necesarios | Where-Object { -not (Test-Path (Join-Path $kit $_)) })
if ($falta.Count -gt 0) {
    Mal "В папке кита не хватает файлов: $($falta -join ', ')"
    Mal "Распакуй архив кита ЦЕЛИКОМ (не по одному файлу) и запусти INSTALAR.bat снова."
    exit 1
}
if ($kit -match ' ') {
    Ojo "Папка кита содержит пробелы: '$kit'"
    Ojo "Мод читает путь к скрипту из конфига — лучше перенести кит в путь без пробелов"
    Ojo "(например D:\Host_Kit), и запустить INSTALAR.bat оттуда."
}
if (-not (Test-Path (Join-Path $kit "Ver Whisper en vivo.exe"))) {
    Ojo "Нет 'Ver Whisper en vivo.exe' — окно не запустится."
    Info "Собери его: запусти 'Construir Ver Whisper.bat' (нужен Python + pyinstaller)."
}

function Refrescar-Path {
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
}

Write-Host "`nMirageVoces - кит хоста (faster-whisper)" -ForegroundColor Magenta
Write-Host "Устанавливаю всё автоматически. Это займёт 10-20 минут." -ForegroundColor Gray
Write-Host "Ничего не спрашиваю — всё по умолчанию.`n" -ForegroundColor Gray

# =========================================================================
# 1/6 Python
# =========================================================================
Paso "1/6 Python"

function Probar-Python($exe) {
    if (-not $exe -or $exe -match "WindowsApps") { return $null }
    try {
        $ver = & $exe -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
        if ($LASTEXITCODE -eq 0 -and $ver) { return @{ Exe = $exe; Ver = $ver.Trim() } }
    } catch { }
    return $null
}

function Buscar-Python {
    try { $exe = (& py -3 -c "import sys; print(sys.executable)" 2>$null); $r = Probar-Python "$exe".Trim(); if ($r) { return $r } } catch { }
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd) { return Probar-Python $cmd.Source }
    return $null
}

$py = Buscar-Python
if (-not $py) {
    Ojo "Python не найден. Устанавливаю через winget..."
    try {
        winget install --id Python.Python.3.12 -e --accept-package-agreements --accept-source-agreements --silent
        Refrescar-Path
        $py = Buscar-Python
    } catch {
        Mal "Не удалось установить Python через winget."
        Mal "Установи вручную: https://www.python.org/downloads/ (отметь 'Add to PATH')"
        exit 1
    }
}

if (-not $py) {
    Mal "Python всё ещё не найден. Установи вручную и запусти INSTALAR.bat снова."
    exit 1
}

$v = [version]$py.Ver
if ($v -lt [version]"3.10" -or $v -ge [version]"3.14") {
    Mal "У тебя Python $($py.Ver). Нужен 3.10-3.13. Установи Python 3.12 и запусти снова."
    exit 1
}

Bien "Python $($py.Ver): $($py.Exe)"
$python = $py.Exe

# =========================================================================
# 2/6 ffmpeg
# =========================================================================
Paso "2/6 ffmpeg (конвертация аудио)"
Refrescar-Path

if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
    Ojo "ffmpeg не найден. Устанавливаю через winget..."
    try {
        winget install --id Gyan.FFmpeg -e --accept-package-agreements --accept-source-agreements --silent
        Refrescar-Path
    } catch {
        Mal "Не удалось установить ffmpeg через winget."
        Mal "Установи вручную: https://www.gyan.dev/ffmpeg/builds/"
        exit 1
    }
}

if (Get-Command ffmpeg -ErrorAction SilentlyContinue) {
    Bien "ffmpeg готов"
} else {
    Mal "ffmpeg не найден после установки. Добавь его в PATH вручную."
    exit 1
}

# =========================================================================
# 3/6 Видеокарта + PyTorch + faster-whisper
# =========================================================================
Paso "3/6 faster-whisper (распознавание речи)"

$gpu = $null; $vram = 0
if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
    $linea = (nvidia-smi --query-gpu=name,memory.total --format=csv,noheader,nounits | Select-Object -First 1)
    if ($linea) { $p = $linea.Split(","); $gpu = $p[0].Trim(); $vram = [int]$p[1].Trim() }
}

if ($gpu) {
    Bien "Видеокарта: $gpu ($([math]::Round($vram / 1024, 1)) ГБ)"
} else {
    Ojo "Видеокарта NVIDIA не найдена. Whisper будет работать на процессоре (медленнее)."
}

# Выбор модели по VRAM
$modelo = if (-not $gpu) { "base" } elseif ($vram -ge 6000) { "turbo" } elseif ($vram -ge 3500) { "small" } else { "base" }
Bien "Модель Whisper: $modelo"

# Проверяем, установлен ли уже PyTorch + faster-whisper
$tieneTodo = $false
try {
    & $python -c "import torch, faster_whisper, librosa, tiktoken, av" 2>$null
    $tieneTodo = ($LASTEXITCODE -eq 0)
} catch { }

if ($tieneTodo) {
    # Проверяем версию av (критично: нужна 12+)
    $avVer = & $python -c "import av; print(av.__version__)" 2>$null
    if ($avVer -and [version]$avVer -ge [version]"12.0.0") {
        Bien "PyTorch + faster-whisper + зависимости уже установлены (av=$avVer)"
    } else {
        Ojo "av устарел ($avVer). Обновляю до 12+..."
        & $python -m pip install --upgrade "av>=12.0.0" --quiet
        Bien "av обновлён"
    }
} else {
    Info "Устанавливаю PyTorch + faster-whisper + зависимости (~3 ГБ). Это займёт 5-15 минут..."
    
    # Обновляем pip
    & $python -m pip install --upgrade pip --quiet
    
    # PyTorch
    if ($gpu) {
        # RTX 50xx / Blackwell → cu128, иначе cu126
        $idx = if ($gpu -match "RTX 50|RTX PRO|Blackwell") { "cu128" } else { "cu126" }
        Info "PyTorch с CUDA $idx..."
        & $python -m pip install torch --index-url "https://download.pytorch.org/whl/$idx" --quiet
    } else {
        Info "PyTorch для CPU..."
        & $python -m pip install torch --index-url "https://download.pytorch.org/whl/cpu" --quiet
    }
    
    if ($LASTEXITCODE -ne 0) {
        Mal "Не удалось установить PyTorch."
        exit 1
    }
    Bien "PyTorch установлен"
    
    # Зависимости из requirements.txt (faster-whisper, librosa, tiktoken, av>=12)
    Info "Устанавливаю faster-whisper и зависимости..."
    & $python -m pip install -r (Join-Path $kit "requirements.txt") --quiet
    
    if ($LASTEXITCODE -ne 0) {
        Mal "Не удалось установить зависимости."
        Mal "Проверь requirements.txt — должен быть faster-whisper>=1.1.0 и av>=12.0.0"
        exit 1
    }
    Bien "faster-whisper + зависимости установлены"
}

# Скачиваем модель Whisper заранее (чтобы не ждать в первой партии)
Info "Скачиваю модель '$modelo' (~1.6 ГБ для turbo)..."
& $python -W ignore -c "from faster_whisper import WhisperModel; WhisperModel('$modelo', device='cpu', compute_type='int8'); print('   модель готова')" 2>$null
if ($LASTEXITCODE -eq 0) {
    Bien "Модель $modelo скачана"
} else {
    Ojo "Не удалось скачать модель. Она скачается автоматически при первом запуске."
}

# =========================================================================
# 4/6 Lethal Company
# =========================================================================
Paso "4/6 Lethal Company"

function Buscar-Juego {
    $steam = $null
    try { $steam = (Get-ItemProperty "HKCU:\Software\Valve\Steam" -ErrorAction Stop).SteamPath } catch { }
    if (-not $steam) { return $null }
    $libs = @($steam.Replace("/", "\"))
    $vdf = Join-Path $steam "steamapps\libraryfolders.vdf"
    if (Test-Path $vdf) {
        foreach ($m in [regex]::Matches((Get-Content $vdf -Raw), '"path"\s+"([^"]+)"')) { $libs += $m.Groups[1].Value.Replace("/", "\") }
    }
    foreach ($lib in $libs | Select-Object -Unique) {
        $c = Join-Path $lib "steamapps\common\Lethal Company"
        if (Test-Path (Join-Path $c "Lethal Company.exe")) { return $c }
    }
    return $null
}

$juego = Buscar-Juego
if (-not $juego) {
    Mal "Не нашёл Lethal Company через Steam."
    Mal "Укажи путь вручную в config.json: carpeta_juego"
    exit 1
}
Bien "Игра найдена: $juego"

# Имя Steam (последний активный аккаунт)
$nombre = ""
try {
    $steam = (Get-ItemProperty "HKCU:\Software\Valve\Steam").SteamPath
    $lu = Get-Content (Join-Path $steam "config\loginusers.vdf") -Raw
    $masReciente = -1
    foreach ($b in [regex]::Matches($lu, '"\d{17}"\s*{([^}]*)}')) {
        $t = $b.Groups[1].Value
        $cuando = if ($t -match '"MostRecent"\s+"1"') { [long]::MaxValue } elseif ($t -match '"timestamp"\s+"(\d+)"') { [long]$Matches[1] } else { 0 }
        if ($cuando -gt $masReciente -and $t -match '"PersonaName"\s+"([^"]+)"') { $nombre = $Matches[1]; $masReciente = $cuando }
    }
} catch { }

if (-not $nombre) { $nombre = "Host" }
Bien "Имя Steam: $nombre"

# =========================================================================
# 5/6 config.json
# =========================================================================
Paso "5/6 Настройка config.json"

$tmpScript = [System.IO.Path]::GetTempFileName() + ".py"
$scriptContent = @"
import json
p = r'$kit\config.json'
with open(p, encoding='utf-8') as f:
    data = json.load(f)
data['carpeta_juego'] = r'''$juego'''
data['mi_nombre_steam'] = '''$nombre'''
data['modelo_whisper'] = '$modelo'
# Добавляем modelo_whisper_offline если нет
if 'modelo_whisper_offline' not in data:
    data['modelo_whisper_offline'] = '$modelo'
with open(p, 'w', encoding='utf-8') as f:
    json.dump(data, f, ensure_ascii=False, indent=1)
"@

Set-Content -Path $tmpScript -Value $scriptContent -Encoding UTF8
& $python $tmpScript
Remove-Item $tmpScript -Force

if ($LASTEXITCODE -ne 0) {
    Mal "Не удалось записать config.json"
    exit 1
}
Bien "config.json обновлён"

# =========================================================================
# 6/6 Профиль менеджера модов
# =========================================================================
Paso "6/6 Мод MirageVoces"

$raices = @(
    @{ App = "Thunderstore Mod Manager"; Dir = Join-Path $env:APPDATA "Thunderstore Mod Manager\DataFolder\LethalCompany\profiles" },
    @{ App = "r2modman"; Dir = Join-Path $env:APPDATA "r2modmanPlus-local\LethalCompany\profiles" },
    @{ App = "Gale"; Dir = Join-Path $env:APPDATA "com.kesomannen.gale\lethal-company\profiles" }
)

$perfiles = @()
foreach ($r in $raices) {
    if (-not (Test-Path $r.Dir)) { continue }
    foreach ($d in Get-ChildItem $r.Dir -Directory) {
        $plugins = Join-Path $d.FullName "BepInEx\plugins"
        if (Test-Path $plugins) {
            $mod = Get-ChildItem $plugins -Recurse -Depth 1 -Filter "MirageVoces.dll" -ErrorAction SilentlyContinue | Select-Object -First 1
            if ($mod) { $perfiles += [pscustomobject]@{ Nombre = "$($r.App): $($d.Name)"; Dir = $d.FullName } }
        }
    }
}

# Проверяем установку прямо в папке игры
if (Test-Path (Join-Path $juego "BepInEx\plugins")) {
    $mod = Get-ChildItem (Join-Path $juego "BepInEx\plugins") -Recurse -Depth 1 -Filter "MirageVoces.dll" -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($mod) { $perfiles += [pscustomobject]@{ Nombre = "BepInEx в папке игры"; Dir = $juego } }
}

if ($perfiles.Count -eq 0) {
    Mal "Не нашёл ни одного профиля с установленным MirageVoces."
    Ojo "Установи MirageVoces через менеджер модов, зайди в игру один раз и запусти INSTALAR.bat снова."
    exit 1
}

# Берём первый профиль автоматически
$p = $perfiles[0]
if ($perfiles.Count -gt 1) {
    Ojo "Найдено $($perfiles.Count) профилей. Беру первый: $($p.Nombre)"
    Info "Если нужен другой — укажи вручную в config мода."
}

$destino = Join-Path $p.Dir "BepInEx\plugins\MirageVoces-Anfitrion"
$cfg = Join-Path $p.Dir "BepInEx\config\lloreria.miragevoces.cfg"

New-Item -ItemType Directory -Force $destino | Out-Null
Copy-Item (Join-Path $kit "plugin\MirageVoces.Anfitrion.dll") $destino -Force

if (Test-Path $cfg) {
    $texto = Get-Content $cfg -Raw -Encoding UTF8
    $texto = [regex]::Replace($texto, '(?m)^Script = .*$', "Script = $kit\mirage_vivo.py")
    $texto = [regex]::Replace($texto, '(?m)^Python = .*$', "Python = $python")
} else {
    New-Item -ItemType Directory -Force (Split-Path $cfg) | Out-Null
    $texto = "[Whisper en vivo]`r`n`r`nPython = $python`r`n`r`nScript = $kit\mirage_vivo.py`r`n"
}

[IO.File]::WriteAllText($cfg, $texto, (New-Object System.Text.UTF8Encoding($false)))
Bien "Мод настроен в '$($p.Nombre)'"

# =========================================================================
# ИТОГ
# =========================================================================
Write-Host "`n========================================" -ForegroundColor Green
Write-Host "  ВСЁ УСТАНОВЛЕНО" -ForegroundColor Green
Write-Host "========================================`n" -ForegroundColor Green

Write-Host "Что дальше:" -ForegroundColor Cyan
Write-Host "  1. Заполни apodos.txt (имена Steam и прозвища группы) — необязательно, но улучшает распознавание." -ForegroundColor Gray
Write-Host "  2. Запусти Lethal Company из этого профиля и стань хостом — Whisper запустится сам." -ForegroundColor Gray
Write-Host "  3. Для отладки: запусти 'Ver Whisper en vivo.bat' — увидишь распознавание в реальном времени." -ForegroundColor Gray
Write-Host "  4. Предупреди группу: хост записывает голосовой чат. Только с согласия всех." -ForegroundColor Gray

Write-Host "`nГотово! Можешь играть.`n" -ForegroundColor Magenta