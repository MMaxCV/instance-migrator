"""Lógica del migrador de instancias de MultiMC (sin interfaz gráfica).

La instancia de origen solo se lee. La nueva se arma en una carpeta temporal y se
mueve a `instances` únicamente cuando está completa.
"""
import hashlib
import json
import os
import re
import shutil
import tempfile
import tomllib
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from textos import tr

VERSION = "1.2.1"
# "usuario/proyecto" en GitHub. Modrinth pide que cada programa se identifique; con esto
# pueden contactar por el repositorio si hiciera falta.
REPOSITORIO = ""
AGENTE = (f"{REPOSITORIO}/{VERSION} (https://github.com/{REPOSITORIO})" if REPOSITORIO
          else f"mc-instance-migrator/{VERSION}")
META = "https://meta.multimc.org/v1"
MODRINTH = "https://api.modrinth.com/v2"

CARGADORES = {
    "Fabric": "net.fabricmc.fabric-loader",
    "Quilt": "org.quiltmc.quilt-loader",
    "Forge": "net.minecraftforge",
    "NeoForge": "net.neoforged",
}
MODRINTH_CARGADORES = {
    "Fabric": ["fabric"],
    "Quilt": ["quilt", "fabric"],
    "Forge": ["forge"],
    "NeoForge": ["neoforge"],
}
INTERMEDIARY = "net.fabricmc.intermediary"
SIN_CARGADOR = "Ninguno (vanilla)"
EXPERIMENTALES = {"Quilt", "Forge", "NeoForge"}  # sin probar abriendo el juego

# Se regeneran solos o tienen su propia pestaña.
IGNORADOS = {
    "mods", "config", "saves", "logs", "crash-reports", ".fabric", ".cache", "cache",
    "downloads", "debug", "coremods", "server-resource-packs", "servers.dat_old",
    "usercache.json", "realms_persistence.json", "debug-profile.json", "icon.png",
    ".mixin.out",
}
MAX_FICHA = 2**20  # una ficha de mod ocupa unos pocos KB
RECOMENDADOS = {
    "options.txt", "servers.dat", "command_history.txt", "resourcepacks", "shaderpacks",
    "schematics", "itemscroller", "optionsof.txt", "optionsshaders.txt", "hotbar.nbt",
}


class ErrorMigracion(Exception):
    """Error con un mensaje pensado para mostrarse al usuario."""


class Cancelado(Exception):
    pass


# ---------------------------------------------------------------- red

def pedir_json(url, cuerpo=None):
    datos = None if cuerpo is None else json.dumps(cuerpo).encode()
    cabeceras = {"User-Agent": AGENTE}
    if datos is not None:
        cabeceras["Content-Type"] = "application/json"
    with urllib.request.urlopen(urllib.request.Request(url, datos, cabeceras), timeout=30) as r:
        return json.load(r)


# ---------------------------------------------------------------- instancias

@dataclass
class Instancia:
    carpeta: Path
    nombre: str
    minecraft: str
    cargador: str
    componentes: list

    @property
    def juego(self):
        for n in (".minecraft", "minecraft"):
            if (self.carpeta / n).is_dir():
                return self.carpeta / n
        return self.carpeta / ".minecraft"

    @property
    def etiqueta(self):
        extra = "" if self.nombre == self.carpeta.name else "  " + tr("[carpeta: {carpeta}]", carpeta=self.carpeta.name)
        return f"{self.nombre}  ({self.minecraft}, {tr(self.cargador)}){extra}"


def leer_cfg(ruta):
    valores = {}
    for linea in Path(ruta).read_text("utf-8", errors="replace").splitlines():
        clave, sep, valor = linea.partition("=")
        if sep and not linea.startswith(("#", "[")):
            valores[clave.strip()] = valor
    return valores


def carpeta_instancias(raiz):
    raiz = Path(raiz)
    if not (raiz / "multimc.cfg").is_file():
        raise ErrorMigracion(tr("No encuentro multimc.cfg en {carpeta}", carpeta=raiz))
    carpeta = leer_cfg(raiz / "multimc.cfg").get("InstanceDir") or "instances"
    # Basta abrir una ruta de red para que Windows envíe credenciales a ese servidor.
    if carpeta.strip().replace("/", "\\").startswith("\\\\"):
        raise ErrorMigracion(tr("multimc.cfg apunta a una carpeta de red ({carpeta}) y no se abre por seguridad. "
                                "Si es tuya, asígnale una letra de unidad.", carpeta=carpeta))
    return raiz / carpeta


