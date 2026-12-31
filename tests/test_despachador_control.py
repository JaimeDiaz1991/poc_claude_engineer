import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


RAIZ = Path(__file__).resolve().parent.parent
CONTROL = RAIZ / "scripts" / "despachador-control.sh"


@unittest.skipUnless(shutil.which("zsh"), "hace falta zsh")
class TestIntervaloControl(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="control__")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.home = self.base / "home"
        self.logs = self.base / "logs"
        self.bin = self.base / "bin"
        self.bin.mkdir()
        self.home.mkdir()
        self.launchctl = self.bin / "launchctl"
        self.launchctl.write_text("#!/bin/sh\necho \"$*\" >> \"$LAUNCHCTL_LOG\"\nif [ \"$1\" = print ]; then [ \"$ACTIVE\" = 1 ]; else exit 0; fi\n")
        self.launchctl.chmod(0o755)
        fake_bash = self.bin / "bash"
        fake_bash.write_text("#!/bin/sh\nexit 0\n")
        fake_bash.chmod(0o755)
        fake_python = self.bin / "python311"
        fake_python.write_text("#!/bin/sh\nexit 0\n")
        fake_python.chmod(0o755)
        self.env = {**os.environ, "HOME": str(self.home), "DESPACHADOR_LOGS": str(self.logs),
                    "DESPACHADOR_PYTHON": str(fake_python), "PATH": f"{self.bin}:{os.environ['PATH']}",
                    "LAUNCHCTL_LOG": str(self.base / "launchctl.log"), "ACTIVE": "0"}

    def run_control(self, *args, active="0"):
        env = {**self.env, "ACTIVE": active}
        return subprocess.run(["zsh", str(CONTROL), *args], cwd=RAIZ, env=env, text=True,
                              capture_output=True, timeout=10)

    def test_intervalo_guarda_valor_y_rechaza_invalidos(self):
        r = self.run_control("intervalo", "15")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.logs / "intervalo").read_text().strip(), "15")
        self.assertIn("encender usará 15", r.stdout)
        for valor in ("0", "-3", "abc", "1.5", ""):
            with self.subTest(valor=valor):
                self.assertNotEqual(self.run_control("intervalo", valor).returncode, 0)

    def test_intervalo_en_marcha_genera_plist_y_recarga(self):
        r = self.run_control("intervalo", "5", active="1")
        self.assertEqual(r.returncode, 0, r.stderr)
        plist = self.home / "Library/LaunchAgents/dev.agentes-lab.despachador.plist"
        self.assertIn("<integer>300</integer>", plist.read_text())
        llamadas = (self.base / "launchctl.log").read_text()
        self.assertIn("bootout", llamadas)
        self.assertIn("bootstrap", llamadas)

    def test_encender_y_apagar_gestionan_el_guardian(self):
        plist = self.home / "Library/LaunchAgents/dev.agentes-lab.guardian.plist"
        r = self.run_control("encender")
        self.assertEqual(r.returncode, 0, r.stderr)
        contenido = plist.read_text()
        for marcador in ("__HOME__", "__PYTHON__"):
            self.assertNotIn(marcador, contenido)
        self.assertIn(f"bootstrap gui/{os.getuid()} {plist}", (self.base / "launchctl.log").read_text())
        r = self.run_control("apagar")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(plist.exists())
        llamadas = (self.base / "launchctl.log").read_text()
        for etiqueta in ("despachador", "guardian"):
            self.assertIn(f"bootout gui/{os.getuid()}/dev.agentes-lab.{etiqueta}", llamadas)

    def test_encender_respeta_intervalo_guardado(self):
        self.assertEqual(self.run_control("intervalo", "15").returncode, 0)
        r = self.run_control("encender")
        self.assertEqual(r.returncode, 0, r.stderr)
        plist = self.home / "Library/LaunchAgents/dev.agentes-lab.despachador.plist"
        self.assertIn("<integer>900</integer>", plist.read_text())
        self.assertIn("cada 15 minutos", r.stdout)


    def test_motor_auto_persistente_y_validado(self):
        r = self.run_control("motor", "auto")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.logs / "motor").read_text(), "auto\n")
        self.assertIn("siguiente pasada", r.stdout)
        self.assertNotEqual(self.run_control("motor", "inventado").returncode, 0)
        self.assertEqual((self.logs / "motor").read_text(), "auto\n")
        self.assertEqual(self.run_control("motor", "codex").returncode, 0)
        self.assertEqual((self.logs / "motor").read_text(), "codex\n")
        self.assertEqual(self.run_control("motor", "claude").returncode, 0)
        self.assertFalse((self.logs / "motor").exists())
        self.assertFalse((self.base / "launchctl.log").exists())  # no interrumpe una ejecución


@unittest.skipUnless(shutil.which("bash"), "hace falta bash")
class TestCanarioLaunchd(unittest.TestCase):
    def test_sin_directorio_de_logs_arranca_el_runtime_habitual(self):
        with tempfile.TemporaryDirectory(prefix="canario__") as tmp:
            runtime = Path(tmp) / "runtime"
            scripts = runtime / "scripts"
            scripts.mkdir(parents=True)
            (scripts / "actualizar-runtime.sh").write_text("printf 'runtime actualizado\\n'\n")
            normal = scripts / "despachador.py"
            normal.write_text("printf 'despachador habitual\\n'\n")
            canario = RAIZ / "scripts" / "innovacion-launchd.sh"
            entorno = dict(os.environ)
            entorno.pop("DESPACHADOR_LOGS", None)
            for valor in (None, ""):
                with self.subTest(despachador_logs=valor):
                    if valor is not None:
                        entorno["DESPACHADOR_LOGS"] = valor
                    resultado = subprocess.run(
                        ["bash", str(canario), str(runtime), str(RAIZ), "/bin/bash", "no-usado"],
                        env=entorno, text=True, capture_output=True, timeout=10,
                    )
                    self.assertEqual(resultado.returncode, 0, resultado.stderr)
                    self.assertEqual(resultado.stdout.splitlines(), [
                        "runtime actualizado", "despachador habitual",
                    ])
