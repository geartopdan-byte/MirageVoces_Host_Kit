"""Отчёт ночи: веб-страница (один .html файл с аудио внутри) с тем, что произошло в партии:
награды, смерти с последними словами, вопросы, на которые ответил монстр (вопрос и ответ), крики,
скримеры, кто больше говорил и лучшие фразы.
Генерируется mirage_vivo.py при закрытии игры в Mirage/Biblioteca/noches/<дата>.html, на основе
Centralizado/Vivo/eventos.jsonl (пишет мод) и resultados.jsonl (что понял Whisper).
Открывается двойным кликом и пересылается в WhatsApp/Discord: ничего дополнительного не нужно.
Ручное использование:  python resumen_noche.py    (перегенерирует отчёт последней партии)
"""
import base64
import datetime as dt
import html
import json
import os
import random
import re
import shutil
import subprocess

AQUI = os.path.dirname(os.path.abspath(__file__))

# Ключи — внутренние имена мода (на испанском/английском), значения — отображаемые имена на русском.
MONSTRUOS = {
    "Flowerman": "Бракен", "Crawler": "Тумпер", "Hoarding bug": "Жук-накопитель", "Spring": "Коилхед",
    "Jester": "Джестер", "Blob": "Гигродер", "Centipede": "Блоха-ловушка", "Bunker Spider": "Паук",
    "MouthDog": "Пёс без глаз", "ForestGiant": "Гигант", "Masked": "Маскированный", "Nutcracker": "Щелкунчик",
    "Butler": "Дворецкий", "Girl": "Призрак девочки", "Puffer": "Споровая ящерица", "Baboon hawk": "Бабаун-ястреб",
    "Earth Leviathan": "Земной левиафан", "RadMech": "Старая птица", "Clay Surgeon": "Барбер", "Maneater": "Людоед",
}

CAUSAS = {
    "Unknown": "неизвестно", "Bludgeoning": "забит до смерти", "Gravity": "упал с высоты", "Blast": "взорвался",
    "Strangulation": "задушен", "Suffocation": "задохнулся", "Mauling": "растерзан", "Gunshots": "застрелен",
    "Crushing": "раздавлен", "Drowning": "утонул", "Abandoned": "брошен на луне",
    "Electrocution": "удар током", "Kicking": "запинан", "Burning": "сгорел", "Stabbing": "зарезан",
    "Fan": "вентилятор", "Inertia": "столкновение", "Snipped": "разрезан пополам",
}

SUSTOS = [
    ("imita", "Монстры, имитировавшие голос"), ("respuesta", "Вопросы, на которые ответило нечто нечеловеческое"),
    ("solo", "Шёпот тому, кто был один"), ("ultimas", "Последние слова, повторённые монстром"),
    ("cadaver", "Трупы, которые шептали"), ("walkie", "Фальшивые рации"), ("puerta", "Голоса за дверью"),
    ("altavoz", "Погибшие через динамик корабля"), ("bracken", "Фразы Бракена"),
    ("bracken_enfado", "Разы, когда Бракен разозлился"),
]


def leer_jsonl(ruta):
    out = []
    try:
        with open(ruta, encoding="utf-8-sig") as f:  # мод (C#) пишет BOM в начале
            for linea in f:
                try:
                    out.append(json.loads(linea))
                except ValueError:
                    pass
    except OSError:
        pass
    return out


def audio_b64(ruta):
    """Аудио в opus, встроенное в страницу (можно делиться без лишних файлов)."""
    if not ruta or not os.path.exists(ruta):
        return None
    r = subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "fatal", "-i", ruta, "-t", "8", "-ac", "1", "-ar", "48000",
                        "-c:a", "libopus", "-b:a", "24k", "-f", "ogg", "-"], capture_output=True)
    return base64.b64encode(r.stdout).decode() if r.returncode == 0 and r.stdout else None