def listar_instancias(raiz):
    salida = []
    for carpeta in sorted(carpeta_instancias(raiz).iterdir()):
        try:
            comps = json.loads((carpeta / "mmc-pack.json").read_text("utf-8"))["components"]
            versiones = {c["uid"]: c.get("version", "") for c in comps}
            cargador = next((n for n, u in CARGADORES.items() if u in versiones), SIN_CARGADOR)
            nombre = leer_cfg(carpeta / "instance.cfg").get("name") or carpeta.name
            salida.append(Instancia(carpeta, nombre, versiones["net.minecraft"], cargador, comps))
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            continue  # no es una instancia legible
    return salida


# ---------------------------------------------------------------- contenido

@dataclass
class Elemento:
    """Archivo o carpeta que se puede copiar."""
    ruta: Path
    tamano: int
    marcado: bool = True


@dataclass
class Mod(Elemento):
    nombre: str = ""
    activo: bool = True
    es_mod: bool = True
    sha512: str = ""
    proyecto: str = ""
    estado: str = ""
    nueva: dict | None = None  # versión de Modrinth que reemplaza al archivo
    titulo: str = ""           # proyecto de Modrinth del que saldría `nueva`
    slug: str = ""


def tamano(ruta):
    ruta = Path(ruta)
    if ruta.is_file():
        return ruta.stat().st_size
    return sum((Path(d) / f).stat().st_size for d, _, fs in os.walk(ruta) for f in fs)


def legible(n):
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024 or u == "GB":
            return f"{n:.0f} {u}" if u in ("B", "KB") else f"{n:.1f} {u}"
        n /= 1024


def _elementos(carpeta, filtro=lambda p: True):
    if not carpeta.is_dir():
        return []
    rutas = sorted(carpeta.iterdir(), key=lambda p: p.name.lower())
    pares = [(p, tamano(p)) for p in rutas if filtro(p)]
    return [Elemento(p, t) for p, t in pares if t]


def listar_mundos(inst):
    return _elementos(inst.juego / "saves", lambda p: (p / "level.dat").is_file())


def listar_configs(inst):
    return _elementos(inst.juego / "config")


def listar_otros(inst):
    otros = _elementos(inst.juego, lambda p: p.name not in IGNORADOS)
    for e in otros:
        e.marcado = e.ruta.name in RECOMENDADOS
    return otros


def _leer_ficha(z, ficha):
    """Texto de una ficha. No se fía del tamaño declarado: podría descomprimirse en varios GB."""
    if z.getinfo(ficha).compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        raise ValueError("compresión no admitida")  # ningún .jar usa otra
    with z.open(ficha) as f:
        datos = f.read(MAX_FICHA + 1)
    if len(datos) > MAX_FICHA:
        raise ValueError("ficha demasiado grande")
    return datos.decode("utf-8", "replace")


def _fichas(ruta):
    """(id, nombre) de cada ficha legible del .jar. El contenido es ajeno: lo que falle se ignora."""
    salida = []
    try:
        with zipfile.ZipFile(ruta) as z:
            for ficha in ("fabric.mod.json", "quilt.mod.json", "META-INF/neoforge.mods.toml", "META-INF/mods.toml"):
                if ficha not in z.namelist():
                    continue
                try:
                    texto = _leer_ficha(z, ficha)
                    if ficha.endswith(".toml"):
                        d = tomllib.loads(texto)["mods"][0]
                        salida.append((d.get("modId"), d.get("displayName")))
                    elif ficha[0] == "q":
                        d = json.loads(texto, strict=False)["quilt_loader"]
                        salida.append((d.get("id"), d.get("metadata", {}).get("name")))
                    else:
                        d = json.loads(texto, strict=False)
                        salida.append((d.get("id"), d.get("name")))
                except Exception:
                    continue
    except Exception:  # zipfile lanza muchos tipos distintos con archivos dañados
        pass
    return salida


