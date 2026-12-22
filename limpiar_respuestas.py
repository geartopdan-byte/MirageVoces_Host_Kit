"""
Чистка Centralizado/Respuestas: удаляет вырезы, которые НЕ прошли бы новые правила
(правило покрытия из respuestas.py v3), и имена, которые не подтверждаются словарём имён.
Перед правкой делает бэкап indice.json. Файлы удаляются сразу, индекс перезаписывается.

Запуск:
  python limpiar_respuestas.py --dry-run   # только показать, что будет удалено
  python limpiar_respuestas.py             # реально удалить
"""
import argparse
import json
import os
import shutil
import time

from mirage_voces import Curador, normalizar
from respuestas import tipo_texto

AQUI = os.path.dirname(os.path.abspath(__file__))
TS = time.strftime("%Y%m%d_%H%M%S")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=os.path.join(AQUI, "config.json"))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    with open(args.config, encoding="utf-8-sig") as f:
        cfg = json.load(f)

    c = Curador(cfg, simular=False)   # simular=False нужен, чтобы resp.guardar() реально писал
    r = c.resp

    if not os.path.exists(r.ruta_indice):
        print(f"[ОШИБКА] Нет индекса: {r.ruta_indice}")
        input("\nEnter...")
        return

    # Считаем, что будет удалено
    borrados = 0
    nombres_malos = 0
    por_tipo = {}
    ejemplos = []
    for clave in list(r.indice.keys()):
        items = r.indice[clave]
        for archivo in list(items.keys()):
            e = items[archivo]
            tipo = e.get("tipo")
            texto = e.get("texto", "")
            quitar = False
            if tipo == "nombre":
                if c.nombre_solo(normalizar(texto)) != e.get("a"):
                    quitar = True
                    nombres_malos += 1
            else:
                if tipo_texto(texto, normalizar) != tipo:
                    quitar = True
                    por_tipo[tipo] = por_tipo.get(tipo, 0) + 1
            if quitar:
                borrados += 1
                if len(ejemplos) < 12:
                    ejemplos.append(f"    [{tipo}] \"{texto}\"  ({c.jugadores.get(clave, clave)})")

    print("=" * 70)
    print("  ЧИСТКА КОРОТКИХ ОТВЕТОВ" + ("  [ПРОБНЫЙ ПРОГОН]" if args.dry_run else ""))
    print("=" * 70)
    print(f"  Всего вырезов в индексе: {sum(len(v) for v in r.indice.values())}")
    print(f"  Будет удалено:           {borrados}")
    print(f"    из них кривых имён:    {nombres_malos}")
    for t, n in sorted(por_tipo.items(), key=lambda x: -x[1]):
        print(f"    тип {t}: {n}")
    if ejemplos:
        print("  Примеры того, что уйдёт:")
        for x in ejemplos:
            print(x)

    if args.dry_run:
        print("\n  ПРОБНЫЙ ПРОГОН: ничего не удалено и не изменено.")
        input("\nEnter...")
        return

    if borrados == 0:
        print("\n  ✅ Мусора не найдено — индекс уже чистый.")
        input("\nEnter...")
        return

    bak = r.ruta_indice + f".backup_{TS}"
    shutil.copy2(r.ruta_indice, bak)
    print(f"\n  Бэкап индекса: {os.path.basename(bak)}")

    for clave in list(r.indice.keys()):
        items = r.indice[clave]
        for archivo in list(items.keys()):
            e = items[archivo]
            tipo = e.get("tipo")
            texto = e.get("texto", "")
            quitar = False
            if tipo == "nombre":
                quitar = c.nombre_solo(normalizar(texto)) != e.get("a")
            else:
                quitar = tipo_texto(texto, normalizar) != tipo
            if quitar:
                for ext in (".wav", ".opus"):
                    p = os.path.join(r.raiz, clave, archivo + ext)
                    if os.path.exists(p):
                        try:
                            os.remove(p)
                        except OSError:
                            pass
                del items[archivo]
        if not items:
            del r.indice[clave]

    r.guardar()   # перезаписывает indice.json и nombres.txt без мусора

    print(f"  Удалено вырезов: {borrados}")
    print(f"  Осталось вырезов: {sum(len(v) for v in r.indice.values())}")
    print("\n  Дальше (по желанию): python mirage_voces.py — обновит resumen.txt.")
    print(f"  Откат: скопируй {os.path.basename(bak)} поверх indice.json.")
    input("\nEnter...")


if __name__ == "__main__":
    main()