def tramo_seguido(frases, desde, hasta):
    """Одно аудио от 'desde' до 'hasta' (в секундах) с фразами человека на своих местах
    и тишиной между ними: слышно как было на самом деле, подряд. Возвращает base64 или None."""
    import numpy as np
    from respuestas import cargar_audio
    sr = 24000
    pista = np.zeros(int((hasta - desde) * sr), dtype=np.float32)
    puesto = False
    for inicio, ruta in frases:
        audio = cargar_audio(ruta, sr)
        a = int((inicio - desde) * sr)
        b0 = max(0, -a)                         # если началось до окна, обрезается начало
        a = max(0, a)
        n = min(len(audio) - b0, len(pista) - a)
        if n > 0:
            pista[a:a + n] += audio[b0:b0 + n]
            puesto = True
    if not puesto:
        return None
    pista = np.clip(pista, -1, 1)
    r = subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "fatal", "-f", "f32le", "-ar", str(sr), "-ac", "1", "-i", "-",
                        "-c:a", "libopus", "-b:a", "24k", "-f", "ogg", "-"], input=pista.tobytes(), capture_output=True)
    return base64.b64encode(r.stdout).decode() if r.returncode == 0 and r.stdout else None


def reproductor(ruta):
    b = audio_b64(ruta)
    return f'<audio controls preload="none" src="data:audio/ogg;base64,{b}"></audio>' if b else ""


def esc(t):
    return html.escape(str(t or ""))


