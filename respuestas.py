"""Короткие ответы: вырезает из любой записи кусочки, которые годятся для ответов
("Да.", "Я тут!", "Иду", "Слышу тебя"...) и сохраняет их отдельно, чтобы мод мог
отвечать на "кто-нибудь есть?", "где ты?", "ты меня слышишь?"...
Годится только кусок, который является целой фразой (между знаками препинания или в начале/конце).
Каждый вырезанный кусок снова прогоняется через faster-whisper и сохраняется только если понято ожидаемое.
Лежат в Centralizado/Respuestas/<игрок>/<тип>__<имя>.wav (двери и рации) и .opus (монстры),
со списком в Centralizado/Respuestas/indice.json.

ВАЖНО ПРО НОРМАЛИЗАЦИЮ: текст приходит уже обработанным normalizar() из mirage_voces:
"й"->"и", "ё"->"е", пунктуация убрана. Таблицы ниже написаны по-человечески,
но перед сравнением нормализуются автоматически (_tipos_norm и т.д.).
ВАЖНО ПРО ПОКРЫТИЕ (v3): найденная фраза должна СОСТАВЛЯТЬ кусок (слов в фразе >= слов в куске - 1),
иначе "Ну здесь тупик" становилось ответом "я тут", а "Реактор точно надо забрать" — ответом "да".
"""
import json
import os
import re
import subprocess

# Тип ответа -> фразы, которые его формируют.
TIPOS = {
    "aqui": [
        "я тут", "тут я", "здесь", "я здесь", "я на месте", "на месте",
        "я рядом", "рядом", "я внизу", "внизу", "я наверху", "наверху",
        "я внутри", "внутри", "я снаружи", "снаружи", "я все еще тут",
        "все еще тут", "остаюсь тут", "стою тут", "сижу тут",
        "я еще тут", "я с вами", "иду к вам", "ща подойду", "щас буду",
        "сейчас буду", "скоро буду", "это я", "я тута", "тута", "я тут же",
        "я рядом с тобой", "я рядом с вами", "на месте я",
    ],
    "oigo": [
        "слышу", "слышу тебя", "слышу вас", "тебя слышно", "вас слышно",
        "слышу хорошо", "хорошо слышу", "да слышу", "слышим", "громко и четко",
        "прием", "приём", "на связи", "слышимость хорошая", "все слышу", "копирую",
        "слушаю", "слушаем", "хорошо слышно", "нормально слышно", "слышу отлично",
    ],
    "hola": [
        "привет", "здарова", "хай", "хей", "здорово", "салют", "йо",
        "ку", "здравствуйте", "добрый день", "добрый вечер", "доброе утро", "чего",
        "приветик", "даров", "дарова", "прив", "красава", "красавчик", "молодец", "умничка",
        "пока", "до свидания",
        "спасибо", "благодарю", "пожалуйста", "пасиб", "спс",
    ],
    "bien": [
        "я в норме", "все нормально", "нормально", "живой", "жива", "жив",
        "цел", "цела", "в порядке", "все хорошо", "не ранен", "здоров",
        "дышу", "на ногах", "стою",
        "все заебись", "все путем", "все пучком", "я в порядке", "я норм",
        "все норм", "норм", "целы", "заебись", "порядок",
        "вайб", "все ништяк", "нормалек", "более менее", "держимся", "пока жив",
    ],
    "voy": [
        "иду", "уже иду", "сейчас буду", "бегу", "уже бегу", "подхожу",
        "подбегаю", "лечу", "скоро буду", "через секунду", "минуточку",
        "подожди", "погоди", "секунду", "момент", "выдвигаюсь", "двигаю",
        "уже близко", "почти пришел", "подтягиваюсь",
        "ща буду", "щас буду", "почти там", "почти тут", "на подходе", "уже рядом",
    ],
    "si": [
        "да", "ага", "угу", "ок", "окей", "ладно", "хорошо", "понял",
        "принял", "точно", "верно", "конечно", "разумеется", "без проблем",
        "ясно", "так точно", "есть", "будет сделано", "само собой",
        "да да да", "норм", "лады", "добро", "принято", "ок-ок",
    ],
    "grito": [
        "блять", "блядь", "сука", "пиздец", "пизда", "нахуй", "хуйня", "ёбаный", "ебаный",
        "охуеть", "заебал", "ебать", "епт", "нихуя", "нахуя", "уебали",
        "раскрошил", "сдохли", "умерли", "двести", "200", "иди нахуй",
        "пошел нахуй", "отъебись", "нихуя себе", "ох", "ой", "ах", "ух",
        "фу", "блин", "бля", "пиздос", "аааа", "оооо", "уууу",
        "нет нет нет", "ой ой ой", "ай ай ай",
        "быстро", "бегом", "беги", "уходи", "съебись", "вали",
        "пидор", "мудак", "мразь", "залупа", "долбаёб", "господи", "боже", "мама",
    ],
}

