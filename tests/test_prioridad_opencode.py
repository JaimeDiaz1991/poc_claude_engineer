"""ARQ-159: los tickets Highest nunca se hacen con opencode."""
import importlib.util
import sys
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("despachador", RAIZ / "scripts" / "despachador.py")
d = importlib.util.module_from_spec(_spec)
sys.modules.setdefault("despachador", d)
_spec.loader.exec_module(d)


class PrioridadOpencode(unittest.TestCase):
    def test_highest_es_prioridad_maxima(self):
        self.assertTrue(d.es_prioridad_maxima({"prioridad": "Highest"}))
        self.assertFalse(d.es_prioridad_maxima({"prioridad": "High"}))
        self.assertFalse(d.es_prioridad_maxima({}))

    def test_elegibles_para_motor_excluye_highest(self):
        c = [{"clave": "A-1", "etiquetas": ["talla-XS"], "prioridad": "Highest"},
             {"clave": "A-2", "etiquetas": ["talla-XS"], "prioridad": "Medium"}]
        claves = [x["clave"] for x in d.elegibles_para_motor(c, "opencode")]
        self.assertEqual(claves, ["A-2"])
        self.assertEqual(len(d.elegibles_para_motor(c, "claude")), 2)


if __name__ == "__main__":
    unittest.main()
