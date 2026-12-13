"""ARQ-177: guía de buenas prácticas agénticas."""
import re
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
GUIA = RAIZ / "docs" / "buenas-practicas.md"


def leer(ruta):
    return (RAIZ / ruta).read_text(encoding="utf-8")


class TestBuenasPracticas(unittest.TestCase):
    def test_cada_practica_tiene_regla_fuente_y_ticket(self):
        secciones = re.split(r"^### ", GUIA.read_text(encoding="utf-8"), flags=re.M)[1:]
        self.assertGreaterEqual(len(secciones), 18)
        for s in secciones:
            titulo = s.splitlines()[0]
            for campo in ("**Regla:**", "**Por qué:**", "**Fuente:**", "**En ARQ:**"):
                self.assertIn(campo, s, titulo)
            self.assertRegex(s, r"\*\*Fuente:\*\* \[[^\]]+\]\(https://", titulo)
            self.assertRegex(s.split("**En ARQ:**")[1], r"ARQ-\d+|pendiente", titulo)

    def test_antipatrones(self):
        t = GUIA.read_text(encoding="utf-8").split("## Antipatrones")[1]
        for a in ("Roles fijos", "Autoevaluación", "sin verificación independiente",
                  "una sola ejecución", "Arnés que no se revisa"):
            self.assertIn(a, t)

    def test_lectura_breve(self):
        # 200 palabras por minuto, 15 minutos
        self.assertLess(len(GUIA.read_text(encoding="utf-8").split()), 3000)

    def test_enlazada(self):
        self.assertIn("(docs/buenas-practicas.md)", leer("README.md"))
        self.assertIn("(buenas-practicas.md)", leer("docs/flujo-de-trabajo.md"))

    def test_radar_incluye_las_fuentes(self):
        for f in (".claude/agents/radar.md", ".opencode/agent/radar.md"):
            t = leer(f)
            for fuente in ("anthropic.com/engineering", "claude.com/blog", "docs/buenas-practicas.md"):
                self.assertIn(fuente, t, f)
