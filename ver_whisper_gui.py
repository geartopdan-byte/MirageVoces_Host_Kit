# -*- coding: utf-8 -*-
"""Whisper вживую — красивое окно (GUI) для MirageVoces.
Читает те же файлы, что ver_whisper.ps1 (resultados.jsonl + eventos.jsonl).
Запуск:  python ver_whisper_gui.py   |   ver_whisper_gui.py --self-test
"""
import json
import os
import re
import sys
import time
import traceback


def base_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


BASE = base_dir()
LOG = os.path.join(BASE, "ver_whisper_gui.log")


def registrar(msg):
    """Пишет диагностику в файл рядом с программой: у exe нет консоли, ошибки иначе пропадают."""
    try:
        if os.path.exists(LOG) and os.path.getsize(LOG) > 400000:
            os.replace(LOG, LOG + ".old")
        with open(LOG, "a", encoding="utf-8") as f:
            f.write("[%s] %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except OSError:
        pass

TEXTOS = {
    "respuesta": "отвечает голосом", "solo": "один, слышит голос", "muerte": "УМИРАЕТ",
    "invocacion": "призывает", "ultimas": "последние слова", "altavoz": "динамик корабля:",
    "bracken": "Бракен:", "bracken_enfado": "Бракен разозлился", "luna": "высадка на",
    "imita": "монстр имитирует", "cadaver": "шепчет труп", "walkie": "фейковая рация голосом",
    "puerta": "голос за дверью:", "despegue": "взлёт:",
}
MONSTRUOS = {"Flowerman": "Бракен", "Crawler": "Тумпер", "Spring": "Коилхед", "Blob": "Гигродер",
             "Centipede": "Блоха-ловушка", "MouthDog": "Пёс без глаз", "ForestGiant": "Гигант",
             "Masked": "Маскированный", "Girl": "Призрак девочки", "Puffer": "Споровая ящерица",
             "Jester": "Джестер", "Hoarding bug": "Жук-накопитель", "Bunker Spider": "Паук",
             "Nutcracker": "Щелкунчик", "Butler": "Дворецкий", "Earth Leviathan": "Земной левиафан",
             "RadMech": "Старая птица", "Clay Surgeon": "Барбер", "Maneater": "Людоед"}
CAUSAS = {"Mauling": "растерзан", "Bludgeoning": "избит", "Burning": "сгорел", "Blast": "взорван",
          "Crushing": "раздавлен", "Drowning": "утонул", "Fall": "разбился", "Gravity": "гравитация",
          "Gunshots": "застрелен", "Stabbing": "зарезан", "Strangulation": "задушен",
          "Suffocation": "задохнулся", "Electricution": "убит током", "Fan": "вентилятор",
          "Landmine": "мина", "Turret": "турель", "su cadaver": "его труп", "cadaver": "труп"}


def traducir(s):
    t = str(s or "").strip()
    if not t:
        return ""
    if t in MONSTRUOS:
        return MONSTRUOS[t]
    if t in CAUSAS:
        return CAUSAS[t]
    return t.replace("vivos de", "живых из")


def vivo_dir():
    try:
        with open(os.path.join(BASE, "config.json"), encoding="utf-8-sig") as f:
            cfg = json.load(f)
        return os.path.join(cfg["carpeta_juego"], "Mirage", "Centralizado", "Vivo")
    except Exception:
        return None


def nombre_carpeta(texto):
    # та же нормализация, что в mirage_voces.py — чтобы имя в заготовке
    # совпало с полем «jugador» из resultados.jsonl
    return re.sub(r'[<>:"/\\|?*]', "_", str(texto)).strip() or "sin_nombre"


def fuentes_voz():
    """Откуда берётся свежая речь: [(ключ_для_сопоставления, имя_для_показа, папка, расширение)].
    Ключ совпадает с полем «jugador» в resultados.jsonl, чтобы поймать результат."""
    try:
        with open(os.path.join(BASE, "config.json"), encoding="utf-8-sig") as f:
            cfg = json.load(f)
        mirage = os.path.join(cfg["carpeta_juego"], "Mirage")
    except Exception:
        return []
    rec = os.path.join(mirage, "Recording")
    central = os.path.join(mirage, "Centralizado")
    ent = os.path.join(central, "Entrantes")
    try:
        with open(os.path.join(central, "jugadores.json"), encoding="utf-8-sig") as f:
            jug = json.load(f)
    except (OSError, ValueError):
        jug = {}
    fuentes = [("Tu", "Ты", rec, ".opus")]
    try:
        sids = os.listdir(ent)
    except OSError:
        sids = []
    for sid in sids:
        if os.path.isdir(os.path.join(ent, sid)):
            nom = nombre_carpeta(jug.get(sid, sid))
            fuentes.append((nom, nom, os.path.join(ent, sid), ".wav"))
    return fuentes


def leer_nuevo(ruta, pos):
    """Возвращает (lineas, nueva_pos, se_reinicio). Читает только новое."""
    try:
        largo = os.path.getsize(ruta)
    except OSError:
        return [], pos, False
    reinicio = False
    if largo < pos:
        pos = 0
        reinicio = True
    if largo == pos:
        return [], pos, reinicio
    try:
        with open(ruta, "rb") as f:
            f.seek(pos)
            buf = f.read(largo - pos)
    except OSError:
        # файл в этот момент переписывается/недоступен — просто попробуем в следующий раз
        return [], pos, reinicio
    texto = buf.decode("utf-8-sig", errors="replace")
    fin = texto.rfind("\n")
    if fin < 0:
        return [], pos, reinicio
    consumido = texto[:fin + 1]
    nueva = pos + len(consumido.encode("utf-8"))
    out = []
    for l in consumido.splitlines():
        l = l.strip()
        if l:
            try:
                out.append(json.loads(l))
            except ValueError:
                pass
    return out, nueva, reinicio


def formatear_frase(x):
    quien = "Ты" if x.get("jugador") == "Tu" else x.get("jugador", "?")
    guardada = bool(x.get("guardada"))
    return quien, (x.get("texto") or ""), guardada, x.get("respuestas")


def formatear_evento(e):
    tipo = str(e.get("tipo", "")).strip()
    que = TEXTOS.get(tipo, tipo)
    otro = traducir(e.get("otro"))
    det = traducir(e.get("detalle"))
    if tipo == "muerte":
        causa = otro or det
        partes = ["УМИРАЕТ", e.get("jugador"), ("(%s)" % causa) if causa else ""]
    elif tipo == "invocacion":
        partes = [e.get("jugador"), "призывает:", det]
    elif tipo == "respuesta":
        partes = [e.get("otro"), que, e.get("jugador")]
    elif tipo == "solo":
        partes = [e.get("jugador"), que, e.get("otro")]
    elif tipo == "ultimas":
        partes = [que, e.get("jugador"), ("(%s)" % det) if det else ""]
    elif tipo == "imita":
        partes = [que, e.get("jugador"), det]
    else:
        partes = [e.get("otro"), que, e.get("jugador"), det]
    return [p for p in partes if p], (tipo == "muerte")


def _run_self_test():
    d = vivo_dir()
    print("BASE:", BASE)
    print("Vivo:", d, "| есть:", bool(d and os.path.isdir(d)))
    print("frase:", formatear_frase({"jugador": "Игрок", "texto": "я тут", "guardada": True}))
    print("ev muerte:", formatear_evento({"tipo": "muerte", "jugador": "Игрок", "otro": "Crawler", "detalle": "Mauling"}))
    print("ev respuesta:", formatear_evento({"tipo": "respuesta", "jugador": "Игрок", "otro": "игрок2"}))
    print("ev luna:", formatear_evento({"tipo": "luna", "detalle": "Экспериментация"}))


# ======================= GUI =======================
def main():
    if "--self-test" in sys.argv:
        _run_self_test()
        return
    import tkinter as tk
    from tkinter import font as tkfont

    C = dict(bg="#0b0d0c", panel="#121614", line="#232a26", txt="#e7ece9", dim="#8d9a93",
             acc="#c8ff5a", red="#ff5a5a", yel="#ffd75a", cyan="#5ad7ff")

    class App(tk.Tk):
        def __init__(self):
            super().__init__()
            self.title("Whisper вживую — MirageVoces")
            self.configure(bg=C["bg"])
            self.geometry("940x600")
            self.minsize(760, 440)
            self.vivo = vivo_dir()
            self.pos = {}
            self.n_frases = self.n_eventos = 0
            self.ultimo_dato = 0.0
            self.t0 = time.time()
            self.vivos = fuentes_voz()
            self.vistos = set()
            self._t_vivos = 0.0
            self.t_inicio = time.time()
            self.pendientes = []
            self.n_files = 0
            self._mk = 0
            self.spin = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
            self.spin_i = 0
            self.errores = 0
            self.ultimo_poll = time.time()
            self.poll_ms = 0
            self.aviso_parada = 0.0
            self.report_callback_exception = self._error_tk
            self.f_title = tkfont.Font(family="Segoe UI Semibold", size=15)
            self.f_sub = tkfont.Font(family="Segoe UI", size=9)
            self.f_time = tkfont.Font(family="Consolas", size=9)
            self.f_who = tkfont.Font(family="Segoe UI", size=11, weight="bold")
            self.f_txt = tkfont.Font(family="Segoe UI", size=11)
            self.f_ev = tkfont.Font(family="Segoe UI", size=11, weight="bold")
            self._build()
            self._reset_pos()
            self.after(60, self._tick)
            self.after(300, self._poll)
            self.after(200, self._reloj)

        def _build(self):
            head = tk.Frame(self, bg=C["panel"], height=62)
            head.pack(fill="x"); head.pack_propagate(False)
            izq = tk.Frame(head, bg=C["panel"]); izq.pack(side="left", padx=18)
            tk.Label(izq, text="🎙  Whisper вживую", bg=C["panel"], fg=C["txt"], font=self.f_title).pack(anchor="w")
            tk.Label(izq, text="распознавание речи хоста · MirageVoces", bg=C["panel"], fg=C["dim"], font=self.f_sub).pack(anchor="w")
            der = tk.Frame(head, bg=C["panel"]); der.pack(side="right", padx=18)
            self.estado = tk.Label(der, text="ожидание…", bg=C["panel"], fg=C["dim"], font=self.f_sub)
            self.estado.pack(anchor="e")
            self.dot = tk.Canvas(der, width=90, height=16, bg=C["panel"], highlightthickness=0); self.dot.pack(anchor="e")
            self.dot_o = self.dot.create_oval(74, 2, 88, 16, fill=C["dim"], outline="")
            self.dot_t = self.dot.create_text(0, 9, text="LIVE", anchor="w", fill=C["dim"], font=self.f_sub)

            mid = tk.Frame(self, bg=C["bg"]); mid.pack(fill="both", expand=True, padx=12, pady=(10, 6))
            self.txt = tk.Text(mid, bg=C["bg"], fg=C["txt"], bd=0, highlightthickness=0,
                               wrap="word", padx=10, pady=8, insertwidth=0, spacing3=2, state="disabled")
            self.txt.pack(side="left", fill="both", expand=True)
            sb = tk.Scrollbar(mid, command=self.txt.yview, width=12); sb.pack(side="right", fill="y")
            self.txt.config(yscrollcommand=sb.set)
            self.txt.tag_config("flash", background="#20331a")
            self.txt.tag_config("t", foreground=C["dim"], font=self.f_time)
            self.txt.tag_config("who", foreground=C["acc"], font=self.f_who)
            self.txt.tag_config("txt", foreground=C["txt"], font=self.f_txt)
            self.txt.tag_config("hint", foreground=C["cyan"], font=self.f_sub)
            self.txt.tag_config("disc", foreground=C["dim"], font=self.f_txt)
            self.txt.tag_config("ev", foreground=C["yel"], font=self.f_ev)
            self.txt.tag_config("death", foreground=C["red"], font=self.f_ev)
            self.txt.tag_config("sep", foreground=C["dim"], font=self.f_sub)
            self.txt.tag_config("spin", foreground=C["yel"], font=self.f_ev)
            self.txt.tag_config("pend", foreground=C["dim"], font=self.f_txt)

            pie = tk.Frame(self, bg=C["panel"], height=30); pie.pack(fill="x"); pie.pack_propagate(False)
            self.pie = tk.Label(pie, text="", bg=C["panel"], fg=C["dim"], font=self.f_sub); self.pie.pack(side="left", padx=16)

        def _reset_pos(self):
            if self.vivo:
                for n in ("resultados.jsonl", "eventos.jsonl"):
                    p = os.path.join(self.vivo, n)
                    try:
                        self.pos[p] = os.path.getsize(p)
                    except OSError:
                        self.pos[p] = 0
            self._linea("", "Подключено. Жду начало партии…", "hint", flash=False)

        def _linea(self, hora, texto, tag, flash=True):
            self.txt.config(state="normal")
            self.txt.insert("end", hora + "  ")
            ini = self.txt.index("end-1c linestart")
            self.txt.insert("end", texto + "\n")
            fin = self.txt.index("end-1c")
            self.txt.tag_add("t", ini, "%s + %dc" % (ini, len(hora) + 2))
            self.txt.tag_add(tag, "%s + %dc" % (ini, len(hora) + 2), fin)
            if flash:
                self.txt.tag_add("flash", ini, fin)
                self.after(500, lambda a=ini, b=fin: self.txt.tag_remove("flash", a, b))
            self.txt.see("end")
            self.txt.config(state="disabled")

        def _hora(self, t):
            try:
                return time.strftime("%H:%M:%S", time.localtime(float(t)))
            except Exception:
                return "--:--:--"

        def _tick(self):
            try:
                edad = time.time() - self.ultimo_poll
                if edad > 3:
                    # цикл опроса почему-то встал — показываем это явно, а не молча «зависаем»
                    self.estado.config(text="⚠ нет опроса %.0f с" % edad, fg=C["red"])
                    self.dot.itemconfig(self.dot_o, fill=C["red"])
                    self.dot.itemconfig(self.dot_t, fill=C["red"])
                    if time.time() - self.aviso_parada > 10:
                        self.aviso_parada = time.time()
                        registrar("внимание: цикл опроса не обновлялся %.0f с" % edad)
                    return
                self._girar()
                activo = self.ultimo_dato > 0 and (time.time() - self.ultimo_dato) < 6
                fase = (time.time() - self.t0) % 1.6
                if activo:
                    k = 0.5 + 0.5 * abs(1 - fase / 0.8)
                    r = int(0x30 + (0xc8 - 0x30) * k); g = int(0x60 + (0xff - 0x60) * k)
                    col = "#%02x%02x%02x" % (r, g, 0x3a)
                    self.estado.config(text="ВЖИВУЮ", fg=C["acc"])
                else:
                    col = C["dim"]; self.estado.config(text="ожидание…", fg=C["dim"])
                self.dot.itemconfig(self.dot_o, fill=col)
                self.dot.itemconfig(self.dot_t, fill=col if activo else C["dim"])
            except Exception:
                registrar("ОШИБКА в _tick:\n" + traceback.format_exc())
            finally:
                self.after(60, self._tick)

        def _poll(self):
            t0 = time.time()
            try:
                if not self.vivo:
                    self.vivo = vivo_dir()
                if self.vivo and os.path.isdir(self.vivo):
                    for nombre, ev in (("resultados.jsonl", False), ("eventos.jsonl", True)):
                        p = os.path.join(self.vivo, nombre)
                        lineas, self.pos[p], rein = leer_nuevo(p, self.pos.get(p, 0))
                        if rein:
                            self._linea("", "──────── новая партия ────────", "sep", flash=False)
                        for x in lineas:
                            try:
                                self._mostrar(x, ev)
                            except Exception:
                                registrar("ОШИБКА в _mostrar:\n" + traceback.format_exc())
            except Exception:
                registrar("ОШИБКА в _poll:\n" + traceback.format_exc())
            finally:
                self.poll_ms = int((time.time() - t0) * 1000)
                self.ultimo_poll = time.time()
                try:
                    self._pie()
                except Exception:
                    pass
                # перепланируем В ЛЮБОМ СЛУЧАЕ: раньше ошибка навсегда останавливала окно
                self.after(300, self._poll)

        def _reloj(self):
            """Отдельный быстрый цикл по папкам: ловит и короткоживущие записи."""
            try:
                self._poll_dir()
            except Exception:
                registrar("ОШИБКА в _poll_dir:\n" + traceback.format_exc())
            finally:
                self.after(200, self._reloj)

        def _error_tk(self, exc, val, tb):
            self.errores += 1
            registrar("ОШИБКА интерфейса: %s: %s\n%s" % (
                getattr(exc, "__name__", exc), val,
                "".join(traceback.format_exception(exc, val, tb))))
            try:
                self._linea("", "⚠ внутренняя ошибка (записана в ver_whisper_gui.log): %s" % val, "death", flash=False)
            except Exception:
                pass

        def _pie(self):
            dato = ("папка: " + self.vivo) if self.vivo else "config.json не найден — запусти INSTALAR.bat"
            if self.errores:
                dato = "⚠ внутренних ошибок: %d (см. ver_whisper_gui.log)" % self.errores
            self.pie.config(text="Фраз: %d      События: %d      записей поймано: %d      опрос %d мс      %s" % (
                self.n_frases, self.n_eventos, self.n_files, self.poll_ms, dato))

        # ---------- живые «заготовки»: фраза появляется сразу после того, как её сказали ----------
        T_GRACIA = 2.0        # допуск по времени файла относительно запуска окна
        PEND_MAX = 20.0       # сколько секунд заготовка может ждать результат
        PEND_VISIBLES = 12    # максимум одновременных заготовок в окне

        def _poll_dir(self):
            # раз в 5 с пересобираем список источников: ловим игроков, зашедших в середине партии
            if not self.vivos or time.time() - self._t_vivos > 5:
                self.vivos = fuentes_voz()
                self._t_vivos = time.time()
            for clave, nombre, carpeta, ext in self.vivos:
                try:
                    actuales = os.listdir(carpeta)
                except OSError:
                    continue
                for f in actuales:
                    if not f.lower().endswith(ext):
                        continue
                    ruta = os.path.join(carpeta, f)
                    if ruta in self.vistos:
                        continue
                    self.vistos.add(ruta)
                    # заготовку показываем ТОЛЬКО для того, что сказано уже после запуска окна.
                    # Иначе восстановленные/старые файлы (их обработчик считает «опоздавшими» и не
                    # отвечает) превращались бы в вечно висящие строки «распознавание whisper…».
                    try:
                        if os.path.getmtime(ruta) < self.t_inicio - self.T_GRACIA:
                            continue
                    except OSError:
                        continue
                    self._placeholder(clave, nombre, ruta)
                    if len(self.pendientes) > self.PEND_VISIBLES:
                        self._borrar(self.pendientes.pop(0)["mark"])
            # заготовки, по которым так и не пришёл результат (файл удалён/пропущен) — убираем
            ahora = time.time()
            for p in list(self.pendientes):
                if ahora - p["t0"] > self.PEND_MAX:
                    self.pendientes.remove(p)
                    self._borrar(p["mark"])

        def _girar(self):
            """Крутит спиннеры у заготовок (одним кадром на все)."""
            self.spin_i += 1
            ch = self.spin[self.spin_i % len(self.spin)]
            rangos = self.txt.tag_ranges("spin")
            if not rangos:
                return
            self.txt.config(state="normal")
            for i in range(len(rangos) - 1, 0, -2):
                self.txt.delete(rangos[i - 1], rangos[i])
                self.txt.insert(rangos[i - 1], ch, "spin")   # тег обязателен, иначе спиннер умирает
            self.txt.config(state="disabled")

        def _placeholder(self, clave, nombre, ruta):
            hora = time.strftime("%H:%M:%S")
            self.txt.config(state="normal")
            self.txt.insert("end", hora + "  ", "t")
            self.txt.insert("end", "%s: " % nombre, "who")
            self.txt.insert("end", self.spin[self.spin_i % len(self.spin)], "spin")
            ini = self.txt.index("end-1c linestart")   # до перевода строки — иначе метка уедет на строку ниже
            self.txt.insert("end", "   распознавание whisper…\n", "pend")
            mk = "pend_%d" % self._mk
            self._mk += 1
            self.txt.mark_set(mk, ini)
            self.txt.mark_gravity(mk, "left")
            self.pendientes.append({"mark": mk, "key": clave, "ruta": ruta, "t0": time.time()})
            self.n_files += 1
            self.txt.see("end")
            self.txt.config(state="disabled")

        def _borrar(self, mark):
            try:
                ini = self.txt.index(mark)
            except Exception:
                return
            self.txt.config(state="normal")
            self.txt.delete(mark, "%s lineend +1c" % ini)
            self.txt.mark_unset(mark)
            self.txt.config(state="disabled")

        def _resolver(self, key, hora, quien, texto, guardada):
            """Находит самую раннюю заготовку этого игрока и подставляет текст на её место."""
            for i, p in enumerate(self.pendientes):
                if p["key"] != key:
                    continue
                self.pendientes.pop(i)
                mk = p["mark"]
                try:
                    ini = self.txt.index(mk)
                except Exception:
                    return False
                self.txt.config(state="normal")
                # меняем ТОЛЬКО содержимое строки, перевод строки не трогаем:
                # так число строк не меняется и метки других заготовок не «переезжают».
                self.txt.delete(ini, "%s lineend" % ini)
                self.txt.insert(ini, "%s  %s  %s" % (hora, quien + ":", texto),
                                "txt" if guardada else "disc")
                self.txt.mark_unset(mk)
                self.txt.tag_add("t", ini, "%s + %dc" % (ini, len(hora) + 2))
                if guardada:
                    fin = self.txt.index("%s lineend" % ini)
                    self.txt.tag_add("flash", ini, fin)
                    self.after(500, lambda a=ini, b=fin: self.txt.tag_remove("flash", a, b))
                self.txt.config(state="disabled")
                return True
            return False

        def _mostrar(self, x, ev):
            if ev:
                if str(x.get("tipo", "")).strip() == "bracken":
                    return
                partes, muerte = formatear_evento(x)
                if not partes:
                    return
                self.n_eventos += 1
                self.ultimo_dato = time.time()
                self._linea(self._hora(x.get("t")), "   ▸ " + "  ".join(str(p) for p in partes),
                            "death" if muerte else "ev")
            else:
                quien, texto, guardada, resp = formatear_frase(x)
                self.n_frases += 1
                self.ultimo_dato = time.time()
                key = x.get("jugador")
                if not texto:
                    # фраза дошла до обработчика, но Whisper не разобрал (тихо/шум) —
                    # показываем это, иначе кажется, что фраза вообще «пропала»
                    texto = "⟨не разобрал — тихо или шум⟩"
                    if not self._resolver(key, self._hora(x.get("t")), quien, texto, False):
                        self._linea(self._hora(x.get("t")), "%s  %s" % (quien + ":", texto), "disc", flash=False)
                    return
                if not self._resolver(key, self._hora(x.get("t")), quien, texto, guardada):
                    self._linea(self._hora(x.get("t")), "%s  %s" % (quien + ":", texto),
                                "txt" if guardada else "disc", flash=guardada)
                if isinstance(resp, (list, tuple)) and resp and isinstance(resp[0], dict):
                    r = resp[0]
                    self._linea("", "            ↳ если к месту, ответит %s: «%s»" % (r.get("voz"), r.get("texto")),
                                "hint", flash=False)

    App().mainloop()


if __name__ == "__main__":
    main()
