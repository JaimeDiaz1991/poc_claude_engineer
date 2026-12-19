"""Tests del vigía (ARQ-130): grafo puro, sin red."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import vigia  # noqa: E402


def g(**kw):
    return {k: {"estado": v[0], "bloqueado_por": list(v[1])} for k, v in kw.items()}


class TestVigia(unittest.TestCase):
    def test_ciclo_simple(self):
        r = vigia.analizar(g(A=("To Do", ["B"]), B=("To Do", ["A"])))
        self.assertEqual(r["ciclos"], [["A", "B"]])

    def test_ciclo_largo(self):
        n = 50
        gr = {f"T{i}": {"estado": "To Do", "bloqueado_por": [f"T{(i + 1) % n}"]} for i in range(n)}
        gr["X"] = {"estado": "To Do", "bloqueado_por": ["T0"]}
        r = vigia.analizar(gr)
        self.assertEqual(len(r["ciclos"]), 1)
        self.assertEqual(len(r["ciclos"][0]), n)
        self.assertNotIn("X", r["ciclos"][0])

    def test_autoenlace(self):
        r = vigia.analizar(g(A=("To Do", ["A"])))
        self.assertEqual(r["autoenlaces"], ["A"])
        self.assertEqual(r["ciclos"], [])

    def test_bloqueo_por_finalizada(self):
        r = vigia.analizar(g(A=("To Do", ["B"]), B=("Finalizada", [])))
        self.assertEqual(r["bloqueos_finalizada"], [("A", "B")])

    def test_enlace_a_inexistente(self):
        r = vigia.analizar(g(A=("To Do", ["Z"])))
        self.assertEqual(r["enlaces_rotos"], [("A", "Z")])

    def test_grafo_sano(self):
        gr = g(A=("To Do", ["B", "C"]), B=("En curso", ["C"]), C=("To Do", []), D=("Finalizada", ["C"]))
        r = vigia.analizar(gr)
        self.assertFalse(vigia.hay_problemas(r))

    def test_grafo_vacio(self):
        self.assertFalse(vigia.hay_problemas(vigia.analizar({})))


if __name__ == "__main__":
    unittest.main()
