"""Бенчмарк скорости Whisper: замеряет время транскрипции на реальных файлах из библиотеки
и на синтетическом аудио фиксированной длины. Показывает min/max/avg/median и использование VRAM.
Ничего не меняет, только читает файлы и меряет время.

Автоматически определяет движок:
  - если установлен faster-whisper -> мерит его (как в игре после перехода)
  - иначе -> мерит openai-whisper (как было раньше)
Это нужно, чтобы честно сравнить скорость ДО и ПОСЛЕ перехода.
"""
import os
import sys
import time
import json
import statistics
import subprocess

AQUI = os.path.dirname(os.path.abspath(__file__))

# Определяем, какой движок доступен
ENGINE = None
try:
    from faster_whisper import WhisperModel
    ENGINE = "faster-whisper"
except ImportError:
    try:
        import whisper
        ENGINE = "openai-whisper"
    except ImportError:
        ENGINE = None


def find_test_files(base_dir, max_files=20):
    """Находит реальные аудиофайлы в библиотеке для теста."""
    files = []
    bib = os.path.join(base_dir, "Mirage", "Biblioteca")
    if not os.path.isdir(bib):
        print(f"[!] Папка библиотеки не найдена: {bib}")
        return files
    for root, dirs, filenames in os.walk(bib):
        for f in filenames:
            if f.lower().endswith((".wav", ".opus", ".mp3")):
                files.append(os.path.join(root, f))
                if len(files) >= max_files:
                    return files
    return files


def get_file_duration(ruta):
    """Длительность аудио в секундах через ffprobe."""
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", ruta],
            capture_output=True, text=True, timeout=5
        )
        return float(r.stdout.strip())
    except Exception:
        return None


def get_vram_usage_mb():
    """Текущее использование VRAM в МБ через nvidia-smi."""
    try:
        r = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5
        )
        if r.returncode == 0:
            return float(r.stdout.strip().split("\n")[0])
    except Exception:
        pass
    return None


def load_audio(ruta, sr=16000):
    """Загрузка аудио в 16 кГц моно float32 — одинаково для обоих движков."""
    import numpy as np
    if ENGINE == "faster-whisper":
        import librosa
        audio, _ = librosa.load(ruta, sr=sr, mono=True)
        return audio.astype(np.float32)
    else:
        import whisper
        return whisper.load_audio(ruta)  # уже float32 16кГц


def generate_silence(duration_sec, sr=16000):
    """Генерирует тишину заданной длительности (для чистого замера без чтения с диска)."""
    import numpy as np
    return np.zeros(int(duration_sec * sr), dtype=np.float32)


def run_bench(model, audio, duration, beam_size, label, rapido=False, language="ru"):
    """Замеряет время одной транскрипции. Возвращает (время_сек, текст).

    ВАЖНО для faster-whisper: transcribe() возвращает ГЕНЕРАТОР сегментов.
    Декодирование происходит лениво, при итерации. Поэтому время меряем
    ПОСЛЕ полного прохода по сегментам, иначе замерим только запуск.
    """
    t0 = time.perf_counter()
    try:
        if ENGINE == "faster-whisper":
            kwargs = dict(
                language=language,
                beam_size=beam_size,
                temperature=(0.0, 0.4, 0.8),
                vad_filter=True,
                vad_parameters=dict(min_silence_duration_ms=500),
                initial_prompt="Игра Lethal Company. Говорят о: блять, сука, пиздец, нахуй, ща, щас, вайб, каво, 200.",
            )
            if not rapido:
                kwargs["word_timestamps"] = True
            segments, info = model.transcribe(audio, **kwargs)
            # Исчерпываем генератор — вот здесь реально идёт декодирование
            parts = [s.text.strip() for s in segments]
            elapsed = time.perf_counter() - t0
            text = " ".join(parts).strip()[:60]
        else:
            r = model.transcribe(
                audio,
                language=language,
                fp16=(getattr(model, "device", "cpu") != "cpu"),
                beam_size=beam_size,
                condition_on_previous_text=False,
                temperature=(0.0, 0.4, 0.8),
                sample_len=80,
                word_timestamps=not rapido,
                initial_prompt="Игра Lethal Company. Говорят о: блять, сука, пиздец, нахуй, ща, щас, вайб, каво, 200.",
            )
            elapsed = time.perf_counter() - t0
            text = r.get("text", "").strip()[:60]
        return elapsed, text
    except Exception as e:
        return None, f"ОШИБКА: {e}"


