r"""Диалог: выбирает лучшую фразу из Библиотеки для ответа на то, что кто-то только что сказал.
Каждая сохранённая фраза помечается тем, что она "делает" (акт): приветствует, спрашивает где кто-то,
говорит где находится, говорит что идёт, просит помощи, предупреждает, смеётся... и кого называет.
То, что только что сказали, понимается так же (интенция): "Привет" — это приветствие,
"Кто тут?" — поиск кого-то, "Где ты?" / "Ты где?" — вопрос о месте, "Ты кто?" — вопрос о личности,
"Макс" — обращение к кому-то...
Для каждой интенции есть список актов, которые хорошо её отвечают, от лучшего к худшему.
Каждая фраза оценивается: подходящий акт, назвала ли того, кто говорил ("Аня, ты тут?"),
короткость и то, как давно использовалась.
Возвращаются лучшие кандидаты от разных голосов: мод выбирает тот, чей владелец не может ответить по-настоящему.

ВАЖНО: normalizar() из mirage_voces превращает "й"->"и" и "ё"->"е", а знаки препинания убирает.
Поэтому все шаблоны ниже пишутся как [йи] / [ёе] и без "\?". Иначе они никогда не срабатывают.
Исключение — actos_de(..., crudo): там проверяется СЫРОЙ текст, поэтому "?" и "ё" там уместны.
"""
import os
import random
import re
from functools import lru_cache