# Фразы, которые НЕ должны считаться прощанием, даже если содержат "пока"
NO_DESPEDIDA = {"пока что", "пока не", "пока ещё", "пока еще", "пока нет",
                "пока мы", "пока вы", "пока они", "пока буду"}

# Whitelist коротких однозначных ответов, СРАЗУ с типом.
# Раньше тип присваивался тремя копиями цепочки if/elif, и candidatos его вообще не видел —
# из-за этого "Нет", "Тихо", "Стой", "Помоги", "хаха" никогда не вырезались.
WHITELIST_TIPOS = {
    "si": {"да", "ага", "угу", "ок", "окей", "ладно", "хорошо", "понял", "принял", "нет", "лады", "принято"},
    "hola": {"привет", "здарова", "здорово", "пока", "хай", "ку", "даров",
             "спасибо", "благодарю", "пожалуйста", "пасиб", "спс",
             "хаха", "хахаха", "лол", "кек", "ахаха", "ржу", "смешно"},
    "grito": {"блять", "блядь", "сука", "пиздец", "нахуй", "ох", "ой", "ах", "ух",
              "фу", "блин", "бля", "пиздос", "охуеть", "нихуя", "нахуя",
              "аааа", "ааа", "200", "двести", "пидор", "мудак", "мразь", "господи", "боже"},
    "voy": {"тихо", "молчи", "стой", "стоп", "беги", "бежим", "иди", "пошли", "го", "погнали"},
    "bien": {"труп", "мертв", "умер", "сдох", "живой", "жив"},
    "aqui": {"где", "кто", "что", "чё", "как", "внимание", "осторожно", "сзади",
             "помоги", "помогите", "спаси", "это я"},
    "oigo": {"слышал", "слышу", "вижу", "не вижу"},
}

# Совместимость: плоский набор, как раньше.
CORTAS_WHITELIST = {w for grupo in WHITELIST_TIPOS.values() for w in grupo}

# Одиночные вопросительные слова не должны становиться "ответами".
PREGUNTAS_SUELTAS = {"где", "кто", "что", "чё", "че", "как", "когда", "почему", "зачем", "куда"}

# Фильтр искажений Whisper.
# ВНИМАНИЕ: "вечер" убран — он ломал "добрый вечер" из TIPOS["hola"].
DISTORSIONES = re.compile(
    r"\b(узи|бахуй|прохлад|уцар|аминь|остаток|подарка|рассинхрон|"
    r"затамызаде|дубз|пиздим|неслам|эбану|кроксон|маши|пейде|голубой|"
    r"анальные\s+мячики|дохи|съебешься|найтивижон|меноры|"
    r"узи\s+махн|блять\s+клоксон|клоксон\s+наш|"
    r"я\s+не\s+голубой|не\s+голубой)\b",
    re.IGNORECASE
)

# Фильтр мусора (субтитры, описания предметов)
BASURA_RESPUESTAS = re.compile(
    r"\b(субтитры\s+(сделал|создавал|от)|редактор\s+субтитров|продолжение\s+следует|"
    r"небольшая\s+доработка|оптимизирующ|сжатие\s+текста|транслятор|"
    r"дима\s*torzok|dima\s*torzok)\b",
    re.IGNORECASE
)

MAX_POR_TIPO = 12
FIN_DE_FRASE = re.compile(r"[,.!?;:…]$")
# Отрицание прямо перед найденной фразой: "я не живой", "он не в порядке"
NEGACION = re.compile(r"\bне\s+(\w+\s+){0,2}$")

_NORM_FN = None
_TIPOS_NORM = None
_NO_DESP_NORM = None
_WL_NORM = None


