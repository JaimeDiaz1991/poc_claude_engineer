"""ARQ-164: runtime aislado del despachador (logs, actualizador por tag y plantilla del plist)."""
import importlib.util
import os
import plistlib
import shutil
import site
import subprocess
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from tempfile import TemporaryDirectory

RAIZ = Path(__file__).resolve().parent.parent
SCRIPTS = RAIZ / "scripts"

HAY_BASH_GIT = bool(shutil.which("bash") and shutil.which("git"))
HAY_PYTEST = importlib.util.find_spec("pytest") is not None


def correr(cmd, cwd=None, env=None, **kw):
    return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, **kw)


class TestLogsFueraDelRepo(unittest.TestCase):
    def test_rutas_cuelgan_de_despachador_logs(self):
        env = dict(os.environ, DESPACHADOR_LOGS="/x")
        codigo = ("import sys; sys.path.insert(0, %r); import despachador as d; "
                  "print(*[str(p) for p in (d.CUOTA_REAL, d.HOY_DESDE, d.SIN_TOPE_DIA, d.LIMITE_USO)], sep='\\n')"
                  % str(SCRIPTS))
        r = correr([sys.executable, "-c", codigo], env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        for linea in r.stdout.split():
            self.assertTrue(linea.startswith("/x/"), linea)

    def test_la_suite_no_usa_logs_del_repo(self):
        import despachador
        self.assertNotEqual(Path(despachador.LOGS).resolve(), (RAIZ / "logs").resolve())
        self.assertNotIn(str((RAIZ / "logs").resolve()), str(despachador.CUOTA_REAL))


class TestPlantillaPlist(unittest.TestCase):
    def setUp(self):
        self.texto = (SCRIPTS / "despachador.plist").read_text()

    def test_sin_rutas_personales(self):
        self.assertIn("__HOME__", self.texto)
        self.assertIn("__PYTHON__", self.texto)
        self.assertNotIn("/Users/", self.texto)
        self.assertNotIn("/usr/bin/python3", self.texto)

    def test_sustituida_es_xml_valido(self):
        sustituido = (self.texto.replace("__HOME__", "/h").replace("__PYTHON__", "/p/python3.12")
                      .replace("__INTERVALO__", "600"))
        ET.fromstring(sustituido.split("?>", 1)[1].replace(
            '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">', ""))
        self.assertIn("agentes-lab-runtime/scripts/despachador.py", sustituido)


class TestControl(unittest.TestCase):
    def setUp(self):
        self.texto = (SCRIPTS / "despachador-control.sh").read_text()

    def test_genera_plist_y_exige_python_311(self):
        self.assertIn("scripts/despachador.plist", self.texto)
        self.assertIn("__PYTHON__", self.texto)
        self.assertIn("(3, 11)", self.texto)
        self.assertIn("actualizar-runtime.sh", self.texto)

    def test_estado_muestra_version_del_runtime(self):
        self.assertIn("describe --tags", self.texto)
        self.assertIn("sin runtime", self.texto)


@unittest.skipUnless(HAY_BASH_GIT and HAY_PYTEST, "hacen falta bash, git y pytest")
class TestActualizarRuntime(unittest.TestCase):
    def git(self, cwd, *args):
        r = correr(["git", "-c", "user.name=t", "-c", "user.email=t@example.com",
                    "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false", *args], cwd=cwd)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def publicar(self, tag, ok=True):
        """Commit en el repo origen con tests verdes o rotos, y tag empujado al remoto."""
        (self.src / "tests").mkdir(exist_ok=True)
        (self.src / "tests" / "test_x.py").write_text("def test_x():\n    assert %s\n" % ok)
        (self.src / "VERSION").write_text(tag + "\n")
        self.git(self.src, "add", "-A")
        self.git(self.src, "commit", "-m", tag)
        self.git(self.src, "tag", tag)
        self.git(self.src, "push", "origin", "HEAD", "--tags")

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name).resolve()
        self.origen = base / "origen.git"
        self.src = base / "src"
        self.repo = base / "agentes-lab"
        self.runtime = base / "runtime"
        self.logs = base / "logs"
        self.git(base, "init", "--bare", "-q", str(self.origen))
        self.git(base, "init", "-q", str(self.src))
        self.git(self.src, "remote", "add", "origin", str(self.origen))
        (self.src / "scripts").mkdir()
        shutil.copy(SCRIPTS / "actualizar-runtime.sh", self.src / "scripts")
        # despachador de mentira: --simular termina bien
        (self.src / "scripts" / "despachador.py").write_text("import sys\nsys.exit(0)\n")
        for carpeta in ("config", "oficina"):
            (self.src / carpeta).mkdir()
        (self.src / "config" / "c.json").write_text("{}\n")
        (self.src / "oficina" / "index.html").write_text("v1\n")
        self.publicar("v1.0.0")
        self.git(base, "clone", "-q", str(self.origen), str(self.repo))
        self.env = dict(os.environ, DESPACHADOR_RUNTIME=str(self.runtime),
                        DESPACHADOR_LOGS=str(self.logs), DESPACHADOR_PYTHON=sys.executable,
                        # nunca la Oficina real ni el launchctl real
                        OFICINA_DESTINO=str(base / "Oficina de agentes"))
        self.oficina = base / "Oficina de agentes"
        self.llamadas = base / "launchctl.txt"
        falso = base / "bin" / "launchctl"
        falso.parent.mkdir()
        falso.write_text('#!/bin/sh\necho "$*" >> "%s"\nexit "${LAUNCHCTL_SALIDA:-0}"\n' % self.llamadas)
        falso.chmod(0o755)
        self.env["PATH"] = str(falso.parent) + os.pathsep + self.env["PATH"]

    def actualizar(self):
        r = correr(["bash", str(self.repo / "scripts" / "actualizar-runtime.sh")], cwd="/", env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)

    def version_runtime(self):
        return self.git(self.runtime, "describe", "--tags", "--exact-match").strip()

    def log(self):
        p = self.logs / "despachador.log"
        return p.read_text() if p.exists() else ""

    def test_tag_nuevo_ok_mueve_el_runtime(self):
        self.actualizar()
        self.assertEqual(self.version_runtime(), "v1.0.0")
        self.publicar("v1.0.1")
        self.actualizar()
        self.assertEqual(self.version_runtime(), "v1.0.1")
        self.assertIn("v1.0.1", self.log())

    def test_mismo_tag_no_hace_nada(self):
        self.actualizar()
        antes = self.log()
        self.actualizar()
        self.assertEqual(self.log(), antes)
        self.assertEqual(self.version_runtime(), "v1.0.0")

    def test_comparacion_numerica_de_versiones(self):
        self.publicar("v1.9.0")
        self.publicar("v1.10.0")
        self.actualizar()
        self.assertEqual(self.version_runtime(), "v1.10.0")

    def test_tag_con_tests_rotos_no_cambia_el_runtime_y_no_se_reintenta(self):
        self.actualizar()
        self.publicar("v1.0.1", ok=False)
        self.actualizar()
        self.assertEqual(self.version_runtime(), "v1.0.0")
        self.assertEqual((self.logs / "runtime-fallido").read_text().split(), ["v1.0.1"])
        log = self.log()
        self.assertIn("v1.0.1", log)
        self.assertIn(str(self.logs), str(self.logs.resolve()))
        self.actualizar()  # segunda vez: no reintenta
        self.assertEqual(self.log(), log)
        self.assertEqual((self.logs / "runtime-fallido").read_text().split(), ["v1.0.1"])
        self.publicar("v1.0.2")  # un tag posterior sí se prueba
        self.actualizar()
        self.assertEqual(self.version_runtime(), "v1.0.2")

    def instalar_oficina_antigua(self):
        (self.oficina / "oficina").mkdir(parents=True)
        (self.oficina / "oficina" / "index.html").write_text("vieja\n")
        (self.oficina / "propio.txt").write_text("mio\n")
        self.logs.mkdir(exist_ok=True)
        (self.oficina / "logs").symlink_to(self.logs)
        (self.oficina / "VERSION").write_text("v0.9.0\n")

    def reinicios(self):
        return self.llamadas.read_text().splitlines() if self.llamadas.exists() else []

    def assert_oficina_en(self, tag):
        self.assertEqual((self.oficina / "VERSION").read_text().strip(), tag)

    def test_tag_nuevo_actualiza_la_oficina_sin_borrar(self):
        self.instalar_oficina_antigua()
        self.actualizar()
        self.assert_oficina_en("v1.0.0")
        self.assertEqual((self.oficina / "oficina" / "index.html").read_text(), "v1\n")
        for f in ("scripts/despachador.py", "config/c.json", "propio.txt"):
            self.assertTrue((self.oficina / f).is_file(), f)
        self.assertTrue((self.oficina / "logs").is_symlink())
        self.assertEqual(self.reinicios(), ["kickstart -k gui/%d/dev.agentes-lab.oficina" % os.getuid()])
        self.assertIn("[runtime] oficina actualizada a v1.0.0", self.log())

    def test_anota_revisado_y_respeta_la_copia_fijada(self):
        import json
        self.instalar_oficina_antigua()
        self.actualizar()
        manifiesto = json.loads((self.oficina / "instalada.json").read_text())
        self.assertEqual(manifiesto["version"], "1.0.0")
        (self.oficina / "FIJADA").touch()
        self.publicar("v1.0.1")
        self.actualizar()
        self.assert_oficina_en("v1.0.0")
        revisado = json.loads((self.logs / "oficina-revisado.json").read_text())
        self.assertEqual(revisado["version"], "1.0.1")
        anotado = '{"commit": "abc", "version": "1.2.0"}'  # «revisar» de algo más nuevo
        (self.logs / "oficina-revisado.json").write_text(anotado)
        self.actualizar()
        self.assertEqual((self.logs / "oficina-revisado.json").read_text(), anotado)

    def test_runtime_al_dia_y_oficina_atrasada(self):
        self.actualizar()
        self.instalar_oficina_antigua()
        self.actualizar()
        self.assert_oficina_en("v1.0.0")
        self.actualizar()  # ya al día: ni copia ni reinicia
        self.assertEqual(len(self.reinicios()), 1)

    def test_sin_destino_no_instala_nada(self):
        self.actualizar()
        self.assertEqual(self.version_runtime(), "v1.0.0")
        self.assertFalse(self.oficina.exists())
        self.assertEqual(self.reinicios(), [])

    def test_tag_sin_verificar_no_toca_la_oficina(self):
        self.actualizar()
        self.instalar_oficina_antigua()
        self.publicar("v1.0.1", ok=False)
        for _ in range(2):  # el fallo y la pasada que ya no lo reintenta
            self.actualizar()
            self.assert_oficina_en("v0.9.0")
            self.assertEqual((self.oficina / "oficina" / "index.html").read_text(), "vieja\n")
        self.assertEqual(self.reinicios(), [])

    def test_fallo_al_reiniciar_se_anota_y_se_reintenta(self):
        self.instalar_oficina_antigua()
        self.env["LAUNCHCTL_SALIDA"] = "1"
        self.actualizar()  # comprueba que sale con 0
        self.assertEqual(self.version_runtime(), "v1.0.0")
        self.assert_oficina_en("v0.9.0")
        self.assertIn("falla el reinicio", self.log())
        del self.env["LAUNCHCTL_SALIDA"]
        self.actualizar()
        self.assert_oficina_en("v1.0.0")

    def test_fallo_al_copiar_se_anota_y_no_rompe_el_runtime(self):
        self.instalar_oficina_antigua()
        (self.oficina / "config").write_text("un fichero donde va una carpeta\n")
        self.actualizar()
        self.assertEqual(self.version_runtime(), "v1.0.0")
        self.assert_oficina_en("v0.9.0")
        self.assertIn("falla la copia", self.log())
        self.assertEqual(self.reinicios(), [])

    @unittest.skipUnless(shutil.which("zsh"), "hace falta zsh")
    def test_comando_del_plist_ejecuta_el_script_del_runtime_y_no_el_del_clon(self):
        """ARQ-286: clon en otra rama y script que se sustituye a sí mismo al mover el runtime."""
        base = Path(self.tmp.name).resolve()
        runtime = self.runtime = base / "agentes-lab-runtime"
        # PYTHONUSERBASE: al cambiar HOME no se pierde un pytest instalado con --user
        self.env.update(HOME=str(base), DESPACHADOR_RUNTIME=str(runtime), PYTHONUSERBASE=site.getuserbase())
        self.actualizar()
        # Python >= 3.11 de mentira para resolver_python, sea cual sea el que corre los tests
        python = base / "bin" / "python311"
        python.write_text('#!/bin/sh\n[ "$1" = -c ] && exit 0\nexec "%s" "$@"\n' % sys.executable)
        python.chmod(0o755)
        # plist tal como lo genera despachador-control.sh (el launchctl es el falso)
        r = correr(["zsh", str(SCRIPTS / "despachador-control.sh"), "intervalo", "5"],
                   env=dict(self.env, DESPACHADOR_PYTHON=str(python)))
        self.assertEqual(r.returncode, 0, r.stderr)
        plist = base / "Library" / "LaunchAgents" / "dev.agentes-lab.despachador.plist"
        comando = plistlib.loads(plist.read_bytes())["ProgramArguments"]

        self.git(self.repo, "switch", "-q", "-c", "otra-rama")
        (self.repo / "scripts" / "actualizar-runtime.sh").write_text('echo clon >> "$HOME/marca"\n')
        (self.src / "scripts" / "actualizar-runtime.sh").write_text('echo nuevo >> "$HOME/marca"\n')
        (self.src / "scripts" / "despachador.py").write_text(
            "import os, sys\nif not sys.argv[1:]:  # --simular no cuenta\n"
            "    open(os.environ['HOME'] + '/marca', 'a').write('despachador\\n')\n")
        self.publicar("v1.0.1")
        self.instalar_oficina_antigua()  # se actualiza después del checkout: el script llega al final

        def pasada():
            r = correr(comando, cwd=str(runtime), env=self.env)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stderr, "")
            return (base / "marca").read_text().split()

        self.assertEqual(pasada(), ["despachador"])
        self.assertEqual(self.version_runtime(), "v1.0.1")
        self.assert_oficina_en("v1.0.1")
        # la siguiente pasada usa ya el script del tag nuevo
        self.assertEqual(pasada(), ["despachador", "nuevo", "despachador"])

    def test_log_con_ruta_absoluta_aunque_logs_sea_relativo(self):
        base = Path(self.tmp.name).resolve()
        self.env["DESPACHADOR_LOGS"] = "rel-logs"
        r = correr(["bash", str(self.repo / "scripts" / "actualizar-runtime.sh")], cwd=str(base), env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((base / "rel-logs" / "despachador.log").exists())


if __name__ == "__main__":
    unittest.main()