def _nombre_mod(ruta):
    for _, nombre in _fichas(ruta):
        if isinstance(nombre, str) and nombre.strip():
            return " ".join(nombre.split())[:100]  # en una línea: se muestra en los avisos
    return re.sub(r"\.jar(\.disabled)?$", "", ruta.name)


def _simple(texto):
    return re.sub(r"[\W_]", "", texto.lower())


def ids_mod(ruta):
    """Identificadores del mod, sin guiones: Fabric y Forge los escriben distinto."""
    return {_simple(i) for i, _ in _fichas(ruta) if isinstance(i, str)} - {""}


def listar_mods(inst):
    mods = []
    for e in _elementos(inst.juego / "mods"):
        es_mod = e.ruta.is_file() and bool(re.search(r"\.jar(\.disabled)?$", e.ruta.name))
        activo = not e.ruta.name.endswith(".disabled")
        mods.append(Mod(e.ruta, e.tamano, es_mod and activo,
                        _nombre_mod(e.ruta) if es_mod else e.ruta.name, activo, es_mod))
    return sorted(mods, key=lambda m: (not m.es_mod, not m.activo, m.nombre.lower()))


# ---------------------------------------------------------------- versiones

def versiones_minecraft():
    """Versiones estables, de la más nueva a la más antigua."""
    vs = pedir_json(f"{META}/net.minecraft/index.json")["versions"]
    vs = sorted((v for v in vs if v.get("type") == "release"),
                key=lambda v: v["releaseTime"], reverse=True)
    return [v["version"] for v in vs]


def _sirve(v, minecraft):
    return all(r.get("equals") in (None, minecraft)
               for r in v.get("requires", []) if r["uid"] == "net.minecraft")


def elegir_componente(uid, minecraft):
    """Recomendada más nueva; si no hay, estable más nueva; si no, la más nueva."""
    vs = [v for v in pedir_json(f"{META}/{uid}/index.json")["versions"] if _sirve(v, minecraft)]
    vs.sort(key=lambda v: v["releaseTime"], reverse=True)
    vs.sort(key=lambda v: 0 if v.get("recommended") else 2 if v.get("type") == "snapshot" else 1)
    if not vs:
        raise ErrorMigracion(tr("MultiMC no tiene {componente} para Minecraft {version}.",
                                componente=uid, version=minecraft))
    return vs[0]


def crear_componentes(minecraft, cargador):
    comps = [{"cachedName": "Minecraft", "cachedVersion": minecraft, "important": True,
              "uid": "net.minecraft", "version": minecraft}]
    if cargador == SIN_CARGADOR:
        return comps
    if cargador in ("Fabric", "Quilt"):
        v = elegir_componente(INTERMEDIARY, minecraft)
        comps.append({"cachedName": "Intermediary Mappings", "cachedRequires": v["requires"],
                      "cachedVersion": v["version"], "cachedVolatile": True,
                      "dependencyOnly": True, "uid": INTERMEDIARY, "version": v["version"]})
    uid = CARGADORES[cargador]
    v = elegir_componente(uid, minecraft)
    comps.append({"cachedName": f"{cargador} Loader" if cargador in ("Fabric", "Quilt") else cargador,
                  "cachedRequires": v.get("requires", []), "cachedVersion": v["version"],
                  "uid": uid, "version": v["version"]})
    return comps


# ---------------------------------------------------------------- Modrinth

def _sha512(ruta):
    with open(ruta, "rb") as f:
        return hashlib.file_digest(f, "sha512").hexdigest()


def archivo_principal(version):
    archivos = version["files"]
    return next((a for a in archivos if a.get("primary")), archivos[0])


def _proyectos(ids):
    """Datos públicos de varios proyectos: id -> proyecto."""
    ids, salida = sorted(ids), {}
    for i in range(0, len(ids), 100):
        consulta = urllib.parse.urlencode({"ids": json.dumps(ids[i:i + 100])})
        salida |= {p["id"]: p for p in pedir_json(f"{MODRINTH}/projects?{consulta}")}
    return salida


