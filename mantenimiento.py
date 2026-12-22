"""
Обслуживание библиотеки Mirage:
  1) удаляет тестовый мусор (test_) из Biblioteca, Respuestas, Activas, Efectos
     (файлы + индексы + nombres.txt), считая каждый файл ОДИН раз
  2) сбрасывает метку resp у активных фраз, чтобы новые правила respuestas.py
     заново вытащили короткие ответы

Запуск:
  python mantenimiento.py --dry-run       # только показать, ничего не менять
  python mantenimiento.py --limit 150     # почистить + сбросить 150 лучших фраз
  python mantenimiento.py --limit 0       # почистить + сбросить ВСЕ (очень долго)
"""
import argparse
import json
import os
import shutil
import time

AQUI = os.path.dirname(os.path.abspath(__file__))
TS = time.strftime("%Y%m%d_%H%M%S")


def load(p):
    try:
        with open(p, encoding="utf-8-sig") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def load_strict(p):
    """Для главного индекса: если файл есть, но не читается — лучше остановиться."""
    if not os.path.exists(p):
        return None, "файл не найден"
    try:
        with open(p, encoding="utf-8-sig") as f:
            return json.load(f), None
    except (OSError, ValueError) as e:
        return None, f"не читается: {e}"


def save(p, data):
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def backup(p):
    if os.path.exists(p):
        b = f"{p}.backup_{TS}"
        shutil.copy2(p, b)
        return os.path.basename(b)
    return None


def rm(p):
    try:
        os.remove(p)
        return 1
    except OSError:
        return 0


def es_test(s):
    return "test_" in str(s).lower()


