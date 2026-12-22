# -*- coding: utf-8 -*-
"""Повторная классификация уже собранной библиотеки (БЕЗ Whisper, только по сохранённому тексту).
- Перекладывает записи в правильные категории.
- Убирает мусор из активных (переносит в Centralizado/Reclasificadas, не удаляет).
- Делает бэкап индекса. Запуск: python reclasificar.py [--dry-run]
"""
import argparse
import datetime
import json
import os
import shutil
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
from mirage_voces import Curador  # noqa: E402


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=os.path.join(AQUI, "config.json"))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    with open(args.config, encoding="utf-8-sig") as f:
        cfg = json.load(f)
    c = Curador(cfg, simular=args.dry_run)

    if not args.dry_run and os.path.exists(c.ruta_indice):
        bak = c.ruta_indice + ".reclas_" + datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        shutil.copy2(c.ruta_indice, bak)
        print("бэкап индекса:", os.path.basename(bak))

    back_root = os.path.join(c.central, "Reclasificadas")

    def fake(e):
        return {"texto": e.get("texto", ""), "dur": float(e.get("duracion") or 1.5),
                "confianza": float(e.get("confianza") or -0.5), "silencio": 0.0, "palabras": [], "emotion": {}}

    stats = dict(total=0, igual=0, recat=0, descart=0)
    movidos = {}
    ejemplos = []
    for k, e in list(c.indice.items()):
        if e.get("estado") != "activa":
            continue
        stats["total"] += 1
        cats, _ = c.clasificar(fake(e))
        viejo = e.get("categorias") or ["?"]
        jugador = k.split("/", 1)[0]
        if not cats:
            stats["descart"] += 1
            if len(ejemplos) < 20:
                ejemplos.append("ОТБРОС (%s): \"%s\"" % (viejo[0], (e.get("texto") or "")[:60]))
            if not args.dry_run:
                act = c._abs(e["activa"]) if e.get("activa") else None
                if act and os.path.exists(act):
                    dst = os.path.join(back_root, jugador, os.path.basename(act))
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    try:
                        shutil.move(act, dst)
                        e["activa"] = c._rel(dst)
                    except OSError:
                        pass
                e["estado"] = "reclasificada_descartada"
            continue
        if cats[0] == viejo[0]:
            stats["igual"] += 1
            e["categorias"] = cats
            continue
        stats["recat"] += 1
        movidos[(viejo[0], cats[0])] = movidos.get((viejo[0], cats[0]), 0) + 1
        if len(ejemplos) < 20:
            ejemplos.append("%s->%s: \"%s\"" % (viejo[0], cats[0], (e.get("texto") or "")[:55]))
        if not args.dry_run:
            if e.get("copia"):
                src = c._abs(e["copia"])
                if os.path.exists(src):
                    dst = os.path.join(c.bib, jugador, cats[0], os.path.basename(src))
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    try:
                        shutil.move(src, dst)
                        e["copia"] = c._rel(dst)
                    except OSError:
                        pass
            e["categorias"] = cats
            e["puntos"] = c.puntuar(fake(e), cats) + (5 if e.get("importada") else 0)

    if not args.dry_run:
        c._guardar_indice()
        c.preparar_efectos()
        c.resumen()

    print(json.dumps(dict(dry=args.dry_run, **stats,
                          top=[[("%s->%s" % (a, b)), n] for (a, b), n in sorted(movidos.items(), key=lambda x: -x[1])[:15]]),
                     ensure_ascii=False))
    print("--- примеры ---")
    for x in ejemplos:
        print(" ", x)


if __name__ == "__main__":
    main()