def otro_nombre(m):
    """El proyecto del que se descargaría no se llama como el mod: puede ser de otra persona."""
    if not m.nueva or archivo_principal(m.nueva)["hashes"]["sha512"] == m.sha512:
        return False
    a, b = _simple(m.nombre), _simple(m.titulo)
    return not a or not b or (a not in b and b not in a)


def buscar_mods(mods, inst, minecraft, cargador):
    """Completa estado, versión nueva y marcado de cada mod para el destino."""
    mismo = minecraft == inst.minecraft and cargador == inst.cargador
    reales = [m for m in mods if m.es_mod]
    for m in mods:
        m.nueva, m.titulo, m.slug = None, "", ""
        m.estado = tr("Se copia igual") if m.es_mod else tr("No es un mod")
        m.marcado = m.es_mod and m.activo
    if mismo or not reales:
        return
    if cargador == SIN_CARGADOR:
        for m in reales:
            m.marcado, m.estado = False, tr("Necesita un cargador de mods")
        return

    with ThreadPoolExecutor(4) as ex:
        pendientes = [m for m in reales if not m.sha512]
        for m, h in zip(pendientes, ex.map(lambda m: _sha512(m.ruta), pendientes)):
            m.sha512 = h
        base = {"hashes": [m.sha512 for m in reales], "algorithm": "sha512"}
        destino = base | {"loaders": MODRINTH_CARGADORES[cargador], "game_versions": [minecraft]}
        url = f"{MODRINTH}/version_files"
        actuales = ex.submit(pedir_json, url, base)
        # La más reciente aunque sea beta: los mods declaran incompatibles las versiones
        # viejas de otros, y quedarse en la última estable puede impedir que el juego abra.
        nuevas = ex.submit(pedir_json, url + "/update", destino)
        actuales, nuevas = actuales.result(), nuevas.result()

    proyectos = _proyectos({v["project_id"] for v in nuevas.values()})
    vistos = set()
    for m in reales:
        m.proyecto = actuales.get(m.sha512, {}).get("project_id", "")
        m.nueva = nuevas.get(m.sha512)
        if m.nueva:
            p = proyectos.get(m.nueva["project_id"], {})
            m.titulo, m.slug = p.get("title", ""), p.get("slug") or m.nueva["project_id"]
            tipo = {"beta": " (beta)", "alpha": " (alpha)"}.get(m.nueva.get("version_type"), "")
            m.estado = tr("Descarga {version}", version=m.nueva["version_number"]) + tipo
            if m.proyecto in vistos:
                m.marcado, m.estado = False, tr("Repetido: ya está en la lista")
            elif m.marcado:
                vistos.add(m.proyecto)
        else:
            m.marcado = False
            m.estado = (tr("Sin versión para {version}", version=minecraft) if m.proyecto
                        else tr("No está en Modrinth: revísalo a mano"))


def version_para(proyecto, minecraft, cargador):
    """Versión compatible más reciente de un proyecto, o None."""
    filtro = urllib.parse.urlencode({"loaders": json.dumps(MODRINTH_CARGADORES[cargador]),
                                     "game_versions": json.dumps([minecraft])})
    vs = pedir_json(f"{MODRINTH}/project/{proyecto}/version?{filtro}")
    return max(vs, key=lambda v: v["date_published"], default=None)


def buscar_dependencias(mods, minecraft, cargador):
    """Dependencias obligatorias que faltan. Devuelve (versiones, avisos)."""
    if cargador == SIN_CARGADOR:
        return [], []
    presentes = {m.proyecto for m in mods if m.proyecto and m.activo}
    cola = [d for m in mods if m.nueva for d in m.nueva.get("dependencies", [])]
    extra, avisos = [], []
    while cola:
        d = cola.pop()
        if d.get("dependency_type") != "required":
            continue
        proyecto = d.get("project_id")
        if not proyecto and d.get("version_id"):
            proyecto = pedir_json(f"{MODRINTH}/version/{d['version_id']}")["project_id"]
        if not proyecto or proyecto in presentes:
            continue
        presentes.add(proyecto)
        v = version_para(proyecto, minecraft, cargador)
        if not v:
            titulo = pedir_json(f"{MODRINTH}/project/{proyecto}")["title"]
            avisos.append(tr("Falta la dependencia «{mod}»: no tiene versión para {version}.",
                             mod=titulo, version=minecraft))
            continue
        extra.append(v)
        cola += v.get("dependencies", [])
    return extra, avisos