def filtrar_nombres(p, dry):
    if not os.path.exists(p):
        return 0
    with open(p, encoding="utf-8-sig") as f:
        lineas = f.readlines()
    kept = [l for l in lineas if not es_test(l)]
    n = len(lineas) - len(kept)
    if n and not dry:
        backup(p)
        with open(p, "w", encoding="utf-8") as f:
            f.writelines(kept)
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=os.path.join(AQUI, "config.json"))
    ap.add_argument("--limit", type=int, default=150, help="сколько фраз сбросить (0 = все)")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    dry = args.dry_run

    cfg = load(args.config)
    juego = cfg.get("carpeta_juego")
    if not juego or not os.path.isdir(juego):
        print(f"[ОШИБКА] Не нахожу игру: {juego}. Проверь 'carpeta_juego' в config.json")
        input("\nEnter...")
        return

    base = os.path.join(juego, "Mirage")
    bib = os.path.join(base, "Biblioteca")
    central = os.path.join(base, "Centralizado")
    resp = os.path.join(central, "Respuestas")
    activas = os.path.join(central, "Activas")
    efectos = os.path.join(central, "Efectos")
    bib_idx = os.path.join(bib, "indice.json")
    resp_idx = os.path.join(resp, "indice.json")

    print("=" * 74)
    print("  ОБСЛУЖИВАНИЕ БИБЛИОТЕКИ MIRAGE" + ("  [ПРОБНЫЙ ПРОГОН]" if dry else ""))
    print("=" * 74)
    print(f"  База: {base}")

    indice, err = load_strict(bib_idx)
    if err:
        print(f"\n[ОШИБКА] Biblioteca/indice.json — {err}")
        print("Ничего не делаю, чтобы не потерять данные.")
        input("\nEnter...")
        return

    jugadores = load(os.path.join(central, "jugadores.json"))
    имя = lambda k: "Tu" if k == "yo" else jugadores.get(k, k)

    # Один набор путей — каждый файл считается ровно один раз.
    archivos = set()

    def add(p):
        if p and os.path.exists(p):
            archivos.add(os.path.normcase(os.path.abspath(p)))

    # ---------- 1. Biblioteca ----------
    print(f"\n[1/5] Biblioteca/indice.json — записей: {len(indice)}")
    if not dry:
        b = backup(bib_idx)
        if b:
            print(f"      бэкап: {b}")
    claves_test = [k for k, e in indice.items()
                   if es_test(k) or es_test(e.get("copia", "")) or es_test(e.get("activa", ""))]
    activas_test = sum(1 for k in claves_test if indice[k].get("estado") == "activa")
    por_jugador = {}
    for k in claves_test:
        e = indice[k]
        add(os.path.join(base, e["activa"]) if e.get("activa") else None)
        add(os.path.join(base, e["copia"]) if e.get("copia") else None)
        quien = имя(k.split("/", 1)[0])
        por_jugador[quien] = por_jugador.get(quien, 0) + 1
        if not dry:
            del indice[k]
    print(f"      записей с test_: {len(claves_test)}  (из них АКТИВНЫХ: {activas_test})")
    for quien, n in sorted(por_jugador.items(), key=lambda x: -x[1]):
        print(f"        {quien}: {n}")
    if claves_test and not dry:
        save(bib_idx, indice)

    # ---------- 2. Respuestas ----------
    print("\n[2/5] Respuestas/indice.json")
    rindice = load(resp_idx)
    if not dry and rindice:
        b = backup(resp_idx)
        if b:
            print(f"      бэкап: {b}")
    cortes = 0
    por_tipo = {}
    for clave in list(rindice.keys()):
        items = rindice[clave]
        for archivo in list(items.keys()):
            if es_test(archivo):
                add(os.path.join(resp, clave, archivo + ".wav"))
                add(os.path.join(resp, clave, archivo + ".opus"))
                tipo = items[archivo].get("tipo", "?")
                por_tipo[tipo] = por_tipo.get(tipo, 0) + 1
                cortes += 1
                if not dry:
                    del items[archivo]
        if not items and not dry:
            del rindice[clave]
    print(f"      вырезов с test_: {cortes}")
    for tipo, n in sorted(por_tipo.items(), key=lambda x: -x[1]):
        print(f"        {tipo}: {n}")
    if rindice and not dry:
        save(resp_idx, rindice)

    # ---------- 3. nombres.txt ----------
    print("\n[3/5] nombres.txt (Respuestas + Efectos)")
    for p in (os.path.join(resp, "nombres.txt"), os.path.join(efectos, "nombres.txt")):
        n = filtrar_nombres(p, dry)
        print(f"      {os.path.basename(os.path.dirname(p))}: строк с test_ — {n}")

    # ---------- 4. Activas / Efectos ----------
    print("\n[4/5] файлы test_ в Activas и Efectos")
    sueltos = 0
    for raiz in (activas, efectos):
        if not os.path.isdir(raiz):
            continue
        for carpeta, _, fs in os.walk(raiz):
            for f in fs:
                if es_test(f):
                    p = os.path.join(carpeta, f)
                    antes = len(archivos)
                    add(p)
                    if len(archivos) > antes:
                        sueltos += 1
    print(f"      новых файлов, не учтённых выше: {sueltos}")

    # ---------- Удаление файлов (один проход по уникальному набору) ----------
    if dry:
        borrados = len(archivos)
        print(f"\n      УНИКАЛЬНЫХ файлов к удалению: {borrados}")
    else:
        borrados = 0
        for p in sorted(archivos):
            borrados += rm(p)
        print(f"\n      удалено файлов: {borrados} из {len(archivos)}")

    # ---------- 5. Сброс resp ----------
    print(f"\n[5/5] сброс метки resp (лимит {args.limit or 'ВСЕ'})")
    candidatos = [(e.get("puntos", 0), k) for k, e in indice.items()
                  if e.get("estado") == "activa" and e.get("resp", 0) >= 2]
    candidatos.sort(reverse=True)
    elegidas = candidatos if args.limit == 0 else candidatos[:args.limit]
    for _, k in elegidas:
        if not dry:
            indice[k]["resp"] = 0
    print(f"      активных с resp>=2: {len(candidatos)}")
    print(f"      {'будет сброшено' if dry else 'сброшено'}: {len(elegidas)}")
    if elegidas and not dry:
        save(bib_idx, indice)

    # ---------- Проверка с диска ----------
    print("\n" + "=" * 74)
    print("  ПРОВЕРКА С ДИСКА")
    print("=" * 74)
    ind2, err2 = load_strict(bib_idx)
    if err2:
        print(f"  [!] не могу перечитать индекс: {err2}")
        ind2 = {}
    rin2 = load(resp_idx)
    ost_bib = sum(1 for k, e in ind2.items()
                  if es_test(k) or es_test(e.get("copia", "")) or es_test(e.get("activa", "")))
    ost_resp = sum(1 for items in rin2.values() for a in items if es_test(a))
    resp0 = sum(1 for e in ind2.values() if e.get("estado") == "activa" and e.get("resp", 0) == 0)
    activas_total = sum(1 for e in ind2.values() if e.get("estado") == "activa")
    print(f"  записей всего в Biblioteca: {len(ind2)}   (активных: {activas_total})")
    print(f"  осталось test_ в Biblioteca: {ost_bib}")
    print(f"  осталось test_ в Respuestas: {ost_resp}")
    print(f"  фраз ждут повторного выреза (resp=0): {resp0}")
    print(f"  файлов {'к удалению' if dry else 'удалено'}: {borrados}   записей: {len(claves_test) + cortes}")

    if dry:
        print("\n  ПРОБНЫЙ ПРОГОН: ничего не изменено, бэкапы не создавались.")
    else:
        if ost_bib == 0 and ost_resp == 0:
            print("\n  ✅ Мусор test_ убран полностью.")
        else:
            print("\n  ⚠️ Часть test_ осталась — пришли этот вывод, разберусь.")
        if resp0:
            print(f"\n  Дальше: python mirage_voces.py")
            print(f"  Переработает {resp0} фраз и вытащит ответы по новым правилам.")
            print(f"  Может занять много минут (Whisper прогоняет каждую фразу и каждый вырез).")
        print(f"\n  Откат индексов: файлы *.backup_{TS}")
    input("\nEnter для выхода...")


if __name__ == "__main__":
    main()