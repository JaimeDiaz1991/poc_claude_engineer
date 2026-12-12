"""Tests de .github/workflows/publicar.yml (ARQ-6): validación textual, sin PyYAML.

Un parser mínimo por indentación separa los jobs y los bloques `run:` para poder afirmar cosas
como «dentro del job publicar» o «ningún run interpola ${{ }}».
"""

import re
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
PUBLICAR = RAIZ / ".github" / "workflows" / "publicar.yml"
CI = RAIZ / ".github" / "workflows" / "ci.yml"


def _sangria(linea: str) -> int:
    return len(linea) - len(linea.lstrip(" "))


def _sin_comentarios(texto: str) -> str:
    """Quita las líneas que son solo comentario (los comentarios no cuentan como contenido)."""
    return "\n".join(l for l in texto.splitlines() if not l.lstrip().startswith("#"))


def bloques_jobs(texto: str) -> dict:
    """{nombre del job: texto del job} a partir de la sección `jobs:` de primer nivel."""
    lineas = texto.splitlines()
    inicio = lineas.index("jobs:")
    jobs, actual = {}, None
    for linea in lineas[inicio + 1:]:
        if linea.strip() and _sangria(linea) == 0:
            break  # otra clave de primer nivel
        m = re.match(r"^  ([A-Za-z0-9_-]+):\s*$", linea)
        if m:
            actual = m.group(1)
            jobs[actual] = []
        elif actual:
            jobs[actual].append(linea)
    return {k: "\n".join(v) for k, v in jobs.items()}


def bloques_run(texto: str) -> list:
    """Contenido de cada `run:` (en línea o bloque `|`/`>`)."""
    lineas = texto.splitlines()
    bloques = []
    for i, linea in enumerate(lineas):
        m = re.match(r"^(\s*)(?:- )?run:\s*(.*)$", linea)
        if not m:
            continue
        base = _sangria(linea)
        valor = m.group(2)
        cuerpo = [valor]
        if valor.startswith(("|", ">")):
            for siguiente in lineas[i + 1:]:
                if siguiente.strip() and _sangria(siguiente) <= base:
                    break
                cuerpo.append(siguiente)
        bloques.append("\n".join(cuerpo))
    return bloques