# ---------------------------------------------------------------- migración

def descargar(version, carpeta, avanzar, activo=True):
    """Descarga el archivo de una versión de Modrinth, comprueba su SHA-512 y devuelve su ruta."""
    a = archivo_principal(version)
    nombre = a["filename"]
    if not re.fullmatch(r'[^<>:"/\\|?*\x00-\x1f]+\.jar', nombre):
        raise ErrorMigracion(tr("Modrinth devolvió un nombre de archivo no válido: {archivo}",
                                archivo=repr(nombre)))
    if not a["url"].startswith("https://"):
        raise ErrorMigracion(tr("La descarga de {archivo} no es segura (no usa HTTPS).", archivo=nombre))
    destino = carpeta / (nombre if activo else nombre + ".disabled")
    if destino.exists():
        return destino
    carpeta.mkdir(parents=True, exist_ok=True)
    suma = hashlib.sha512()
    peticion = urllib.request.Request(a["url"], headers={"User-Agent": AGENTE})
    with urllib.request.urlopen(peticion, timeout=30) as r, open(destino, "wb") as f:
        while bloque := r.read(256 * 1024):
            suma.update(bloque)
            f.write(bloque)
            avanzar(len(bloque), tr("Descargando {archivo}", archivo=nombre))
    if suma.hexdigest() != a["hashes"]["sha512"]:
        raise ErrorMigracion(tr("La descarga de {archivo} llegó dañada. Vuelve a intentarlo.", archivo=nombre))
    return destino


@dataclass
class Plan:
    raiz: Path
    origen: Instancia
    nombre: str
    minecraft: str
    cargador: str
    mods: list = field(default_factory=list)
    mundos: list = field(default_factory=list)
    configs: list = field(default_factory=list)
    otros: list = field(default_factory=list)
    dependencias: list = field(default_factory=list)
    ajustes_java: bool = False
    avisos: list = field(default_factory=list)  # los rellena `migrar`

    @property
    def mismo_destino(self):
        return self.minecraft == self.origen.minecraft and self.cargador == self.origen.cargador

    @property
    def bytes_totales(self):
        n = sum(archivo_principal(m.nueva)["size"] if m.nueva else m.tamano for m in self.mods)
        n += sum(archivo_principal(v)["size"] for v in self.dependencias)
        return n + sum(e.tamano for e in self.mundos + self.configs + self.otros)


def validar_nombre(nombre, instancias):
    """Comprueba que el nombre sirva como carpeta de Windows y esté libre."""
    if not nombre:
        raise ErrorMigracion(tr("Escribe un nombre para la instancia nueva."))
    if re.search(r'[<>:"/\\|?*#\x00-\x1f]', nombre) or nombre[-1] in ". " or nombre[0] in "._ ":
        raise ErrorMigracion(tr('El nombre no puede contener < > : " / \\ | ? * # '
                                "ni empezar por punto o guion bajo, ni terminar en punto."))
    if re.fullmatch(r"(con|prn|aux|nul|com\d|lpt\d)(\..*)?", nombre, re.I):
        raise ErrorMigracion(tr("Windows reserva ese nombre. Elige otro."))
    if (Path(instancias) / nombre).exists():
        raise ErrorMigracion(tr("Ya existe una instancia en la carpeta «{carpeta}».", carpeta=nombre))


def mundo_en_uso(mundo):
    """Minecraft bloquea session.lock mientras el mundo está abierto."""
    try:
        with open(Path(mundo) / "session.lock", "rb") as f:
            f.read(1)
    except FileNotFoundError:
        return False
    except PermissionError:
        return True
    return False


