"""Mirage Voces: обрабатывает записи Mirage через faster-whisper.
Источники (все в <игра>/Mirage):
  Твой голос: Recording/*.opus — то, что Mirage проигрывает, когда тебя имитируют.
  Голоса друзей: Centralizado/Entrantes/<steamId>/*.wav — записывает мод MirageVoces
    на ПК хоста. Хорошие фразы конвертируются в Centralizado/Activas/<steamId>/*.opus,
    и мод использует их, когда монстр имитирует этого друга.
Для каждой новой записи:
  Транскрибирует через faster-whisper (локально, без интернета, в 3-4 раза быстрее openai-whisper).
  Классифицирует (имя, помощь, зов, следуй, предупреждение, лут, корабль, смех...).
  Если полезна — оставляет активной; если мусор — удаляет (чтобы не тратить диск).
  Вырезает короткие ответы ("Да", "Я тут", "Иду"...) из сохранённых, чтобы
    монстры могли отвечать на вопросы (см. respuestas.py).
  Сохраняет копию полезных в Biblioteca/<игрок>/<категория>/, с индексом и сводкой.
Также импортирует аудио из Mirage/Importar как твои фразы, и из Mirage/Importar/Bracken
  — фразы Бракена твоим голосом (см. monstruos.py).
Использование:   python mirage_voces.py [--simular] [--config путь] [--recalibrar]

ВАЖНО ПРО normalizar(): NFD + удаление Mn превращает "й"->"и" и "ё"->"е".
Поэтому все шаблоны ниже пишутся как [йи] / е — иначе они никогда не срабатывают.
Сам normalizar не меняем: от него зависят сохранённые индексы и три других модуля.
"""
import argparse
import datetime as dt
import itertools
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import time
import unicodedata
import warnings
from functools import lru_cache

import numpy as np

from monstruos import MONSTRUOS, importar_monstruos, resumen_monstruos
from respuestas import Respuestas

warnings.filterwarnings("ignore")

AQUI = os.path.dirname(os.path.abspath(__file__))
EXT_IMPORT = (".wav", ".mp3", ".m4a", ".ogg", ".opus", ".flac", ".aac", ".webm")
FFMPEG_OPUS = ["-ac", "1", "-ar", "48000", "-c:a", "libopus", "-b:a", "24k", "-frame_duration", "20"]

# Значения по умолчанию: отсутствие ключа в config.json больше не роняет программу.
CFG_DEFAULTS = {
    "idioma": "ru",
    "modelo_whisper": "small",
    "modelo_whisper_cpu": "base",
    "beam_size": 5,
    "beam_size_vivo": 1,
    "duracion_minima_seg": 0.35,
    "duracion_maxima_seg": 30.0,
    "max_grabaciones_activas": 800,
    "categorias": {},
    "frases_basura": [],
    "nombres_amigos": [],
    "alias_amigos": {},
    "mi_nombre_steam": "",
    "restaurar_biblioteca": True,
    "voz_rara": {"probabilidad": 0, "efectos": {}},
}

# === СЛОВАРЬ ЧАСТЫХ ОШИБОК WHISPER ===
# Убраны правила, которые портили НОРМАЛЬНУЮ русскую речь:
#   "Дай" -> "Да"      (ломало "Дай ключ" -> "Да ключ")
#   "Николай" -> "ну"  (ломало обычное имя)
#   "Дорогие" -> "Да"  (ломало "дорогие друзья")
#   "Ай!" -> "Ага!"    (вскрик боли превращался в согласие)
#   blanket "скрой" -> "открой" (инвертировало смысл команды)
CORRECCIONES = [
    # --- Утечки промпта (агрессивный фильтр) ---
    (r"^Продолжение следует\.?$", "", True),
    (r"^Продолжение следует\.\.\.$", "", True),
    (r"^Человек кричит от ужаса\.?$", "", True),
    (r"^Человек шепчет тихо\.?$", "", True),
    (r"^Игра Lethal Company\.?$", "", True),
    (r"^Говорят о:.*$", "", True),
    (r"^Их зовут:.*$", "", True),
    (r".*Продолжение следует.*", "", True),
    (r".*Человек кричит от ужаса.*", "", True),
    (r".*Человек шепчет тихо.*", "", True),

    # --- Субтитры/магазин ---
    (r"^Субтитры (сделал|создавал|добавил).*", "", True),
    (r".*DimaTorzok.*", "", True),
    (r".*субтитр.*", "", True),

    # --- Короткие вырезы (из лога) ---
    (r"\bИ, конечно\b", "Да", True),
    (r"\bБест\b", "Да", True),
    (r"\bОрдин\b", "погоди", True),
    (r"\bСышен\b", "слышу", True),
    (r"\bСышен\?\b", "слышу?", True),
    # Свои искажения имён можно дописать здесь: (r"\bКак_слышит\b", "Как_правильно", True),
    (r"\bВодорова\b", "Здорово", True),
    (r"\bролл облако\b", "Здорово", True),
    (r"\bВеркально\b", "вертикально", True),
    (r"\bКотово\b", "готово", True),
    (r"\bс улицами\b", "с улицы", True),

    # --- Конфликт "открой/скрой": только там, где "скрой" бессмысленно ---
    (r"\bскрой\b(?=\s+(дверь|двери|рычаг|выход|ворота|замок|бля|блядь|тихо))", "открой", True),

    # --- Фонетические искажения ---
    (r"\bКустарус\b", "кустарник", True),
    (r"\bкустарус\b", "кустарник", True),
    (r"\bкустарнзе\b", "кустарнике", True),
    (r"\bСударбро\b", "телепорт", True),
    (r"\bСписер\b", "спринтер", True),
    (r"\bХабрет\b", "херобрин", True),
    (r"\bдотинят\b", "догоняют", True),
]


# Шаблоны исправлений компилируются один раз (раньше re.sub компилировал на каждом вызове).
CORRECCIONES_COMPILADAS = [(re.compile(p, re.IGNORECASE) if f else re.compile(p), r)
                           for p, r, f in CORRECCIONES]


def aplicar_correcciones(texto):
    """Применяет словарь исправлений к распознанному тексту."""
    for patron, reemplazo in CORRECCIONES_COMPILADAS:
        texto = patron.sub(reemplazo, texto)
    return texto


def safe_remove(ruta, intentos=3):
    """Удаляет файл с реальными повторными попытками (раньше выходил на первой ошибке)."""
    for i in range(intentos):
        try:
            os.remove(ruta)
            return True
        except FileNotFoundError:
            return True
        except PermissionError:
            if i == intentos - 1:
                print(f"  [внимание] Не удалось удалить {os.path.basename(ruta)} (файл занят)")
                return False
            time.sleep(0.5 * (i + 1))
        except OSError:
            return False
    return False