# ---------------------------------------------------------------- акты каждой фразы
# Нечёткое сопоставление для криков/матов: бл[яа]+т[ьб]? ловит "блять", "бляяять", "блят", "бляяяять"
ACTOS = [
    ("saludo", [r"\b(привет\w*|здарова|здоров\w*|здаров|даров|дарова|прив\w*|ха[йи]|хе[йи]|ку|салют|[йи]о|хэллоу|хеллоу|hi|hello)\b",
                r"\b(добр\w*\s+(день|вечер|утро)|красава|красавчик|молодец|умничка)\b"]),
    ("busca", [r"\b(кто\s+(тут|здесь|там|живо[йи]|жив|осталс\w*|дома|есть)|есть\s+(кто|живые|живо[йи]|народ)|кто\s*-?\s*(нибудь|нить)(\s+(тут|здесь|там|есть|живо[йи]|жив))?)\b",
               r"\b((ты|вы)\s+(там|тут|здесь)|тут\s+(кто|есть\s+кто)|здесь\s+кто)\b",
               r"\b(слышишь?\s+меня|слышите?\s+меня|меня\s+слышишь?|меня\s+слышите|меня\s+слышно|слышно\s+меня|копирую|слышал\?|как\s+слышно|при[ёе]м)\b",
               r"\b(где\s+(ты|вы|все|все\s+пропали|народ)|куда\s+(пропал\w*|ты|вы)|(ты|вы)\s+(где|куда))\b",
               r"\b(ау+|алло+|ало+|ку[\s-]?ку|отзовись|отзовитесь|ответь|ответьте|откликнись|откликнитесь|есть\s+живо[йи]|каво|ч[ёе]\s+там|что\s+там)\b",
               r"\b(кто\s+это|это\s+кто)\b"]),
    ("aqui", [r"\b(я\s+(тут|здесь|на\s+месте|рядом|возле|недалеко|внизу|наверху|внутри|снаружи|еще\s+тут|все\s+еще\s+тут|живо[йи]|цел\w*)|тут\s+я|здесь\s+я|на\s+месте|это\s+я|я\s+это)\b",
              r"\b(внизу|наверху|внутри|снаружи|рядом)\b"]),
    ("sitio", [r"\b(в\s+(комнате|зале|коридоре|лифте|тупике|главной|корабле|туалете|серверной|шахте|вентиляции)|на\s+(складе|базе|верху|корабле|мостике|этаже|крыше))\b",
               r"\b(у\s+(двери|выхода|входа|лестницы|лифта|телепорта|корабля|шлюза)|возле\s+(двери|выхода|входа|лестницы|лифта)|около\s+(двери|выхода|входа))\b",
               r"\b(слева|справа|налево|направо|позади|впереди)\b"]),
    ("voy", [r"\b(иду|бегу|лечу|подхожу|двигаюсь|подбегаю|выдвигаюсь|подтягиваюсь|уже\s+(иду|бегу|близко)|почти\s+(пришел|приш[её]л|там|тут|на\s+месте)|на\s+подходе)\b",
             r"\b(сейчас\s+буду|щас\s+буду|ща\s+буду|скоро\s+буду|через\s+секунду|минуточку|секунду|момент)\b",
             r"\b(подожди|подождите|погоди|погодите|жди)\b"]),
    ("ven", [r"\b(иди\s+(сюда|ко\s+мне)|беги\s+(сюда|ко\s+мне)|ползи\s+сюда|ко\s+мне|сюда|подтягива[йи]ся)\b",
             r"\b(за\s+мно[йи]|следу[йи]\s+за\s+мно[йи]|следуйте|по\s+моим\s+следам)\b",
             r"\b(пошли|по[йи]дем|бежим|го|погнали|поехали|дава[йи]\s+сюда|валим|съ[ёе]бываем|уходим|отходим|отступаем|домо[йи])\b"]),
    ("oigo", [r"\b(слышу(\s+(тебя|вас|хорошо|отлично))?|слышим|все\s+слышу|да\s+слышу|тебя\s+слышно|вас\s+слышно|громко\s+и\s+четко|слушаю|слушаем|слышим\s+тебя)\b",
              r"\b(прием|при[ёе]м|на\s+связи|слышимость\s+хорошая|хорошо\s+слышно)\b"]),
    ("bien", [r"\b(все\s+(нормально|хорошо|заебись|отлично|путем|пучком|норм|окей|ок|круто)|я\s+(в\s+порядке|в\s+норме|норм|живо[йи]|жива|цел|цела|на\s+ногах)|живо[йи]|жива|жив|живы|цел|цела|целы|не\s+ранен|здоров|дышу|держимся|пока\s+жив|порядок|вс[ёе]\s+ок|вс[ёе]\s+в\s+порядке)\b"]),
    ("si", [r"\b(да|ага|угу|ок|окей|ладно|хорошо|понял|принял|точно|верно|конечно|разумеется|ясно|так\s+точно|есть|будет\s+сделано|само\s+собой|норм|лады|добро|принято)\b"]),
    ("no", [r"^\W*нет\b(?!.*(?:себя|меня|тебя))"]),
    ("ayuda", [r"\b(помоги\w*|помощь|спаси(те)?|спаса[йи]\w*|вытащи\w*|забери\w*|хелп|help|sos|выруча[йи]\w*|не\s+броса[йи](те)?|тащи\s+меня|подними\s+меня|прикр[оо][йи]\w*|прикрыва[йи]|на\s+помощь|мне\s+конец)\b",
               r"\b(не\s+могу\s+вы[йи]ти|застрял\w*|я\s+умираю|меня\s+убивают|теряю\s+хп|хп\s+мало)\b"]),
    ("aviso", [r"\b(осторожно|аккуратн\w*|сзади|за\s+спино[йи]|за\s+тобо[йи]|беги|убега[йи]|прячься|не\s+ходи|не\s+входи|не\s+заходи|опасно\w*|внимание|пиздец|конец|труп)\b",
               r"\b(он\s+(тут|рядом)|она\s+(тут|рядом)|они\s+(тут|рядом)|монстр|тварь|идет|бежит|преследует|гонится)\b",
               r"\b(собака|п[ёе]с|коил|коилхед|бракен|тумпер|щелкунчик|маска|мимик|джестер|шут|паук|жук|гигант|червь|пч[ёе]лы|ящерка|ящер|турель|мина|ловушка|блоха|слизень|гигродер|людоед|барбер|дворецки[йи]|левиафан)\b"]),
    ("que_pasa", [r"\b(что\s+(это|такое|было|произошло|случилось|стряслось|за\s+(шум|звук|звуки|хрень|фигня|дичь))|(что|ч[ёе]|чо)\s+за\s+(хрень|фигня|шум|звук|дичь|ху[йи]ня)|ч[ёео]\s+случилось|чо\s+за|каво|ты\s+о\s+ч[ёе]м|ты\s+про\s+что|а\s+ч[ёе]|думаешь|ч[ёе]\s+наш[ёе]л|что\s+наш[ёе]л)\b",
                  r"\b(ты\s+слышал|вы\s+слышали|что\s+там|че\s+там|чо\s+там|что\s+тут|че\s+тут|(что|ч[ёе]|чо|шо)\s+происходит|что\s+за\s+дела|в\s+ч[ёе]м\s+дело|какого\s+(хера|хуя|ч[ёе]рта)|кто\s+это)\b"]),
    ("miedo", [r"\b(страшно|жутко|боюсь|мне\s+страшно|не\s+нравится|жуть|кошмар|паника|ссыкотно|ужас|мне\s+плохо|стр[ёе]мно)\b",
               r"\b(слышу\s+(шаги|звуки|что\s+то|голос))\b"]),
    ("risa", [r"\bа?(ха|хе|хи|гы|хы){2,}а?\b", r"\b(лол|кек|ору|ржу|смешно|рофл|ахаха|угар|прикол|жиза|база|красава|красавчик|молодец|умничка|хахаха|вахаха|бугога|баян)\b"]),
    ("grito", [r"\bа{3,}h*\b",
               # Нечёткое сопоставление для растянутых криков и матов
               r"\bбл[яа]+т[ьб]?\b",
               r"\bсу[уа]+к[аа]?\b",
               r"\bпизд[ео]?[сц]?\b",
               r"\bоху[еи]+ть\b",
               r"\bнаху[йия]\b",
               r"\bниху[йия]\b",
               r"\bуеб[ао]+ли\b",
               r"\bсдохл[иы]\b",
               r"\bумерл[иы]\b",
               r"\b(пид[оа]р\w*|долбо[её]б\w*|гондон\w*|мудак\w*|мразь|залуп\w*|[её]б\w*ть|дэбил\w*|дебил\w*|отвали|отъебись)\b",
               r"\b(бля|сука|пиздец|пизда|пиздос|наху[йи]|ху[йи]ня|ебаны[йи]|охуеть|заебал|ебать|епт|нихуя|нахуя|уебали|раскрошил|сдохли|умерли|двести|200|иди\s+наху[йи]|пошел\s+наху[йи]|нихуя\s+себе|ох|о[йи]|ах|ух|фу|блин|боже|господи|мама|туши)\b",
               r"\b(нет\s+нет\s+нет|о[йи]\s+о[йи]\s+о[йи]|а[йи]\s+а[йи]\s+а[йи])\b"]),
    ("adios", [r"\b(пока|до\s+свидания|увидимся|всем\s+удачи|до\s+связи|счастливо|бб|бывай)\b"]),
]
_ACTOS = [(a, [re.compile(p) for p in ps]) for a, ps in ACTOS]

