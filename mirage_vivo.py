"""Mirage Voces вживую: обрабатывает фразы во время игры и сообщает моду, что было сказано.

Запускается только модом MirageVoces, когда ты хост (вручную открывать не нужно):
  1. При старте делает то же, что Ejecutar.bat (импорт, восстановление, выбор странного голоса...).
  2. Потом следит за новыми записями (твоими от Mirage и записями друзей, которые сохраняет мод),
     прогоняет их через Whisper, как только кто-то закончил говорить, и оставляет готовыми
     для использования в той же партии.
  3. Записывает каждую понятую фразу в Mirage/Centralizado/Vivo/resultados.jsonl; мод читает его,
     чтобы отвечать на вопросы, запрещённые слова и Signal Translator.
  4. Закрывается сам, когда игра перестаёт подавать признаки жизни (latido.txt).
  5. Слушает только то, на что мод может среагировать: то, что говорят живые на луне.
     То, что говорят на корабле (между лунами) или будучи мёртвым, выбрасывается без Whisper
     (чтобы не перегружаться при большом количестве людей).

Ручное использование (для тестов):  python mirage_vivo.py [--config путь] [--sin-latido]
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time

from dialogo import Repertorio
from mirage_voces import AQUI, CFG_DEFAULTS, Curador, normalizar, safe_remove

# Отчёт ночи — необязательный модуль: без него скрипт всё равно работает.
try:
    from resumen_noche import generar as generar_resumen
except ImportError:
    generar_resumen = None


def proverit_sovmestimost(cfg):
    """Мягкая проверка совместимости с модом/игрой при старте.
    Только читает файлы и печатает предупреждения: ничего не меняет и никогда не падает."""
    problemas = []
    for clave in ("carpeta_juego", "modelo_whisper", "idioma", "mi_nombre_steam"):
        if not cfg.get(clave):
            problemas.append(f"config.json: отсутствует ключ '{clave}'")
    base = os.path.join(cfg.get("carpeta_juego", ""), "Mirage")
    for sub in ("Centralizado", "Biblioteca", "Recording"):
        if not os.path.isdir(os.path.join(base, sub)):
            problemas.append(f"нет папки Mirage/{sub} — мод не установлен или игра/мод обновились")
    try:
        r = subprocess.run(["ffmpeg", "-nostdin", "-version"], capture_output=True, timeout=10)
        if r.returncode != 0:
            problemas.append("ffmpeg завершился с ошибкой — конвертация аудио не будет работать")
    except Exception:
        problemas.append("ffmpeg не найден — конвертация аудио не будет работать")
    if generar_resumen is None:
        problemas.append("нет resumen_noche.py — отчёт ночи создаваться не будет (остальное работает)")
    ruta_jug = os.path.join(base, "Centralizado", "jugadores.json")
    if os.path.exists(ruta_jug):
        try:
            with open(ruta_jug, encoding="utf-8-sig") as f:
                json.load(f)
        except Exception:
            problemas.append("jugadores.json не читается как JSON — возможно, мод изменил формат")
    else:
        problemas.append("нет jugadores.json — не смогу сопоставить голоса с игроками")
    ruta_presentes = os.path.join(base, "Centralizado", "Vivo", "presentes.json")
    if not os.path.exists(ruta_presentes):
        problemas.append("нет Vivo/presentes.json — возьму всех известных игроков (иначе ответов не будет)")
    ruta_ev = os.path.join(base, "Centralizado", "Vivo", "eventos.jsonl")
    if os.path.exists(ruta_ev):
        try:
            with open(ruta_ev, "rb") as f:
                f.seek(max(0, os.path.getsize(ruta_ev) - 65536))
                cola = f.read().decode("utf-8-sig", errors="replace")
            lineas = [l for l in cola.splitlines() if l.strip()]
            if lineas:
                e = json.loads(lineas[-1])
                if "tipo" not in e or "t" not in e:
                    problemas.append("eventos.jsonl: у событий нет полей 'tipo'/'t' — мод изменил формат журнала")
        except Exception:
            pass
    if problemas:
        print("[проверка совместимости] Возможные проблемы после обновления:")
        for p in problemas:
            print(f"  - {p}")
        print("[проверка совместимости] Работа продолжится; если что-то сломается — пришли этот текст мне.")
    else:
        print("[проверка совместимости] Всё в порядке: форматы мода и игры распознаны.")


class Fase:
    GRACIA_MUERTE = 6
    GRACIA_DESPEGUE = 3

    def __init__(self, ruta, asumir_luna=True):
        self.ruta, self.pos, self.resto = ruta, 0, b""
        # Если событий ещё нет (файл обнулён при старте), считаем что мы уже на луне.
        # Иначе до следующей высадки ВСЁ удалялось бы как "nave".
        self.lunas = [[0.0, None]] if asumir_luna else []
        self.muertes = []

    def leer(self):
        try:
            tam = os.path.getsize(self.ruta)
        except OSError:
            return
        if tam < self.pos:
            self.pos, self.resto = 0, b""
        if tam == self.pos:
            return
        with open(self.ruta, "rb") as f:
            f.seek(self.pos)
            datos = f.read()
        self.pos += len(datos)
        *lineas, self.resto = (self.resto + datos).split(b"\n")
        for linea in lineas:
            try:
                e = json.loads(linea.decode("utf-8-sig", errors="replace"))
            except ValueError:
                continue
            tipo, t = e.get("tipo"), e.get("t", 0)
            if tipo == "luna":
                if self.lunas and self.lunas[-1][1] is None:
                    self.lunas[-1][1] = t
                self.lunas.append([t, None])
            elif tipo == "despegue" and self.lunas and self.lunas[-1][1] is None:
                self.lunas[-1][1] = t
            elif tipo == "muerte" and e.get("jugador"):
                self.muertes.append((t, normalizar(e["jugador"])))

    def sirve(self, t, jugador):
        luna = next((l for l in reversed(self.lunas) if l[0] <= t), None)
        if luna is None or (luna[1] is not None and t > luna[1] + self.GRACIA_DESPEGUE):
            return False, "nave"
        j = normalizar(jugador or "")
        if any(mj == j and luna[0] <= mt and mt + self.GRACIA_MUERTE < t for mt, mj in self.muertes):
            return False, "muerto"
        return True, ""


def pistas(ruta):
    """(длительность, средняя громкость, самая громкая полсекунды) без Whisper: для выбора, что слушать."""
    import numpy as np
    from respuestas import cargar_audio
    audio = cargar_audio(ruta, 16000)
    dur = len(audio) / 16000
    if len(audio) < 1600:
        return dur, None, None
    db = lambda x: float(20 * np.log10(max(np.sqrt(np.mean(x ** 2)), 1e-6)))
    ventana = 8000
    trozos = [audio[i:i + ventana] for i in range(0, max(1, len(audio) - ventana + 1), ventana // 2)]
    trozos = [t for t in trozos if len(t) >= 800] or [audio]
    return dur, round(db(audio), 1), round(max(db(t) for t in trozos), 1)


def importancia(dur, media, pico):
    p = 0
    if pico is not None and media is not None and (pico - media >= 8 or pico > -12):
        p += 3
    if 0.6 <= dur <= 4:
        p += 2
    elif dur <= 8:
        p += 1
    else:
        p -= 2
    return p


def repartir(nuevas, apartadas, datos_de, saturado, max_retraso, ahora):
    if not saturado:
        return max(nuevas, key=lambda x: x[0])
    por_persona = {}
    for x in nuevas:
        por_persona.setdefault(x[1].clave, []).append(x)
    elegidas = []
    for xs in por_persona.values():
        frescas = [x for x in xs if ahora - x[0] <= max_retraso] or xs
        mejor = max(frescas, key=lambda x: (importancia(*datos_de(x)), x[0]))
        elegidas.append(mejor)
        apartadas.update((x[1].clave, x[2]) for x in xs if x is not mejor)
    return max(elegidas, key=lambda x: x[0])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=os.path.join(AQUI, "config.json"))
    ap.add_argument("--latido", type=float, default=30, help="секунд без пульса игры перед закрытием")
    ap.add_argument("--sin-latido", action="store_true", help="не ждать игру (для тестов)")
    ap.add_argument("--log", help="писать лог в этот файл (так продолжает работать, даже если игра уже закрылась)")
    args = ap.parse_args()
    registro = None
    if args.log:
        try:
            registro = open(args.log, "a", encoding="utf-8", buffering=1)
        except OSError:
            # Файл занят прошлым процессом (Sharing violation) — пишем в соседний.
            alt = f"{args.log}.{time.strftime('%Y%m%d_%H%M%S')}"
            registro = open(alt, "a", encoding="utf-8", buffering=1)
            args.log = alt
        sys.stdout = sys.stderr = registro
    elif sys.stdout is None:
        sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")
    else:
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
        except (AttributeError, OSError):
            pass
    with open(args.config, encoding="utf-8-sig") as f:
        cfg = json.load(f)
    for k, v in CFG_DEFAULTS.items():
        cfg.setdefault(k, v)

    try:
        proverit_sovmestimost(cfg)
    except Exception as ex:
        print(f"[проверка совместимости] не удалось выполнить: {ex}")

    c = Curador(cfg, simular=False)
    c.en_vivo = True
    vivo = os.path.join(c.central, "Vivo")
    os.makedirs(vivo, exist_ok=True)
    ruta_resultados = os.path.join(vivo, "resultados.jsonl")
    ruta_latido = os.path.join(vivo, "latido.txt")

    importadas = c.importar()
    c.restaurar()
    for fuente in c.fuentes():
        for f in sorted(importadas.get(fuente.clave, ())):
            c.procesar_archivo(fuente, f)
    c._guardar_indice()
    c.limitar()
    c.voz_rara()
    c.preparar_efectos()
    c.purgar_descartadas()
    c.resumen()
    c._whisper()

    repertorio = Repertorio(c, normalizar)
    mi_nombre = cfg.get("mi_nombre_steam", "Ты")
    # Неизвестный SteamID больше не даёт None — иначе ответы этому игроку не подбирались.
    nombre_de_clave = lambda k: mi_nombre if k == "yo" else (c.jugadores.get(k) or k)
    presentes_ahora = [mi_nombre] + [n for n in c.jugadores.values() if n and n != mi_nombre]
    aviso_presentes = False
    inicio_sesion = time.time()
    with open(os.path.join(vivo, "estado.json"), "w", encoding="utf-8") as f:
        json.dump({"pid": os.getpid(), "dispositivo": c.dispositivo, "inicio": inicio_sesion}, f)
    print(f"Вживую ({'видеокарта' if c.dispositivo == 'cuda' else 'процессор'}). Жду фразы...")

    salida = open(ruta_resultados, "w", encoding="utf-8")
    tarde = open(os.path.join(vivo, "tarde.jsonl"), "w", encoding="utf-8")
    max_retraso = cfg.get("retraso_max_vivo", 20)
    retraso_saturado = cfg.get("retraso_saturado_vivo", 6)
    fase = Fase(os.path.join(vivo, "eventos.jsonl"),
                asumir_luna=bool(cfg.get("asumir_luna_al_inicio", True)))
    sin_escuchar = {"nave": 0, "muerto": 0}
    ultimo_aviso_fase = time.time()
    apartadas = set()
    tiradas = 0
    datos = {}
    avisado = 0
    with open(os.path.join(vivo, "eventos.jsonl"), "w"):
        pass
    sesion = os.path.join(vivo, "sesion")
    shutil.rmtree(sesion, ignore_errors=True)
    os.makedirs(sesion, exist_ok=True)
    cambios = False
    ultimo_efectos = ultimo_jugadores = time.time()
    sin_latido_desde = time.time()
    ruta_presentes = os.path.join(vivo, "presentes.json")
    presentes_visto = None
    try:
        ruta_parar = os.path.join(vivo, "parar.txt")
        if os.path.exists(ruta_parar):
            safe_remove(ruta_parar)
        while True:
            ahora = time.time()
            if os.path.exists(ruta_parar):
                safe_remove(ruta_parar)
                print("Игра закрывается: закрываюсь.")
                break
            if not args.sin_latido:
                try:
                    if ahora - os.path.getmtime(ruta_latido) > args.latido:
                        print("Игра больше не подаёт признаков жизни: закрываюсь.")
                        break
                    sin_latido_desde = ahora
                except OSError:
                    # Отдельный счётчик: раньше опирался на ultimo_jugadores,
                    # который обновляется каждые 10 с — цикл не завершался никогда.
                    if ahora - sin_latido_desde > args.latido:
                        print("Нет latido.txt — закрываюсь.")
                        break
            if ahora - ultimo_jugadores > 10:
                c.recargar_jugadores()
                ultimo_jugadores = ahora
            try:
                mtime_pres = os.path.getmtime(ruta_presentes)
                if mtime_pres != presentes_visto:
                    with open(ruta_presentes, encoding="utf-8-sig") as f:
                        presentes = json.load(f)
                    presentes_visto = mtime_pres
                    lista = [p for p in presentes if p]
                    if lista:
                        presentes_ahora = lista
                        fuera, dentro = c.aparcar_ausentes(presentes_ahora)
                        if fuera or dentro:
                            print(f"Играют: {', '.join(presentes_ahora)} -> отложено {fuera}, возвращено {dentro}")
                            cambios = True
            except (OSError, ValueError):
                if not aviso_presentes:
                    aviso_presentes = True
                    print("  [внимание] нет/не читается Vivo/presentes.json — "
                          "считаю присутствующими всех известных игроков, иначе ответов не будет.")
                conocidos = [mi_nombre] + [n for n in c.jugadores.values() if n and n != mi_nombre]
                if len(conocidos) > 1:
                    presentes_ahora = conocidos

            trabajo = False
            nuevas, atrasadas = [], []
            fase.leer()
            for fuente in list(c.fuentes()):
                espera = 3 if fuente.clave == "yo" else 1
                for f in c.pendientes(fuente, espera=espera):
                    try:
                        mtime = os.path.getmtime(os.path.join(fuente.origen, f))
                    except OSError:
                        continue
                    if mtime < inicio_sesion - 5:
                        atrasadas.append((mtime, fuente, f))
                        continue
                    sirve, motivo = (True, "") if args.sin_latido else fase.sirve(mtime, nombre_de_clave(fuente.clave))
                    if not sirve:
                        safe_remove(os.path.join(fuente.origen, f))
                        sin_escuchar[motivo] += 1
                        continue
                    nuevas.append((mtime, fuente, f))
            ahora = time.time()
            if ahora - ultimo_aviso_fase > 60 and any(sin_escuchar.values()):
                print(f"  (не слушаю: {sin_escuchar['nave']} на корабле, {sin_escuchar['muerto']} мёртвых)")
                ultimo_aviso_fase = ahora

            def datos_de(x):
                ruta = os.path.join(x[1].origen, x[2])
                if ruta not in datos:
                    try:
                        datos[ruta] = pistas(ruta)
                    except Exception:
                        datos[ruta] = (0, None, None)
                return datos[ruta]

            if nuevas:
                saturado = len(nuevas) > 4 or ahora - min(x[0] for x in nuevas) > retraso_saturado
                tanda = [repartir(nuevas, apartadas, datos_de, saturado, max_retraso, ahora)]
                por_ruta = {(x[1].clave, x[2]): os.path.join(x[1].origen, x[2]) for x in nuevas}
                for k in apartadas:
                    safe_remove(por_ruta[k])
                    datos.pop(por_ruta[k], None)
                tiradas += len(apartadas)
                apartadas.clear()
                if tiradas and time.time() - avisado > 30:
                    print(f"  (большая задержка: от каждого слушаю только важное; {tiradas} не услышано)")
                    avisado = time.time()
            else:
                tanda = sorted(atrasadas, key=lambda x: -x[0])[:1]
            if not tanda and any(e.get("resp", 0) < 2 for e in c.indice.values()):
                c.respuestas_pendientes(limite=1)
                trabajo = cambios = True
            for mtime, fuente, f in tanda:
                if mtime < inicio_sesion - 5:
                    if c.procesar_archivo(fuente, f, "[опоздавшая] ") is not None:
                        trabajo = True
                        cambios = True
                    continue
                t0 = time.time()
                llega_tarde = t0 - mtime > max_retraso
                rapido = len(nuevas) > 1 or llega_tarde
                if len(nuevas) > 3:
                    print(f"  (очередь: {len(nuevas)} фраз, задержка {t0 - mtime:.0f} с)")
                copia = os.path.join(sesion, f"{fuente.clave}_{os.path.splitext(f)[0]}.opus")
                fin_habla = os.path.getmtime(os.path.join(fuente.origen, f))
                vol = datos_de((mtime, fuente, f))[1:]
                datos.pop(os.path.join(fuente.origen, f), None)
                # loudnorm как у библиотечной копии: иначе один и тот же ответ звучит по-разному.
                if subprocess.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "fatal",
                                   "-i", os.path.join(fuente.origen, f),
                                   "-af", "loudnorm=I=-18:TP=-1.5", "-ac", "1",
                                   "-c:a", "libopus", "-b:a", "16k", "-f", "ogg", copia]).returncode != 0:
                    copia = None
                e = c.procesar_archivo(fuente, f, "[опоздавшая] " if llega_tarde else "[вживую] ", rapido=rapido)
                if e is None:
                    continue
                trabajo = True
                linea = {"clave": fuente.clave, "jugador": fuente.jugador, "texto": e["texto"],
                         "categorias": e.get("categorias", []), "guardada": e["estado"] == "activa",
                         "activa": e.get("activa"), "audio": copia, "dur": e.get("duracion"),
                         "inicio": fin_habla - (e.get("duracion") or 0), "vol_media": vol[0], "vol_pico": vol[1],
                         "t": time.time(), "ms": int((time.time() - t0) * 1000),
                         "retraso": round(time.time() - fin_habla, 1)}
                if llega_tarde:
                    tarde.write(json.dumps(linea, ensure_ascii=False) + "\n")
                    tarde.flush()
                    cambios = cambios or e["estado"] == "activa"
                    continue
                try:
                    intent, cand = repertorio.elegir(e["texto"], nombre_de_clave(fuente.clave) or "", presentes_ahora,
                                                     nombre_de_clave)
                    if cand:
                        linea["intencion"] = intent
                        linea["respuestas"] = [{k: x[k] for k in ("voz", "wav", "opus", "texto")} for x in cand]
                        repertorio.usada(cand[0]["wav"])
                        print(f"    ответ ({intent}): {cand[0]['voz']}: \"{cand[0]['texto']}\"")
                except Exception as ex:
                    print(f"    (не удалось выбрать ответ: {ex})")
                salida.write(json.dumps(linea, ensure_ascii=False) + "\n")
                salida.flush()
                cambios = cambios or e["estado"] == "activa"

            if cambios and time.time() - ultimo_efectos > 5:
                c._guardar_indice()
                c.preparar_efectos()
                repertorio.recargar()
                cambios = False
                ultimo_efectos = time.time()
            if not trabajo:
                time.sleep(0.3)
    except KeyboardInterrupt:
        pass
    finally:
        salida.close()
        tarde.close()
        c.aparcar_ausentes(None)
        c._guardar_indice()
        c.limitar()
        c.preparar_efectos()
        c.resumen()
        if generar_resumen is not None:
            try:
                pagina = generar_resumen(c.base, nombres=dict(c.jugadores, Tu=cfg.get("mi_nombre_steam", "Ты")))
                if pagina:
                    print(f"Отчёт ночи: {pagina}")
                    try:
                        carpeta_otchet = os.path.join(AQUI, "Отчет")
                        os.makedirs(carpeta_otchet, exist_ok=True)
                        sello = time.strftime("%Y-%m-%d_%H-%M-%S")
                        ext = os.path.splitext(pagina)[1] or ".html"
                        destino = os.path.join(carpeta_otchet, f"Отчет_ночи_{sello}{ext}")
                        shutil.copy2(pagina, destino)
                        print(f"Копия отчёта: {destino}")
                    except Exception as ex:
                        print(f"Не удалось скопировать отчёт в кит: {ex}")
            except Exception as ex:
                print(f"Не удалось сделать отчёт ночи: {ex}")
        else:
            print("resumen_noche.py не найден — отчёт ночи пропущен.")

        try:
            historial_dir = os.path.join(c.central, "Historial", time.strftime("%Y-%m-%d_%H-%M-%S"))
            os.makedirs(historial_dir, exist_ok=True)
            for nombre in ("resultados.jsonl", "tarde.jsonl", "eventos.jsonl"):
                src = os.path.join(vivo, nombre)
                if os.path.exists(src) and os.path.getsize(src) > 0:
                    shutil.copy2(src, os.path.join(historial_dir, nombre))
            print(f"Логи партии сохранены в архив: {historial_dir}")
        except Exception as ex:
            print(f"Не удалось сохранить логи в архив: {ex}")

        print("Сессия сохранена.")
        if registro is not None:
            try:
                sys.stdout = sys.__stdout__
                sys.stderr = sys.__stderr__
                registro.close()
            except Exception:
                pass


if __name__ == "__main__":
    main()