# Кэш нормализации: функция чистая, вызывается тысячи раз на каждую реплику.
@lru_cache(maxsize=100000)
def normalizar(texto):
    texto = unicodedata.normalize("NFD", texto.lower())
    texto = "".join(c for c in texto if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", re.sub(r"[^a-zа-яё0-9ñ ]", " ", texto)).strip()


# Кэш скомпилированных шаблонов "фраза как отдельное слово" (ключ — нормализованная фраза).
_CONTIENE_RE = {}


def contiene(texto_norm, frase):
    frase_n = normalizar(frase)
    pat = _CONTIENE_RE.get(frase_n)
    if pat is None:
        pat = re.compile(r"(?<![a-zа-яё])" + re.escape(frase_n) + r"(?![a-zа-яё])")
        _CONTIENE_RE[frase_n] = pat
    return pat.search(texto_norm) is not None


# ВНИМАНИЕ: набор сравнивается с УЖЕ нормализованным текстом, поэтому "эй"->"эи" и т.д.
PEGADAS = {"беги", "иди", "стой", "слушай", "слушаи", "эй", "эи", "ой", "ои", "привет",
           "давай", "вперед", "смотри", "жди", "тихо", "бежим", "помоги", "спаси",
           "сюда", "туда", "быстро", "ну", "а", "и", "пошли", "побежали", "прячься",
           "молчи", "осторожно", "брат", "чувак", "парень", "друг"}

META = re.compile(r"\b(mods?|whisper|prueba de voces|pruebas de voces|funciona|funcionar|bots?|discord|configuracion|"
                  r"config|thunderstore|instalar|instalado|servidor|ordenador|micro|microfono|grabando|grabacion|"
                  r"grabar|audios?|programa|script|virus|antivirus|subtitul\w*|suscrib\w*|intensidad|actualiza\w*|"
                  r"descarga\w*|calibr\w*|mirage|"
                  r"настро[йи]к\w*|микрофон\w*|запис\w*|программ\w*|скрипт\w*|дискорд\w*|конфиг\w*|"
                  r"сервер\w*|компьютер\w*|антивирус\w*|калибровк\w*|обнов\w*|скачиван\w*|винду|виндовс|windows|драйвер\w*|переустанов\w*|"
                  r"интенсивност\w*|перевод\w*|русификатор\w*|"
                  r"\b(модификаци\w*|мод|модом|модем|модуль)\b|"
                  r"\b(патч\w*|верси\w*|версиям)\b)", re.IGNORECASE)

DESCRIPCIONES_ITEMS = re.compile(
    r"\b(небольшая\s+доработка|оптимизирующ\w*|сжатие\s+текста|транслятор|сцепление\s+с\s+поверхностью|"
    r"механические\s+руки|беговые\s+кроссовки|шип\w*нные\s+ботинки|увеличение\s+легких|увеличение\s+лёгких|"
    r"записывает\s+все\s+с\s+передач|учебных\s+целей|быстрое\s+шифрование|"
    r"радиосистема|поздравляю\s+тебя\s+наградить|скорость\s+увеличивает|"
    r"инвизи[-\s]?бол|доктор\s+пеппер|пеппер\s+доктор|"
    r"туалетн\w*\s+бумаг|туалетк|шабоход|скоростн\w*\s+шабоход|"
    r"шарик\s+дороже|дороже\s+друзей|жжения)\b",
    re.IGNORECASE
)

# Набор для сравнения с нормализованным текстом: добавлены формы без "й".
CORTAS_UTILES = {
    "да", "нет", "ок", "окей", "ага", "угу", "ладно", "хорошо", "понял", "принял",
    "привет", "здарова", "здорово", "пока", "до свидания",
    "ох", "ой", "ои", "ах", "ух", "фу", "блин", "бля", "сука", "пиздец", "нахуй", "нахуи",
    "тихо", "молчи", "стой", "стоп", "беги", "бежим", "иди", "пошли", "го", "погнали",
    "труп", "мертв", "умер", "сдох", "живой", "жив",
    "где", "кто", "что", "чё", "как", "где?", "кто?", "что?", "чё?", "как?",
    "слышал", "слышу", "вижу", "не вижу",
    "хаха", "хахаха", "лол", "кек", "ахаха", "ржу", "смешно",
    "спасибо", "благодарю", "пожалуйста",
    "внимание", "осторожно", "сзади", "помоги", "помогите", "спаси",
    "я", "мы", "они", "он", "она", "оно",
    "200", "двести", "пиздос", "охуеть", "нихуя", "нахуя",
    "здорово", "здарова", "даров", "хай", "ку",
    "труп-труп", "трупы", "мертвый", "убит",
    "тихо-тихо", "молчать",
    "что случилось", "что там", "че случилось", "чё случилось",
    "пасиб",
    "пусто", "чисто", "никого", "никого нет",
    "это я", "я это",
    "выручай",
    "бегу", "подхожу", "уже иду", "щас буду",
    "иду", "закрыл", "закрыла", "открыл", "готово", "держитесь", "держись", "тише", "пошёл", "пошел",
    "на связи", "прием",
    "погоди", "подожди", "секунду", "момент",
    "валить",
    "лут", "скрап", "хлам", "деньги",
    "фонарь", "фонарик", "рация", "ключ", "дверь", "выход",
    "аааа", "ааа",
    "ржу",
}


def cargar_apodos(ruta=os.path.join(AQUI, "apodos.txt")):
    alias = {}
    try:
        with open(ruta, encoding="utf-8-sig") as f:
            for linea in f:
                linea = linea.strip()
                if not linea or linea.startswith("#") or ":" not in linea:
                    continue
                steam, apodos = linea.rsplit(":", 1)
                for apodo in apodos.split(","):
                    if apodo.strip():
                        alias[apodo.strip()] = steam.strip()
    except OSError:
        pass
    return alias


def nombre_carpeta(texto):
    return re.sub(r'[<>:"/\\|?*]', "_", texto).strip() or "sin_nombre"


def a_opus(src, dst, normalizar_volumen, efecto=None):
    filtros = [f for f in (efecto, "loudnorm=I=-18:TP=-1.5" if normalizar_volumen else None) if f]
    filtro = ["-af", ",".join(filtros)] if filtros else []
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = dst + ".tmp"
    r = subprocess.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "fatal", "-i", src] + filtro
                       + FFMPEG_OPUS + ["-f", "ogg", tmp])
    try:
        if r.returncode != 0:
            return False
        os.replace(tmp, dst)
        return True
    except OSError:
        return False
    finally:
        if os.path.exists(tmp):
            safe_remove(tmp)


# librosa импортируется один раз (раньше — на каждую реплику).
try:
    import librosa as _librosa
except ImportError:
    _librosa = None


def load_audio_faster(ruta, sr=16000):
    """Декодирует аудио в float32. Без librosa — через ffmpeg (та же функция, что в respuestas.py)."""
    if _librosa is None:
        out = subprocess.run(
            ["ffmpeg", "-nostdin", "-loglevel", "fatal", "-i", ruta,
             "-f", "s16le", "-ac", "1", "-ar", str(sr), "-"],
            capture_output=True
        ).stdout
        return np.frombuffer(out, np.int16).astype(np.float32) / 32768.0
    audio, _ = _librosa.load(ruta, sr=sr, mono=True)
    return audio


def normalizar_volumen(audio, objetivo_rms=0.06, ganancia_max=10.0):
    """Поднимает ТИХУЮ речь до целевой громкости перед Whisper (улучшает распознавание на тихих микрофонах).
    Безопасно: только усиливает (громкое не трогает), ограничивает усиление и не допускает клиппинга;
    тишину/шум (rms < 1e-4) не трогает."""
    if audio is None or len(audio) == 0:
        return audio
    rms = float(np.sqrt(np.mean(audio.astype(np.float64) ** 2)))
    if rms < 1e-4 or rms >= objetivo_rms:
        return audio
    peak = float(np.max(np.abs(audio)))
    if peak <= 0:
        return audio
    g = objetivo_rms / rms
    g = min(g, 0.99 / peak, ganancia_max)
    return (audio * g).astype(np.float32)


class Fuente:
    def __init__(self, clave, jugador, origen, ext, activas, convertir):
        self.clave, self.jugador, self.origen, self.ext = clave, jugador, origen, ext
        self.activas = activas
        self.convertir = convertir


