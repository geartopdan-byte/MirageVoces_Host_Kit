"""Голоса для монстра: Бракен говорит ТВОИМ голосом в зависимости от того, что делает.
Положите аудио в Mirage/Importar/Bracken/<момент>/ (или прямо в Importar/Bracken/ с названием
момента в начале имени файла, например "погоня 1.m4a"). Моменты:
acecho       следит сзади, когда вы его не видите (шепот)
pillado      вы его увидели, и он прячется
persecucion  злится и бежит за вами
muerte       убивает вас
arrastre     утаскивает ваш труп
Короткое аудио (до 8 с) — одна фраза; длинное с несколькими фразами, разделёнными тишиной,
разрезается автоматически.
Результат сохраняется в Centralizado/Monstruos/Bracken/<момент>/*.wav (16 кГц); мод берёт оттуда.
"""
import os
import re
import subprocess

# Русские алиасы: папку можно назвать "Бракен" — раньше она молча игнорировалась.
MONSTRUOS = {"bracken": "Bracken", "бракен": "Bracken", "braken": "Bracken"}

# Служебные папки внутри Importar, про которые не надо предупреждать.
SERVICIO = {"hechos", "hecho", "importado", "готово"}

# Ключи остаются на испанском (используются для путей в Centralizado/Monstruos/),
# но значения теперь включают русские слова — можно называть папки в Importar по-русски.
MOMENTOS = {
    "acecho": ["acecho", "acechar", "seguimiento", "sigilo", "susurro", "susurros",
               "слежка", "следит", "крадется", "шепот", "тишина", "подкрадывается",
               "прячется", "наблюдает", "дышит"],
    "pillado": ["pillado", "pillar", "visto", "descubierto", "huida",
                "замечен", "увидел", "спрятался", "скрылся", "убежал",
                "исчез", "пропал", "спрыгнул"],
    "persecucion": ["persecucion", "perseguir", "enfadado", "enfado", "ataque", "caza",
                    "погоня", "преследует", "злится", "атакует", "охота", "бежит",
                    "гонится", "нападает", "ярость", "агрессия"],
    "muerte": ["muerte", "matar", "asesinato", "mata", "kill",
               "смерть", "убил", "убивает", "казнь", "килл", "прикончил",
               "задушил", "свернул шею"],
    "arrastre": ["arrastre", "arrastrar", "cadaver", "llevar",
                 "тащит", "волочет", "труп", "несет", "утащил",
                 "уносит", "тянет тело"],
}

# [ИСПРАВЛЕНО] Синхронизирован с mirage_voces.py: добавлены DimaTorzok, магазин, утечки промпта
BASURA_MONSTRUOS = re.compile(
    r"\b(субтитры\s+(сделал|создавал|от|добавил)|редактор\s+субтитров|продолжение\s+следует|"
    r"небольшая\s+доработка|оптимизирующ|сжатие\s+текста|транслятор|"
    r"дима\s*torzok|dima\s*torzok|"
    r"человек\s+кричит\s+от\s+ужаса|человек\s+шепчет\s+тихо|"
    r"игра\s+lethal\s+company|говорят\s+о|их\s+зовут)\b",
    re.IGNORECASE
)


def momento_de(nombre, normalizar):
    """Определяет момент по имени файла или папки."""
    n = normalizar(nombre)
    for momento, palabras in MOMENTOS.items():
        # Точное совпадение
        for p in palabras:
            p_norm = normalizar(p)
            if n == p_norm:
                return momento
        # Совпадение по целым словам (ИСПРАВЛЕНО: добавлена буква "я" в lookahead)
        for p in palabras:
            p_norm = normalizar(p)
            if re.search(r"(?<![a-zа-яё])" + re.escape(p_norm) + r"(?![a-zа-яё])", n):
                return momento
    return None


def trozos_por_silencio(src, minimo=0.4):
    """Находит участки с голосом в аудио, разделённые тишиной >= 0.6 с."""
    try:
        r = subprocess.run(
            ["ffmpeg", "-nostdin", "-i", src, "-af", "silencedetect=noise=-35dB:d=0.6", "-f", "null", "-"],
            capture_output=True, text=True, errors="replace"
        )
    except (FileNotFoundError, OSError):
        # Нет ffmpeg — не роняем импорт, просто нечего резать.
        return []
    dur = re.search(r"Duration: (\d+):(\d+):([\d.]+)", r.stderr)
    total = int(dur.group(1)) * 3600 + int(dur.group(2)) * 60 + float(dur.group(3)) if dur else None
    inicios = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", r.stderr)]
    finales = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)]
    tramos, t = [], 0.0
    # ИСПРАВЛЕНО: защита от отрицательного умножения
    padding = max(0, len(inicios) - len(finales))
    for a, b in zip(inicios, finales + [None] * padding):
        if a - t >= minimo:
            tramos.append((max(0, t - 0.1), a + 0.15))
        t = b if b is not None else (total or a)
    if total and total - t >= minimo:
        tramos.append((max(0, t - 0.1), total))
    return tramos or [(0, total)]


def duracion(src):
    """Длительность аудиофайла в секундах."""
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", src],
            capture_output=True, text=True, timeout=5
        )
        return float(r.stdout.strip())
    except (ValueError, subprocess.TimeoutExpired, FileNotFoundError):
        return None