# Вопрос о личности: "ты кто?", "это кто?", "кто это сказал?", "кто там?"
QUIEN_RE = re.compile(
    r"\b((ты|вы)\s+кто|кто\s+(ты|вы)|это\s+кто|кто\s+это|"
    r"кто\s+(?:\w+\s+){0,2}(там|тут|здесь|говорит|говорил|сказал|шепчет|дышит|стоит|ид[её]т|стучит|звонит|кричит))\b"
)
# "кто это сделал?" — это НЕ вопрос о личности, а вопрос о событии
QUIEN_NO_RE = re.compile(
    r"\bкто\s+это\s+(сделал|сломал|убил|разбил|взял|открыл|поставил|бросил|сказал\s+что)\b"
)
# Короткие переспросы, которые раньше терялись
CORTAS_QUE = {"чё", "че", "чо", "шо", "чего", "что", "ась", "а", "м", "эм", "э", "хм"}
CORTAS_DONDE = {"где", "куда"}


@lru_cache(maxsize=50000)
def actos_de(norm, crudo=""):
    """Акты фразы. Вопросы о месте ("Где ты?") считаются 'busca', а не 'sitio'.
    norm — нормализованный текст (й->и, ё->е, без пунктуации), crudo — сырой.
    Возвращаемый набор только читается вызывающими, поэтому кэш безопасен."""
    res = {a for a, ps in _ACTOS if any(p.search(norm) for p in ps)}
    bajo = crudo.lower().strip(" ¡!¿?.,")
    if len(norm.split()) <= 5 and re.match(r"(да|ладно|ок|окей|ясно|понял|принял|ага|угу|хорошо)\b", bajo):
        res.add("si")
    if "?" in crudo or "¿" in crudo:
        res.add("pregunta")
    if "busca" in res:
        res -= {"aqui", "sitio"}
    palabras = norm.split()
    if "pregunta" in res and ("ты" in palabras or "вы" in palabras) and "я" not in palabras:
        res -= {"aqui", "sitio", "oigo", "bien", "voy", "si"}
    return res