def _norm():
    """normalizar из mirage_voces (отложенный импорт против циклического)."""
    global _NORM_FN
    if _NORM_FN is None:
        try:
            from mirage_voces import normalizar as f
        except ImportError:
            import unicodedata

            def f(texto):
                texto = unicodedata.normalize("NFD", texto.lower())
                texto = "".join(c for c in texto if unicodedata.category(c) != "Mn")
                return re.sub(r"\s+", " ", re.sub(r"[^a-zа-яё0-9ñ ]", " ", texto)).strip()
        _NORM_FN = f
    return _NORM_FN


def _tipos_norm():
    global _TIPOS_NORM
    if _TIPOS_NORM is None:
        n = _norm()
        _TIPOS_NORM = {t: [n(f) for f in fs] for t, fs in TIPOS.items()}
    return _TIPOS_NORM


def _no_desp_norm():
    global _NO_DESP_NORM
    if _NO_DESP_NORM is None:
        n = _norm()
        _NO_DESP_NORM = {n(x) for x in NO_DESPEDIDA}
    return _NO_DESP_NORM


def _wl_norm():
    global _WL_NORM
    if _WL_NORM is None:
        n = _norm()
        _WL_NORM = {n(w): t for t, grupo in WHITELIST_TIPOS.items() for w in grupo}
    return _WL_NORM


def colapsar(norm):
    """'да да да' -> 'да'; 'ладно ладно' -> 'ладно' (повторы не меняют смысл)."""
    out = []
    for w in norm.split():
        if not out or out[-1] != w:
            out.append(w)
    return " ".join(out)


def tipo_corto(norm):
    """Тип одиночного короткого ответа из whitelist (с учётом нормализации)."""
    wl = _wl_norm()
    n = colapsar(norm).strip()
    return wl.get(n) or wl.get(n.rstrip("?"))


def tipo_de(norm):
    """Определяет тип фразы по словарю TIPOS.
    Ищет с границами слов: 'чего' НЕ матчится внутри 'ничего'.
    v3: правило ПОКРЫТИЯ — фраза должна составлять кусок, а не сидеть внутри длинного предложения.
    Отрицания ("не живой") и "пока что" не ломают всю фразу."""
    n = colapsar(norm)
    tipos = _tipos_norm()
    for tipo, frases in tipos.items():
        if n in frases:
            return tipo
    palabras_n = n.split()
    for tipo, frases in tipos.items():
        for f in frases:
            m = re.search(r"(?<![a-zа-яё])" + re.escape(f) + r"(?![a-zа-яё])", n)
            if not m:
                continue
            # ПОКРЫТИЕ: "здесь" внутри "ну здесь тупик" больше не считается ответом.
            if len(f.split()) < len(palabras_n) - 1:
                continue
            if f == "пока":
                # "пока что / пока не" — не прощание, но остальная фраза может быть ответом
                if any(exc in n for exc in _no_desp_norm()):
                    continue
                if not re.search(r"пока\s*(!|\.|$)", n):
                    continue
            # "я не живой" — это не "живой"
            if NEGACION.search(n[:m.start()]):
                continue
            return tipo
    return None


def tipo_respuesta(norm):
    """Единая точка: словарь TIPOS, а если не нашлось — whitelist коротких ответов.
    Именно её использует candidatos, иначе "Нет"/"Тихо"/"Помоги" не вырезаются."""
    return tipo_de(norm) or tipo_corto(norm)


def tipo_texto(crudo, normalizar):
    """Тип целого текста ("Ладно, ладно, уже иду." -> voy): каждый кусок между знаками
    должен быть ответом, и максимум одного типа кроме "si"."""
    trozos = [t for t in re.split(r"[,.!;:…]+", crudo) if normalizar(t)]
    tipos = set()
    for t in trozos:
        n = normalizar(t).strip()
        # ФИЛЬТР ИСКАЖЕНИЙ: если слово похоже на искажение Whisper — отбрасываем
        if DISTORSIONES.search(n):
            return None
        tipo = tipo_respuesta(n)
        if tipo is None or ("?" in t and tipo != "hola"):
            return None
        tipos.add(tipo)
    otros = tipos - {"si"}
    if len(otros) > 1:
        return None
    return next(iter(otros)) if otros else ("si" if tipos else None)


