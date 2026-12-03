"""Tests de .github/workflows/despachador.yml (CONV-8): validación textual, sin PyYAML."""

import re
import unittest
from pathlib import Path

from tests.test_workflow_publicar import _sin_comentarios, bloques_jobs, bloques_run

RAIZ = Path(__file__).resolve().parent.parent
WORKFLOWS = RAIZ / ".github" / "workflows"
TEXTO = (WORKFLOWS / "despachador.yml").read_text()
SIN_COM = _sin_comentarios(TEXTO)
JOBS = bloques_jobs(TEXTO)


class TestDespachadorYml(unittest.TestCase):
    def test_eventos(self):
        self.assertRegex(SIN_COM, r"(?m)^on:")
        self.assertRegex(SIN_COM, r"(?m)^  schedule:\n    - cron: \"\*/10 \* \* \* \*\"")
        self.assertRegex(SIN_COM, r"(?m)^  workflow_dispatch:")
        self.assertNotIn("pull_request", SIN_COM)

    def test_concurrencia(self):
        m = re.search(r"(?m)^concurrency:\n((?:  .*\n)+)", SIN_COM)
        self.assertIsNotNone(m)
        self.assertIn("group: despachador", m.group(1))
        self.assertIn("cancel-in-progress: false", m.group(1))

    def test_permisos_de_primer_nivel_restringidos(self):
        self.assertRegex(SIN_COM, r"(?m)^permissions: \{\}")
        self.assertNotIn("contents: write", SIN_COM)

    def test_dos_jobs_con_timeout(self):
        self.assertEqual(set(JOBS), {"buscar", "despachar"})
        for nombre, texto in JOBS.items():
            self.assertIn("timeout-minutes:", texto, nombre)
            self.assertIn("environment: despachador", texto, nombre)

    def test_guardas(self):
        self.assertIn("refs/heads/main", JOBS["buscar"])
        self.assertIn("vars.DESPACHADOR_NUBE == 'true'", JOBS["buscar"])
        self.assertIn("workflow_dispatch", JOBS["buscar"])
        self.assertIn("needs: buscar", JOBS["despachar"])
        self.assertIn("needs.buscar.outputs.hay_ticket == 'true'", JOBS["despachar"])
        self.assertIn("refs/heads/main", JOBS["despachar"])

    def test_uses_fijados_por_sha(self):
        usos = re.findall(r"(?m)^\s*(?:- )?uses:\s*(\S+)(.*)$", SIN_COM)
        self.assertTrue(usos)
        conocidos = {}
        for f in WORKFLOWS.glob("*.yml"):
            if f.name != "despachador.yml":
                for accion, sha in re.findall(r"uses:\s*([\w./-]+)@([0-9a-f]{40})", f.read_text()):
                    conocidos.setdefault(accion, set()).add(sha)
        for ref, _ in usos:
            m = re.fullmatch(r"([\w./-]+)@([0-9a-f]{40})", ref)
            self.assertIsNotNone(m, f"{ref} no está fijada por SHA")
        # el comentario de versión
        for linea in TEXTO.splitlines():
            if re.match(r"\s*(?:- )?uses:", linea):
                self.assertRegex(linea, r"# v\d")
        # las que ya existen en otros workflows usan el mismo SHA
        for ref, _ in usos:
            accion, sha = ref.split("@")
            if accion in conocidos:
                self.assertIn(sha, conocidos[accion], accion)

    def test_ningun_run_interpola(self):
        bloques = bloques_run(SIN_COM)
        self.assertTrue(bloques)
        for b in bloques:
            self.assertNotIn("${{", b)

    def test_secretos_solo_en_env(self):
        for linea in SIN_COM.splitlines():
            if "secrets." in linea:
                self.assertRegex(linea, r"^\s+[A-Z_]+: \$\{\{ secrets\.[A-Z_]+( != '')? \}\}", linea)
        for nombre in ("DESPACHADOR_GH_TOKEN", "JIRA_API_TOKEN", "JIRA_LOGIN", "CLAUDE_CODE_OAUTH_TOKEN"):
            self.assertIn(f"secrets.{nombre}", SIN_COM)

    def test_solo_conv(self):
        self.assertIn("DESPACHADOR_PROYECTOS: CONV", JOBS["buscar"])
        self.assertIn("DESPACHADOR_PROYECTOS: CONV", JOBS["despachar"])

    def test_artefacto_de_logs(self):
        m = re.search(r"upload-artifact@.*?(?=\n      - |\Z)", JOBS["despachar"], re.S)
        self.assertIsNotNone(m)
        self.assertIn("if: always()", JOBS["despachar"][m.start() - 200:m.end()])
        self.assertIn("retention-days:", m.group(0))

    def test_checkout_sin_credenciales(self):
        for job in JOBS.values():
            for bloque in re.findall(r"actions/checkout@.*?(?=\n      - |\Z)", job, re.S):
                self.assertIn("persist-credentials: false", bloque)

    def test_jira_cli_y_claude_fijados(self):
        self.assertRegex(SIN_COM, r"JIRA_CLI_SHA256: [0-9a-f]{64}")
        self.assertIn("sha256sum", SIN_COM)
        self.assertRegex(SIN_COM, r"CLAUDE_CODE_VERSION: \"\d+\.\d+\.\d+\"")

    def test_sin_correos(self):
        texto = SIN_COM.replace("users.noreply.github.com", "")
        self.assertIsNone(re.search(r"[\w.+-]+@[\w-]+\.[\w.-]+", texto))


if __name__ == "__main__":
    unittest.main()
