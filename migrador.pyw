"""Ventana del Migrador de instancias para MultiMC."""
import ctypes
import json
import os
import queue
import threading
import tkinter as tk
import urllib.error
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import nucleo as n
import textos
from textos import tr

NOMBRE = "Migrador de instancias para MultiMC"
PREFERENCIAS = textos.DATOS / "preferencias.json"
ICONO = Path(__file__).with_name("icono.ico")
MARCA = {True: "☑", False: "☐"}
CANDIDATAS = [f"{u}:\\{c}" for u in "CDEF" for c in ("Games\\MultiMC", "MultiMC", "Juegos\\MultiMC")]
OPCIONES_CARGADOR = [n.SIN_CARGADOR, *n.CARGADORES]


def leer_preferencias():
    try:
        datos = json.loads(PREFERENCIAS.read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    return datos if isinstance(datos, dict) else {}


def guardar_preferencias(**cambios):
    try:
        PREFERENCIAS.parent.mkdir(parents=True, exist_ok=True)
        PREFERENCIAS.write_text(json.dumps(leer_preferencias() | cambios), "utf-8")
    except OSError:
        pass  # solo se pierde el recordatorio


class Lista(ttk.Frame):
    """Tabla con casillas. Cada elemento necesita un atributo `marcado`."""

    def __init__(self, padre, columnas, al_cambiar, ayuda):
        super().__init__(padre, padding=8)
        self.elementos, self.al_cambiar = [], al_cambiar
        barra = ttk.Frame(self)
        barra.pack(fill="x", pady=(0, 6))
        ttk.Label(barra, text=ayuda).pack(side="left")
        ttk.Button(barra, text=tr("Ninguno"), command=lambda: self.todos(False)).pack(side="right")
        ttk.Button(barra, text=tr("Todos"), command=lambda: self.todos(True)).pack(side="right", padx=4)
        self.tabla = ttk.Treeview(self, columns=[c[0] for c in columnas], selectmode="browse")
        self.tabla.heading("#0", text="")
        escala = self.winfo_fpixels("1i") / 96
        self.tabla.column("#0", width=int(50 * escala), stretch=False)
        for clave, titulo, ancho, estira in columnas:
            derecha = clave == "tamano"
            self.tabla.heading(clave, text=titulo, anchor="e" if derecha else "w")
            self.tabla.column(clave, width=int(ancho * escala), stretch=estira,
                              anchor="e" if derecha else "w")
        self.tabla.tag_configure("aviso", foreground="#a33c00")
        scroll = ttk.Scrollbar(self, command=self.tabla.yview)
        self.tabla.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tabla.pack(side="left", fill="both", expand=True)
        self.tabla.bind("<Button-1>", self._clic)
        self.tabla.bind("<space>", lambda e: self._alternar(self.tabla.focus()))

    def cargar(self, elementos, fila, aviso=lambda e: False):
        self.elementos = elementos
        self.tabla.delete(*self.tabla.get_children())
        for i, e in enumerate(elementos):
            self.tabla.insert("", "end", iid=str(i), text=MARCA[e.marcado], values=fila(e),
                              tags=("aviso",) if aviso(e) else ())

    def _clic(self, evento):
        if self.tabla.identify_region(evento.x, evento.y) in ("tree", "cell"):
            self._alternar(self.tabla.identify_row(evento.y))

    def _alternar(self, iid):
        if iid:
            e = self.elementos[int(iid)]
            if getattr(e, "bloqueado", False):
                return
            e.marcado = not e.marcado
            self.tabla.item(iid, text=MARCA[e.marcado])
            self.al_cambiar()

    def todos(self, valor):
        for i, e in enumerate(self.elementos):
            if getattr(e, "bloqueado", False):
                continue
            e.marcado = valor
            self.tabla.item(str(i), text=MARCA[valor])
        self.al_cambiar()

    def marcados(self):
        return [e for e in self.elementos if e.marcado]


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        textos.cargar()
        textos.usar(leer_preferencias().get("idioma") or textos.del_sistema())
        if ICONO.is_file():
            self.iconbitmap(default=str(ICONO))
        escala = self.winfo_fpixels("1i") / 96
        self.geometry(f"{int(940 * escala)}x{int(660 * escala)}")
        self.minsize(int(760 * escala), int(500 * escala))
        ttk.Style(self).configure("Treeview", rowheight=int(24 * escala))
        self.cola = queue.Queue()
        self.raiz_mmc = None
        self.instancias, self.origen, self.versiones = [], None, []
        self.turno = 0            # descarta respuestas de búsquedas anteriores
        self.ocupado = False      # planificando o migrando
        self.mods_listos = False
        self.cancelar = threading.Event()
        self.creada = None        # última instancia creada: la que propone el buscador
        self._construir()
        self.protocol("WM_DELETE_WINDOW", self._cerrar)
        self.after(50, self._atender)
        self.after(100, self._inicio)

    # ---------------- construcción
    def _construir(self):
        self.title(tr(NOMBRE))
        arriba = ttk.Frame(self, padding=(12, 12, 12, 4))
        arriba.pack(fill="x")
        arriba.columnconfigure(1, weight=1)
        arriba.columnconfigure(3, weight=1)
        self.v_origen, self.v_nombre = tk.StringVar(), tk.StringVar()
        self.v_version, self.v_cargador = tk.StringVar(), tk.StringVar()
        self.v_java = tk.BooleanVar()

        def etiqueta(texto, f, c):
            ttk.Label(arriba, text=texto).grid(row=f, column=c, sticky="w", padx=(0, 8), pady=4)

        etiqueta(tr("Copiar desde"), 0, 0)
        self.c_origen = ttk.Combobox(arriba, textvariable=self.v_origen, state="readonly")
        self.c_origen.grid(row=0, column=1, columnspan=3, sticky="ew")
        self.b_carpeta = ttk.Button(arriba, text=tr("Carpeta de MultiMC…"), command=self._elegir_carpeta)
        self.b_carpeta.grid(row=0, column=4, padx=(8, 0))
        etiqueta(tr("Nombre nuevo"), 1, 0)
        self.e_nombre = ttk.Entry(arriba, textvariable=self.v_nombre)
        self.e_nombre.grid(row=1, column=1, columnspan=3, sticky="ew")
        etiqueta("Minecraft", 2, 0)
        self.c_version = ttk.Combobox(arriba, textvariable=self.v_version, state="readonly")
        self.c_version.grid(row=2, column=1, sticky="ew", padx=(0, 16))
        etiqueta(tr("Cargador"), 2, 2)
        self.c_cargador = ttk.Combobox(arriba, textvariable=self.v_cargador, state="readonly",
                                       values=[tr(c) for c in OPCIONES_CARGADOR])
        self.c_cargador.grid(row=2, column=3, sticky="ew")
        self.k_java = ttk.Checkbutton(arriba, variable=self.v_java,
                                      text=tr("Mantener los ajustes propios de Java, memoria y ventana"))
        self.k_java.grid(row=3, column=1, columnspan=3, sticky="w", pady=4)
        idiomas = textos.disponibles()
        self.c_idioma = ttk.Combobox(arriba, state="readonly", width=12, values=list(idiomas.values()))
        self.c_idioma.current(list(idiomas).index(textos.actual()))
        self.c_idioma.grid(row=3, column=4, sticky="ew", padx=(8, 0))
        self.c_idioma.bind("<<ComboboxSelected>>",
                           lambda e: self._cambiar_idioma(list(idiomas)[self.c_idioma.current()]))
        self.c_origen.bind("<<ComboboxSelected>>", lambda e: self._cambiar_origen())
        self.c_version.bind("<<ComboboxSelected>>", lambda e: self._cambiar_destino())
        self.c_cargador.bind("<<ComboboxSelected>>", lambda e: self._cambiar_destino())

        abajo = ttk.Frame(self, padding=12)
        abajo.pack(side="bottom", fill="x")
        self.progreso = ttk.Progressbar(abajo, maximum=1000)
        self.progreso.pack(fill="x", pady=(0, 8))
        self.b_migrar = ttk.Button(abajo, text=tr("Crear instancia"), command=self._accion)
        self.b_migrar.pack(side="right")
        self.b_buscar = ttk.Button(abajo, text=tr("Buscar mods…"), command=self._buscar)
        self.b_buscar.pack(side="right", padx=8)
        ttk.Button(abajo, text=tr("Acerca de"), command=self._acerca).pack(side="right")
        self.b_reintentar = ttk.Button(abajo, text=tr("Reintentar búsqueda"), command=self._cambiar_destino)
        self.v_estado = tk.StringVar()
        ttk.Label(abajo, textvariable=self.v_estado).pack(side="left")

        self.pestanas = ttk.Notebook(self)
        self.pestanas.pack(fill="both", expand=True, padx=12)
        tam = ("tamano", tr("Tamaño"), 90, False)
        self.l_mods = self._pestana(tr("Mods"), [("nombre", tr("Mod"), 190, True), ("archivo", tr("Archivo actual"), 230, True),
                                             ("estado", tr("Qué se hará"), 200, True),
                                             ("proyecto", tr("Proyecto en Modrinth"), 150, True), tam],
                                    tr("Marca los mods que quieres en la instancia nueva."))
        self.l_configs = self._pestana(tr("Configuraciones"), [("nombre", tr("Archivo o carpeta"), 400, True), tam],
                                       tr("Configuración de cada mod."))
        self.l_mundos = self._pestana(tr("Mundos"), [("nombre", tr("Mundo"), 400, True), tam],
                                      tr("Se copian: los mundos originales no se tocan."))
        self.l_otros = self._pestana(tr("Otros"), [("nombre", tr("Archivo o carpeta"), 400, True), tam],
                                     tr("options.txt son tus controles y opciones; servers.dat, tus servidores."))

    def _pestana(self, titulo, columnas, ayuda):
        lista = Lista(self.pestanas, columnas, self._resumen, ayuda)
        lista.titulo = titulo
        self.pestanas.add(lista, text=titulo)
        return lista

    def _cambiar_idioma(self, codigo):
        """Rehace la ventana en otro idioma conservando lo que se había elegido."""
        if codigo == textos.actual():
            return
        guardar_preferencias(idioma=codigo)
        listas = [lista.elementos for lista in self._listas()]
        elegido = (self.c_origen.current(), self.v_nombre.get(), self.v_version.get(), self._cargador(),
                   self.v_java.get(), self.pestanas.index("current"))
        listos = self.mods_listos
        textos.usar(codigo)
        for w in self.winfo_children():
            w.destroy()
        self._construir()
        self._mostrar_versiones()
        self.c_origen["values"] = [i.etiqueta for i in self.instancias]
        if not self.origen:
            self.v_estado.set(tr("No hay instancias en esa carpeta.") if self.raiz_mmc
                              else tr("Elige la carpeta donde está MultiMC.exe."))
            self._habilitar()
            return
        self.c_origen.current(elegido[0])
        self.v_nombre.set(elegido[1])
        self.pestanas.select(elegido[5])
        if not listos:  # aún se estaba leyendo o comprobando: se empieza de nuevo
            self._cambiar_origen()
            return
        self.v_version.set(elegido[2])
        self.v_cargador.set(tr(elegido[3]))
        self.v_java.set(elegido[4])
        for lista, elementos in zip(self._listas()[1:], listas[1:]):
            lista.cargar(elementos, self._fila)
        self.l_mods.elementos = listas[0]
        self._cambiar_destino({m.ruta: m.marcado for m in listas[0]})

    @staticmethod
    def _fila(e):
        return e.ruta.name, n.legible(e.tamano)

    def _cargador(self):
        return next((c for c in OPCIONES_CARGADOR if tr(c) == self.v_cargador.get()), "")

    # ---------------- hilos
    def _en_hilo(self, trabajo, exito, fallo):
        def correr():
            try:
                resultado = trabajo()
            except Exception as error:  # todo error se muestra en la ventana
                self.cola.put((fallo, error))
            else:
                self.cola.put((exito, resultado))
        threading.Thread(target=correr, daemon=True).start()

    def _atender(self):
        try:
            while True:
                funcion, dato = self.cola.get_nowait()
                funcion(dato)
        except queue.Empty:
            pass
        finally:
            self.after(50, self._atender)

    @staticmethod
    def _explicar(error):
        if isinstance(error, n.ErrorMigracion):
            return str(error)
        if isinstance(error, (urllib.error.URLError, TimeoutError)):
            return tr("No se pudo consultar internet: {error}", error=error)
        return f"{type(error).__name__}: {error}"

    # ---------------- carga
    def _inicio(self):
        recordada = leer_preferencias().get("multimc")
        recordada = recordada if isinstance(recordada, str) else None
        for c in ([recordada] if recordada else []) + [c for c in CANDIDATAS if c != recordada]:
            # Las demás se confirman: otra persona pudo crearlas o venir en un USB.
            if (Path(c) / "multimc.cfg").is_file() and (c == recordada or messagebox.askyesno(
                    "MultiMC", tr("Se encontró MultiMC en {carpeta}. ¿Es el tuyo?", carpeta=c))):
                self._abrir(Path(c))
                break
        else:
            self.v_estado.set(tr("Elige la carpeta donde está MultiMC.exe."))
            self._habilitar()
        self._en_hilo(n.versiones_minecraft, self._versiones_ok,
                      lambda e: self.v_estado.set(self._explicar(e)))

    def _versiones_ok(self, versiones):
        self.versiones = versiones
        self._mostrar_versiones()

    def _mostrar_versiones(self):
        lista = list(self.versiones)
        if self.origen and self.origen.minecraft not in lista:
            lista.insert(0, self.origen.minecraft)
        self.c_version["values"] = lista

    def _elegir_carpeta(self):
        carpeta = filedialog.askdirectory(title=tr("Carpeta donde está MultiMC.exe"))
        if carpeta:
            self._abrir(Path(carpeta))

    def _abrir(self, raiz, elegir=None):
        try:
            instancias = n.listar_instancias(raiz)
        except (n.ErrorMigracion, OSError) as error:
            messagebox.showerror("MultiMC", self._explicar(error))
            return
        self.raiz_mmc, self.instancias = raiz, instancias
        guardar_preferencias(multimc=str(raiz))
        self.c_origen["values"] = [i.etiqueta for i in instancias]
        if instancias:
            self.c_origen.current(next((k for k, i in enumerate(instancias) if i.carpeta == elegir), 0))
            self._cambiar_origen()
        else:
            self.v_estado.set(tr("No hay instancias en esa carpeta."))

    def _cambiar_origen(self):
        inst = self.origen = self.instancias[self.c_origen.current()]
        self._mostrar_versiones()
        self.v_version.set(inst.minecraft)
        self.v_cargador.set(tr(inst.cargador))
        cfg = n.leer_cfg(inst.carpeta / "instance.cfg")
        self.v_java.set(any(k.startswith("Override") and v == "true" for k, v in cfg.items()))
        self._proponer_nombre()
        self.turno += 1
        turno, self.mods_listos = self.turno, False
        for lista in (self.l_mods, self.l_configs, self.l_mundos, self.l_otros):
            lista.cargar([], None)
        self.v_estado.set(tr("Leyendo la instancia…"))
        self._habilitar()

        def leer():
            return n.listar_mods(inst), n.listar_configs(inst), n.listar_mundos(inst), n.listar_otros(inst)

        def listo(datos):
            if turno != self.turno:
                return
            mods, configs, mundos, otros = datos
            self.l_configs.cargar(configs, self._fila)
            self.l_mundos.cargar(mundos, self._fila)
            self.l_otros.cargar(otros, self._fila)
            self.l_mods.elementos = mods
            self._cambiar_destino()

        self._en_hilo(leer, listo, lambda e: turno == self.turno and self.v_estado.set(self._explicar(e)))

    def _proponer_nombre(self):
        base = " ".join(x for x in (self.v_version.get(), self._cargador()) if x != n.SIN_CARGADOR)
        usados = {p.name.lower() for p in n.carpeta_instancias(self.raiz_mmc).iterdir()}
        nombre, k = base, 2
        while nombre.lower() in usados:
            nombre, k = f"{base} ({k})", k + 1
        actual = self.v_nombre.get()
        if not actual or actual == getattr(self, "_propuesto", None):
            self.v_nombre.set(nombre)
            self._propuesto = nombre

    def _cambiar_destino(self, marcas=None):
        if not self.origen:
            return
        self._proponer_nombre()
        self.turno += 1
        turno, inst, mods = self.turno, self.origen, self.l_mods.elementos
        version, cargador = self.v_version.get(), self._cargador()
        self.mods_listos = False
        self.b_reintentar.pack_forget()
        # Copias: una búsqueda anterior aún en marcha no debe tocar los datos de esta.
        mods = [n.Mod(**vars(m)) for m in mods]
        self.v_estado.set(tr("Buscando tus mods para {version}…", version=version))
        self._habilitar()

        def mostrar():
            self.l_mods.cargar(mods, lambda m: (m.nombre + ("" if m.activo else "  " + tr("(desactivado)")),
                                                m.ruta.name, m.estado, m.slug, n.legible(m.tamano)),
                               lambda m: m.es_mod and not aviso_ok(m))

        def aviso_ok(m):
            return bool(m.nueva) or m.estado == tr("Se copia igual")

        def listo(_):
            if turno == self.turno:
                self.mods_listos = True
                for m in mods:
                    m.marcado = (marcas or {}).get(m.ruta, m.marcado)
                mostrar()
                self._resumen()
                self._habilitar()

        def fallo(error):
            if turno == self.turno:
                for m in mods:
                    m.marcado, m.estado = False, tr("No se pudo comprobar")
                mostrar()
                self.v_estado.set(self._explicar(error))
                self.b_reintentar.pack(side="right", padx=8)
                self._habilitar()

        self._en_hilo(lambda: n.buscar_mods(mods, inst, version, cargador), listo, fallo)

    # ---------------- estado
    def _listas(self):
        return (self.l_mods, self.l_configs, self.l_mundos, self.l_otros)

    def _resumen(self):
        for lista in self._listas():
            self.pestanas.tab(lista, text=f"{lista.titulo} ({len(lista.marcados())}/{len(lista.elementos)})")
        if self.mods_listos and not self.ocupado:
            total = self._plan().bytes_totales
            self.v_estado.set(tr("Seleccionado: {tamano}", tamano=n.legible(total)))

    def _habilitar(self):
        libre = not self.ocupado
        for w in (self.c_origen, self.c_version, self.c_cargador, self.c_idioma):
            w.configure(state="readonly" if libre else "disabled")
        for w in (self.b_carpeta, self.e_nombre, self.k_java):
            w.configure(state="normal" if libre else "disabled")
        self.b_buscar.configure(state="normal" if libre and self.instancias else "disabled")
        self.b_migrar.configure(text=tr("Crear instancia") if libre else tr("Cancelar"),
                                state="normal" if not libre or self.mods_listos else "disabled")

    def _plan(self):
        # Copias superficiales: cambiar casillas mientras se migra no altera el plan.
        return n.Plan(self.raiz_mmc, self.origen, self.v_nombre.get().strip(), self.v_version.get(),
                      self._cargador(), self.l_mods.marcados(), self.l_mundos.marcados(),
                      self.l_configs.marcados(), self.l_otros.marcados(), [], self.v_java.get())

    # ---------------- migración
    def _accion(self):
        if self.ocupado:
            self.cancelar.set()
            self.v_estado.set(tr("Cancelando…"))
            return
        plan = self._plan()
        try:
            n.validar_nombre(plan.nombre, n.carpeta_instancias(plan.raiz))
        except n.ErrorMigracion as error:
            messagebox.showerror(tr("Nombre"), str(error))
            return
        self.ocupado = True
        self.cancelar.clear()
        self._habilitar()
        self.v_estado.set(tr("Comprobando dependencias…"))
        self._en_hilo(lambda: n.buscar_dependencias(plan.mods, plan.minecraft, plan.cargador),
                      lambda r: self._confirmar(plan, *r), self._fallo)

    def _confirmar(self, plan, dependencias, avisos):
        if self.cancelar.is_set():
            return self._fallo(n.Cancelado())
        plan.dependencias = dependencias
        nuevos = sum(1 for m in plan.mods if m.nueva)
        lineas = [tr("Se creará «{nombre}» con Minecraft {version} y cargador: {cargador}.", nombre=plan.nombre,
                     version=plan.minecraft, cargador=tr(plan.cargador)), "",
                  "• " + tr("Mods: {total} ({nuevos} actualizados, {iguales} copiados igual)",
                            total=len(plan.mods), nuevos=nuevos, iguales=len(plan.mods) - nuevos),
                  f"• {tr('Configuraciones')}: {len(plan.configs)}", f"• {tr('Mundos')}: {len(plan.mundos)}",
                  f"• {tr('Otros')}: {len(plan.otros)}", f"• {tr('Total')}: {n.legible(plan.bytes_totales)}"]
        if dependencias:
            lineas += ["", tr("Se añaden porque otros mods las necesitan:")]
            lineas += [f"• {n.archivo_principal(v)['filename']}" for v in dependencias]
        distintos = [m for m in plan.mods if n.otro_nombre(m)]
        if distintos:
            detalle = [f"{m.nombre} → {n.archivo_principal(m.nueva)['filename']} (modrinth.com/mod/{m.slug})"
                       for m in distintos[:10]]
            detalle += ["…"] if len(distintos) > 10 else []
            avisos = avisos + [tr("Se descargan de un proyecto con otro nombre; comprueba que sea el mismo mod:\n{mods}",
                                  mods="\n".join(f"    {d}" for d in detalle))]
        if not plan.mismo_destino:
            if plan.cargador in n.EXPERIMENTALES:
                avisos = avisos + [tr("Cambiar de versión con {cargador} es experimental.", cargador=plan.cargador)]
            iguales = [m.nombre for m in plan.mods if not m.nueva]
            if iguales:
                avisos = avisos + [tr("Sin versión confirmada, pueden impedir que el juego abra: {mods}",
                                       mods=", ".join(iguales))]
            conocidos = {"net.minecraft", n.INTERMEDIARY, "org.lwjgl", "org.lwjgl3", *n.CARGADORES.values()}
            raros = [c.get("cachedName", c["uid"]) for c in plan.origen.componentes if c["uid"] not in conocidos]
            if raros:
                avisos = avisos + [tr("No se migran estos componentes: {componentes}", componentes=", ".join(raros))]
        if plan.mundos and plan.minecraft != plan.origen.minecraft:
            vs = self.versiones
            if (plan.minecraft in vs and plan.origen.minecraft in vs
                    and vs.index(plan.minecraft) > vs.index(plan.origen.minecraft)):
                avisos = avisos + [tr("Vas a una versión más antigua: los mundos pueden dañarse o no abrir.")]
        if avisos:
            lineas += ["", tr("Atención:")] + [f"• {a}" for a in avisos]
        if not messagebox.askokcancel(tr("Crear instancia"), "\n".join(lineas),
                                      icon="warning" if avisos else "question"):
            return self._fallo(n.Cancelado())

        ultimo = [-1]

        def progreso(hecho, total, texto):
            paso = int(1000 * hecho / total) if total else 1000
            if (paso, texto) != ultimo[0]:
                ultimo[0] = (paso, texto)
                self.cola.put((self._avance, (paso, texto)))

        self._en_hilo(lambda: n.migrar(plan, progreso, self.cancelar.is_set),
                      lambda destino: self._terminado(destino, plan.avisos), self._fallo)

    def _avance(self, dato):
        self.progreso["value"] = dato[0]
        if not self.cancelar.is_set():
            self.v_estado.set(dato[1])

    def _soltar(self):
        self.ocupado = False
        self.progreso["value"] = 0
        self._habilitar()
        self._resumen()

    def _fallo(self, error):
        self._soltar()
        if isinstance(error, n.Cancelado):
            self.v_estado.set(tr("Cancelado. No se creó ninguna instancia."))
        else:
            messagebox.showerror(tr("No se creó la instancia"), self._explicar(error))

    def _terminado(self, destino, avisos):
        self._soltar()
        self.creada = destino
        self.v_estado.set(tr("Creada en {carpeta}", carpeta=destino))
        if avisos:
            lineas = [f"• {a}" for a in avisos[:10]] + (["…"] if len(avisos) > 10 else [])
            messagebox.showwarning(tr("Revisa estos mods"), "\n".join(
                [tr("Comprueba que sean los correctos antes de abrir el juego:"), "", *lineas]))
        if messagebox.askyesno(tr("Listo"), tr("La instancia «{nombre}» está creada.\n"
                                           "Si no aparece en MultiMC, reinícialo.\n\n¿Abrir su carpeta?",
                                           nombre=destino.name)):
            os.startfile(destino)

    def _acerca(self):
        enlace = f"\n\nhttps://github.com/{n.REPOSITORIO}" if n.REPOSITORIO else ""
        messagebox.showinfo(tr("Acerca de"), f"{tr(NOMBRE)} {n.VERSION}\n" + tr(
                            "Licencia MIT.\n\n"
                            "Proyecto no oficial, sin afiliación con MultiMC, Mojang, Microsoft ni Modrinth.\n\n"
                            "Para buscar y descargar mods, envía a Modrinth los hashes de tus mods y lo que "
                            "escribes en el buscador.") + enlace)

    def _buscar(self):
        Buscador(self, self.creada or (self.origen and self.origen.carpeta))

    def _cerrar(self):
        if self.ocupado:
            messagebox.showinfo(tr("En curso"), tr("Cancela la migración antes de cerrar."))
        else:
            self.destroy()


class Buscador(tk.Toplevel):
    """Busca mods en Modrinth y los añade a una instancia existente."""

    def __init__(self, app, carpeta):
        super().__init__(app)
        self.app, self.cancelar = app, threading.Event()
        self.title(tr("Buscar mods en Modrinth"))
        escala = self.winfo_fpixels("1i") / 96
        self.geometry(f"{int(940 * escala)}x{int(600 * escala)}")
        self.minsize(int(760 * escala), int(420 * escala))
        self.transient(app)
        self.instancias = [i for i in n.listar_instancias(app.raiz_mmc) if i.cargador != n.SIN_CARGADOR]
        self.inst = None
        self.vistos = {}          # proyecto -> Resultado: conserva las marcas entre búsquedas
        self.resultados, self.total = [], 0
        self.instalados = None    # proyecto -> texto; None mientras no se sabe
        self.consulta, self.turno, self.ocupado = "", 0, False
        self._construir()
        self.protocol("WM_DELETE_WINDOW", self._cerrar)
        self.grab_set()
        if self.instancias:
            self.c_inst.current(next((k for k, i in enumerate(self.instancias) if i.carpeta == carpeta), 0))
            self._cambiar_instancia()
        else:
            self.v_estado.set(tr("Ninguna instancia tiene un cargador de mods."))
            self._habilitar()

    def _construir(self):
        arriba = ttk.Frame(self, padding=(12, 12, 12, 4))
        arriba.pack(fill="x")
        arriba.columnconfigure(1, weight=1)
        self.v_texto, self.v_estado = tk.StringVar(), tk.StringVar()
        ttk.Label(arriba, text=tr("Añadir a")).grid(row=0, column=0, sticky="w", padx=(0, 8), pady=4)
        self.c_inst = ttk.Combobox(arriba, state="readonly", values=[i.etiqueta for i in self.instancias])
        self.c_inst.grid(row=0, column=1, columnspan=3, sticky="ew")
        self.c_inst.bind("<<ComboboxSelected>>", lambda e: self._cambiar_instancia())
        ttk.Label(arriba, text=tr("Buscar")).grid(row=1, column=0, sticky="w", padx=(0, 8), pady=4)
        self.e_texto = ttk.Entry(arriba, textvariable=self.v_texto)
        self.e_texto.grid(row=1, column=1, sticky="ew")
        self.e_texto.bind("<Return>", lambda e: self._buscar())
        self.b_buscar = ttk.Button(arriba, text=tr("Buscar"), command=self._buscar)
        self.b_buscar.grid(row=1, column=2, padx=(8, 0))
        self.b_archivo = ttk.Button(arriba, text=tr("Añadir archivo .jar…"), command=self._elegir_archivos)
        self.b_archivo.grid(row=1, column=3, padx=(8, 0))
        self.e_texto.focus_set()

        abajo = ttk.Frame(self, padding=12)
        abajo.pack(side="bottom", fill="x")
        self.progreso = ttk.Progressbar(abajo, maximum=1000)
        self.progreso.pack(fill="x", pady=(0, 8))
        self.b_instalar = ttk.Button(abajo, text=tr("Instalar"), command=self._accion)
        self.b_instalar.pack(side="right")
        self.b_marcados = ttk.Button(abajo, text=tr("Ver marcados"), command=self._ver_marcados)
        self.b_marcados.pack(side="right", padx=8)
        self.b_web = ttk.Button(abajo, text=tr("Ver en Modrinth"), command=self._web)
        self.b_web.pack(side="right")
        self.b_mas = ttk.Button(abajo, text=tr("Más resultados"), command=lambda: self._pedir(len(self.resultados)))
        self.b_mas.pack(side="right", padx=8)
        ttk.Label(abajo, textvariable=self.v_estado).pack(side="left")

        self.lista = Lista(self, [("nombre", tr("Mod"), 210, False), ("descripcion", tr("Descripción"), 400, True),
                                  ("descargas", tr("Descargas"), 100, False), ("estado", tr("Estado"), 150, False)],
                           self._habilitar, tr("Solo aparecen mods compatibles con la instancia elegida."))
        self.lista.pack(fill="both", expand=True, padx=4)

    def _en_hilo(self, trabajo, exito, fallo):
        """Como el de la ventana principal, pero ignora respuestas si esta ya se cerró."""
        def si_abierta(funcion):
            return lambda dato: funcion(dato) if self.winfo_exists() else None
        self.app._en_hilo(trabajo, si_abierta(exito), si_abierta(fallo))

    def _marcados(self):
        return [r for r in self.vistos.values() if r.marcado]

    def _habilitar(self):
        k, libre = len(self._marcados()), not self.ocupado
        listo = libre and self.inst is not None

        def estado(w, activo):
            w.configure(state="normal" if activo else "disabled")
        self.c_inst.configure(state="readonly" if libre else "disabled")
        for w in (self.e_texto, self.b_buscar, self.b_archivo, self.b_web):
            estado(w, listo)
        estado(self.b_mas, listo and len(self.resultados) < self.total)
        estado(self.b_marcados, listo and k)
        estado(self.b_instalar, not libre or (k and self.instalados is not None))
        self.b_instalar.configure(text=f"{tr('Instalar')} ({k})" if libre else tr("Cancelar"))

    def _mostrar(self, elementos):
        self.lista.cargar(elementos, lambda r: (r.nombre, r.descripcion.replace("\n", " "),
                                                textos.numero(r.descargas), r.instalado))

    # ---------------- instancia y búsqueda
    def _cambiar_instancia(self):
        self.inst = self.instancias[self.c_inst.current()]
        self.vistos = {}
        self._leer_instalados()
        self._buscar()

    def _leer_instalados(self):
        inst, self.instalados = self.inst, None

        def listo(mods):
            if inst is self.inst:
                self.instalados = {m.proyecto: tr("Instalado") if m.activo else tr("Desactivado")
                                   for m in sorted(mods, key=lambda m: m.activo) if m.proyecto}
                for r in self.vistos.values():
                    self._anotar(r)
                self._mostrar(self.lista.elementos)
                self._habilitar()

        def fallo(error):
            if inst is self.inst:
                self.v_estado.set(self.app._explicar(error))

        self._en_hilo(lambda: n.mods_instalados(inst), listo, fallo)

    def _anotar(self, r):
        r.instalado = (self.instalados or {}).get(r.proyecto, "")
        if r.instalado:
            r.marcado = False

    def _buscar(self):
        self.consulta = self.v_texto.get().strip()
        self.resultados, self.total = [], 0
        if self.instalados is None:
            self._leer_instalados()  # también sirve de reintento si antes falló la conexión
        self._pedir(0)

    def _pedir(self, desde):
        self.turno += 1
        turno, inst, consulta = self.turno, self.inst, self.consulta
        self.v_estado.set(tr("Buscando…"))

        def listo(respuesta):
            if turno != self.turno:
                return
            nuevos, self.total = respuesta
            ya = {r.proyecto for r in self.resultados}
            for r in nuevos:
                r = self.vistos.setdefault(r.proyecto, r)
                self._anotar(r)
                if r.proyecto not in ya:
                    self.resultados.append(r)
            if not nuevos:
                self.total = len(self.resultados)
            self._mostrar(self.resultados)
            if desde and nuevos:
                self.lista.tabla.see(str(min(desde, len(self.resultados) - 1)))
            self.v_estado.set(tr("{vistos} de {total} resultados",
                                 vistos=len(self.resultados), total=self.total)
                              if self.resultados else tr("Sin resultados para esta versión."))
            self._habilitar()

        self._en_hilo(lambda: n.buscar_en_modrinth(consulta, inst.minecraft, inst.cargador, desde), listo,
                      lambda e: turno == self.turno and self.v_estado.set(self.app._explicar(e)))
        self._habilitar()

    def _ver_marcados(self):
        self.turno += 1
        self.resultados = self._marcados()
        self.total = len(self.resultados)
        self._mostrar(self.resultados)
        self.v_estado.set(tr("Marcados: {total}", total=self.total))
        self._habilitar()

    def _web(self):
        iid = self.lista.tabla.focus()
        if iid:
            webbrowser.open(f"https://modrinth.com/mod/{self.lista.elementos[int(iid)].slug}")
        else:
            self.v_estado.set(tr("Haz clic en un mod de la lista primero."))

    # ---------------- instalación
    def _accion(self):
        if self.ocupado:
            self.cancelar.set()
            self.v_estado.set(tr("Cancelando…"))
            return
        self.turno += 1  # descarta una búsqueda pendiente
        inst, elegidos = self.inst, self._marcados()
        self.ocupado = True
        self.cancelar.clear()
        self.v_estado.set(tr("Comprobando versiones y dependencias…"))
        self._habilitar()
        self._en_hilo(lambda: n.preparar_instalacion(elegidos, inst),
                      lambda r: self._confirmar(inst, *r), self._fallo)

    def _confirmar(self, inst, versiones, extra, avisos):
        if self.cancelar.is_set():
            return self._fallo(n.Cancelado())
        if not versiones:
            return self._fallo(n.ErrorMigracion("\n".join(avisos)))

        def linea(v):
            a = n.archivo_principal(v)
            tipo = "" if v["version_type"] == "release" else f", {v['version_type']}"
            return f"• {a['filename']}  ({n.legible(a['size'])}{tipo})"
        lineas = [tr("Se añadirán a «{nombre}»:", nombre=inst.nombre), ""] + [linea(v) for v in versiones]
        if extra:
            lineas += ["", tr("También hacen falta:")] + [linea(v) for v in extra]
        if avisos:
            lineas += ["", tr("Atención:")] + [f"• {a}" for a in avisos]
        if not messagebox.askokcancel(tr("Instalar mods"), "\n".join(lineas), parent=self,
                                      icon="warning" if avisos else "question"):
            return self._fallo(n.Cancelado())

        def progreso(hecho, total, texto):
            self.app.cola.put((self._avance, (1000 * hecho / total if total else 1000, texto)))
        self._en_hilo(lambda: n.instalar(versiones + extra, inst, progreso, self.cancelar.is_set),
                      self._terminado, self._fallo)

    def _avance(self, dato):
        self.progreso["value"] = dato[0]
        if not self.cancelar.is_set():
            self.v_estado.set(dato[1])

    def _soltar(self):
        self.ocupado = False
        self.progreso["value"] = 0
        self._habilitar()

    def _fallo(self, error):
        self._soltar()
        if isinstance(error, n.Cancelado):
            self.v_estado.set(tr("Cancelado. No se instaló nada."))
        else:
            self.v_estado.set(tr("No se instaló nada."))
            messagebox.showerror(tr("No se instaló"), self.app._explicar(error), parent=self)

    def _elegir_archivos(self):
        rutas = filedialog.askopenfilenames(parent=self, title=tr("Elige los mods que quieres añadir"),
                                            filetypes=[(tr("Mods"), "*.jar")])
        if not rutas:
            return
        inst = self.inst
        self.ocupado = True
        self.cancelar.clear()
        self.v_estado.set(tr("Revisando archivos…"))
        self._habilitar()
        self._en_hilo(lambda: n.revisar_archivos(rutas, inst),
                      lambda r: self._confirmar_archivos(inst, *r), self._fallo)

    def _confirmar_archivos(self, inst, rutas, avisos):
        if self.cancelar.is_set():
            return self._fallo(n.Cancelado())
        if not rutas:
            return self._fallo(n.ErrorMigracion("\n".join(avisos)))
        lineas = [tr("Se copiarán a «{nombre}» ({version}, {cargador}):", nombre=inst.nombre,
                     version=inst.minecraft, cargador=inst.cargador), ""]
        lineas += [f"• {r.name}  ({n.legible(n.tamano(r))})" for r in rutas]
        if avisos:
            lineas += ["", tr("Atención:")] + [f"• {a}" for a in avisos]
        lineas += ["", tr("Comprueba tú que sirvan para esa versión de Minecraft y que no falten "
                          "dependencias: con archivos propios el programa no lo revisa.")]
        if not messagebox.askokcancel(tr("Añadir archivos"), "\n".join(lineas), parent=self,
                                      icon="warning" if avisos else "question"):
            return self._fallo(n.Cancelado())

        def progreso(hecho, total, texto):
            self.app.cola.put((self._avance, (1000 * hecho / total if total else 1000, texto)))
        self._en_hilo(lambda: n.instalar_archivos(rutas, inst, progreso, self.cancelar.is_set),
                      lambda nombres: self._terminado(nombres, desmarcar=False), self._fallo)

    def _terminado(self, anadidos, desmarcar=True):
        if desmarcar:  # los archivos propios no tienen que ver con lo marcado en la búsqueda
            for r in self.vistos.values():
                r.marcado = False
        self._soltar()
        self._leer_instalados()
        self.v_estado.set(tr("Listo. Archivos añadidos: {total}", total=len(anadidos)))
        if self.app.origen and self.app.origen.carpeta == self.inst.carpeta:
            self.app._cambiar_origen()
        messagebox.showinfo(tr("Listo"), tr("Archivos añadidos a «{nombre}»: {total}.\n"
                                        "Si el juego está abierto, reinícialo para cargarlos.",
                                        nombre=self.inst.nombre, total=len(anadidos)), parent=self)

    def _cerrar(self):
        if self.ocupado:
            messagebox.showinfo(tr("En curso"), tr("Cancela la instalación antes de cerrar."), parent=self)
        else:
            self.destroy()


if __name__ == "__main__":
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass
    App().mainloop()