def main():
    print("=" * 70)
    print("  БЕНЧМАРК СКОРОСТИ WHISPER")
    print("=" * 70)
    print()

    if ENGINE is None:
        print("[!] Не найден ни faster-whisper, ни openai-whisper.")
        print("    Установи: pip install faster-whisper librosa")
        input("Нажмите Enter для выхода...")
        return

    print(f"Движок: {ENGINE}")
    print()

    cfg_path = os.path.join(AQUI, "config.json")
    if not os.path.exists(cfg_path):
        print(f"[!] Не найден config.json в {AQUI}")
        return
    with open(cfg_path, encoding="utf-8") as f:
        cfg = json.load(f)

    model_name = cfg.get("modelo_whisper", "turbo")
    beam_vivo = cfg.get("beam_size_vivo", 1)
    beam_off = cfg.get("beam_size", 5)
    game_dir = cfg.get("carpeta_juego", "")

    print(f"Модель: {model_name}")
    print(f"beam_size (оффлайн): {beam_off}")
    print(f"beam_size_vivo (живой): {beam_vivo}")
    print(f"Папка игры: {game_dir}")
    print()

    # Загружаем модель
    print("[1/4] Загрузка модели...")
    t0 = time.perf_counter()
    import torch
    device = "cuda" if torch.cuda.is_available() else "cpu"
    if ENGINE == "faster-whisper":
        compute_type = "float16" if device == "cuda" else "int8"
        model = WhisperModel(model_name, device=device, compute_type=compute_type)
    else:
        import whisper
        compute_type = "float16" if device == "cuda" else "int8"
        model = whisper.load_model(model_name, device=device)
    load_time = time.perf_counter() - t0
    print(f"    Загрузка: {load_time:.2f} с")
    print(f"    Устройство: {device} ({compute_type})")
    vram_before = get_vram_usage_mb()
    if vram_before:
        print(f"    VRAM до тестов: {vram_before:.0f} МБ")
    print()

    # Находим тестовые файлы
    print("[2/4] Поиск тестовых файлов в библиотеке...")
    test_files = find_test_files(game_dir, max_files=15)
    if not test_files:
        print("    [!] Файлы не найдены. Проверь путь к игре.")
        return
    print(f"    Найдено файлов: {len(test_files)}")
    print()

    # Тест 1: Реальные файлы с beam_vivo (живой режим)
    print("[3/4] Тест на реальных файлах...")
    print(f"    --- Режим ЖИВОЙ (beam={beam_vivo}, word_timestamps=False) ---")
    times_vivo = []
    for i, ruta in enumerate(test_files, 1):
        dur = get_file_duration(ruta)
        if dur is None or dur < 0.3:
            continue
        try:
            audio = load_audio(ruta)
        except Exception as e:
            print(f"    [{i}/{len(test_files)}] {os.path.basename(ruta)[:30]:30s} ОШИБКА загрузки: {e}")
            continue
        t, text = run_bench(model, audio, dur, beam_vivo, f"#{i}", rapido=True)
        if t is None:
            print(f"    [{i}/{len(test_files)}] {os.path.basename(ruta)[:30]:30s} ОШИБКА: {text}")
            continue
        times_vivo.append((dur, t))
        print(f"    [{i}/{len(test_files)}] {dur:5.2f}с -> {t:5.2f}с ({t/max(dur,0.1):.2f}x realtime)  \"{text}\"")

    # Тест 2: Реальные файлы с beam_off (оффлайн режим)
    print(f"\n    --- Режим ОФФЛАЙН (beam={beam_off}, word_timestamps=True) ---")
    times_off = []
    for i, ruta in enumerate(test_files[:8], 1):
        dur = get_file_duration(ruta)
        if dur is None or dur < 0.3:
            continue
        try:
            audio = load_audio(ruta)
        except Exception:
            continue
        t, text = run_bench(model, audio, dur, beam_off, f"#{i}", rapido=False)
        if t is None:
            continue
        times_off.append((dur, t))
        print(f"    [{i}/{min(8,len(test_files))}] {dur:5.2f}с -> {t:5.2f}с ({t/max(dur,0.1):.2f}x realtime)  \"{text}\"")

    # Тест 3: Синтетическое аудио фиксированной длины
    print(f"\n[4/4] Тест на синтетическом аудио (чистый замер без диска)...")
    print(f"    --- Синтетика (beam={beam_vivo}) ---")
    import numpy as np
    synth_durations = [0.5, 1.0, 2.0, 3.0, 5.0, 8.0]
    synth_times = []
    for d in synth_durations:
        audio = generate_silence(d)
        audio += np.random.randn(len(audio)).astype(np.float32) * 0.01
        t, _ = run_bench(model, audio, d, beam_vivo, f"синт {d}с", rapido=True)
        if t is not None:
            synth_times.append((d, t))
            print(f"    {d:5.1f}с аудио -> {t:5.2f}с обработки ({t/max(d,0.1):.2f}x realtime)")

    vram_after = get_vram_usage_mb()
    if vram_before and vram_after:
        print(f"\n    VRAM после тестов: {vram_after:.0f} МБ (изменение: {vram_after - vram_before:+.0f} МБ)")

    # Статистика
    print("\n" + "=" * 70)
    print("  СТАТИСТИКА")
    print("=" * 70)

    if times_vivo:
        durations_v = [d for d, _ in times_vivo]
        times_only_v = [t for _, t in times_vivo]
        print(f"\n  ЖИВОЙ режим (beam={beam_vivo}):")
        print(f"    Файлов: {len(times_vivo)}")
        print(f"    Длительность аудио: min={min(durations_v):.2f}с  max={max(durations_v):.2f}с  avg={statistics.mean(durations_v):.2f}с")
        print(f"    Время обработки: min={min(times_only_v):.2f}с  max={max(times_only_v):.2f}с  avg={statistics.mean(times_only_v):.2f}с  median={statistics.median(times_only_v):.2f}с")
        realtime_ratios = [t/max(d,0.1) for d,t in times_vivo]
        print(f"    Realtime ratio: min={min(realtime_ratios):.2f}x  max={max(realtime_ratios):.2f}x  avg={statistics.mean(realtime_ratios):.2f}x")
        print(f"    Фраз в секунду: {len(times_vivo)/sum(times_only_v):.2f}")

    if times_off:
        durations_o = [d for d, _ in times_off]
        times_only_o = [t for _, t in times_off]
        print(f"\n  ОФФЛАЙН режим (beam={beam_off}):")
        print(f"    Файлов: {len(times_off)}")
        print(f"    Время обработки: min={min(times_only_o):.2f}с  max={max(times_only_o):.2f}с  avg={statistics.mean(times_only_o):.2f}с")
        realtime_ratios = [t/max(d,0.1) for d,t in times_off]
        print(f"    Realtime ratio: min={min(realtime_ratios):.2f}x  max={max(realtime_ratios):.2f}x  avg={statistics.mean(realtime_ratios):.2f}x")

    if synth_times:
        print(f"\n  СИНТЕТИКА (beam={beam_vivo}):")
        for d, t in synth_times:
            print(f"    {d:5.1f}с -> {t:5.2f}с")

    # Выводы
    print("\n" + "=" * 70)
    print("  ВЫВОДЫ")
    print("=" * 70)
    if times_vivo:
        avg_vivo = statistics.mean([t for _, t in times_vivo])
        if avg_vivo < 1.0:
            print(f"  ✅ Отлично! Средняя обработка: {avg_vivo:.2f}с — очереди почти не будет.")
        elif avg_vivo < 2.0:
            print(f"  ⚠️  Нормально. Средняя обработка: {avg_vivo:.2f}с — при 2-3 говорящих возможны небольшие очереди.")
        elif avg_vivo < 4.0:
            print(f"  ⚠️  Средне. Средняя обработка: {avg_vivo:.2f}с — очереди будут при активной болтовне.")
        else:
            print(f"  ❌ Плохо. Средняя обработка: {avg_vivo:.2f}с — большие потери фраз гарантированы.")

    if times_vivo and times_off:
        avg_v = statistics.mean([t for _, t in times_vivo])
        avg_o = statistics.mean([t for _, t in times_off])
        print(f"\n  Оффлайн в {avg_o/max(avg_v,0.01):.1f} раз медленнее живого (из-за beam и word_timestamps).")

    print("\n  Рекомендации:")
    print(f"  - Если avg живого > 2с: попробуй beam_size_vivo=1 (сейчас {beam_vivo})")
    print(f"  - Если avg живого < 1с: можно поднять beam_size_vivo до 2 для точности")
    print()


if __name__ == "__main__":
    main()
    input("Нажмите Enter для выхода...")