# ---------------------------------------------------------------- что отвечает на что
RESPUESTAS = {
    "saludo": ["saludo", "busca", "aqui", "si"],
    "busca": ["aqui", "busca", "oigo", "saludo", "si"],
    "quien": ["aqui", "saludo", "busca", "oigo", "si"],
    "donde": ["aqui", "sitio", "ven", "voy", "grito"],
    "oir": ["oigo", "si", "aqui", "busca"],
    "llamada": ["aqui", "saludo", "si", "busca", "oigo"],
    "estado": ["bien", "si", "ayuda", "aqui"],
    "venir": ["voy", "si", "ven"],
    "ayuda": ["voy", "busca", "aviso", "ven", "oigo", "aqui"],
    "que_pasa": ["aviso", "miedo", "que_pasa", "grito", "busca"],
    "aviso": ["que_pasa", "grito", "miedo", "voy"],
    "grito": ["que_pasa", "busca", "voy", "grito"],
    "miedo": ["aviso", "que_pasa", "ven", "ayuda", "grito"],
    "risa": ["risa", "saludo", "bien"],
    "adios": ["adios", "no", "ayuda"],
}

MAX_PALABRAS = 10


def intencion(norm, crudo, es_nombre):
    """Что ищут в том, что сказали. es_nombre(слово) говорит, является ли слово чьим-то именем."""
    a = actos_de(norm, crudo)
    palabras = norm.split()
    if not palabras or len(palabras) > 20:
        return None
    pregunta = "pregunta" in a

    if re.search(r"\b((где|куда)\s+(\w+\s+){0,3}(ты|вы|все|всех|народ)|(ты|вы)\s+(\w+\s+){0,2}(где|куда)|где\s+все|куда\s+все|куда\s+(убежал\w*|пропал\w*|делся|уш[её]л|свалил\w*))\b", norm):
        return "donde"
    if re.search(r"\b(слышишь?\s+меня|слышите?\s+меня|меня\s+слышишь?|меня\s+слышите|меня\s+слышно|слышно\s+меня|копирую|при[ёе]м|как\s+слышно|хорошо\s+слышно|слышимость)\b", norm):
        return "oir"
    if re.search(r"\b((ты\s+(жив\w*|цел\w*|норм\w*|как|в\s+порядке))|как\s+(ты|вы|сам|дела|оно)|вы\s+(живы|целы|норм\w*)|тебе\s+плохо)\b", norm) and (pregunta or len(palabras) <= 6):
        return "estado"
    if re.search(r"\b(идешь?\s+(сюда|ко\s+мне|домо[йи])|бежишь?\s+сюда|поможешь?\s+мне|подо[йи]дешь|подо[йи]ди|ты\s+идешь|вы\s+идете|идешь|прид[её]шь|принес[её]шь)\b", norm) and (pregunta or len(palabras) <= 6):
        return "venir"

    # --- ВОПРОС О ЛИЧНОСТИ: раньше "ты кто" вообще не понимался ---
    if QUIEN_RE.search(norm) and not QUIEN_NO_RE.search(norm):
        return "quien"
    if len(palabras) <= 4 and re.search(r"\bэто\s+(ты|вы)\b", norm):
        return "quien"
    if len(palabras) <= 2 and "кто" in palabras:
        return "quien"
    if re.search(r"\b(какого\s+(хера|хуя|ч[ёе]рта)\s+(тут|здесь|ты|вы|это|там)|ты\s+кто\s+тако[йи]|вы\s+кто\s+такие)\b", norm):
        return "quien"

    if "que_pasa" in a:
        return "que_pasa"
    if "busca" in a:
        return "busca"
    if "ayuda" in a and len(palabras) <= 12:
        return "ayuda"
    if "grito" in a and len(palabras) <= 5:
        return "grito"
    if "aviso" in a and len(palabras) <= 9:
        return "aviso"
    if "miedo" in a and len(palabras) <= 6:
        return "miedo"
    if "risa" in a and len(palabras) <= 4:
        return "risa"

    resto = [w for w in palabras if not es_nombre(w)]
    # Формы без "й": normalizar превращает ой->ои, эй->эи, хей->хеи, слушай->слушаи.
    relleno = {"эх", "ой", "ои", "эй", "эи", "хей", "хеи", "брат", "сестра", "привет",
               "а", "и", "ну", "слушай", "слушаи", "народ", "ребята", "пацаны", "алло", "ало",
               "ау", "да", "эм", "э", "хм", "м", "слышь", "тут", "здесь", "там", "тут-то"}
    if len(resto) < len(palabras) and all(w in relleno for w in resto):
        return "llamada"
    if "saludo" in a and len(palabras) <= 4:
        return "saludo"
    if "adios" in a and len(palabras) <= 4:
        return "adios"

    # --- Короткие переспросы: "чё", "шо", "что", "где" одним словом ---
    if len(palabras) <= 2:
        if any(w in CORTAS_QUE for w in palabras):
            return "que_pasa"
        if any(w in CORTAS_DONDE for w in palabras):
            return "donde"
    return None


