"""Отчёт всей игры: агрегирует статистику всех партий из архива Historial."""
import datetime as dt
import html
import json
import os

AQUI = os.path.dirname(os.path.abspath(__file__))

MONSTRUOS = {
    "Flowerman": "Бракен", "Crawler": "Тумпер", "Hoarding bug": "Жук-накопитель", "Spring": "Коилхед",
    "Jester": "Джестер", "Blob": "Гигродер", "Centipede": "Блоха-ловушка", "Bunker Spider": "Паук",
    "MouthDog": "Пёс без глаз", "ForestGiant": "Гигант", "Masked": "Маскированный", "Nutcracker": "Щелкунчик",
    "Butler": "Дворецкий", "Girl": "Призрак девочки", "Puffer": "Споровая ящерица", "Baboon hawk": "Бабаун-ястреб",
    "Earth Leviathan": "Земной левиафан", "RadMech": "Старая птица", "Clay Surgeon": "Барбер", "Maneater": "Людоед",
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
        with open(ruta, encoding="utf-8-sig") as f:
            for linea in f:
                try:
                    out.append(json.loads(linea))
                except ValueError:
                    pass
    except OSError:
        pass
    return out

def generar(mirage_dir, nombres=None, salida=None):
    historial_dir = os.path.join(mirage_dir, "Centralizado", "Historial")
    if not os.path.isdir(historial_dir):
        return None
        
    eventos_totales = []
    frases_totales = []
    partidos = 0
    tiempo_total_seg = 0
    
    for carpeta in sorted(os.listdir(historial_dir)):
        ruta_carpeta = os.path.join(historial_dir, carpeta)
        if not os.path.isdir(ruta_carpeta):
            continue
        
        eventos = [e for e in leer_jsonl(os.path.join(ruta_carpeta, "eventos.jsonl")) if e.get("tipo") != "invocacion"]
        todas = leer_jsonl(os.path.join(ruta_carpeta, "resultados.jsonl")) + leer_jsonl(os.path.join(ruta_carpeta, "tarde.jsonl"))
        
        if not eventos and not todas:
            continue
        
        partidos += 1
        tiempos = [e["t"] for e in eventos] + [f["t"] for f in todas if f.get("t")]
        if tiempos:
            tiempo_total_seg += max(tiempos) - min(tiempos)
            
        eventos_totales.extend(eventos)
        frases_totales.extend([f for f in todas if f.get("texto")])
        
    if partidos == 0:
        return None
        
    nombre = lambda j: (nombres or {}).get(j, j)
    
    habla = {}
    for f in frases_totales:
        j = nombre(f["jugador"])
        habla[j] = habla.get(j, 0) + 1
    maximo = max(habla.values(), default=1)
        
    muertes = [e for e in eventos_totales if e["tipo"] == "muerte"]
    muertes_count = {}
    for m in muertes:
        j = nombre(m.get("jugador"))
        muertes_count[j] = muertes_count.get(j, 0) + 1
        
    cuenta_sustos = {t: sum(1 for e in eventos_totales if e["tipo"] == t) for t, _ in SUSTOS}
    activos = [(t, txt) for t, txt in SUSTOS if cuenta_sustos[t]]
    
    horas = tiempo_total_seg // 3600
    minutos = (tiempo_total_seg % 3600) // 60

    h = []
    h.append(f"""<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Глобальный отчёт</title>
<style>
:root{{--bg:#0b0d0c;--card:#141816;--line:#232a26;--txt:#e7ece9;--dim:#8d9a93;--acc:#c8ff5a;--red:#ff5a5a}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--txt);font:16px/1.5 system-ui,Segoe UI,sans-serif}}
main{{max-width:860px;margin:0 auto;padding:28px 16px 60px}}
h1{{font-size:30px;margin:0 0 4px;letter-spacing:.5px}}.sub{{color:var(--dim);margin:0 0 24px}}
h2{{font-size:15px;text-transform:uppercase;letter-spacing:2px;color:var(--acc);margin:32px 0 12px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px;margin:10px 0}}
.row{{display:flex;gap:12px;align-items:center;flex-wrap:wrap}}.dim{{color:var(--dim)}}.red{{color:var(--red)}}
.bar{{height:10px;background:var(--acc);border-radius:99px;opacity:.85}}.barbox{{flex:1;min-width:120px;background:#1c2420;border-radius:99px}}
.who{{width:150px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:10px}}
.num{{font-size:28px;font-weight:700;color:var(--acc)}}
footer{{color:var(--dim);font-size:13px;margin-top:40px;text-align:center}}
</style></head><body><main>
<h1>📊 Глобальный отчёт</h1>
<p class="sub">Всего партий: <b>{partidos}</b> · Общее время в игре: <b>{horas}ч {minutos}мин</b></p>""")

    h.append("<h2>🗣️ Кто больше говорил (за всё время)</h2><div class='card'>")
    for j, n in sorted(habla.items(), key=lambda x: -x[1])[:10]:
        h.append(f'<div class="row" style="margin:6px 0"><span class="who">{html.escape(j)}</span><div class="barbox">'
                 f'<div class="bar" style="width:{100 * n / maximo:.0f}%"></div></div><span class="dim">{n}</span></div>')
    h.append("</div>")

    if muertes_count:
        h.append("<h2>💀 Больше всех смертей</h2><div class='card'>")
        for j, n in sorted(muertes_count.items(), key=lambda x: -x[1])[:5]:
            h.append(f'<div class="row" style="margin:6px 0"><span class="who">{html.escape(j)}</span><span class="red">{n} раз</span></div>')
        h.append("</div>")

    if activos:
        h.append("<h2>🎃 Скримеры (всего)</h2>")
        h.append('<div class="grid">' + "".join(f'<div class="card"><div class="num">{cuenta_sustos[t]}</div>{html.escape(txt)}</div>'
                                                for t, txt in activos) + "</div>")

    h.append(f'<footer>MirageVoces · сгенерировано {dt.datetime.now():%d/%m/%Y %H:%M}</footer></main></body></html>')
    
    carpeta = os.path.join(AQUI, "Отчет")
    os.makedirs(carpeta, exist_ok=True)
    salida = salida or os.path.join(carpeta, "Отчет_всей_игры.html")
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
    print(generar(mirage, nombres) or "Нет данных в архиве (нужно сыграть хотя бы одну партию с новым mirage_vivo.py).")