import re
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
DOC = (RAIZ / "docs" / "flujo-de-trabajo.md").read_text(encoding="utf-8")


class TestDocFlujo(unittest.TestCase):
    def test_diez_secciones(self):
        nums = re.findall(r"^## (\d+)\.", DOC, re.M)
        self.assertEqual(nums, [str(i) for i in range(1, 11)])

    def test_diagramas_mermaid_validos_basicos(self):
        bloques = re.findall(r"```mermaid\n(.*?)```", DOC, re.S)
        self.assertGreaterEqual(len(bloques), 4)
        tipos = ("flowchart", "sequenceDiagram", "stateDiagram-v2")
        for b in bloques:
            self.assertTrue(b.lstrip().startswith(tipos), b[:30])
        self.assertEqual(DOC.count("```") % 2, 0)

    def test_sin_datos_personales_ni_tokens(self):
        self.assertNotRegex(DOC, r"[\w.+-]+@[\w-]+\.[\w.]+")
        self.assertNotRegex(DOC, r"ATATT|ghp_|sk-")

    def test_breve(self):
        self.assertLess(len(DOC.split()), 1800)

    def test_enlazado_desde_readme(self):
        self.assertIn("docs/flujo-de-trabajo.md", (RAIZ / "README.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
