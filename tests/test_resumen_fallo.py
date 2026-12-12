"""ARQ-153: resumen de salida de tests fallidos."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from resumen_fallo import resumir_salida_tests  # noqa: E402


class ResumenFallo(unittest.TestCase):
    def test_vitest_con_ruido_muestra_test_fallido(self):
        ruido = "\n".join(f"    at happy-dom/Window.js:{i}" for i in range(300))
        salida = (" FAIL  tests/app.test.js > pinta el titulo\nAssertionError: esperado 1 a ser 2\n"
                  "  - 1\n  + 2\n" + ruido + "\n Test Files  1 failed (1)\n      Tests  1 failed (3)\n")
        r = resumir_salida_tests(salida)
        self.assertIn("pinta el titulo", r)
        self.assertIn("Tests  1 failed", r)
        self.assertNotIn("Window.js:150", r)

    def test_sin_lineas_utiles_devuelve_cola(self):
        salida = "\n".join(f"linea {i}" for i in range(1000))
        self.assertEqual(resumir_salida_tests(salida, 100), salida[-100:])

    def test_vacia(self):
        self.assertEqual(resumir_salida_tests(""), "")

    def test_limite_pequeno_conserva_final(self):
        salida = "FAIL uno\nx\ny\nFAIL dos\nz\nfin"
        r = resumir_salida_tests(salida, 10)
        self.assertLessEqual(len(r), 10)
        self.assertTrue(r.endswith("fin"))

    def test_maximo_40_lineas_y_final(self):
        salida = "\n".join(f"FAIL t{i}" for i in range(100))
        r = resumir_salida_tests(salida, 100000).splitlines()
        self.assertEqual(len(r), 40)
        self.assertEqual(r[-1], "FAIL t99")

    def test_limite_cero_y_no_str(self):
        self.assertEqual(resumir_salida_tests("FAIL x", 0), "")
        self.assertIsInstance(resumir_salida_tests(None), str)  # type: ignore[arg-type]

    def test_sh_usa_el_resumen_y_mantiene_formato(self):
        import despachador
        with self.assertRaises(RuntimeError) as cm:
            despachador.sh("sh", "-c", "echo 'FAIL tests/x > caso'; exit 3")
        msg = str(cm.exception)
        self.assertIn("(código 3):\n", msg)
        self.assertIn("FAIL tests/x > caso", msg)


if __name__ == "__main__":
    unittest.main()