def _cfg_nueva(plan):
    viejo = leer_cfg(plan.origen.carpeta / "instance.cfg")
    nuevo = {"InstanceType": viejo.get("InstanceType", "OneSix"),
             "iconKey": viejo.get("iconKey", "default")}
    if plan.ajustes_java:
        nuevo |= {k: v for k, v in viejo.items()
                  if k.startswith(("Override", "Java", "Jvm")) or k in
                  ("MinMemAlloc", "MaxMemAlloc", "PermGen", "PreLaunchCommand", "WrapperCommand",
                   "PostExitCommand", "LaunchMaximized", "MinecraftWinWidth", "MinecraftWinHeight",
                   "ShowConsole", "AutoCloseConsole", "ShowConsoleOnError", "UseNativeOpenAL",
                   "UseNativeGLFW", "ShowGameTime", "RecordGameTime", "MCLaunchMethod")}
    nuevo["name"] = plan.nombre
    return "".join(f"{k}={v}\n" for k, v in sorted(nuevo.items()))


def migrar(plan, progreso=lambda hecho, total, texto: None, cancelado=lambda: False):
    """Crea la instancia y devuelve su carpeta."""
    instancias = carpeta_instancias(plan.raiz)
    validar_nombre(plan.nombre, instancias)
    abiertos = [m.ruta.name for m in plan.mundos if mundo_en_uso(m.ruta)]
    if abiertos:
        raise ErrorMigracion(tr("Cierra Minecraft antes de migrar. Mundo abierto: {mundos}",
                                mundos=", ".join(abiertos)))
    total = plan.bytes_totales
    if shutil.disk_usage(instancias).free < total * 1.05 + 50 * 2**20:
        raise ErrorMigracion(tr("No hay espacio suficiente: hacen falta {tamano}.", tamano=legible(total)))

    hecho = 0

    def avanzar(n, texto):
        nonlocal hecho
        if cancelado():
            raise Cancelado
        hecho += n
        progreso(hecho, total, texto)

    def copiar_archivo(origen, destino):
        avanzar(0, tr("Copiando {archivo}", archivo=Path(origen).name))
        shutil.copy2(origen, destino)
        avanzar(Path(destino).stat().st_size, tr("Copiando {archivo}", archivo=Path(origen).name))
        return destino

    def copiar(e, carpeta):
        carpeta.mkdir(parents=True, exist_ok=True)
        if e.ruta.is_dir():
            shutil.copytree(e.ruta, carpeta / e.ruta.name, copy_function=copiar_archivo,
                            ignore=shutil.ignore_patterns("session.lock"))
        else:
            copiar_archivo(e.ruta, carpeta / e.ruta.name)

    # Junto a `instances`, para que MultiMC no la vea a medias y el cambio final sea un renombrado.
    temporal = Path(tempfile.mkdtemp(prefix=".migrador-", dir=instancias.parent))
    try:
        nueva = temporal / "instancia"
        juego = nueva / ".minecraft"
        juego.mkdir(parents=True)
        avanzar(0, tr("Preparando la instancia"))
        if plan.mismo_destino:
            shutil.copy2(plan.origen.carpeta / "mmc-pack.json", nueva)
            for n in ("patches", "jarmods", "libraries"):
                if (plan.origen.carpeta / n).is_dir():
                    shutil.copytree(plan.origen.carpeta / n, nueva / n)
        else:
            pack = {"components": crear_componentes(plan.minecraft, plan.cargador), "formatVersion": 1}
            (nueva / "mmc-pack.json").write_text(json.dumps(pack, indent=4), "utf-8")
        (nueva / "instance.cfg").write_text(_cfg_nueva(plan), "utf-8", newline="\n")

        for m in plan.mods:
            if m.nueva and archivo_principal(m.nueva)["hashes"]["sha512"] != m.sha512:
                archivo = descargar(m.nueva, juego / "mods", avanzar, m.activo)
                antes, ahora = ids_mod(m.ruta), ids_mod(archivo)
                if antes and not antes & ahora:
                    plan.avisos.append(tr("«{mod}» se descargó como {archivo}, que se identifica como otro mod: {id}.",
                                          mod=m.nombre, archivo=archivo.name, id=", ".join(sorted(ahora)) or "?"))
            else:
                copiar(m, juego / "mods")
        for v in plan.dependencias:
            descargar(v, juego / "mods", avanzar)
        for lista, carpeta in ((plan.configs, juego / "config"), (plan.mundos, juego / "saves"),
                               (plan.otros, juego)):
            for e in lista:
                copiar(e, carpeta)

        avanzar(0, tr("Terminando"))
        destino = instancias / plan.nombre
        os.rename(nueva, destino)  # en Windows falla si ya existe: nunca pisa nada
        progreso(total, total, tr("Listo"))
        return destino
    finally:
        shutil.rmtree(temporal, ignore_errors=True)


