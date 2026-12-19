"""ARQ-125: causa_fallo estructurada y aviso de e2e sin ejecutar."""
import subprocess
import sys
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))
import despachador as d  # noqa: E402
import informe_consumo as ic  # noqa: E402


class CausaDeFallo(unittest.TestCase):
    def test_causas(self):
        casos = [(d.ErrorLimiteUso("x", d.dt.datetime.now()), "limite_uso"), (d.ErrorCI("check tests falló"), "ci"),
                 (d.ErrorCI("fallo en e2e"), "e2e"), (d.ErrorFusion("Tiempo agotado (30 min)"), "tiempo"),
                 (subprocess.TimeoutExpired("c", 1), "tiempo"), (d.ErrorPublicacion("x"), "publicacion"),
                 (RuntimeError("Los tests fallan"), "verificacion"), (RuntimeError("raro"), "otro")]
        for e, esperado in casos:
            self.assertEqual(d.causa_de_fallo(e), esperado, repr(e))

    def test_e2e_sin_ejecutar(self):
        self.assertTrue(d.e2e_sin_ejecutar({"tests": [{"name": "e2e login", "status": "not_run"}]}))
        self.assertTrue(d.e2e_sin_ejecutar({"resumen": "Escribí tests e2e sin ejecutar."}))
        self.assertFalse(d.e2e_sin_ejecutar({"resumen": "Todo ejecutado, e2e en verde."}))


class Informe(unittest.TestCase):
    def test_cuenta_causas_y_avisos(self):
        regs = [{"resultado": "fallo", "causa_fallo": "ci"}, {"resultado": "fallo", "causa_fallo": "ci"},
                {"resultado": "fallo"}, {"resultado": "aviso_e2e", "clave": "ARQ-9", "e2e_sin_ejecutar": True}]
        self.assertEqual(ic.causas_de_fallo(regs), {"ci": 2, "sin_dato": 1})
        self.assertEqual(ic.avisos_e2e(regs), ["ARQ-9"])


if __name__ == "__main__":
    unittest.main()
