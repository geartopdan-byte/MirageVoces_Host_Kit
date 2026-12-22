# Whisper вживую: показывает, что понимает Whisper во время игры, и что делает мод (ответы,
# скримеры, призывы). Читает только текстовые файлы: не влияет на производительность игры.
# Запускается через "Ver Whisper en vivo.bat". Закрывайте когда угодно.
param([string]$vivo = "")
if (-not $vivo) {
    $cfg = Get-Content (Join-Path $PSScriptRoot "config.json") -Raw -Encoding UTF8 | ConvertFrom-Json
    $vivo = Join-Path $cfg.carpeta_juego "Mirage\Centralizado\Vivo"
}
$resultados = Join-Path $vivo "resultados.jsonl"
$eventos = Join-Path $vivo "eventos.jsonl"
$Host.UI.RawUI.WindowTitle = "Whisper вживую - MirageVoces"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Write-Host "Whisper вживую  (белый = сохранено, серый = отброшено, жёлтый = события мода)" -ForegroundColor Cyan
Write-Host "Ожидание начала партии...`n" -ForegroundColor DarkGray

# Ключи БЕЗ пробелов на конце: PowerShell ищет точное совпадение.
$textos = @{
    "respuesta"      = "отвечает голосом"
    "solo"           = "один, слышит голос"
    "muerte"         = "УМИРАЕТ"
    "invocacion"     = "призывает"
    "ultimas"        = "последние слова"
    "altavoz"        = "динамик корабля:"
    "bracken"        = "Бракен:"
    "bracken_enfado" = "Бракен разозлился"
    "luna"           = "высадка на"
    "imita"          = "монстр имитирует"
    "cadaver"        = "шепчет труп"
    "walkie"         = "фейковая рация голосом"
    "puerta"         = "голос за дверью:"
    "despegue"       = "взлёт:"
}

$monstruos = @{
    "Flowerman"       = "Бракен"
    "Crawler"         = "Тумпер"
    "Spring"          = "Коилхед"
    "Blob"            = "Гигродер"
    "Centipede"       = "Блоха-ловушка"
    "MouthDog"        = "Пёс без глаз"
    "ForestGiant"     = "Гигант"
    "Masked"          = "Маскированный"
    "Girl"            = "Призрак девочки"
    "Puffer"          = "Споровая ящерица"
    "Jester"          = "Джестер"
    "Hoarding bug"    = "Жук-накопитель"
    "Bunker Spider"   = "Паук"
    "Nutcracker"      = "Щелкунчик"
    "Butler"          = "Дворецкий"
    "Earth Leviathan" = "Земной левиафан"
    "RadMech"         = "Старая птица"
    "Clay Surgeon"    = "Барбер"
    "Maneater"        = "Людоед"
}

# Причины смерти и испанские хвосты, которые приходят из самого мода (dll).
$causas = @{
    "Mauling"       = "растерзан"
    "Bludgeoning"   = "избит"
    "Burning"       = "сгорел"
    "Blast"         = "взорван"
    "Crushing"      = "раздавлен"
    "Drowning"      = "утонул"
    "Fall"          = "разбился"
    "Gravity"       = "гравитация"
    "Gunshots"      = "застрелен"
    "Stabbing"      = "зарезан"
    "Strangulation" = "задушен"
    "Suffocation"   = "задохнулся"
    "Electricution" = "убит током"
    "Fan"           = "вентилятор"
    "Landmine"      = "мина"
    "Turret"        = "турель"
    "su cadaver"    = "его труп"
    "su cuerpo"     = "его тело"
    "cadaver"       = "труп"
}

function Traducir($s) {
    $t = ([string]$s).Trim()
    if (-not $t) { return "" }
    if ($monstruos.ContainsKey($t)) { return $monstruos[$t] }
    if ($causas.ContainsKey($t)) { return $causas[$t] }
    return ($t -replace "\bvivos de\b", "живых из")
}

$pos = @{ $resultados = 0L; $eventos = 0L }
# Начинаем с конца: только новое (если файл очистился — началась новая партия).
foreach ($f in @($resultados, $eventos)) {
    if (Test-Path $f) { $pos[$f] = (Get-Item $f).Length }
}