def importar_monstruos(curador, normalizar):
    """Импортирует аудио из Importar/<Монстр>/... Возвращает {монстр: {момент: кол-во новых фраз}}."""
    hechos = {}
    if not os.path.isdir(curador.imp):
        print(f"  Нет папки Importar: {curador.imp}")
        return hechos
    for carpeta in sorted(os.listdir(curador.imp)):
        monstruo = MONSTRUOS.get(normalizar(carpeta))
        ruta = os.path.join(curador.imp, carpeta)
        if not os.path.isdir(ruta):
            continue
        if not monstruo:
            if normalizar(carpeta) not in SERVICIO:
                print(f"  ПРОПУЩЕНА папка '{carpeta}': не знаю такого монстра. "
                      f"Доступно: {', '.join(sorted(MONSTRUOS))}")
            continue
        archivos = []
        for raiz, _, fs in os.walk(ruta):
            for f in sorted(fs):
                if f.lower().endswith((".wav", ".mp3", ".m4a", ".ogg", ".opus", ".flac", ".aac", ".webm")):
                    sub = os.path.relpath(raiz, ruta)
                    momento = momento_de(sub, normalizar) if sub != "." else None
                    archivos.append((os.path.join(raiz, f), momento or momento_de(os.path.splitext(f)[0], normalizar)))
        for src, momento in archivos:
            rel = os.path.relpath(src, curador.imp)

            # Проверка на мусор
            if BASURA_MONSTRUOS.search(normalizar(os.path.basename(src))):
                print(f"  ПРОПУЩЕН (мусор): {rel}")
                continue

            # Проверка длительности
            dur = duracion(src)
            if dur is None or dur < 0.3:
                print(f"  ПРОПУЩЕН (слишком короткий или не читается): {rel}")
                continue

            if momento is None:
                print(f"ВНИМАНИЕ! {rel}: не могу определить момент. Положите его в папку "
                      f"({', '.join(MOMENTOS)}) внутри Importar\\{carpeta}.")
                continue
            destino = os.path.join(curador.central, "Monstruos", monstruo, momento)
            os.makedirs(destino, exist_ok=True)
            base = re.sub(r"[^\w-]", "_", os.path.splitext(os.path.basename(src))[0])
            n = 0
            tramos = trozos_por_silencio(src)
            total = dur
            # Здесь b всегда float (см. trozos_por_silencio), None возможен только
            # в fallback [(0, total)] — его отсекает проверка tramos[0][1].
            if total is not None and total <= 8 and tramos and tramos[0][1] is not None:
                # Короткое аудио — одна фраза (шепот имеет паузы): убираем только тишину по краям.
                tramos = [(max(0, tramos[0][0] - 0.25), min(total, tramos[-1][1] + 0.3))]
            for i, (a, b) in enumerate(tramos):
                if b is not None and b - a > 12:
                    b = a + 12
                dst = os.path.join(destino, f"{base}_{i}.wav")
                # -t (длительность) вместо -to: при входном -ss таймстампы сбрасываются,
                # и -to отсчитывался от точки seek — вырез получался длиннее нужного.
                cmd = ["ffmpeg", "-nostdin", "-y", "-loglevel", "fatal", "-ss", f"{a:.2f}"] + \
                      (["-t", f"{(b - a):.2f}"] if b is not None else []) + \
                      ["-i", src, "-af", "loudnorm=I=-16:TP=-1.5", "-ac", "1", "-ar", "16000",
                       "-c:a", "pcm_s16le", "-f", "wav", dst + ".tmp"]
                if subprocess.run(cmd).returncode == 0:
                    os.replace(dst + ".tmp", dst)
                    n += 1
            print(f"Импортировано {rel} -> {monstruo}/{momento}: {n} фраз(а)")
            if n:
                curador._mover(src, os.path.join(curador.imp, "hechos", rel))
                hechos.setdefault(monstruo, {}).setdefault(momento, 0)
                hechos[monstruo][momento] += n
    return hechos


def resumen_monstruos(curador):
    """Строки для resumen.txt: сколько фраз есть у каждого монстра по моментам."""
    lineas = []
    raiz = os.path.join(curador.central, "Monstruos")
    if not os.path.isdir(raiz):
        return lineas
    for monstruo in sorted(os.listdir(raiz)):
        if not os.path.isdir(os.path.join(raiz, monstruo)):
            continue
        lineas.append(f"######## {monstruo} твоим голосом ########")
        for momento in MOMENTOS:
            d = os.path.join(raiz, monstruo, momento)
            if os.path.isdir(d):
                archivos = [f for f in os.listdir(d) if f.endswith(".wav")]
                n = len(archivos)
                # Показываем общую длительность
                total_dur = sum(duracion(os.path.join(d, f)) or 0 for f in archivos)
                dur_str = f" ({total_dur:.1f}с)" if total_dur > 0 else ""
                lineas.append(f"  {momento:<12} {n} фраз(а){dur_str}" + ("   <- нет записей" if n == 0 else ""))
            else:
                lineas.append(f"  {momento:<12} 0 фраз(а)   <- нет записей")
        lineas.append("")
    return lineas