class TestWorkflowPublicar(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.texto = PUBLICAR.read_text()
        cls.util = _sin_comentarios(cls.texto)
        cls.jobs = bloques_jobs(cls.util)

    def test_existen_los_tres_jobs(self):
        for job in ("comprobar", "tests", "publicar"):
            self.assertIn(job, self.jobs)

    def test_eventos(self):
        self.assertNotIn("pull_request", self.util)  # incluye pull_request_target
        self.assertRegex(self.util, r"(?m)^on:")
        self.assertRegex(self.util, r"(?m)^  push:\s*\n    branches: \[main\]")
        self.assertRegex(self.util, r"(?m)^  workflow_dispatch:")
        self.assertRegex(self.util, r"forzar:\s*\n(\s+.*\n)*?\s+type: boolean")

    def test_permisos(self):
        self.assertRegex(self.util, r"(?m)^permissions:\s*\n  contents: read")
        self.assertEqual(self.util.count("contents: write"), 1)
        self.assertIn("contents: write", self.jobs["publicar"])
        for job in ("comprobar", "tests"):
            self.assertIn("contents: read", self.jobs[job])

    def test_concurrency_solo_en_el_job_publicar(self):
        # A nivel de workflow, un push sin release ocuparía el grupo y podría cancelar un run de
        # release pendiente; en el job, solo compiten los despliegues de verdad.
        self.assertNotRegex(self.util, r"(?m)^concurrency:")
        self.assertEqual(self.util.count("concurrency:"), 1)
        self.assertRegex(self.jobs["publicar"], r"(?m)^    concurrency:\s*\n      group: produccion\s*\n"
                                                r"      cancel-in-progress: false\s*$")

    def test_environment_y_secretos(self):
        publicar = self.jobs["publicar"]
        self.assertRegex(publicar, r"environment:\s*\n\s+name: produccion")
        self.assertIn("secrets[needs.comprobar.outputs.secreto_token]", publicar)
        self.assertIn("secrets[needs.comprobar.outputs.secreto_cuenta]", publicar)
        self.assertNotIn("secrets: inherit", self.util)
        # Los secretos solo aparecen en el job que tiene el environment
        for job in ("comprobar", "tests"):
            self.assertNotRegex(self.jobs[job], r"secrets[.\[]")

    def test_tests_reutiliza_ci_y_publicar_depende_de_todo(self):
        self.assertIn("uses: ./.github/workflows/ci.yml", self.jobs["tests"])
        self.assertIn("needs: comprobar", self.jobs["tests"])
        m = re.search(r"needs:\s*\[([^\]]*)\]", self.jobs["publicar"])
        self.assertIsNotNone(m)
        needs = {n.strip() for n in m.group(1).split(",")}
        self.assertEqual(needs, {"comprobar", "tests"})

    def test_publicar_solo_en_main_y_si_hay_que_publicar(self):
        publicar = self.jobs["publicar"]
        self.assertIn("needs.comprobar.outputs.publicar == 'true'", publicar)
        self.assertIn("github.ref == 'refs/heads/main'", publicar)
        self.assertIn("needs.comprobar.outputs.publicar == 'true'", self.jobs["tests"])

    def test_orden_tests_deploy_release(self):
        publicar = self.jobs["publicar"]
        i_deploy = publicar.index("wrangler")
        i_view = publicar.index("gh release view")
        i_create = publicar.index("gh release create")
        self.assertLess(i_deploy, i_create)
        self.assertLess(i_view, i_create)  # release idempotente

    def test_comprobar_valida_version_y_calcula_publicar(self):
        comprobar = self.jobs["comprobar"]
        self.assertIn("VERSION", comprobar)
        self.assertIn(r"^[0-9]+\.[0-9]+\.[0-9]+$", comprobar)
        self.assertIn("gh release view", comprobar)
        self.assertIn("GITHUB_OUTPUT", comprobar)
        self.assertIn("FORZAR", comprobar)

    def test_acciones_fijadas_por_sha(self):
        usos = re.findall(r"(?m)^\s*(?:- )?uses:\s*(\S+)(.*)$", self.texto)
        self.assertTrue(usos)
        for accion, resto in usos:
            if accion.startswith("./"):
                continue
            with self.subTest(accion=accion):
                self.assertRegex(accion, r"@[0-9a-f]{40}$")
                self.assertRegex(resto, r"#\s*v\d")

    def test_mismos_sha_que_ci(self):
        ci = CI.read_text()
        for accion in re.findall(r"uses:\s*(\S+@[0-9a-f]{40})", self.texto):
            with self.subTest(accion=accion):
                self.assertIn(accion, ci)

    def test_ningun_run_interpola_expresiones(self):
        bloques = bloques_run(self.texto)
        self.assertGreaterEqual(len(bloques), 3)
        for bloque in bloques:
            with self.subTest(run=bloque[:60]):
                self.assertNotIn("${{", bloque)

    def test_version_de_wrangler_exacta(self):
        m = re.search(r"WRANGLER_VERSION:\s*\"?(\S+?)\"?\s*$", self.util, re.M)
        self.assertIsNotNone(m)
        self.assertRegex(m.group(1), r"^\d+\.\d+\.\d+$")
        self.assertNotIn("@latest", self.util)
        self.assertIn('wrangler@$WRANGLER_VERSION', self.jobs["publicar"])

    def test_checkout_sin_credenciales(self):
        self.assertEqual(self.util.count("actions/checkout@"), self.util.count("persist-credentials: false"))


class TestModosDePublicacion(unittest.TestCase):
    """ARQ-57: cada paso de despliegue depende del modo de config/proyecto.json."""

    def test_pasos_condicionados_al_modo(self):
        texto = PUBLICAR.read_text()
        for modo in ("!= 'ninguna'", "== 'cloudflare'", "== 'script'"):
            self.assertIn(f"needs.comprobar.outputs.modo {modo}", texto)
        self.assertIn("config_proyecto.py publicacion", texto)


class TestCiConservaPush(unittest.TestCase):
    def test_ci_sigue_siendo_puerta_y_ci_de_main(self):
        texto = _sin_comentarios(CI.read_text())
        self.assertRegex(texto, r"(?m)^name: Tests\s*$")
        self.assertRegex(texto, r"(?m)^  push:\s*\n    branches: \[main\]")
        self.assertRegex(texto, r"(?m)^  workflow_call:")
        self.assertRegex(texto, r"(?m)^    name: tests\s*$")


class TestParser(unittest.TestCase):
    """El parser mínimo también se prueba, para que los tests de arriba sean fiables."""

    EJEMPLO = (
        "name: X\n"
        "jobs:\n"
        "  uno:\n"
        "    steps:\n"
        "      - run: echo 1\n"
        "      - name: dos lineas\n"
        "        run: |\n"
        "          echo \"$A\"\n"
        "          echo b\n"
        "        env:\n"
        "          A: ${{ github.sha }}\n"
        "  dos:\n"
        "    runs-on: ubuntu-latest\n"
    )

    def test_bloques_jobs(self):
        jobs = bloques_jobs(self.EJEMPLO)
        self.assertEqual(set(jobs), {"uno", "dos"})
        self.assertIn("echo 1", jobs["uno"])
        self.assertNotIn("echo 1", jobs["dos"])

    def test_bloques_run_no_incluyen_env(self):
        bloques = bloques_run(self.EJEMPLO)
        self.assertEqual(len(bloques), 2)
        self.assertIn("echo b", bloques[1])
        self.assertFalse(any("${{" in b for b in bloques))
        self.assertIn("${{", bloques_run(self.EJEMPLO.replace('"$A"', "${{ github.sha }}"))[1])


if __name__ == "__main__":
    unittest.main()
