"""Tests de scripts/montar-dist.sh (CONV-6): monta en una carpeta la web + src/temperatura.py.

Siempre con un directorio temporal como destino: nunca se toca dist/ del repo. Los destinos
peligrosos (/, la raíz, web/, src/...) se prueban sobre una COPIA desechable del repo, para
que un fallo del script nunca pueda borrar nada del repo de verdad.
"""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
SCRIPT = RAIZ / "scripts" / "montar-dist.sh"


def montar(*args, script=SCRIPT):
    return subprocess.run(["bash", str(script), *args], capture_output=True, text=True, timeout=60)


def huella(carpeta: Path) -> dict:
    """{ruta relativa: contenido} de todos los archivos (para ver que nada cambió)."""
    return {p.relative_to(carpeta): p.read_bytes() for p in sorted(carpeta.rglob("*")) if p.is_file()}


@unittest.skipUnless(shutil.which("bash"), "requiere bash")
class TestMontarDist(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.destino = Path(self.tmp.name) / "dist"

    def tearDown(self):
        self.tmp.cleanup()

    def test_copia_web_y_modulo_python_byte_a_byte(self):
        r = montar(str(self.destino))
        self.assertEqual(r.returncode, 0, r.stderr)
        for nombre in ("index.html", "sw.js", "temperatura.py"):
            self.assertTrue((self.destino / nombre).is_file(), nombre)
        for origen in (RAIZ / "web").rglob("*"):
            if origen.is_file():
                copia = self.destino / origen.relative_to(RAIZ / "web")
                with self.subTest(archivo=str(copia)):
                    self.assertEqual(copia.read_bytes(), origen.read_bytes())
        self.assertEqual((self.destino / "temperatura.py").read_bytes(),
                         (RAIZ / "src" / "temperatura.py").read_bytes())

    def test_segundo_montaje_borra_lo_sobrante(self):
        self.assertEqual(montar(str(self.destino)).returncode, 0)
        sobrante = self.destino / "sobrante.txt"
        sobrante.write_text("no debería publicarse")
        self.assertEqual(montar(str(self.destino)).returncode, 0)
        self.assertFalse(sobrante.exists())
        self.assertTrue((self.destino / "index.html").is_file())

    def test_es_ejecutable(self):
        self.assertTrue(os.access(SCRIPT, os.X_OK))
        modo = subprocess.run(["git", "ls-files", "-s", "scripts/montar-dist.sh"], cwd=RAIZ,
                              capture_output=True, text=True).stdout
        if modo:  # si ya está en el índice, con el bit +x registrado
            self.assertTrue(modo.startswith("100755"), modo)


@unittest.skipUnless(shutil.which("bash"), "requiere bash")
class TestDestinosPeligrosos(unittest.TestCase):
    """Sobre una copia del repo en un tmpdir: scripts/montar-dist.sh, web/ y src/."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.falso = Path(self.tmp.name).resolve() / "repo"
        (self.falso / "scripts").mkdir(parents=True)
        shutil.copy2(SCRIPT, self.falso / "scripts" / "montar-dist.sh")
        shutil.copytree(RAIZ / "web", self.falso / "web")
        (self.falso / "src").mkdir()
        shutil.copy2(RAIZ / "src" / "temperatura.py", self.falso / "src" / "temperatura.py")
        self.script = self.falso / "scripts" / "montar-dist.sh"
        self.antes = huella(self.falso)

    def tearDown(self):
        self.tmp.cleanup()

    def comprobar_rechazo(self, destinos):
        for destino in destinos:
            with self.subTest(destino=destino):
                r = montar(destino, script=self.script)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("montar-dist", r.stderr)
                self.assertEqual(huella(self.falso), self.antes, "el script borró o cambió algo")

    def test_copia_funciona(self):
        # Control: la copia del repo es válida y el destino por defecto (dist) funciona
        r = montar(script=self.script)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((self.falso / "dist" / "index.html").is_file())

    def test_vacio_raiz_y_padres(self):
        self.comprobar_rechazo(["", "/", str(self.falso), ".", "..", str(self.falso.parent)])

    def test_no_monta_sobre_web_ni_src(self):
        self.comprobar_rechazo(["web", "src", "./web", "web/", "web/dist", "src/dist", "web/iconos",
                                str(self.falso / "web"), str(self.falso / "src" / "dist")])
        self.assertFalse((self.falso / "web" / "dist").exists())
        self.assertFalse((self.falso / "src" / "dist").exists())


if __name__ == "__main__":
    unittest.main()