def clausulas(palabras, normalizar):
    """Разбивает слова от Whisper на фразы по знакам препинания."""
    actual, todas = [], []
    for w in palabras:
        actual.append(w)
        if FIN_DE_FRASE.search(w["word"].strip()):
            todas.append(actual)
            actual = []
    if actual:
        todas.append(actual)
    res = []
    for c in todas:
        crudo = " ".join(w["word"] for w in c)
        n = normalizar(crudo)
        # "?Я тут?" — не ответ (а "?Привет?" — годится: страшнее)
        if "?" in crudo and tipo_respuesta(n) != "hola":
            n = "?"
        res.append((c, n))
    return res


def candidatos(palabras, normalizar):
    """Куски, которые являются полным ответом. Склеиваются идущие подряд ("Да, да, я тут")."""
    cl = clausulas(palabras, normalizar)
    res, i = [], 0
    while i < len(cl):
        if cl[i][1] in PREGUNTAS_SUELTAS:
            i += 1
            continue
        tipo = tipo_respuesta(cl[i][1])
        if not tipo:
            i += 1
            continue
        trozo, textos, j = list(cl[i][0]), [cl[i][1]], i + 1
        # Увеличен лимит склейки с 3 до 4 кусков
        while j < len(cl) and j - i < 4:
            if cl[j][1] in PREGUNTAS_SUELTAS:
                break
            t2 = tipo_respuesta(cl[j][1])
            if not t2 or (t2 != tipo and "si" not in (tipo, t2)):
                break
            if tipo == "si":
                tipo = t2  # "Да, я тут" — больше чем просто "да"
            trozo += cl[j][0]
            textos.append(cl[j][1])
            j += 1
        res.append((i, j, tipo, trozo, " ".join(textos)))
        i = j
    return res, cl


def candidatos_nombre(palabras, normalizar, quien):
    """Куски, которые являются только именем ("Лео!", "Макс, Макс", "Эй, Аня"):
    годятся чтобы шепнуть имя тому, кто остался один.
    quien(norm) возвращает игрока, если фраза — только его имя."""
    cl = clausulas(palabras, normalizar)
    res, i = [], 0
    while i < len(cl):
        steam = quien(cl[i][1]) if cl[i][1] != "?" else None
        crudo = " ".join(w["word"] for w in cl[i][0])
        if steam is None and "?" in crudo:
            steam = quien(normalizar(crudo))  # "?Лео?" тоже годится
        if not steam:
            i += 1
            continue
        trozo, textos, j = list(cl[i][0]), [normalizar(crudo)], i + 1
        while j < len(cl) and j - i < 3:
            crudo2 = " ".join(w["word"] for w in cl[j][0])
            if quien(normalizar(crudo2)) != steam:
                break
            trozo += cl[j][0]
            textos.append(normalizar(crudo2))
            j += 1
        res.append((i, j, steam, trozo, " ".join(textos)))
        i = j
    return res, cl


def cargar_audio(ruta, sr):
    import numpy as np
    out = subprocess.run(
        ["ffmpeg", "-nostdin", "-loglevel", "fatal", "-i", ruta,
         "-f", "s16le", "-ac", "1", "-ar", str(sr), "-"],
        capture_output=True
    ).stdout
    return np.frombuffer(out, np.int16).astype(np.float32) / 32768.0


def guardar_wav(ruta, audio, sr):
    import wave
    import numpy as np
    with wave.open(ruta, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())