# ---------------------------------------------------------------- mods nuevos

@dataclass
class Resultado:
    """Mod encontrado en Modrinth."""
    proyecto: str
    slug: str
    nombre: str
    descripcion: str
    descargas: int
    instalado: str = ""  # texto a mostrar; vacío si no está
    marcado: bool = False

    @property
    def bloqueado(self):
        return bool(self.instalado)


def buscar_en_modrinth(texto, minecraft, cargador, desde=0, cantidad=50):
    """Devuelve (resultados, total). Sin texto, los más descargados."""
    filtros = [["project_type:mod"], [f"versions:{minecraft}"],
               [f"categories:{c}" for c in MODRINTH_CARGADORES[cargador]]]
    consulta = urllib.parse.urlencode({"query": texto, "facets": json.dumps(filtros), "offset": desde,
                                       "limit": cantidad, "index": "relevance" if texto else "downloads"})
    r = pedir_json(f"{MODRINTH}/search?{consulta}")
    return [Resultado(h["project_id"], h["slug"], h["title"], h["description"], h["downloads"])
            for h in r["hits"]], r["total_hits"]


def mods_instalados(inst):
    """Mods de la instancia con su proyecto de Modrinth, si se reconoce."""
    mods = [m for m in listar_mods(inst) if m.es_mod]
    if mods:
        with ThreadPoolExecutor(4) as ex:
            for m, h in zip(mods, ex.map(lambda m: _sha512(m.ruta), mods)):
                m.sha512 = h
        r = pedir_json(f"{MODRINTH}/version_files",
                       {"hashes": [m.sha512 for m in mods], "algorithm": "sha512"})
        for m in mods:
            m.proyecto = r.get(m.sha512, {}).get("project_id", "")
    return mods


def preparar_instalacion(elegidos, inst):
    """Busca qué descargar. Devuelve (versiones elegidas, dependencias, avisos)."""
    instalados = mods_instalados(inst)
    with ThreadPoolExecutor(4) as ex:
        versiones = list(ex.map(lambda r: version_para(r.proyecto, inst.minecraft, inst.cargador), elegidos))
    avisos = [tr("«{mod}» no tiene versión para {version} y se omite.", mod=r.nombre, version=inst.minecraft)
              for r, v in zip(elegidos, versiones) if not v]
    versiones = [v for v in versiones if v]
    nuevos = [Mod(Path(), 0, proyecto=v["project_id"], nueva=v) for v in versiones]
    extra, avisos_dep = buscar_dependencias(instalados + nuevos, inst.minecraft, inst.cargador)

    nombres = {m.proyecto: m.nombre for m in instalados if m.proyecto and m.activo}
    nombres |= {v["project_id"]: v["name"] for v in versiones + extra}
    for v in versiones + extra:
        for d in v.get("dependencies", []):
            if d.get("dependency_type") == "incompatible" and d.get("project_id") in nombres:
                avisos.append(tr("«{archivo}» se declara incompatible con «{mod}».",
                                 archivo=archivo_principal(v)["filename"], mod=nombres[d["project_id"]]))
    return versiones, extra, avisos + avisos_dep


FICHAS = {
    "fabric.mod.json": "Fabric", "quilt.mod.json": "Quilt",
    "META-INF/mods.toml": "Forge", "META-INF/neoforge.mods.toml": "NeoForge",
}


def cargadores_de(ruta):
    """Cargadores que declara un .jar. Lanza una excepción si no se puede leer."""
    with zipfile.ZipFile(ruta) as z:
        return {c for ficha, c in FICHAS.items() if ficha in z.namelist()}