function Leer($archivo) {
    if (-not (Test-Path $archivo)) { return @() }
    $largo = (Get-Item $archivo).Length
    if ($largo -lt $pos[$archivo]) {
        $pos[$archivo] = 0L
        Write-Host "`n--- новая партия ---`n" -ForegroundColor Cyan
    }
    if ($largo -eq $pos[$archivo]) { return @() }
    $fs = [System.IO.File]::Open($archivo, 'Open', 'Read', 'ReadWrite, Delete')
    try {
        $fs.Seek($pos[$archivo], 'Begin') | Out-Null
        $buf = New-Object byte[] ($largo - $pos[$archivo])
        $n = $fs.Read($buf, 0, $buf.Length)
    } finally { $fs.Close() }
    $texto = [System.Text.Encoding]::UTF8.GetString($buf, 0, $n)
    $fin = $texto.LastIndexOf("`n")
    if ($fin -lt 0) { return @() }  # строка ещё не дописана: попробуем в следующий раз
    $pos[$archivo] += [System.Text.Encoding]::UTF8.GetByteCount($texto.Substring(0, $fin + 1))
    return $texto.Substring(0, $fin).Split("`n") | Where-Object { $_.Trim() }
}

while ($true) {
    foreach ($l in Leer $resultados) {
        try { $x = $l.TrimStart([char]0xFEFF) | ConvertFrom-Json } catch { continue }
        if (-not $x.texto) { continue }
        $hora = (Get-Date "1970-01-01").AddSeconds($x.t).ToLocalTime().ToString("HH:mm:ss")
        $quien = if ($x.jugador -eq "Tu") { "Ты" } else { $x.jugador }
        $texto = if ($x.texto.Length -gt 140) { $x.texto.Substring(0, 140) + "..." } else { $x.texto }
        Write-Host "$hora  " -NoNewline -ForegroundColor DarkGray
        Write-Host "$($quien):  " -NoNewline -ForegroundColor Green
        Write-Host $texto -ForegroundColor $(if ($x.guardada) { "White" } else { "DarkGray" })
        if ($x.respuestas) {
            $r = $x.respuestas[0]
            Write-Host "           (если к месту, ответит $($r.voz): `"$($r.texto)`")" -ForegroundColor DarkCyan
        }
    }
    foreach ($l in Leer $eventos) {
        try { $e = $l.TrimStart([char]0xFEFF) | ConvertFrom-Json } catch { continue }
        $tipo = ([string]$e.tipo).Trim()
        if ($tipo -eq "bracken") { continue }  # слишком много: только когда злится
        $hora = (Get-Date "1970-01-01").AddSeconds($e.t).ToLocalTime().ToString("HH:mm:ss")
        $que = $textos[$tipo]
        if (-not $que) { $que = $tipo }
        $bicho = Traducir $e.otro
        $det = Traducir $e.detalle

        if ($tipo -eq "muerte") {
            $causa = if ($bicho) { $bicho } else { $det }
            $partes = @("УМИРАЕТ", $e.jugador, $(if ($causa) { "($causa)" }))
        } elseif ($tipo -eq "invocacion") {
            $partes = @($e.jugador, "призывает:", $det)
        } elseif ($tipo -eq "respuesta") {
            $partes = @($e.otro, $que, $e.jugador)
        } elseif ($tipo -eq "solo") {
            $partes = @($e.jugador, $que, $e.otro)
        } elseif ($tipo -eq "ultimas") {
            $partes = @($que, $e.jugador, $(if ($det) { "($det)" }))
        } elseif ($tipo -eq "imita") {
            $partes = @($que, $e.jugador, $det)
        } else {
            $partes = @($e.otro, $que, $e.jugador, $det)
        }
        $partes = $partes | Where-Object { $_ }

        Write-Host "$hora  " -NoNewline -ForegroundColor DarkGray
        Write-Host ("   > >  " + ($partes -join " ")) -ForegroundColor $(if ($tipo -eq "muerte") { "Red" } else { "Yellow" })
    }
    Start-Sleep -Milliseconds 700
}