# ---------------------------------------------------------------- выбор
class Repertorio:
    """Фразы, которые можно использовать для ответа, с их актами и тем, кого они называют."""

    def __init__(self, curador, normalizar):
        self.c, self.norm = curador, normalizar
        self.frases = []
        self.usadas = []
        self.recargar()

    def recargar(self):
        c, raiz = self.c, os.path.join(self.c.central, "Efectos")
        frases = []
        for k, e in c.indice.items():
            # Битая запись индекса больше не роняет весь диалог
            try:
                if e.get("estado") != "activa":
                    continue
                dur = float(e.get("duracion") or 0)
                if dur > 6:
                    continue
                cats = e.get("categorias") or []
                copia, texto, activa = e.get("copia"), e.get("texto"), e.get("activa")
                if not cats or not copia or not texto or not activa:
                    continue
                jugador = k.split("/", 1)[0]
                wav = os.path.join(raiz, jugador,
                                   f"{cats[0]}__{os.path.splitext(os.path.basename(copia))[0]}.wav")
                opus = c._abs(activa)
                if not (os.path.exists(wav) and os.path.exists(opus)):
                    continue
                n = self.norm(texto)
                frases.append(dict(clave=jugador, texto=texto, actos=actos_de(n, texto),
                                   nombra=c.mencionados(texto), dur=dur, wav=wav, opus=opus))
            except (KeyError, IndexError, TypeError, ValueError, OSError):
                continue

        # Добавлен "grito": раньше вырезанные крики не использовались вообще
        tipo_a_acto = {"aqui": "aqui", "oigo": "oigo", "hola": "saludo", "bien": "bien",
                       "voy": "voy", "si": "si", "grito": "grito"}
        resp = getattr(c, "resp", None)
        if resp is not None:
            for clave, items in resp.indice.items():
                for archivo, e in items.items():
                    acto = tipo_a_acto.get(e.get("tipo"))
                    texto = e.get("texto")
                    if not acto or not texto:
                        continue
                    base = os.path.join(resp.raiz, clave, archivo)
                    if os.path.exists(base + ".wav") and os.path.exists(base + ".opus"):
                        frases.append(dict(clave=clave, texto=texto, actos={acto}, nombra=set(),
                                           dur=1.0, wav=base + ".wav", opus=base + ".opus"))
        self.frases = frases

    def elegir(self, texto, quien_habla, presentes, nombre_de_clave, max_voces=16):
        """Кандидаты для ответа на 'текст', сказанный 'quien_habla' (Steam-имя).
        presentes: Steam-имена в партии. nombre_de_clave: ключ источника -> Steam-имя."""
        norm = self.norm(texto)
        es_nombre = lambda w: bool(self.c.mencionados(w))
        intent = intencion(norm, texto, es_nombre)
        if intent is None:
            return None, []

        presentes_n = {self.norm(p) for p in presentes}
        nombrados = {self.norm(s) for s in self.c.mencionados(texto)}
        habla_n = self.norm(quien_habla)

        candidatas = []
        for f in self.frases:
            voz = nombre_de_clave(f["clave"])
            voz_n = self.norm(voz or "")
            if not voz or voz_n == habla_n or voz_n not in presentes_n:
                continue
            if nombrados and voz_n not in nombrados and intent in ("llamada", "donde", "oir", "estado", "venir", "quien"):
                continue
            nombra_n = {self.norm(s) for s in f["nombra"]}
            if nombra_n - presentes_n:
                continue
            if nombra_n and habla_n not in nombra_n:
                continue
            if len(self.norm(f["texto"]).split()) > MAX_PALABRAS or f["dur"] > 4.5:
                continue

            mejor = next((i for i, acto in enumerate(RESPUESTAS[intent]) if acto in f["actos"]), None)
            if mejor is None:
                continue

            p = 10 - 2 * mejor
            if habla_n in nombra_n:
                p += 3
            p -= max(0, f["dur"] - 3) * 0.7
            if f["wav"] in self.usadas:
                p -= 6
            p += random.random() * 1.5
            candidatas.append((p, voz, f))

        candidatas.sort(key=lambda x: -x[0])
        res, voces = [], set()
        for p, voz, f in candidatas:
            if voz in voces:
                continue
            voces.add(voz)
            res.append(dict(voz=voz, clave=f["clave"], texto=f["texto"], wav=f["wav"],
                            opus=f["opus"], puntos=round(p, 1)))
            if len(res) >= max_voces:
                break
        return intent, res

    def usada(self, wav):
        self.usadas = (self.usadas + [wav])[-40:]