"""
Стресс-тест с ЧЕСТНОЙ диагностикой.
Исправлено:
  1. В начале удаляет СТАРЫЕ test_файлы (иначе статистика врёт).
  2. Проверяет жив ли mirage_vivo.py реально по PID из estado.json, а не по возрасту файла.
  3. Считает "обработано" только по своим файлам (после очистки).
"""
import os, sys, time, json, random, shutil, threading, subprocess

AQUI = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(AQUI, "config.json"), encoding="utf-8") as f:
    cfg = json.load(f)
BASE = os.path.join(cfg["carpeta_juego"], "Mirage")
BIB = os.path.join(BASE, "Biblioteca")
ENTRANTES = os.path.join(BASE, "Centralizado", "Entrantes")
VIVO = os.path.join(BASE, "Centralizado", "Vivo")
RESULTADOS = os.path.join(VIVO, "resultados.jsonl")
EVENTOS = os.path.join(VIVO, "eventos.jsonl")

with open(os.path.join(BASE, "Centralizado", "jugadores.json"), encoding="utf-8") as f:
    JUGADORES = json.load(f)
PLAYER_IDS = list(JUGADORES.keys())[:4]
PLAYER_NAMES = list(JUGADORES.values())[:4]

print("=" * 64)
print("  СТРЕСС-ТЕСТ + ДИАГНОСТИКА (честная)")
print("=" * 64)

# === 1. Проверка версии av ===
try:
    import av
    parts = tuple(int(x) for x in av.__version__.split(".")[:2])
    print(f"[av] {av.__version__} -> {'OK' if parts >= (12,0) else 'СТАРЫЙ, нужен 12+!'}")
except Exception as e:
    print(f"[av] не импортируется: {e}")

# === 2. Проверка ЖИВОГО процесса mirage_vivo.py по PID ===
def vivo_alive():
    """Проверяем реально ли процесс жив по PID из estado.json."""
    estado = os.path.join(VIVO, "estado.json")
    if not os.path.exists(estado):
        return False, "estado.json нет — vivo не запускался"
    try:
        with open(estado, encoding="utf-8") as f:
            e = json.load(f)
        pid = e.get("pid")
        if not pid:
            return False, "в estado.json нет pid"
        # Windows: ищем процесс по PID
        r = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
            capture_output=True, text=True, timeout=5
        )
        if str(pid) in r.stdout and "python" in r.stdout.lower():
            return True, f"жив (pid={pid})"
        return False, f"мёртв (pid={pid} не найден в процессах)"
    except Exception as ex:
        return False, f"ошибка проверки: {ex}"

alive, msg = vivo_alive()
print(f"[vivo] {msg}")
if not alive:
    print("\n  [!] mirage_vivo.py НЕ запущен. Тест создаст файлы, но их никто")
    print("      не обработает — это ожидаемо. Для реального теста запусти:")
    print("      python mirage_vivo.py --sin-latido  (в первом окне)")
    print("      Дождись 'Жду фразы...' и запусти тест снова во втором окне.\n")
    input("  Нажми Enter чтобы продолжить (или Ctrl+C чтобы выйти)...")

# === 3. ОЧИСТКА СТАРЫХ test_файлов (иначе статистика врёт) ===
print("[setup] удаляю старые test_файлы из Entrantes...")
cleaned = 0
for pid in PLAYER_IDS:
    d = os.path.join(ENTRANTES, pid)
    if os.path.isdir(d):
        for f in os.listdir(d):
            if f.startswith("test_"):
                try:
                    os.remove(os.path.join(d, f)); cleaned += 1
                except OSError: pass
print(f"[setup] удалено старых: {cleaned}")

# === 4. Событие luna ===
os.makedirs(VIVO, exist_ok=True)
with open(EVENTOS, "a", encoding="utf-8") as f:
    f.write(json.dumps({"tipo": "luna", "t": time.time(), "detalle": "тест"}, ensure_ascii=False) + "\n")
print("[setup] событие 'luna' записано")

# === 5. Аудио ===
sources = []
for root, _, files in os.walk(BIB):
    for fn in files:
        if fn.lower().endswith((".opus", ".wav", ".mp3")) and os.path.getsize(os.path.join(root, fn)) > 5000:
            sources.append(os.path.join(root, fn))
print(f"[setup] аудио в библиотеке: {len(sources)}")
if not sources:
    print("[!] Пусто."); sys.exit(1)

# === 6. Замер ===
stats = {"gen": 0, "run": True}
def loop(pid, pname):
    d = os.path.join(ENTRANTES, pid); os.makedirs(d, exist_ok=True)
    while stats["run"]:
        name = f"test_{int(time.time()*1000)}_{random.randint(1000,9999)}.wav"
        try:
            shutil.copy2(random.choice(sources), os.path.join(d, name)); stats["gen"] += 1
        except Exception: pass
        time.sleep(2.0)
    print(f"[{pname}] отправлено: {stats['gen']}")

print("\nИдёт 60 секунд...")
ths = [threading.Thread(target=loop, args=(p, n), daemon=True) for p, n in zip(PLAYER_IDS, PLAYER_NAMES)]
for t in ths: t.start()
try: time.sleep(60)
except KeyboardInterrupt: pass
stats["run"] = False

# Ждём дообработки (только если vivo жив)
if alive:
    print("Ждём 30 секунд, пока mirage_vivo.py дообработает...")
    time.sleep(30)
else:
    print("vivo мёртв — не ждём (файлы не обработаются).")

# === 7. Считаем ===
left = 0
for pid in PLAYER_IDS:
    d = os.path.join(ENTRANTES, pid)
    if os.path.isdir(d):
        left += sum(1 for f in os.listdir(d) if f.startswith("test_"))

processed_by_delete = max(0, stats["gen"] - left)  # не даём уйти в минус

print("\n" + "=" * 64)
print("  ДИАГНОЗ")
print("=" * 64)
print(f"Отправлено:              {stats['gen']}")
print(f"Обработано (по удалению):{processed_by_delete}")
print(f"Осталось файлов:         {left}")
print(f"vivo был:                {'ЖИВОЙ' if alive else 'МЁРТВ'}")
print("-" * 64)

if not alive:
    print("ℹ️  Тест показал корректно: vivo был мёртв → файлы не обработались.")
    print("    Это НЕ баг. Для реального замера запусти vivo и повтори тест.")
elif processed_by_delete == 0 and left == stats["gen"]:
    print("❌ vivo живой, но НЕ обработал ни одного файла.")
    print("    Причины: нет события 'luna' (всё отбрасывается как 'на корабле'),")
    print("    или vivo упал на первой фразе (смотри окно mirage_vivo.py).")
elif processed_by_delete == stats["gen"]:
    print(f"✅ ВСЁ обработано ({processed_by_delete}/{stats['gen']}). faster-whisper справляется.")
else:
    pct = processed_by_delete / stats["gen"] * 100
    print(f"⚠️  Обработано {processed_by_delete}/{stats['gen']} ({pct:.0f}%).")
    print(f"    Осталось {left} в очереди — при живом vivo они дообработаются.")

# Чистка
print("\nЧистка...")
for pid in PLAYER_IDS:
    d = os.path.join(ENTRANTES, pid)
    if os.path.isdir(d):
        for f in os.listdir(d):
            if f.startswith("test_"):
                try: os.remove(os.path.join(d, f))
                except OSError: pass
print("Готово.")
input("Enter...")