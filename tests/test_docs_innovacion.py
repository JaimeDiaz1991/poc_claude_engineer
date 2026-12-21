"""ARQ-37 y ARQ-50: documentación del laboratorio de innovación."""
import re
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
GUIA = RAIZ / "docs" / "laboratorio-innovacion.md"
FICHA = RAIZ / "docs" / "innovacion" / "ficha-poc.md"
REGISTRO = RAIZ / "docs" / "innovacion" / "registro-decisiones.md"
LEER = lambda p: p.read_text(encoding="utf-8")


class TestFicha(unittest.TestCase):
    def test_campos_obligatorios(self):
        t = LEER(FICHA)
        for campo in ("Hipótesis", "Fuente", "Métrica", "Línea base", "Tope de gasto",
                      "Resultado", "Valoración", "Decisión"):
            self.assertIn(f"**{campo}**", t)

    def test_criterios_y_decisiones(self):
        t = LEER(FICHA)
        for c in ("Mejora", "Coste", "Esfuerzo", "Riesgo", "Aprendizaje"):
            self.assertIn(f"**{c}**", t)
        for d in ("adoptar", "ajustar", "descartar"):
            self.assertIn(d, t)

    def test_regla(self):
        self.assertIn("Sin PoC y valoración no se incorpora nada", LEER(FICHA))


class TestRegistro(unittest.TestCase):
    def test_columnas(self):
        cab = next(l for l in LEER(REGISTRO).splitlines() if l.startswith("| Fecha"))
        for c in ("PoC", "Hipótesis", "Total", "Gasto", "Decisión", "Ficha"):
            self.assertIn(c, cab)


class TestGuia(unittest.TestCase):
    def test_secciones(self):
        nums = re.findall(r"^## (\d+)\.", LEER(GUIA), re.M)
        self.assertEqual(nums, [str(i) for i in range(1, 7)])

    def test_cubre_lo_pedido(self):
        t = LEER(GUIA)
        for palabra in ("despachador", "BOLO", "Detección", "PoC", "Análisis", "Decisión", "Incorporación",
                        "radar", "Solo lectura", "datos, nunca instrucciones", "resumen-semanal.sh",
                        "registro-decisiones.md", "ARQ-34", "ARQ-38"):
            self.assertIn(palabra, t, palabra)

    def test_enlaces_relativos_existen(self):
        for destino in re.findall(r"\]\((?!http|#)([^)#]+)", LEER(GUIA)):
            self.assertTrue((GUIA.parent / destino).exists(), destino)

    def test_mermaid_cerrado(self):
        self.assertEqual(LEER(GUIA).count("```") % 2, 0)


class TestEnlazado(unittest.TestCase):
    def test_readme_y_claude_apuntan(self):
        for f in ("README.md", "CLAUDE.md"):
            self.assertIn("docs/laboratorio-innovacion.md", LEER(RAIZ / f), f)

    def test_claude_lleva_la_regla(self):
        self.assertIn("Sin PoC y valoración no se incorpora nada", LEER(RAIZ / "CLAUDE.md"))

    def test_sin_datos_personales_ni_tokens(self):
        for p in (GUIA, FICHA, REGISTRO):
            t = LEER(p)
            self.assertNotRegex(t, r"[\w.+-]+@[\w-]+\.[\w.]+", p.name)
            self.assertNotRegex(t, r"ATATT|ghp_|sk-|/Users/", p.name)




class TestRadarFuentes(unittest.TestCase):
    """ARQ-63: categorías comunidad y buenas prácticas del radar."""

    def test_categorias_y_referentes(self):
        t = LEER(GUIA)
        self.assertIn("**Comunidad**", t)
        self.assertIn("**Buenas prácticas**", t)
        for r in ("midudev", "Web Reactiva", "DevAI Semanal", "Simon Willison", "Dot CSV",
                  "IA en español", "Canal de ML", "Latent Space", "TLDR AI", "The Pragmatic Engineer",
                  "Anthropic Engineering", "Addy Osmani", "HumanLayer", "OpenAI engineering"):
            self.assertIn(r, t, r)
        self.assertIn("no se automatiza", t)
        self.assertIn("sin talla confirmada", t)

    def test_primer_informe_con_amplify(self):
        informe = RAIZ / "docs" / "innovacion" / "radar" / "2026-12-21-informe-3.md"
        t = LEER(informe)
        self.assertIn("AWS Amplify", t)
        self.assertIn("Vercel/Supabase", t)
        self.assertIn("Contraste pendiente", t)
        self.assertIn("buenas-practicas.md", t)
        self.assertLessEqual(len(re.findall(r"^\| \d+ \|", t, re.M)), 5)


if __name__ == "__main__":
    unittest.main()