def generar(mirage_dir, nombres=None, salida=None):
    """Создаёт страницу и возвращает её путь (или None, если не было партии)."""
    vivo = os.path.join(mirage_dir, "Centralizado", "Vivo")
    eventos = [e for e in leer_jsonl(os.path.join(vivo, "eventos.jsonl")) if e.get("tipo") != "invocacion"]
    # tarde.jsonl: то, что понялось слишком поздно для реакции (партии с большим кол-вом людей)
    todas = leer_jsonl(os.path.join(vivo, "resultados.jsonl")) + leer_jsonl(os.path.join(vivo, "tarde.jsonl"))
    todas.sort(key=lambda f: f.get("inicio") or f.get("t", 0))
    frases = [f for f in todas if f.get("texto")]
    if not eventos and not todas:
        return None

    nombre = lambda j: (nombres or {}).get(j, j)
    tiempos = [e["t"] for e in eventos] + [f["t"] for f in todas]
    ini, fin = dt.datetime.fromtimestamp(min(tiempos)), dt.datetime.fromtimestamp(max(tiempos))
    lunas = [e.get("detalle") for e in eventos if e["tipo"] == "luna"]
    # партии до версии 0.6.0 не записывали смерти и луны
    con_diario = any(e["tipo"] in ("luna", "muerte", "despegue") for e in eventos)
    jugadores = sorted({nombre(f["jugador"]) for f in frases} | {nombre(e["jugador"]) for e in eventos if e.get("jugador")})

    def audio_de(f):
        """Аудио фразы: копия из сессии (всё сказанное) или, если нет, сохранённая фраза."""
        for ruta in (f.get("audio"), os.path.join(mirage_dir, f["activa"]) if f.get("activa") else None):
            if ruta and os.path.exists(ruta):
                return ruta
        return None

    def hora(f):
        """Когда было сказано (не когда Whisper закончил писать)."""
        return f.get("inicio") or f["t"]

    def basura(f):
        """Whisper не умеет писать крик: оставляет пусто, пишет "¡¡¡¡¡", "Подпишись!" или буквы в цикле."""
        t = (f.get("texto") or "").strip()
        letras = re.sub(r"[^a-zа-яё]", "", t.lower())
        return (not letras or "подпишись" in letras or "субтитры" in letras or "реклама" in letras
                or len(set(letras)) <= 3 and len(letras) > 6)

    def mostrar(f):
        return "(крик)" if basura(f) else f["texto"]

    def de(f, quien):
        return nombre(f["jugador"]) == nombre(quien)

    def limpia(f):
        """Убирает то, что Whisper выдумывает: 'хахаха' на 300 букв или одно слово в цикле."""
        w = f["texto"].split()
        return w and max(len(x) for x in w) <= 20 and len(set(x.lower() for x in w)) > len(w) / 2

    # ---- смерти: последние 3 вещи, которые сказал человек, последняя с аудио ----
    muertes = []
    for e in (e for e in eventos if e["tipo"] == "muerte"):
        quien = e.get("jugador")
        antes = [f for f in frases if de(f, quien) and e["t"] - 90 <= hora(f) <= e["t"] + 5 and limpia(f)][-1:]
        # То, что сказал умирающий от 10 с до до 5 с после (если фраза началась раньше, входит её конец).
        charla = sorted((f for f in todas if de(f, quien) and audio_de(f)
                         and hora(f) + (f.get("dur") or 0) >= e["t"] - 10 and hora(f) <= e["t"] + 5), key=hora)
        luna = next((l.get("detalle") for l in reversed(eventos) if l["tipo"] == "luna" and l["t"] <= e["t"]), "")
        killer = MONSTRUOS.get(e.get("otro"), e.get("otro"))
        causa = CAUSAS.get(e.get("detalle"), e.get("detalle") or "")
        muertes.append((quien, luna, killer, causa, antes, e["t"], charla))

    # ---- кто больше говорил ----
    habla = {}
    for f in frases:
        habla[nombre(f["jugador"])] = habla.get(nombre(f["jugador"]), 0) + 1
    maximo = max(habla.values(), default=1)

    # ---- скримеры ----
    cuenta = {t: sum(1 for e in eventos if e["tipo"] == t) for t, _ in SUSTOS}

    # ---- ответы: вопрос (с аудио) и то, чем ответил монстр ----
    respuestas = []
    for e in (e for e in eventos if e["tipo"] == "respuesta"):
        texto_pregunta, _, como = (e.get("detalle") or "").partition(" -> ")
        preg = [f for f in frases if de(f, e.get("otro")) and e["t"] - 40 <= f["t"] <= e["t"] + 2]
        exacta = [f for f in preg if f["texto"].strip() == texto_pregunta.strip()]
        pregunta = (exacta or preg[-1:] or [None])[-1]
        respuestas.append((e, texto_pregunta, como, pregunta))
    respuestas = respuestas[:8]
    susurros = [e for e in eventos if e["tipo"] == "solo"][:4]

    # ---- крики: почти всегда это значит, что кого-то напугали ----
    def es_grito(f):
        """Настоящий крик: короткий, с "!" или "ааа", а не фраза про помощь мимоходом."""
        texto = f["texto"]
        n = texto.lower()
        palabras = n.split()
        if not palabras or len(palabras) > 8:
            return False
        if re.search(r"\b(a{3,}h*|ah{2,}|a+y{2,}|ay ay|помогите|спасите|мам[ао]|боже|страшно|жутко|"
                     r"блять|сука|пиздец|нахуй|хуй|пизда|блядь|ёбаный|аааа|оооо|уууу|"
                     r"ой блять|ох блять|ёпт|ёкарный)\b", n):
            return True
        exclama = "!" in texto
        if exclama and re.search(r"\b(помоги|помогите|спаси|спасите|беги|бегите|убегай|вытащи|"
                                 r"осторожно|сзади|не ходи|не входи)\b", n):
            return True
        return exclama and len(palabras) <= 4 and re.search(
            r"\b(блять|сука|пиздец|нахуй|хуй|пизда|боже|нет нет|ой|ух|уй|ай|гг)\b", n) is not None

    def contexto(f):
        """Что произошло рядом с этим криком (20 с до или после)."""
        cerca = [e for e in eventos if abs(e["t"] - hora(f)) <= 20]
        for e in cerca:
            if e["tipo"] == "muerte" and de(f, e.get("jugador")):
                return "прямо перед смертью" if e["t"] >= hora(f) else "при смерти"
        textos = {
            "muerte": lambda e: f"когда умер {nombre(e.get('jugador'))}",
            "respuesta": lambda e: f"после того как нечто ответило голосом {nombre(e.get('jugador'))}",
            "solo": lambda e: "один, услышав голос",
            "imita": lambda e: f"рядом {MONSTRUOS.get(e.get('detalle'), e.get('detalle'))}, имитирующий {nombre(e.get('jugador'))}",
            "puerta": lambda e: "голос за дверью",
            "walkie": lambda e: "голос по рации",
            "cadaver": lambda e: "с шепчущим трупом",
            "bracken": lambda e: "Бракен сверху",
            "bracken_enfado": lambda e: "Бракен преследует",
        }
        for e in sorted(cerca, key=lambda e: abs(e["t"] - hora(f))):
            if e["tipo"] in textos:
                return textos[e["tipo"]](e)
        return ""

    def pico(f):
        return f.get("vol_pico", f.get("vol_media"))

    volumenes = {}
    for f in todas:
        if pico(f) is not None:
            volumenes.setdefault(nombre(f["jugador"]), []).append(pico(f))
    normal = {j: sorted(v)[len(v) // 2] for j, v in volumenes.items() if len(v) >= 5}

    def fuerte(f):
        """Его самые громкие полсекунды превышают норму на 6 дБ (у каждого микрофона своя норма)."""
        base = normal.get(nombre(f["jugador"]))
        if base is None or pico(f) is None or pico(f) < base + 6 or (f.get("dur") or 0) > 10:
            return False
        # Громко — не значит страшно: "ПРИВЕТ!" или "проверка голоса" на повышенных — не скример.
        texto = (f.get("texto") or "").lower()
        if re.search(r"\b(привет|голос|проверка|ладно|давай|пошли|до свидания)\b", texto):
            return False
        return basura(f) or "!" in texto or len(texto.split()) <= 2

    gritos = [f for f in todas if audio_de(f) and ((f.get("texto") and es_grito(f) and limpia(f)) or fuerte(f))]
    por_gritos = {}
    for f in gritos:
        por_gritos[nombre(f["jugador"])] = por_gritos.get(nombre(f["jugador"]), 0) + 1
    # сначала те, у которых есть контекст вокруг
    gritos = sorted(gritos, key=lambda f: (contexto(f) == "", -(pico(f) or -99)))[:15]
    gritos.sort(key=hora)

    # ---- фразы ночи ----
    rnd = random.Random(int(min(tiempos)))
    candidatas = [f for f in frases if f.get("guardada") and 3 <= len(f["texto"].split()) <= 18 and limpia(f)
                  and audio_de(f) and f not in gritos]
    destacadas = [f for f in candidatas if set(f.get("categorias") or []) & {"risa", "ayuda", "nombre"}]
    resto = [f for f in candidatas if f not in destacadas]
    rnd.shuffle(destacadas)
    rnd.shuffle(resto)
    mejores = (destacadas + resto)[:6]

    # ---- награды ----
    premios = []
    if habla:
        j, n = max(habla.items(), key=lambda x: x[1])
        premios.append(("🗣️", "Самый разговорчивый", j, f"{n} фраз{'а' if n == 1 else 'ы' if n < 5 else ''}"))
    if por_gritos:
        j, n = max(por_gritos.items(), key=lambda x: x[1])
        premios.append(("😱", "Самый пугливый", j, f"{n} крик{'' if n == 1 else 'а' if n < 5 else 'ов'}"))
    if muertes:
        primero = min(muertes, key=lambda m: m[5])
        premios.append(("⚰️", "Первый погибший", nombre(primero[0]), primero[2] or primero[3]))
        veces = {}
        for m in muertes:
            veces[nombre(m[0])] = veces.get(nombre(m[0]), 0) + 1
        j, n = max(veces.items(), key=lambda x: x[1])
        if n > 1:
            premios.append(("💀", "Больше всех смертей", j, f"{n} раз{'а' if n < 5 else ''}"))
    if con_diario:
        vivos = [j for j in jugadores if j not in {nombre(m[0]) for m in muertes}]
        if vivos:
            premios.append(("🛡️", "Выживший", ", ".join(vivos), "не умер за всю ночь"))

    # ---------------- HTML ----------------
    h = []
    h.append(f"""<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Ночь с {ini:%d/%m}</title>
<style>
:root{{--bg:#0b0d0c;--card:#141816;--line:#232a26;--txt:#e7ece9;--dim:#8d9a93;--acc:#c8ff5a;--red:#ff5a5a}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--txt);font:16px/1.5 system-ui,Segoe UI,sans-serif}}
main{{max-width:860px;margin:0 auto;padding:28px 16px 60px}}
h1{{font-size:30px;margin:0 0 4px;letter-spacing:.5px}}.sub{{color:var(--dim);margin:0 0 24px}}
h2{{font-size:15px;text-transform:uppercase;letter-spacing:2px;color:var(--acc);margin:32px 0 12px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px;margin:10px 0}}
.row{{display:flex;gap:12px;align-items:center;flex-wrap:wrap}}.dim{{color:var(--dim)}}.red{{color:var(--red)}}
.chips span{{display:inline-block;background:#1c2420;border:1px solid var(--line);border-radius:99px;padding:2px 10px;margin:2px 4px 2px 0;font-size:14px}}
.bar{{height:10px;background:var(--acc);border-radius:99px;opacity:.85}}.barbox{{flex:1;min-width:120px;background:#1c2420;border-radius:99px}}
.who{{width:150px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:10px}}
.num{{font-size:28px;font-weight:700;color:var(--acc)}}q{{font-style:italic}}audio{{height:32px;max-width:100%}}
.dialog{{display:grid;grid-template-columns:auto 1fr;gap:6px 12px;align-items:center;margin-top:8px}}
.tag{{font-size:12px;text-transform:uppercase;letter-spacing:1px;color:var(--dim)}}.bicho{{color:var(--red)}}
.premio .ico{{font-size:26px}}.premio b{{display:block}}
footer{{color:var(--dim);font-size:13px;margin-top:40px;text-align:center}}
.muerte-audio{{margin-top:10px;display:grid;gap:4px;max-width:420px}}.muerte-audio audio{{width:100%}}
.linea{{position:relative;height:6px;background:#1c2420;border-radius:99px}}
.linea span{{position:absolute;top:-3px;width:3px;height:12px;background:var(--red);border-radius:2px}}
button.seguido{{margin:8px 0;background:var(--acc);color:#0b0d0c;border:0;border-radius:99px;padding:4px 14px;font-weight:600;cursor:pointer}}
</style>
<script>
function seguido(btn){{
const audios=[...btn.parentElement.querySelectorAll('audio')];
audios.forEach(a=>{{a.pause();a.currentTime=0;a.onended=null}});
audios.forEach((a,i)=>{{a.onended=()=>audios[i+1]&&audios[i+1].play()}});
audios[0]&&audios[0].play();
}}
</script></head><body><main>
<h1>🌙 Ночь с {ini:%d/%m/%Y}</h1>
<p class="sub">{len(jugadores)} игрок{'ов' if len(jugadores) != 1 else ''}{f" · {len(lunas)} лун{'а' if len(lunas)==1 else 'ы' if len(lunas)<5 else ''}" if lunas else ""} · {ini:%H:%M}–{fin:%H:%M} ({int((fin - ini).total_seconds() // 60)} мин)</p>
<div class="chips">{''.join(f'<span>{esc(j)}</span>' for j in jugadores)}</div>""")
    if lunas:
        h.append(f'<div class="chips" style="margin-top:6px">{" ".join(f"<span>🪐 {esc(l)}</span>" for l in lunas)}</div>')
    if premios:
        h.append("<h2>🏆 Награды ночи</h2><div class='grid'>")
        for ico, titulo, quien, extra in premios:
            h.append(f'<div class="card premio"><span class="ico">{ico}</span><b>{esc(titulo)}</b>{esc(quien)} '
                     f'<span class="dim">· {esc(extra)}</span></div>')
        h.append("</div>")
    h.append("<h2>💀 Смерти</h2>")
    if not con_diario:
        h.append('<div class="card dim">Эта партия была до обновления, которое записывает смерти: '
                 'теперь они будут здесь, с последними словами.</div>')
    elif not muertes:
        h.append('<div class="card dim">Никто не умер. Подозрительно.</div>')
    for quien, luna, killer, causa, antes, t_muerte, charla in muertes:
        como = esc(killer) if killer else esc(causa)
        h.append(f'<div class="card"><div class="row"><b class="red">{esc(nombre(quien))}</b>'
                 f'<span class="dim">{esc(luna)} · {como}</span></div>')
        if antes:
            h.append(f'<div class="dialog"><span class="tag">последние слова</span><div class="row">'
                     f'<q>{esc(antes[0]["texto"])}</q></div></div>')
        tramo = tramo_seguido([(hora(f), audio_de(f)) for f in charla], t_muerte - 10, t_muerte + 5) if charla else None
        if tramo:
            h.append(f'<div class="muerte-audio"><span class="tag">🎧 10 с до · смерть · 5 с после</span>'
                     f'<audio controls preload="none" src="data:audio/ogg;base64,{tramo}"></audio>'
                     f'<div class="linea"><span style="left:66.7%"></span></div></div>')
        h.append("</div>")
    if respuestas or susurros:
        h.append("<h2>👂 Ответило нечто нечеловеческое</h2>")
        for e, texto_pregunta, como, pregunta in respuestas:
            voz = nombre(e.get("jugador"))
            h.append(f'<div class="card"><div class="dialog">'
                     f'<span class="tag">{esc(nombre(e.get("otro")))}</span><div class="row"><q>{esc(texto_pregunta)}</q>'
                     f'{reproductor(audio_de(pregunta)) if pregunta else ""}</div>'
                     f'<span class="tag bicho">«{esc(voz)}»</span><div class="row">{reproductor(e.get("archivo"))}'
                     f'<span class="dim">{esc(como)}… но это был не {esc(voz)}</span></div></div></div>')
        for e in susurros:
            h.append(f'<div class="card"><b>{esc(nombre(e.get("jugador")))}</b> остался один и услышал голос: '
                     f'<b>{esc(nombre(e.get("otro")))}</b>.<div style="margin-top:6px">{reproductor(e.get("archivo"))}</div></div>')
    if gritos:
        h.append("<h2>😱 Крики ночи</h2>")
        for f in gritos:
            ctx = contexto(f)
            h.append(f'<div class="card"><div class="row"><b>{esc(nombre(f["jugador"]))}</b><q>{esc(mostrar(f))}</q></div>'
                     f'{f"<div class=dim>{esc(ctx)}</div>" if ctx else ""}'
                     f'<div style="margin-top:6px">{reproductor(audio_de(f))}</div></div>')
    activos = [(t, txt) for t, txt in SUSTOS if cuenta[t]]
    if activos:
        h.append("<h2>🎃 Скримеры, которые сработали</h2>")
        h.append('<div class="grid">' + "".join(f'<div class="card"><div class="num">{cuenta[t]}</div>{esc(txt)}</div>'
                                                for t, txt in activos) + "</div>")
    h.append("<h2>🗣️ Кто больше говорил</h2><div class='card'>")
    for j, n in sorted(habla.items(), key=lambda x: -x[1]):
        h.append(f'<div class="row" style="margin:6px 0"><span class="who">{esc(j)}</span><div class="barbox">'
                 f'<div class="bar" style="width:{100 * n / maximo:.0f}%"></div></div><span class="dim">{n}</span></div>')
    h.append("</div>")
    if mejores:
        h.append("<h2>💬 Фразы ночи</h2>")
        for f in mejores:
            h.append(f'<div class="card"><div class="row"><b>{esc(nombre(f["jugador"]))}</b><q>{esc(f["texto"])}</q></div>'
                     f'<div style="margin-top:6px">{reproductor(audio_de(f))}</div></div>')
    h.append(f'<footer>MirageVoces · сгенерировано {dt.datetime.now():%d/%m/%Y %H:%M}</footer></main></body></html>')
    carpeta = os.path.join(mirage_dir, "Biblioteca", "noches")
    os.makedirs(carpeta, exist_ok=True)
    salida = salida or os.path.join(carpeta, f"{ini:%Y-%m-%d_%H%M}.html")
    with open(salida, "w", encoding="utf-8") as fh:
        fh.write("\n".join(h))
    return salida


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    with open(os.path.join(AQUI, "config.json"), encoding="utf-8") as f:
        cfg = json.load(f)
    mirage = os.path.join(cfg["carpeta_juego"], "Mirage")
    try:
        with open(os.path.join(mirage, "Centralizado", "jugadores.json"), encoding="utf-8") as f:
            nombres = json.load(f)
    except (OSError, ValueError):
        nombres = {}
    nombres["Tu"] = cfg.get("mi_nombre_steam", "Ты")
    pagina = generar(mirage, nombres)
    if pagina:
        print(f"Отчёт ночи: {pagina}")
        # Копия отчёта в папку кита: <кит>/Отчет/Отчет_ночи_<дата>_<время>.html
        # Оригинал в игре не трогаем; сбой копии не ломает генерацию.
        try:
            carpeta_otchet = os.path.join(AQUI, "Отчет")
            os.makedirs(carpeta_otchet, exist_ok=True)
            sello = dt.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            ext = os.path.splitext(pagina)[1] or ".html"
            destino = os.path.join(carpeta_otchet, f"Отчет_ночи_{sello}{ext}")
            shutil.copy2(pagina, destino)
            print(f"Копия отчёта: {destino}")
        except Exception as ex:
            print(f"Не удалось скопировать отчёт в кит: {ex}")
    else:
        print("Нет данных ни об одной партии.")