"""Traducciones de la interfaz.

El texto en español del código es la clave. Cada idioma es un archivo `idiomas/<código>.json`
con {"texto en español": "traducción"}; lo que falte se muestra en inglés y, si no, en español.
"""
import ctypes
import json
import locale
import os
import re
from pathlib import Path

DATOS = Path(os.environ.get("APPDATA") or Path.home()) / "MigradorInstancias"
# La segunda es del usuario: añade idiomas o corrige los incluidos, y sobrevive a las actualizaciones.
CARPETAS = [Path(__file__).with_name("idiomas"), DATOS / "idiomas"]
BASE = "es"

_idiomas = {BASE: {"_idioma": "Español", "_miles": "."}}
_actual = BASE


def cargar():
    """Lee los archivos de idioma. Los que no se entienden se ignoran."""
    for carpeta in CARPETAS:
        for ruta in sorted(carpeta.glob("*.json")):
            try:
                datos = json.loads(ruta.read_text("utf-8-sig"))
                datos = {k: v for k, v in datos.items() if isinstance(v, str) and v}
            except (OSError, ValueError, AttributeError):
                continue
            _idiomas.setdefault(ruta.stem.lower(), {}).update(datos)


def disponibles():
    """Código -> nombre del idioma."""
    return {c: d.get("_idioma", c) for c, d in _idiomas.items()}


def actual():
    return _actual


def usar(codigo):
    global _actual
    _actual = codigo if codigo in _idiomas else BASE


def del_sistema():
    """Idioma de Windows si está disponible («pt-br» y luego «pt»); si no, inglés."""
    try:
        codigo = locale.windows_locale[ctypes.windll.kernel32.GetUserDefaultUILanguage()]
    except (AttributeError, KeyError):
        codigo = "en"
    codigo = codigo.lower().replace("_", "-")
    return next((c for c in (codigo, codigo.split("-")[0], "en") if c in _idiomas), BASE)


def tr(texto, **datos):
    """Traduce y sustituye cada {nombre} por su dato."""
    if _actual != BASE:
        texto = _idiomas[_actual].get(texto) or _idiomas.get("en", {}).get(texto, texto)
    return re.sub(r"\{(\w+)\}", lambda m: str(datos.get(m[1], m[0])), texto)


def numero(n):
    return f"{n:,}".replace(",", _idiomas[_actual].get("_miles", ","))
