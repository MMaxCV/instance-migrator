"""Pruebas sin conexión: python -m unittest pruebas"""
import ast
import hashlib
import io
import json
import re
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import nucleo as n
import textos


def version(proyecto, nombre, datos=b"nuevo", deps=()):
    return {"project_id": proyecto, "name": nombre, "version_number": "2", "version_type": "release",
            "date_published": "2026", "dependencies": list(deps),
            "files": [{"filename": nombre, "url": "https://x/" + nombre, "size": len(datos),
                       "primary": True, "hashes": {"sha512": hashlib.sha512(datos).hexdigest()}}]}


class Pruebas(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.raiz = Path(t.name)
        (self.raiz / "multimc.cfg").write_text("InstanceDir=instances\n")
        self.i = self.raiz / "instances" / "vieja"
        for r, c in {"instance.cfg": "InstanceType=OneSix\nname=Vieja ñ\nJavaPath=j8\nOverrideMemory=true\ntotalTimePlayed=9\n",
                     "mmc-pack.json": json.dumps({"formatVersion": 1, "components": [
                         {"uid": "net.minecraft", "version": "1.21.10"},
                         {"uid": "net.fabricmc.fabric-loader", "version": "0.18.3"}]}),
                     ".minecraft/mods/a.jar": "a", ".minecraft/mods/b.jar.disabled": "b",
                     ".minecraft/mods/m.rar": "r", ".minecraft/config/a.json": "{}",
                     ".minecraft/config/dir/x": "1", ".minecraft/saves/M/level.dat": "l",
                     ".minecraft/saves/M/session.lock": "s", ".minecraft/saves/M/region/r": "rr",
                     ".minecraft/options.txt": "o", ".minecraft/raro.txt": "z",
                     ".minecraft/logs/l": "x"}.items():
            p = self.i / r
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(c, "utf-8")
        self.inst = n.listar_instancias(self.raiz)[0]

    def foto(self):
        return {p.relative_to(self.i): p.read_bytes() for p in self.i.rglob("*") if p.is_file()}

    def plan(self, **k):
        base = dict(raiz=self.raiz, origen=self.inst, nombre="nueva", minecraft="1.21.10", cargador="Fabric")
        return n.Plan(**base | k)

    def sin_restos(self):
        self.assertEqual(list(self.raiz.glob(".migrador-*")), [])

    def test_listados(self):
        self.assertEqual((self.inst.nombre, self.inst.cargador), ("Vieja ñ", "Fabric"))
        self.assertEqual([(m.ruta.name, m.marcado) for m in n.listar_mods(self.inst)],
                         [("a.jar", True), ("b.jar.disabled", False), ("m.rar", False)])
        self.assertEqual([(e.ruta.name, e.marcado) for e in n.listar_otros(self.inst)],
                         [("options.txt", True), ("raro.txt", False)])

    def test_copia_misma_version(self):
        antes = self.foto()
        d = n.migrar(self.plan(mods=n.listar_mods(self.inst)[:2], mundos=n.listar_mundos(self.inst),
                               configs=n.listar_configs(self.inst), otros=n.listar_otros(self.inst)[:1]))
        self.assertEqual(sorted(p.relative_to(d).as_posix() for p in d.rglob("*") if p.is_file()), sorted([
            "instance.cfg", "mmc-pack.json", ".minecraft/mods/a.jar", ".minecraft/mods/b.jar.disabled",
            ".minecraft/config/a.json", ".minecraft/config/dir/x", ".minecraft/saves/M/level.dat",
            ".minecraft/saves/M/region/r", ".minecraft/options.txt"]))
        cfg = n.leer_cfg(d / "instance.cfg")
        self.assertEqual(cfg["name"], "nueva")
        self.assertNotIn("JavaPath", cfg)
        self.assertNotIn("totalTimePlayed", cfg)
        self.assertEqual(self.foto(), antes)
        self.sin_restos()

    def test_ajustes_java(self):
        cfg = n.leer_cfg(n.migrar(self.plan(ajustes_java=True)) / "instance.cfg")
        self.assertEqual((cfg["JavaPath"], cfg["OverrideMemory"]), ("j8", "true"))

    def test_cancelar_y_nombre_ocupado(self):
        llamadas = iter([False, False])
        with self.assertRaises(n.Cancelado):
            n.migrar(self.plan(mundos=n.listar_mundos(self.inst)), cancelado=lambda: next(llamadas, True))
        self.assertFalse((self.raiz / "instances" / "nueva").exists())
        self.sin_restos()
        for malo in ("vieja", "", "a/b", "..", "con", "fin.", "_x"):
            with self.assertRaises(n.ErrorMigracion, msg=malo):
                n.migrar(self.plan(nombre=malo))

    def test_descarga_y_sha(self):
        m = n.listar_mods(self.inst)[1]  # desactivado
        for datos, bien in ((b"nuevo", True), (b"roto!", False)):
            m.nueva = version("P", "b2.jar")
            with mock.patch.object(n.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(datos)):
                if bien:
                    d = n.migrar(self.plan(mods=[m]))
                    self.assertEqual((d / ".minecraft/mods/b2.jar.disabled").read_bytes(), datos)
                else:
                    with self.assertRaises(n.ErrorMigracion):
                        n.migrar(self.plan(nombre="otra", mods=[m]))
                    self.assertFalse((self.raiz / "instances" / "otra").exists())
        m.nueva = version("P", "../malo.jar")
        with self.assertRaises(n.ErrorMigracion):
            n.migrar(self.plan(nombre="otra", mods=[m]))
        self.sin_restos()

    def test_instalar_en_existente(self):
        antes = self.foto()
        vs = [version("P", "p.jar"), version("Q", "a.jar")]  # a.jar ya existe: no se pisa
        with mock.patch.object(n.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(b"nuevo")):
            self.assertEqual(n.instalar(vs, self.inst), ["p.jar"])
        despues = self.foto()
        self.assertEqual(despues.pop(Path(".minecraft/mods/p.jar")), b"nuevo")
        self.assertEqual(despues, antes)
        antes = self.foto()
        respuestas = iter([b"nuevo", b"roto!"])  # falla el segundo: no queda ni el primero
        with mock.patch.object(n.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(next(respuestas))):
            with self.assertRaises(n.ErrorMigracion):
                n.instalar([version("R", "r.jar"), version("S", "s.jar")], self.inst)
        self.assertEqual(self.foto(), antes)
        self.sin_restos()

    def jar(self, nombre, ficha=None, texto="{}"):
        ruta = self.raiz / nombre
        with zipfile.ZipFile(ruta, "w") as z:
            z.writestr(ficha or "x.class", texto)
        return ruta

    def test_archivos_locales(self):
        antes = self.foto()
        bueno = self.jar("bueno.jar", "fabric.mod.json", '{"name": "Bueno"}')
        repetido = self.jar("bueno2.jar", "fabric.mod.json", '{"name": "Bueno"}')
        forge = self.jar("forge.jar", "META-INF/mods.toml", "")
        raro = self.jar("raro.jar")
        roto = self.raiz / "roto.jar"
        roto.write_text("no es un zip")
        ocupados = [self.jar("A.jar"), self.jar("b.jar")]  # b.jar está desactivado en la instancia
        self.assertEqual(n.revisar_archivos([bueno], self.inst), ([bueno], []))
        rutas, avisos = n.revisar_archivos([bueno, repetido, forge, raro, roto, *ocupados], self.inst)
        self.assertEqual(rutas, [bueno, repetido, forge, raro])
        self.assertEqual(len(avisos), 6)

        with self.assertRaises(n.Cancelado):
            n.instalar_archivos([bueno], self.inst, cancelado=lambda: True)
        self.assertEqual(self.foto(), antes)
        self.assertEqual(n.instalar_archivos([bueno, ocupados[0]], self.inst), ["bueno.jar"])
        despues = self.foto()
        self.assertEqual(despues.pop(Path(".minecraft/mods/bueno.jar")), bueno.read_bytes())
        self.assertEqual(despues, antes)
        self.assertTrue(bueno.exists())
        self.sin_restos()

    def test_preparar_avisa(self):
        a = n.listar_mods(self.inst)[0]
        a.proyecto = "A"
        v = version("B", "b.jar", deps=[{"project_id": "A", "dependency_type": "incompatible"}])
        elegidos = [n.Resultado(p, p, p, "", 1) for p in ("B", "SinVersion")]
        with mock.patch.object(n, "mods_instalados", lambda i: [a]), \
                mock.patch.object(n, "version_para", lambda p, *r: v if p == "B" else None):
            vs, extra, avisos = n.preparar_instalacion(elegidos, self.inst)
        self.assertEqual((vs, extra, len(avisos)), ([v], [], 2))

    def test_dependencias(self):
        m = n.listar_mods(self.inst)[0]
        req = lambda p: {"project_id": p, "dependency_type": "required"}
        m.proyecto, m.nueva = "A", version("A", "a.jar", deps=[req("B"), req("Z")])

        def falso(url, cuerpo=None):
            if "/project/B/version" in url:
                return [version("B", "b.jar", deps=[req("A"), req("C")])]
            if "/project/C/version" in url:
                return [version("C", "viejo.jar") | {"date_published": "2025"}, version("C", "c.jar")]
            return {"title": "Zeta"} if url.endswith("/project/Z") else []
        with mock.patch.object(n, "pedir_json", falso):
            extra, avisos = n.buscar_dependencias([m], "26.2", "Fabric")
        self.assertEqual([v["project_id"] for v in extra], ["B", "C"])
        self.assertEqual(n.archivo_principal(extra[1])["filename"], "c.jar")
        self.assertIn("Zeta", avisos[0])


class PruebasIdiomas(unittest.TestCase):
    def test_archivos_de_idioma(self):
        """Inglés completo; en todos, claves que existen y los mismos {datos} que el original."""
        aqui = Path(__file__).parent
        claves = {n.SIN_CARGADOR, "Migrador de instancias para MultiMC"}  # se traducen desde una constante
        for archivo in ("nucleo.py", "migrador.pyw"):
            for x in ast.walk(ast.parse((aqui / archivo).read_text("utf-8"))):
                if isinstance(x, ast.Call) and getattr(x.func, "id", "") == "tr" and isinstance(x.args[0], ast.Constant):
                    claves.add(x.args[0].value)
                    datos = set(re.findall(r"\{(\w+)\}", x.args[0].value))
                    self.assertEqual({k.arg for k in x.keywords}, datos, x.args[0].value)
        for ruta in (aqui / "idiomas").glob("*.json"):
            textos_ = json.loads(ruta.read_text("utf-8-sig"))
            propios = {k for k in textos_ if not k.startswith("_")}
            with self.subTest(ruta.name):
                self.assertIn("_idioma", textos_)
                self.assertEqual(propios - claves, set(), "sobran o están mal copiados")
                if ruta.stem == "en":
                    self.assertEqual(claves - propios, set(), "faltan")
                for k in propios:
                    self.assertEqual(set(re.findall(r"\{\w+\}", k)), set(re.findall(r"\{\w+\}", textos_[k])), k)

    def test_idioma_del_usuario(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.dict(textos._idiomas):
            self.addCleanup(textos.usar, textos.BASE)
            (Path(t) / "fr.json").write_text('{"_idioma": "Français", "Buscar": "Chercher"}', "utf-8-sig")
            (Path(t) / "roto.json").write_text("{", "utf-8")
            with mock.patch.object(textos, "CARPETAS", [textos.CARPETAS[0], Path(t)]):
                textos.cargar()
            self.assertEqual(textos.disponibles()["fr"], "Français")
            self.assertNotIn("roto", textos.disponibles())
            textos.usar("fr")
            self.assertEqual(textos.tr("Buscar"), "Chercher")
            self.assertEqual(textos.tr("Descarga {version}", version="{x}"), "Download {x}")  # cae al inglés
            self.assertEqual(textos.tr("No existe"), "No existe")
            textos.usar("inventado")
            self.assertEqual(textos.actual(), "es")


if __name__ == "__main__":
    unittest.main()
