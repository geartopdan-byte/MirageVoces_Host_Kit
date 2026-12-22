"""Тестовый скрипт: показывает, какие слова из diccionario.txt реально попадают в промпт faster-whisper.
Ничего не меняет, ничего не запускает — только читает файлы и считает токены через tiktoken.
ВАЖНО: ЛИМИТ ниже должен совпадать со значением в mirage_voces.py (строка 'cabe = lambda ...').
"""
import os
import re
import unicodedata

# === ЛИМИТ ТОКЕНОВ: поставь то же число, что в mirage_voces.py (например 350) ===
ЛИМИТ = 350

AQUI = os.path.dirname(os.path.abspath(__file__))

def normalizar(texto):
    texto = unicodedata.normalize("NFD", texto.lower())
    texto = "".join(c for c in texto if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", re.sub(r"[^a-zа-яё0-9ñ ]", " ", texto)).strip()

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

def cargar_jugadores(cfg):
    import json
    ruta = os.path.join(cfg["carpeta_juego"], "Mirage", "Centralizado", "jugadores.json")
    try:
        with open(ruta, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}

def main():
    import json
    with open(os.path.join(AQUI, "config.json"), encoding="utf-8") as f:
        cfg = json.load(f)

    ruta = os.path.join(AQUI, "diccionario.txt")
    palabras = []
    try:
        with open(ruta, encoding="utf-8-sig") as f:
            for i, linea in enumerate(f, 1):
                linea = linea.strip()
                if linea and not linea.startswith("#"):
                    for p in linea.split(","):
                        p = p.strip()
                        if p:
                            palabras.append((i, p))
    except OSError as e:
        print(f"Не удалось открыть {ruta}: {e}")
        return

    alias = cargar_apodos()
    jugadores = cargar_jugadores(cfg)
    de_personas = {normalizar(n) for n in list(alias.keys()) + list(alias.values()) + list(jugadores.values())}

    nombres_list = [w for _, w in palabras if normalizar(w) in de_personas]
    palabras_list = [(i, w) for i, w in palabras if normalizar(w) not in de_personas]

    ya = {normalizar(x) for x in nombres_list}
    nombres_list += sorted({n for n in list(alias.keys()) + list(jugadores.values())
                            if n and "[" not in n and normalizar(n) not in ya})
    apodos = {normalizar(a) for a in alias.keys()}
    steam_con_apodo = {normalizar(st) for st in alias.values()}
    nombres_list = [n for n in nombres_list if normalizar(n) in apodos or normalizar(n) not in steam_con_apodo]
    nombres_list = [n for n in nombres_list if not any(ch.isdigit() for ch in n) and max(len(w) for w in n.split()) <= 12]

    # Используем tiktoken для подсчёта токенов (совместимо с faster-whisper)
    try:
        import tiktoken
        enc = tiktoken.encoding_for_model("gpt-3.5-turbo")
        def tok_len(t):
            return len(enc.encode(t))
    except Exception:
        # Fallback: грубая оценка (4 символа ≈ 1 токен)
        def tok_len(t):
            return len(t) // 4

    contexto = "Игра Lethal Company. Вы сейчас на луне. Это опасное место с монстрами."
    def armar(palabras_текст, имена_текст):
        return f"{contexto} Говорят о: {palabras_текст}. Их зовут: {имена_текст}."

    entran = []
    for nomer, w in palabras_list:
        test_text = armar(", ".join(entran + [w]), ", ".join(nombres_list))
        if tok_len(test_text) <= ЛИМИТ:
            entran.append(w)
        else:
            break

    print(f"=== СЛОВАРЬ (лимит токенов: {ЛИМИТ}) ===")
    print(f"Всего слов после разбивки: {len(palabras_list)}")
    print(f"Слов в промпте (влезло): {len(entran)}")
    print(f"Слов обрезано: {len(palabras_list) - len(entran)}")
    print(f"Токенов промпта: {tok_len(armar(', '.join(entran), ', '.join(nombres_list)))} / {ЛИМИТ}")
    print()

    print(f"=== ИМЕНА ===")
    print(f"Игроков в партии: {len(jugadores)}")
    print(f"Прозвищ в apodos.txt: {len(alias)}")
    print(f"Имён в промпте: {len(nombres_list)}")
    print(f"Имена: {', '.join(nombres_list)}")
    print()

    print(f"=== ВЛЕЗЛИ В ПРОМПТ (первые 60) ===")
    for i, w in enumerate(entran[:60], 1):
        print(f"  {i:3d}. {w}")
    if len(entran) > 60:
        print(f"  ... и ещё {len(entran) - 60} слов")
    print()

    print(f"=== ОБРЕЗАНЫ (первые 30) ===")
    obrezany = palabras_list[len(entran):]
    for i, (nomer, w) in enumerate(obrezany[:30], 1):
        print(f"  {i:3d}. (строка {nomer}) {w}")
    if len(obrezany) > 30:
        print(f"  ... и ещё {len(obrezany) - 30} слов")
    print()

    print(f"=== ПОЛНЫЙ ПРОМПТ ===")
    final = armar(", ".join(entran), ", ".join(nombres_list))
    print(final)
    print()
    print(f"Длина промпта: {len(final)} символов, {tok_len(final)} токенов")

if __name__ == "__main__":
    main()
    input("\nНажмите Enter для выхода...")