class Respuestas:
    def __init__(self, curador):
        self.c = curador
        self.raiz = os.path.join(curador.central, "Respuestas")
        self.ruta_indice = os.path.join(self.raiz, "indice.json")
        try:
            with open(self.ruta_indice, encoding="utf-8-sig") as f:
                self.indice = json.load(f)
        except (OSError, ValueError):
            self.indice = {}

    def guardar(self):
        if self.c.simular:
            return
        os.makedirs(self.raiz, exist_ok=True)
        tmp = self.ruta_indice + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.indice, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.ruta_indice)
        # Для мода (который не читает JSON-словари): "игрок/файл|ИмяSteam" каждого отдельного имени.
        with open(os.path.join(self.raiz, "nombres.txt"), "w", encoding="utf-8") as f:
            for clave, items in self.indice.items():
                for archivo, e in items.items():
                    if e.get("tipo") == "nombre" and e.get("a"):
                        f.write(f"{clave}/{archivo}|{e['a']}\n")

    def extraer(self, clave, ruta, t, base, solo_nombres=False):
        """Вырезает ответы из уже транскрибированной записи (t["palabras"]). Возвращает сколько сохранил."""
        palabras = t.get("palabras") or []
        if not palabras or self.c.simular:
            return 0
        from mirage_voces import normalizar
        trozos, cl = candidatos(palabras, normalizar)
        trozos = [] if solo_nombres else trozos
        nombres, _ = candidatos_nombre(palabras, normalizar, self.c.nombre_solo)
        trozos = [(i, j, t, ws, x, None, f"{base}_{n}") for n, (i, j, t, ws, x) in enumerate(trozos)]
        trozos += [(i, j, "nombre", ws, x, steam, f"{base}_n{n}") for n, (i, j, steam, ws, x) in enumerate(nombres)]
        audio = None
        guardadas = 0
        for i, j, tipo, ws, texto, steam, nombre in trozos:
            if not ws:
                continue
            prob = sum(w.get("probability", 0) for w in ws) / len(ws)
            if prob < 0.5:
                continue
            # Небольшой запас, не задевая слово до и после.
            ini, fin = ws[0]["start"] - 0.12, ws[-1]["end"] + 0.22
            if i > 0:
                ini = max(ini, cl[i - 1][0][-1]["end"] + 0.02)
            if j < len(cl):
                fin = min(fin, cl[j][0][0]["start"] - 0.02)
            # Расширен допуск: от 0.2с до 4.0с (было 0.25-3.0)
            if fin - ini < 0.2 or fin - ini > 4.0:
                continue
            if audio is None:
                audio = cargar_audio(ruta, 48000)
                if len(audio) == 0:
                    return 0
            if self._guardar_trozo(clave, tipo, texto, prob, audio, ini, fin, nombre, steam):
                guardadas += 1
        if guardadas:
            self._limitar(clave)
            self.guardar()
        return guardadas

    def _guardar_trozo(self, clave, tipo, texto, prob, audio, ini, fin, nombre, steam=None):
        """Сохраняет вырез под ЕГО фактическим типом (а не под типом-родителем).
        Это лечит: "Спасибо"→grito, "Ну да"→grito, "У меня ничего нету"→hola."""
        import numpy as np
        from mirage_voces import FFMPEG_OPUS, normalizar
        sr = 48000
        a, b = max(0, int(ini * sr)), min(len(audio), int(fin * sr))
        trozo = audio[a:b].copy()
        if len(trozo) < sr * 0.15:
            return False
        # Короткие фейды (без щелчков) и громкость как у остальных фраз.
        f_in = min(len(trozo) // 4, int(0.015 * sr))
        f_out = min(len(trozo) // 4, int(0.04 * sr))
        trozo[:f_in] *= np.linspace(0, 1, f_in)
        trozo[-f_out:] *= np.linspace(1, 0, f_out)
        rms = float(np.sqrt(np.mean(trozo ** 2))) or 1e-6
        trozo *= min(0.12 / rms, 0.95 / (float(np.abs(trozo).max()) or 1e-6))
        carpeta = os.path.join(self.raiz, clave)
        os.makedirs(carpeta, exist_ok=True)

        # === Общее начало: запись WAV и транскрипция через faster-whisper ===
        tmp48 = os.path.join(carpeta, nombre + ".tmp48.wav")
        guardar_wav(tmp48, trozo, sr)
        try:
            # === Передаём numpy-массив вместо пути, чтобы обойти av.open() ===
            # Если librosa не установлена — ресемплим сами (48000 / 3 = 16000).
            try:
                import librosa
                audio_arr, _ = librosa.load(tmp48, sr=16000, mono=True)
            except ImportError:
                k = len(trozo) // 3
                audio_arr = trozo[:k * 3].reshape(-1, 3).mean(axis=1).astype(np.float32)

            modelo = self.c._whisper()
            segments, info = modelo.transcribe(
                audio_arr,
                language=self.c.cfg["idioma"],
                beam_size=1,
                temperature=0.0,
                vad_filter=False,
                condition_on_previous_text=False,
            )
            texto_parts = [s.text.strip() for s in segments]
            oido = " ".join(texto_parts).strip()

            # Фильтр мусора (субтитры, описания предметов)
            if BASURA_RESPUESTAS.search(normalizar(oido)):
                print(f"    вырез \"{texto}\" — мусор (\"{oido}\"): отброшен")
                return False

            # ФИЛЬТР ИСКАЖЕНИЙ: если распознанное похоже на искажение — отбрасываем
            if DISTORSIONES.search(normalizar(oido)):
                print(f"    вырез \"{texto}\" — искажение (\"{oido}\"): отброшен")
                return False

            # === Определяем фактический тип выреза ===
            if tipo == "nombre":
                # ИСПРАВЛЕНО: раньше ok_texto считался, но не проверялся —
                # в библиотеку попадали имена, которые Whisper услышал иначе.
                ok_texto = self.c.nombre_solo(normalizar(oido)) == steam
                if not ok_texto:
                    print(f"    вырез \"{texto}\" имя не подтвердилось (\"{oido}\"): отброшен")
                    return False
                tipo_final = "nombre"
            else:
                t2 = tipo_texto(oido, normalizar)
                if t2 is None:
                    # Одиночное короткое слово из whitelist: тип берём из whitelist, не из родителя.
                    t2 = tipo_corto(normalizar(oido))
                    if t2 is None:
                        print(f"    вырез \"{texto}\" плохо понимается (\"{oido}\"): отброшен")
                        return False
                tipo_final = t2
                # Если фактический тип выреза вообще не совпадает с родителем и это не si-склейка — отбрасываем шум
                if tipo_final != tipo and tipo_final != "si" and tipo != "si":
                    print(f"    вырез \"{texto}\" сменил тип на {tipo_final}: отброшен")
                    return False

            # Архивируем под фактическим типом
            archivo_final = f"{tipo_final}__{nombre}"
            wav16 = os.path.join(carpeta, archivo_final + ".wav")
            opus = os.path.join(carpeta, archivo_final + ".opus")
            ok = subprocess.run(
                ["ffmpeg", "-nostdin", "-y", "-loglevel", "fatal", "-i", tmp48] + FFMPEG_OPUS + ["-f", "ogg", opus]
            ).returncode == 0
            ok = ok and subprocess.run(
                ["ffmpeg", "-nostdin", "-y", "-loglevel", "fatal", "-i", tmp48, "-ac", "1", "-ar", "16000",
                 "-c:a", "pcm_s16le", "-f", "wav", wav16]
            ).returncode == 0
            if not ok:
                return False
        finally:
            if os.path.exists(tmp48):
                os.remove(tmp48)
        entrada = {"tipo": tipo_final, "texto": oido, "prob": round(prob, 3)}
        if steam:
            entrada["a"] = steam
        self.indice.setdefault(clave, {})[archivo_final] = entrada
        print(f"    + {'имя ' + steam if steam else 'ответ ' + repr(tipo_final)}: \"{oido}\"")
        return True

    def _limitar(self, clave):
        """Максимум MAX_POR_TIPO на тип и игрока: остаются те, что лучше всего понимаются."""
        por_tipo = {}
        for archivo, e in self.indice.get(clave, {}).items():
            # Имена считаются отдельно для каждого названного человека.
            por_tipo.setdefault((e.get("tipo"), e.get("a")), []).append((e.get("prob", 0.0), archivo))
        for lista in por_tipo.values():
            for _, archivo in sorted(lista, reverse=True)[MAX_POR_TIPO:]:
                for ext in (".wav", ".opus"):
                    p = os.path.join(self.raiz, clave, archivo + ext)
                    if os.path.exists(p):
                        os.remove(p)
                del self.indice[clave][archivo]

    def resumen(self, nombre_de):
        """Строки для resumen.txt: какие ответы есть у каждого и каких не хватает."""
        lineas = []
        for clave in sorted(self.indice, key=nombre_de):
            items = self.indice[clave]
            if not items:
                continue
            lineas.append(f"######## Короткие ответы {nombre_de(clave)} ({len(items)}) ########")
            por_tipo = {}
            for e in items.values():
                t = e.get("tipo")
                txt = e.get("texto", "")
                if t == "nombre":
                    por_tipo.setdefault("nombres", []).append(f"{txt} ({e.get('a')})")
                elif t:
                    por_tipo.setdefault(t, []).append(txt)
            for tipo in list(TIPOS) + ["nombres"]:
                if tipo in por_tipo:
                    lineas.append(f"  {tipo}: " + " | ".join(f"\"{t}\"" for t in por_tipo[tipo]))
            faltan = [t for t in TIPOS if t not in por_tipo]
            if faltan:
                lineas.append(f"  (не хватает: {', '.join(faltan)})")
            lineas.append("")
        return lineas