class Curador:
    def __init__(self, cfg, simular):
        self.cfg = cfg
        self.simular = simular
        self.base = os.path.join(cfg["carpeta_juego"], "Mirage")
        self.rec = os.path.join(self.base, "Recording")
        self.central = os.path.join(self.base, "Centralizado")
        self.bib = os.path.join(self.base, "Biblioteca")
        self.desc = os.path.join(self.base, "Descartadas")
        self.imp = os.path.join(self.base, "Importar")
        self.ruta_indice = os.path.join(self.bib, "indice.json")
        for d in (self.rec, self.bib, self.imp, os.path.join(self.central, "Entrantes")):
            os.makedirs(d, exist_ok=True)
        self.indice = self._cargar_indice()
        self.modelo = None
        self.cats = {c: [normalizar(p) for p in ps] for c, ps in cfg["categorias"].items()}
        self.basura = [normalizar(p) for p in cfg["frases_basura"]]
        self._firma_jugadores = None
        self._voz_por_norm = None
        self._mencionados_cache = {}
        self._lista_cache = {}
        self.recargar_jugadores()
        self.resp = Respuestas(self)
        self._transcribe_cache = {}
        self._tok_cache = {}

    def recargar_jugadores(self, forzar=False):
        # Пропускаем перечитывание, если jugadores.json и apodos.txt не менялись
        # (в живой сессии вызывается каждые 10 с, хотя состав меняется редко).
        try:
            firma = (os.path.getmtime(os.path.join(self.central, "jugadores.json")),
                     os.path.getmtime(os.path.join(AQUI, "apodos.txt")))
        except OSError:
            firma = None
        if not forzar and firma is not None and getattr(self, "_firma_jugadores", None) == firma:
            return
        self._firma_jugadores = firma
        self.jugadores = self._cargar_jugadores()
        self.alias = dict(self.cfg.get("alias_amigos") or {})
        self.alias.update(cargar_apodos())
        nombres = list(self.cfg.get("nombres_amigos", [])) + list(self.jugadores.values()) + list(self.alias.keys())
        self.nombres = sorted({normalizar(n) for n in nombres if normalizar(n)})
        # Сбрасываем кэши, зависящие от состава игроков.
        self._voz_por_norm = None
        self._mencionados_cache = {}

    en_vivo = False
    dispositivo = "cpu"
    _vocab_cache = (None, None, set())
    _vocab_base = None

    def _cargar_indice(self):
        try:
            with open(self.ruta_indice, encoding="utf-8-sig") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def _guardar_indice(self):
        if self.simular:
            return
        tmp = self.ruta_indice + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.indice, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.ruta_indice)

    def _cargar_jugadores(self):
        try:
            with open(os.path.join(self.central, "jugadores.json"), encoding="utf-8-sig") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def fuentes(self):
        yield Fuente("yo", "Tu", self.rec, ".opus", self.rec, False)
        entrantes = os.path.join(self.central, "Entrantes")
        for sid in sorted(os.listdir(entrantes)):
            if os.path.isdir(os.path.join(entrantes, sid)):
                nombre = nombre_carpeta(self.jugadores.get(sid, sid))
                yield Fuente(sid, nombre, os.path.join(entrantes, sid), ".wav",
                             os.path.join(self.central, "Activas", sid), True)

    def _whisper(self):
        if self.modelo is None:
            from faster_whisper import WhisperModel
            # torch нужен только чтобы узнать про CUDA; без него работаем на CPU.
            try:
                import torch
                hay_cuda = bool(torch.cuda.is_available())
            except Exception:
                hay_cuda = False
            self.dispositivo = "cuda" if hay_cuda else "cpu"
            nombre = self.cfg.get("modelo_whisper_cpu", "base") if self.dispositivo == "cpu" and self.en_vivo \
                else self.cfg["modelo_whisper"]
            # compute_type настраивается в config.json (int8_float16 — почти вдвое меньше VRAM, ~та же точность).
            compute_type = (self.cfg.get("compute_type") or "float16") if self.dispositivo == "cuda" else "int8"
            print(f"Загружаем faster-whisper ({nombre}) на {'видеокарту' if self.dispositivo == 'cuda' else 'процессор'}...")
            self.modelo = WhisperModel(nombre, device=self.dispositivo, compute_type=compute_type,
                                       cpu_threads=int(self.cfg.get("cpu_threads") or (os.cpu_count() or 4)),
                                       num_workers=int(self.cfg.get("num_workers") or 1))
        return self.modelo

    def _get_current_context(self):
        context_parts = ["Lethal Company. Луна."]
        eventos_path = os.path.join(self.central, "Vivo", "eventos.jsonl")
        try:
            with open(eventos_path, "r", encoding="utf-8") as f:
                lines = f.readlines()[-5:]
                for line in lines:
                    try:
                        event = json.loads(line.strip())
                    except (json.JSONDecodeError, ValueError):
                        continue
                    if event.get("tipo") == "luna":
                        level_name = event.get("detalle", "неизвестная луна")
                        context_parts.append(f"Луна {level_name}. Опасно.")
                    elif event.get("tipo") == "muerte":
                        victim = event.get("jugador", "кто-то")
                        context_parts.append(f"{victim} погиб. Паника.")
                    elif event.get("tipo") == "bracken_enfado":
                        context_parts.append("Бракен разозлился. Крики.")
        except Exception:
            pass
        return " ".join(context_parts)

    def _vocab_palabras(self):
        """Слова словаря и имена — кэшируются по времени изменения diccionario.txt и составу игроков."""
        ruta = os.path.join(AQUI, "diccionario.txt")
        try:
            cambio = os.path.getmtime(ruta)
        except OSError:
            cambio = 0
        firma = (cambio, tuple(sorted(self.alias.items())), tuple(sorted(self.jugadores.items())))
        if self._vocab_base is not None and self._vocab_base[0] == firma:
            return self._vocab_base[1], self._vocab_base[2]
        palabras = []
        try:
            with open(ruta, encoding="utf-8-sig") as f:
                for linea in f:
                    linea = linea.strip()
                    if linea and not linea.startswith("#"):
                        palabras += [p.strip() for p in linea.split(",") if p.strip()]
        except OSError:
            pass
        de_personas = {normalizar(n) for n in list(self.alias.keys()) + list(self.alias.values())
                       + list(self.jugadores.values())}
        nombres = [w for w in palabras if normalizar(w) in de_personas]
        palabras = [w for w in palabras if normalizar(w) not in de_personas]
        ya = {normalizar(x) for x in nombres}
        nombres += sorted({n for n in list(self.alias.keys()) + list(self.jugadores.values())
                           if n and "[" not in n and normalizar(n) not in ya})
        apodos = {normalizar(a) for a in self.alias.keys()}
        steam_con_apodo = {normalizar(st) for st in self.alias.values()}
        nombres = [n for n in nombres if normalizar(n) in apodos or normalizar(n) not in steam_con_apodo]
        nombres = [n for n in nombres if not any(ch.isdigit() for ch in n) and max(len(w) for w in n.split()) <= 12]
        self._vocab_base = (firma, palabras, nombres)
        return palabras, nombres

    def vocabulario(self, emotion_hint=None):
        palabras, nombres = self._vocab_palabras()
        contexto = self._get_current_context()
        firma = (self._vocab_base[0], contexto)
        # Без эмоции промпт кэшируется целиком: clasificar() вызывает это на каждой фразе.
        if emotion_hint is None and self._vocab_cache[0] == firma and self._vocab_cache[1] is not None:
            return self._vocab_cache[1], self._vocab_cache[2]

        def armar(pal):
            base_prompt = f"{contexto} Говорят о: " + ", ".join(pal) + ". Их зовут: " + ", ".join(nombres) + "."
            if emotion_hint == "scream":
                base_prompt += " Крик: АААА, БЛЯТЬ, ПОМОГИТЕ, БЕГИ."
            elif emotion_hint == "whisper":
                base_prompt += " Шёпот: тихо, молчи, сзади."
            return base_prompt

        # Отбор слов: считаем токены ИНКРЕМЕНТАЛЬНО (было O(n^2) на каждую реплику).
        try:
            import tiktoken
            enc = tiktoken.encoding_for_model("gpt-3.5-turbo")

            def n_tok(s):
                hit = self._tok_cache.get(s)
                if hit is None:
                    hit = len(enc.encode(s))
                    self._tok_cache[s] = hit
                return hit

            limite = 350 - n_tok(armar([]))
            usados, entran = 0, []
            for w in palabras:
                coste = n_tok(", " + w)
                if usados + coste <= limite:
                    entran.append(w)
                    usados += coste
        except Exception:
            limite = 600 - len(armar([]))
            usados, entran = 0, []
            for w in palabras:
                coste = len(", " + w)
                if usados + coste <= limite:
                    entran.append(w)
                    usados += coste
        palabras = entran
        texto = armar(palabras) if nombres or palabras else None
        conocidas = {normalizar(x) for x in nombres + palabras}
        conocidas = {w for x in conocidas for w in x.split()}
        if emotion_hint is None:
            self._vocab_cache = (firma, texto, conocidas)
        return texto, conocidas

    def _analyze_audio_emotion(self, audio_array, sample_rate=16000):
        if len(audio_array) < sample_rate * 0.1:
            return {"emotion": "neutral", "confidence": 0}
        chunk_size = min(len(audio_array), sample_rate)
        chunk = audio_array[:chunk_size]
        rms = np.sqrt(np.mean(chunk ** 2))
        peak = np.max(np.abs(chunk))
        duration = len(audio_array) / sample_rate
        if rms > 0.2 and peak > 0.85 and duration < 1.5 and (peak / max(rms, 0.001)) > 3.0:
            return {"emotion": "scream", "rms": rms, "peak": peak}
        if rms < 0.003 and duration > 0.5:
            return {"emotion": "whisper", "rms": rms}
        return {"emotion": "normal", "rms": rms}

    def transcribir(self, ruta, rapido=False):
        # Ключ включает mtime и размер: дописанный файл больше не отдаёт старый обрубок.
        try:
            st = os.stat(ruta)
            cache_key = (ruta, st.st_mtime_ns, st.st_size, rapido)
        except OSError:
            cache_key = (ruta, 0, 0, rapido)
        if cache_key in self._transcribe_cache:
            return self._transcribe_cache[cache_key]

        audio = load_audio_faster(ruta, sr=16000)
        dur = len(audio) / 16000
        if dur < self.cfg["duracion_minima_seg"]:
            return {"texto": "", "dur": dur, "confianza": -9, "silencio": 1}

        emotion_data = self._analyze_audio_emotion(audio)
        emotion_hint = emotion_data.get("emotion")
        modelo = self._whisper()
        prompt, conocidas = self.vocabulario(emotion_hint=emotion_hint)

        beam_size = self.cfg.get("beam_size_vivo", 1) if rapido else self.cfg.get("beam_size", 5)

        transcribe_options = {
            "language": self.cfg["idioma"],
            "beam_size": beam_size,
            "vad_filter": True,
            "vad_parameters": {"min_silence_duration_ms": 500, "speech_pad_ms": 200},
            "initial_prompt": prompt,
            "temperature": (0.0, 0.4, 0.8),
            "compression_ratio_threshold": 2.8,
            "log_prob_threshold": -0.8,
            # Короткие игровые реплики: без этого Whisper зацикливается и галлюцинирует.
            "condition_on_previous_text": False,
        }
        if not rapido:
            transcribe_options["word_timestamps"] = True
        else:
            # Живой путь: таймстемпы не нужны -> без них быстрее (текст тот же).
            transcribe_options["without_timestamps"] = True

        audio_w = normalizar_volumen(audio) if self.cfg.get("normalizar_volumen_whisper", True) else audio
        segments, info = modelo.transcribe(audio_w, **transcribe_options)

        texto_parts = []
        segs = []
        palabras = []
        total_logprob = 0
        total_no_speech = 0
        num_segs = 0

        for segment in segments:
            texto_parts.append(segment.text.strip())
            segs.append({
                "text": segment.text,
                "avg_logprob": segment.avg_logprob,
                "no_speech_prob": segment.no_speech_prob,
                "start": segment.start,
                "end": segment.end,
            })
            total_logprob += segment.avg_logprob
            total_no_speech += segment.no_speech_prob
            num_segs += 1

            if segment.words:
                for word in segment.words:
                    palabras.append({
                        "word": word.word,
                        "start": word.start,
                        "end": word.end,
                        "probability": word.probability,
                    })

        texto = " ".join(texto_parts).strip()
        conf = total_logprob / num_segs if num_segs > 0 else -9
        sil = total_no_speech / num_segs if num_segs > 0 else 1

        dichas = normalizar(texto).split()
        if dichas and sil > 0.5 and all(w in conocidas for w in dichas):
            texto, palabras = "", []
        seguidas = max((sum(1 for _ in g) for _, g in itertools.groupby(dichas)), default=0)
        if seguidas >= 6 and any(len(w) >= 2 and w in conocidas and dichas.count(w) >= 6 for w in set(dichas)):
            texto, palabras = "хахаха", []
        texto = re.sub(r"(.)\1{3,}", lambda m: m.group(1) * 4, texto)

        texto = aplicar_correcciones(texto)

        # Защита от утечки промпта. Короткие тексты (имена, возгласы) не трогаем:
        # иначе эхо имён из промпта обнуляло бы все короткие фразы по имени.
        if prompt and texto and len(texto) >= 10:
            tail = normalizar(prompt[-120:])
            tn = normalizar(texto)
            if tn and (tn in tail or (len(tail) >= 10 and tail in tn)):
                texto, palabras = "", []

        result = {"texto": texto, "dur": dur, "confianza": conf, "silencio": sil, "palabras": palabras, "emotion": emotion_data}
        if dur < 5.0:
            self._transcribe_cache[cache_key] = result
        return result

    def clasificar(self, t):
        n = normalizar(t["texto"])
        if any(b in n for b in self.basura):
            return [], "фраза придумана Whisper"
        if t["dur"] < self.cfg["duracion_minima_seg"]:
            return [], "слишком короткая"
        if t["dur"] > self.cfg["duracion_maxima_seg"]:
            return [], "слишком длинная"
        if not n:
            return [], "без голоса"
        # Не русская речь: латиница без кириллицы (кроме известных коротких возгласов: sos, help…).
        letras = [c for c in n if c.isalpha()]
        LATIN_OK = {"sos", "help", "ok", "gg", "hi"}
        if letras and not any("\u0400" <= c <= "\u04ff" for c in letras) and n not in LATIN_OK:
            return [], "не русская речь"
        # Смешанная фраза, где большинство слов — латиница (русский префикс + английский текст).
        pal_lat = n.split()
        n_lat = sum(1 for w in pal_lat if w and all(c in "abcdefghijklmnopqrstuvwxyz0123456789" for c in w)
                    and any(c.isalpha() for c in w))
        if n_lat >= 3 and n_lat >= len(pal_lat) - n_lat:
            return [], "почти всё латиницей"
        if len(n.split()) > 14:
            return [], "слишком длинная фраза"
        if t["silencio"] > 0.6 and t["confianza"] < -1.0:
            return [], "шум или тишина"
        if DESCRIPCIONES_ITEMS.search(n):
            return [], "описание предмета из магазина"

        # Второй уровень защиты от утечки промпта (только для длинных текстов).
        if t["texto"] and len(t["texto"]) >= 10:
            prompt = self.vocabulario()[0]
            if prompt:
                tail = normalizar(prompt[-120:])
                if n and (n in tail or (len(tail) >= 10 and tail in n)):
                    return [], "утечка промпта"
                if any(phrase in n for phrase in ["продолжение следует", "человек кричит", "человек шепчет", "игра lethal", "говорят о", "их зовут"]):
                    return [], "утечка промпта"

        # ПРОВЕРКА НА КРИК ДО ВСЕХ ОСТАЛЬНЫХ ПРОВЕРОК
        palabras = n.split()
        # Явный крик: капс, повторы букв, маты
        if t["texto"].isupper() and len(t["texto"]) > 3:
            return ["grito"], ""
        if any(re.search(r"(.)\1{3,}", w) for w in palabras):  # "аааа", "бляяяя"
            return ["grito"], ""
        # "нахуи" — нормализованная форма "нахуй" (й -> и)
        if any(w in {"блять", "блядь", "сука", "пиздец", "нахуй", "нахуи", "охуеть", "пиздос", "нихуя", "нахуя"} for w in palabras):
            return ["grito"], ""

        cats = [c for c, ps in self.cats.items() if any(contiene(n, p) for p in ps)]
        if META.search(n) and not set(cats) & {"grito", "risa"}:
            return [], "разговор о моде / технологиях"
        # Границы слова: иначе "хай" -> "хаи" ловилось как крик через латинское "ay".
        if "risa" not in cats and any(re.search(r"\b(?:ja|je|ji|ha|xa|xe|xi|gy|hy|he){2,}j?\b", w) for w in palabras):
            cats.append("risa")
        if "grito" not in cats and any(re.search(r"\b(?:a{2,}h*|ah{2,}|ay+|a+y+|oy+|uy+|uu+)\b", w) for w in palabras):
            cats.append("grito")
        # Имя в категорию "nombre" — только для коротких фраз (само имя / имя + обращение).
        # Раньше длинная болтовня с именем прятала свою настоящую категорию под "nombre".
        if len(palabras) <= 2 and any(contiene(n, nm) for nm in self.nombres):
            cats.insert(0, "nombre")
        audio_emotion = t.get("emotion", {})
        if audio_emotion and audio_emotion.get("emotion") == "scream":
            if "grito" not in cats:
                cats.append("grito")
            if not cats and len(palabras) >= 1:
                cats = ["grito"]
        repetitiva = len(set(palabras)) <= len(palabras) / 2
        # Свалка "frase" ужесточена: только 3–12 слов и уверенность лучше -0.5
        # (раньше сюда попадали длинные монологи и полу-галлюцинации).
        if not cats and 2 <= len(palabras) <= 12 and t["confianza"] > -0.5 and not repetitiva:
            cats = ["frase"]
        if not cats and len(palabras) <= 2:
            primera = palabras[0] if palabras else ""
            if primera in CORTAS_UTILES or n in CORTAS_UTILES:
                if primera in {"да", "ок", "окей", "ага", "угу", "ладно", "хорошо", "понял", "принял"}:
                    cats = ["afirmacion"]
                elif primera in {"нет"}:
                    cats = ["no"]
                elif primera in {"привет", "здарова", "здорово", "пока", "хай", "ку", "даров"}:
                    cats = ["saludo"]
                elif primera in {"блять", "блядь", "сука", "пиздец", "нахуй", "нахуи", "ох", "ой", "ои",
                                 "ах", "ух", "фу", "блин", "бля", "пиздос", "охуеть", "нихуя", "нахуя", "аааа", "ааа"}:
                    cats = ["grito"]
                elif primera in {"тихо", "молчи", "стой", "стоп", "беги", "бежим", "иди", "пошли", "го", "погнали"}:
                    cats = ["seguir"]
                elif primera in {"труп", "мертв", "умер", "сдох", "живой", "жив"}:
                    cats = ["aviso"]
                elif primera in {"где", "кто", "что", "чё", "как", "где?", "кто?", "что?", "чё?", "как?"}:
                    cats = ["llamada"]
                elif primera in {"слышал", "слышу", "вижу", "не вижу"}:
                    cats = ["respuesta"]
                elif primera in {"хаха", "хахаха", "лол", "кек", "ахаха", "ржу", "смешно"}:
                    cats = ["risa"]
                elif primera in {"спасибо", "благодарю", "пожалуйста"}:
                    cats = ["saludo"]
                elif primera in {"внимание", "осторожно", "сзади", "помоги", "помогите", "спаси"}:
                    cats = ["ayuda"] if primera in {"помоги", "помогите", "спаси"} else ["aviso"]
                elif primera in {"200", "двести"}:
                    cats = ["grito"]
                else:
                    cats = ["frase"]
        if cats == ["afirmacion"] and t["confianza"] < -0.6:
            return [], "плохо понятно"
        if not cats:
            return [], "не несёт пользы"
        return cats, ""

    def puntuar(self, t, cats):
        bonus = {"nombre": 3, "ayuda": 3, "grito": 2, "llamada": 2, "seguir": 2, "aviso": 2, "risa": 1}
        return round(sum(bonus.get(c, 1) for c in cats) + t["confianza"], 3)

    def _mover(self, src, dst):
        if not self.simular:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.move(src, dst)

    def _copiar(self, src, dst):
        if not self.simular:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)

    def _rel(self, ruta):
        return os.path.relpath(ruta, self.base)

    def _abs(self, rel):
        return os.path.join(self.base, rel)

    def _es_anfitrion(self, carpeta):
        yo = normalizar(self.cfg.get("mi_nombre_steam", ""))
        if not yo:
            return False
        n = normalizar(carpeta)
        return n == yo or normalizar(self.alias.get(carpeta, "")) == yo or any(
            normalizar(k) == n and normalizar(v) == yo for k, v in self.alias.items())

    def _buscar_amigo(self, carpeta):
        alias = {normalizar(k): v for k, v in self.alias.items()}
        objetivo = alias.get(normalizar(carpeta), carpeta)
        if str(objetivo).isdigit() and str(objetivo) in self.jugadores:
            return str(objetivo)
        n = normalizar(str(objetivo))
        exactos = [sid for sid, nom in self.jugadores.items() if normalizar(nom) == n]
        parecidos = [sid for sid, nom in self.jugadores.items() if n and (n in normalizar(nom) or normalizar(nom) in n)]

        def palabras(nom):
            return [w for w in re.split(r"[^a-zа-яё0-9ñ]+", normalizar(nom).replace(" ", "_")) if len(w) >= 4]

        por_palabra = [sid for sid, nom in self.jugadores.items() if n
                       and any(n.replace(" ", "").startswith(w) or w.startswith(n.replace(" ", "")) for w in palabras(nom))]
        for opciones in (exactos, parecidos, por_palabra):
            if len(opciones) == 1:
                return opciones[0]
        return None

    def importar(self):
        creados = {}
        importar_monstruos(self, normalizar)

        def lote(carpeta, clave, destino_de, normalizar_volumen):
            for f in sorted(os.listdir(carpeta)):
                src = os.path.join(carpeta, f)
                if not (os.path.isfile(src) and f.lower().endswith(EXT_IMPORT)):
                    continue
                base, ext = os.path.splitext(f)
                destino = destino_de("imp_" + re.sub(r"[^\w-]", "_", base))
                print(f"Импортируем {os.path.relpath(src, self.imp)}")
                if self.simular:
                    continue
                os.makedirs(os.path.dirname(destino), exist_ok=True)
                if destino.endswith(".opus"):
                    ok = a_opus(src, destino, normalizar_volumen)
                else:
                    tmp = destino + ".tmp"
                    ok = subprocess.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "fatal", "-i", src,
                                         "-ac", "1", "-ar", "48000",
                                         "-c:a", "pcm_s16le", "-f", "wav", tmp]).returncode == 0
                    if ok:
                        os.replace(tmp, destino)
                    elif os.path.exists(tmp):
                        safe_remove(tmp)
                if ok:
                    self._mover(src, os.path.join(self.imp, "hechos", os.path.relpath(src, self.imp)))
                    creados.setdefault(clave, set()).add(os.path.basename(destino))
                else:
                    print(f"  Не удалось конвертировать {f} (ffmpeg установлен?)")

        lote(self.imp, "yo", lambda b: os.path.join(self.rec, b + ".opus"), False)
        for carpeta in sorted(os.listdir(self.imp)):
            ruta = os.path.join(self.imp, carpeta)
            if not os.path.isdir(ruta) or carpeta.lower() == "hechos" or normalizar(carpeta) in MONSTRUOS:
                continue
            if not any(f.lower().endswith(EXT_IMPORT) for f in os.listdir(ruta)):
                continue
            if self._es_anfitrion(carpeta):
                print(f"'{carpeta}' — это ты")
                lote(ruta, "yo", lambda b: os.path.join(self.rec, b + ".opus"), True)
                continue
            sid = self._buscar_amigo(carpeta)
            if sid is None:
                conocidos = ", ".join(f"{n}" for n in self.jugadores.values()) or "никто пока"
                print(f"\nВНИМАНИЕ! Не знаю, кто такой '{carpeta}'. Известные игроки: {conocidos}.")
                print("  Переименуй папку в имя Steam, или добавь его в 'alias_amigos' в config.json.")
                print("  (Он должен хотя бы раз сыграть с тобой как хост с модом.)\n")
                continue
            print(f"'{carpeta}' — это {self.jugadores[sid]}")
            lote(ruta, sid, lambda b, sid=sid: os.path.join(self.central, "Entrantes", sid, b + ".wav"), True)
        return creados

    def pendientes(self, fuente, importadas=(), espera=15):
        if not os.path.isdir(fuente.origen):
            return []
        # Кэш списка папки по её mtime: не сканируем диск на каждом проходе цикла.
        try:
            firma = os.path.getmtime(fuente.origen)
        except OSError:
            firma = None
        cache = self._lista_cache.get(fuente.clave)
        if cache is not None and cache[0] == firma:
            archivos = cache[1]
        else:
            archivos = sorted(f for f in os.listdir(fuente.origen) if f.lower().endswith(fuente.ext))
            self._lista_cache[fuente.clave] = (firma, archivos)
        return [f for f in archivos if f"{fuente.clave}/{f}" not in self.indice
                and (f in importadas or self._terminado(os.path.join(fuente.origen, f), espera))]

    @staticmethod
    def _terminado(ruta, espera):
        """Готов ли файл. Для .wav проверяем RIFF-заголовок, а не только возраст."""
        try:
            edad = time.time() - os.path.getmtime(ruta)
            if edad > espera:
                return True
            low = ruta.lower()
            if low.endswith(".opus"):
                with open(ruta, "rb") as f:
                    f.seek(max(0, os.path.getsize(ruta) - 65536))
                    cola = f.read()
                i = cola.rfind(b"OggS")
                return i >= 0 and i + 5 < len(cola) and bool(cola[i + 5] & 4)
            if low.endswith(".wav"):
                tam = os.path.getsize(ruta)
                if tam < 44:
                    return False
                with open(ruta, "rb") as f:
                    cab = f.read(44)
                if len(cab) < 44 or cab[0:4] != b"RIFF" or cab[8:12] != b"WAVE":
                    return edad > 2.0
                if cab[36:40] == b"data":
                    declarado = struct.unpack("<I", cab[40:44])[0]
                    # Потоковые wav пишут размер-заглушку — тогда доверяем возрасту.
                    if declarado in (0, 0xFFFFFFFF) or declarado > tam:
                        return edad > 2.0
                    return tam >= 44 + declarado
                return edad > 2.0
            return edad > 0.3
        except OSError:
            return False

    def procesar_archivo(self, fuente, f, etiqueta="", rapido=False):
        ruta = os.path.join(fuente.origen, f)
        try:
            t = self.transcribir(ruta, rapido=rapido)
        except Exception as e:
            print(f"  {etiqueta}{f}: не удалось прочитать ({e})")
            return None
        cats, motivo = self.clasificar(t)
        if not rapido and motivo not in ("фраза придумана Whisper", "шум или тишина", "слишком длинная"):
            try:
                self.resp.extraer(fuente.clave, ruta, t, os.path.splitext(f)[0])
            except Exception as ex:
                print(f"  {etiqueta}{f}: не удалось вырезать ответы ({ex})")
        importada = f.startswith("imp_")
        if importada and not cats and self.cfg["duracion_minima_seg"] <= t["dur"] <= self.cfg["duracion_maxima_seg"]:
            cats = ["frase"]
        entrada = {"jugador": fuente.jugador, "texto": t["texto"], "duracion": round(t["dur"], 2),
                   "confianza": round(t["confianza"], 3), "fecha": dt.datetime.now().isoformat(timespec="seconds"),
                   "resp": 0 if rapido else 2}
        if cats:
            opus = os.path.splitext(f)[0] + ".opus"
            activa = os.path.join(fuente.activas, opus)
            copia = os.path.join(self.bib, fuente.jugador, cats[0], opus)
            if fuente.convertir:
                if not self.simular:
                    if not a_opus(ruta, activa, normalizar_volumen=True):
                        print(f"  {etiqueta}{f}: не удалось конвертировать (ffmpeg?)")
                        return None
                    safe_remove(ruta)
            else:
                activa = ruta
            self._copiar(activa, copia)
            entrada.update(estado="activa", categorias=cats, puntos=self.puntuar(t, cats) + (5 if importada else 0),
                           activa=self._rel(activa), copia=self._rel(copia), importada=importada)
            print(f"  {etiqueta}СОХРАНЕНА  {cats[0]:<10} \"{t['texto']}\"")
        else:
            if not self.simular:
                safe_remove(ruta)
            entrada.update(estado="descartada", motivo=motivo)
            print(f"  {etiqueta}отброшена ({motivo}) \"{t['texto']}\"")
        self.indice[f"{fuente.clave}/{f}"] = entrada
        return entrada

    def procesar(self, fuente, importadas=()):
        nuevas = self.pendientes(fuente, importadas)
        if not nuevas:
            return 0, 0
        print(f"\n== {fuente.jugador}: {len(nuevas)} новых записей ==")
        guardadas = descartadas = 0
        for i, f in enumerate(nuevas, 1):
            e = self.procesar_archivo(fuente, f, f"[{i}/{len(nuevas)}] ")
            if e is not None:
                if e["estado"] == "activa":
                    guardadas += 1
                else:
                    descartadas += 1
            if i % 20 == 0:
                self._guardar_indice()
        self._guardar_indice()
        return guardadas, descartadas

    def restaurar(self):
        if not self.cfg.get("restaurar_biblioteca", True):
            return 0
        n = 0
        for e in self.indice.values():
            if e.get("estado") != "activa" or not e.get("activa") or not e.get("copia"):
                continue
            if os.path.exists(self._abs(e["activa"])):
                continue
            if os.path.exists(self._abs(e["copia"])):
                self._copiar(self._abs(e["copia"]), self._abs(e["activa"]))
                n += 1
        return n

    def limitar(self):
        por_jugador = {}
        for clave, e in self.indice.items():
            if e.get("estado") != "activa" or not e.get("activa"):
                continue
            if os.path.exists(self._abs(e["activa"])):
                por_jugador.setdefault(clave.split("/", 1)[0], []).append(
                    (e.get("puntos", 0), e.get("fecha", ""), clave))
        retiradas = 0
        for activas in por_jugador.values():
            sobran = len(activas) - self.cfg["max_grabaciones_activas"]
            for _, _, clave in sorted(activas)[:max(0, sobran)]:
                if not self.simular:
                    safe_remove(self._abs(self.indice[clave]["activa"]))
                self.indice[clave]["estado"] = "retirada"
                retiradas += 1
        self._guardar_indice()
        return retiradas

    def voz_rara(self):
        cfg = self.cfg.get("voz_rara") or {}
        prob = float(cfg.get("probabilidad", 0))
        efectos = cfg.get("efectos") or {}
        import random
        raras = limpiadas = 0
        for e in self.indice.values():
            if e.get("estado") != "activa" or not e.get("activa") or not e.get("copia"):
                continue
            activa, copia = self._abs(e["activa"]), self._abs(e["copia"])
            if not os.path.exists(copia):
                continue
            nuevo = random.choice(sorted(efectos)) if efectos and random.random() < prob else None
            if nuevo is None and not e.get("efecto"):
                continue
            if self.simular:
                raras += nuevo is not None
                continue
            if nuevo:
                if not a_opus(copia, activa, normalizar_volumen=False, efecto=efectos[nuevo]):
                    print(f"  Не удалось применить '{nuevo}' к {os.path.basename(activa)}")
                    continue
                raras += 1
            else:
                self._copiar(copia, activa)
                limpiadas += 1
            e["efecto"] = nuevo
        self._guardar_indice()
        return raras, limpiadas

    def _quien_por_norm(self):
        """Кэш: нормализованное имя/прозвище -> Steam-имя. Сбрасывается при смене состава игроков."""
        if self._voz_por_norm is None:
            quien = {}
            for steam in self.jugadores.values():
                quien[normalizar(steam)] = steam
            for apodo, steam in self.alias.items():
                quien[normalizar(apodo)] = steam
            self._voz_por_norm = quien
        return self._voz_por_norm

    def mencionados(self, texto):
        # Мемоизация: один и тот же текст анализируется многократно (Repertorio.recargar).
        cache = self._mencionados_cache
        hit = cache.get(texto)
        if hit is not None:
            return hit
        palabras = normalizar(texto).split()
        encontrados = set()
        for nombre_norm, nombre_steam in self._quien_por_norm().items():
            if nombre_norm in palabras:
                encontrados.add(nombre_steam)
                continue
            for w in palabras:
                # Имя внутри слова учитываем только как ПРИСТАВКУ (падежи: "Ваньку" -> "ваня"),
                # иначе короткие прозвища ("Ник") ловятся в обычных словах ("пРИНял", "пРИНеси").
                if len(nombre_norm) >= 3 and w.startswith(nombre_norm) and len(w) > len(nombre_norm):
                    encontrados.add(nombre_steam)
                    break
        if len(cache) >= 20000:
            cache.clear()
        cache[texto] = encontrados
        return encontrados

    def nombre_solo(self, norm):
        if not norm or norm == "?":
            return None
        quien = {normalizar(steam): steam for steam in self.jugadores.values()}
        quien.update({normalizar(apodo): steam for apodo, steam in self.alias.items()})
        resto, encontrados = " " + norm + " ", set()
        for nombre in sorted(quien, key=len, reverse=True):
            if len(nombre) >= 2 and f" {nombre} " in resto:
                encontrados.add(quien[nombre])
                while f" {nombre} " in resto:
                    resto = resto.replace(f" {nombre} ", " ")
        # Формы без "й": normalizar превращает ой->ои, эй->эи, хей->хеи, слушай->слушаи.
        muletillas = {"эх", "ой", "ои", "эй", "эи", "хей", "хеи", "привет", "а", "и", "ну",
                      "о", "е", "ага", "слушай", "слушаи", "брат", "чувак"}
        if len(encontrados) != 1 or any(w not in muletillas for w in resto.split()):
            return None
        return encontrados.pop()

    def aparcar_ausentes(self, presentes):
        aparcadas = os.path.join(self.central, "Aparcadas")
        presentes_n = None if presentes is None else {normalizar(p) for p in presentes}
        apartadas = devueltas = 0
        for clave, e in self.indice.items():
            if e.get("estado") not in ("activa", "aparcada") or not e.get("activa"):
                continue
            nombrados = {normalizar(s) for s in self.mencionados(e.get("texto", ""))}
            falta = presentes_n is not None and bool(nombrados - presentes_n)
            activa = self._abs(e["activa"])
            parking = os.path.join(aparcadas, clave.replace("/", os.sep))
            try:
                if falta and e["estado"] == "activa" and os.path.exists(activa):
                    self._mover(activa, parking)
                    e["estado"] = "aparcada"
                    apartadas += 1
                elif not falta and e["estado"] == "aparcada":
                    if os.path.exists(parking):
                        self._mover(parking, activa)
                    elif e.get("copia") and os.path.exists(self._abs(e["copia"])):
                        self._copiar(self._abs(e["copia"]), activa)
                    e["estado"] = "activa"
                    devueltas += 1
            except OSError:
                continue
        if apartadas or devueltas:
            self._guardar_indice()
        return apartadas, devueltas

    def preparar_efectos(self):
        raiz = os.path.join(self.central, "Efectos")
        deseados = {}
        nombres_lineas = []
        for clave, e in self.indice.items():
            if e.get("estado") != "activa":
                continue
            cats = e.get("categorias") or []
            copia = e.get("copia")
            if not cats or not copia or float(e.get("duracion") or 0) > 6:
                continue
            if not os.path.exists(self._abs(copia)):
                continue
            jugador = clave.split("/", 1)[0]
            nombre = f"{cats[0]}__{os.path.splitext(os.path.basename(copia))[0]}.wav"
            deseados[os.path.join(raiz, jugador, nombre)] = self._abs(copia)
            # mencionados считаем ОДИН раз на запись (было дважды).
            for steam in self.mencionados(e.get("texto", "")):
                nombres_lineas.append(f"{jugador}/{nombre}|{steam}\n")
        if (not self.simular and os.path.isdir(raiz)) or deseados:
            os.makedirs(raiz, exist_ok=True)
            with open(os.path.join(raiz, "nombres.txt"), "w", encoding="utf-8") as fh:
                fh.writelines(nombres_lineas)
        creados = borrados = 0
        for destino, origen in deseados.items():
            if os.path.exists(destino) or self.simular:
                continue
            os.makedirs(os.path.dirname(destino), exist_ok=True)
            tmp = destino + ".tmp"
            r = subprocess.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "fatal", "-i", origen,
                                "-af", "loudnorm=I=-18:TP=-1.5",
                                "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", "-f", "wav", tmp])
            if r.returncode == 0:
                os.replace(tmp, destino)
                creados += 1
            elif os.path.exists(tmp):
                safe_remove(tmp)
        if os.path.isdir(raiz):
            for carpeta, _, archivos in os.walk(raiz):
                for f in archivos:
                    p = os.path.join(carpeta, f)
                    if p not in deseados and f != "nombres.txt":
                        if not self.simular:
                            safe_remove(p)
                        borrados += 1
        return creados, borrados

    def respuestas_pendientes(self, limite=None):
        hechas = vistas = 0
        for clave, e in list(self.indice.items()):
            hecho = e.get("resp", 0)
            if hecho >= 2:
                continue
            if limite is not None and vistas >= limite:
                break
            vistas += 1
            jugador, f = clave.split("/", 1)
            rutas = [self._abs(e[k]) for k in ("activa", "copia") if e.get(k)]
            rutas.append(os.path.join(self.desc, jugador, f))
            ruta = next((r for r in rutas if os.path.exists(r)), None)
            if self.simular:
                continue
            if ruta is None:
                # Файла нет — НЕ помечаем как сделанное, попробуем в следующий раз.
                continue
            try:
                t = self.transcribir(ruta)
            except Exception as ex:
                print(f"  {f}: не удалось прочитать ({ex})")
                continue
            if t["texto"]:
                try:
                    hechas += self.resp.extraer(jugador, ruta, t, os.path.splitext(f)[0], solo_nombres=hecho == 1)
                except Exception as ex:
                    print(f"  {f}: не удалось вырезать ответы ({ex})")
                    continue
            e["resp"] = 2
        if limite is None:
            self._guardar_indice()
        if hechas:
            self.resp.guardar()
        return hechas

    def recalibrar(self):
        modelo_nombre = self.cfg.get("modelo_whisper_offline", self.cfg["modelo_whisper"])
        modelo_antiguo = self.cfg["modelo_whisper"]
        self.cfg["modelo_whisper"] = modelo_nombre
        self.modelo = None

        lista = [(k, e) for k, e in self.indice.items()
                 if e.get("estado") in ("activa", "retirada", "aparcada")
                 and e.get("recalibrada") != modelo_nombre
                 and e.get("copia") and os.path.exists(self._abs(e["copia"]))]
        print(f"Перекалибровка {len(lista)} фраз с '{modelo_nombre}'...")
        cambiadas = movidas = 0
        for i, (k, e) in enumerate(lista, 1):
            try:
                t = self.transcribir(self._abs(e["copia"]))
            except Exception as ex:
                print(f"  {k}: не удалось прочитать ({ex})")
                continue
            cats, _ = self.clasificar(t)
            if cats and t["texto"]:
                if t["texto"] != e.get("texto"):
                    print(f"  [{i}/{len(lista)}] \"{e.get('texto', '')[:60]}\"  ->  \"{t['texto'][:60]}\"")
                    cambiadas += 1
                viejo = e.get("categorias") or ["frase"]
                e.update(texto=t["texto"], confianza=round(t["confianza"], 3), categorias=cats,
                         puntos=self.puntuar(t, cats) + (5 if e.get("importada") else 0))
                if cats[0] != viejo[0]:
                    nueva = os.path.join(self.bib, e.get("jugador", "Tu"), cats[0], os.path.basename(e["copia"]))
                    try:
                        self._mover(self._abs(e["copia"]), nueva)
                        e["copia"] = self._rel(nueva)
                        movidas += 1
                    except OSError:
                        e["categorias"] = viejo
            e["recalibrada"] = modelo_nombre
            if i % 50 == 0:
                self._guardar_indice()
                print(f"  ... {i}/{len(lista)}")
        self._guardar_indice()

        self.cfg["modelo_whisper"] = modelo_antiguo
        self.modelo = None

        return len(lista), cambiadas, movidas

    def purgar_descartadas(self):
        n = 0
        if os.path.isdir(self.desc) and not self.simular:
            n = sum(len(a) for _, _, a in os.walk(self.desc))
            shutil.rmtree(self.desc, ignore_errors=True)
        return n

    def resumen(self):
        arbol = {}
        for e in self.indice.values():
            if e.get("estado") not in ("activa", "retirada"):
                continue
            cats = e.get("categorias") or []
            if not cats:
                continue
            arbol.setdefault(e.get("jugador", "Tu"), {}).setdefault(cats[0], []).append(e)
        lineas = [f"Библиотека Mirage - {dt.datetime.now():%d/%m/%Y %H:%M}", ""]
        totales = {}
        for jugador in sorted(arbol):
            cats = arbol[jugador]
            totales[jugador] = sum(len(v) for v in cats.values())
            lineas.append(f"######## {jugador} ({totales[jugador]} фраз) ########")
            for c in sorted(cats, key=lambda c: -len(cats[c])):
                lineas.append(f"== {c} ({len(cats[c])}) ==")
                for e in sorted(cats[c], key=lambda e: -e.get("puntos", 0)):
                    marca = "" if e.get("estado") == "activa" else "  [убрана]"
                    lineas.append(f"  \"{e.get('texto', '')}\"{marca}")
                lineas.append("")
        lineas += resumen_monstruos(self)
        lineas += self.resp.resumen(lambda k: "Tu" if k == "yo" else self.jugadores.get(k, k))
        if not self.simular:
            with open(os.path.join(self.bib, "resumen.txt"), "w", encoding="utf-8") as fh:
                fh.write("\n".join(lineas))
        return totales


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--simular", action="store_true", help="анализирует, но ничего не двигает и не удаляет")
    ap.add_argument("--recalibrar", action="store_true",
                    help="снова транскрибирует и классифицирует сохранённые фразы с текущей моделью")
    ap.add_argument("--config", default=os.path.join(AQUI, "config.json"))
    args = ap.parse_args()
    with open(args.config, encoding="utf-8-sig") as f:
        cfg = json.load(f)
    # Подставляем недостающие ключи, чтобы не падать с KeyError.
    for k, v in CFG_DEFAULTS.items():
        cfg.setdefault(k, v)
    if not os.path.isdir(cfg["carpeta_juego"]):
        sys.exit(f"Не нахожу игру в {cfg['carpeta_juego']}. Измени 'carpeta_juego' в config.json.")
    c = Curador(cfg, args.simular)
    if args.recalibrar:
        hechas, cambiadas, movidas = c.recalibrar()
        c.preparar_efectos()
        c.resumen()
        print()
        print(f"Перекалибровано: {hechas}   Текст улучшен: {cambiadas}   Сменили тип: {movidas}")
        return
    if args.simular:
        print("РЕЖИМ СИМУЛЯЦИИ: ничего не двигается и не удаляется\n")
    importadas = c.importar()
    restauradas = c.restaurar()
    guardadas = descartadas = 0
    for fuente in c.fuentes():
        g, d = c.procesar(fuente, importadas.get(fuente.clave, ()))
        guardadas += g
        descartadas += d
    respuestas = c.respuestas_pendientes()
    retiradas = c.limitar()
    raras, limpiadas = c.voz_rara()
    efectos_nuevos, efectos_borrados = c.preparar_efectos()
    purgadas = c.purgar_descartadas()
    totales = c.resumen()
    print("\n----- Результат -----")
    print(f"Сохранено: {guardadas}   Отброшено: {descartadas}   Восстановлено: {restauradas} "
          f"   Убрано по лимиту: {retiradas}   Старых отброшенных удалено: {purgadas}")
    print(f"Новых коротких ответов, вытащенных из старых фраз: {respuestas}")
    print(f"Странный голос в этот раз: {raras} фраз (вернулись к нормальному: {limpiadas})")
    print(f"Фразы для эффектов страха: {efectos_nuevos} новых, {efectos_borrados} убрано")
    print("Библиотека: ", ", ".join(f"{k} {v}" for k, v in totales.items()) or "пустая")
    print(f"Полный список фраз: {os.path.join(c.bib, 'resumen.txt')}")


if __name__ == "__main__":
    main()