def revisar_archivos(rutas, inst):
    """Comprueba archivos .jar locales. Devuelve (rutas que se pueden añadir, avisos)."""
    instalados = listar_mods(inst)
    ocupados = {m.ruta.name.lower().removesuffix(".disabled") for m in instalados}
    nombres = {m.nombre.lower() for m in instalados if m.es_mod and m.activo}
    admitidos = {inst.cargador}
    if inst.cargador == "Quilt":
        admitidos.add("Fabric")
    if inst.cargador == "NeoForge" and re.match(r"1\.20(\.[1-4])?$", inst.minecraft):
        admitidos.add("Forge")  # hasta 1.20.4 NeoForge usaba la misma ficha que Forge
    validas, avisos = [], []
    for ruta in map(Path, rutas):
        if ruta.suffix.lower() != ".jar":
            avisos.append(tr("«{archivo}» no es un archivo .jar y se omite.", archivo=ruta.name))
            continue
        if ruta.name.lower() in ocupados:
            avisos.append(tr("«{archivo}» ya está en la instancia y se omite.", archivo=ruta.name))
            continue
        try:
            cargadores = cargadores_de(ruta)
        except Exception:  # archivo ajeno: zipfile lanza muchos tipos distintos
            avisos.append(tr("«{archivo}» está dañado o no se puede leer, y se omite.", archivo=ruta.name))
            continue
        if not cargadores:
            avisos.append(tr("«{archivo}» no indica para qué cargador es: puede que no sea un mod.",
                             archivo=ruta.name))
        elif not cargadores & admitidos:
            avisos.append(tr("«{archivo}» es para {cargadores}, pero la instancia usa {cargador}.",
                             archivo=ruta.name, cargadores=" / ".join(sorted(cargadores)),
                             cargador=inst.cargador))
        nombre = _nombre_mod(ruta)
        if nombre.lower() in nombres:
            avisos.append(tr("«{mod}» parece repetido: ya hay un mod activo con ese nombre.", mod=nombre))
        ocupados.add(ruta.name.lower())
        nombres.add(nombre.lower())
        validas.append(ruta)
    return validas, avisos


def instalar_archivos(rutas, inst, progreso=lambda hecho, total, texto: None, cancelado=lambda: False):
    """Copia archivos .jar locales a la instancia sin reemplazar nada. Devuelve los nombres añadidos."""
    rutas = [Path(r) for r in rutas]

    def traer(temporal, avanzar):
        for ruta in rutas:
            avanzar(0, tr("Copiando {archivo}", archivo=ruta.name))
            shutil.copyfile(ruta, temporal / ruta.name)
            avanzar(ruta.stat().st_size, tr("Copiando {archivo}", archivo=ruta.name))
    return _anadir(sum(r.stat().st_size for r in rutas), traer, inst, progreso, cancelado)


def instalar(versiones, inst, progreso=lambda hecho, total, texto: None, cancelado=lambda: False):
    """Añade mods a una instancia existente sin reemplazar nada. Devuelve los nombres añadidos."""
    def traer(temporal, avanzar):
        for v in versiones:
            avanzar(0, tr("Descargando"))
            descargar(v, temporal, avanzar)
    return _anadir(sum(archivo_principal(v)["size"] for v in versiones), traer, inst, progreso, cancelado)


def _anadir(total, traer, inst, progreso, cancelado):
    """Reúne los archivos con `traer(temporal, avanzar)` y los mueve a la carpeta de mods."""
    if shutil.disk_usage(inst.carpeta).free < total * 1.05 + 50 * 2**20:
        raise ErrorMigracion(tr("No hay espacio suficiente: hacen falta {tamano}.", tamano=legible(total)))
    hecho = 0

    def avanzar(n, texto):
        nonlocal hecho
        if cancelado():
            raise Cancelado
        hecho += n
        progreso(hecho, total, texto)

    # Se reúne todo aparte: si algo falla, la instancia queda como estaba.
    temporal = Path(tempfile.mkdtemp(prefix=".migrador-", dir=inst.carpeta.parent.parent))
    try:
        traer(temporal, avanzar)
        mods = inst.juego / "mods"
        mods.mkdir(parents=True, exist_ok=True)
        anadidos = []
        for archivo in sorted(temporal.iterdir()):
            if not (mods / archivo.name).exists():
                os.rename(archivo, mods / archivo.name)
                anadidos.append(archivo.name)
        return anadidos
    finally:
        shutil.rmtree(temporal, ignore_errors=True)
