"""Tests de scripts/sincronizar-agentes.py (CONV-52): agentes de opencode sin desfases."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("sincronizar_agentes", RAIZ / "scripts" / "sincronizar-agentes.py")
s = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(s)

AGENTE = "---\nname: x\ndescription: Hace algo\ntools: Read, Bash\n---\n\nCuerpo\n"


def montar(raiz: Path):
    (raiz / ".claude" / "agents").mkdir(parents=True)
    (raiz / ".claude" / "agents" / "x.md").write_text(AGENTE)
    (raiz / "CLAUDE.md").write_text("# Reglas\n")


class TestConvertir(unittest.TestCase):
    def test_herramientas_y_permisos_bash(self):
        out = s.convertir_agente(AGENTE, ".claude/agents/x.md")
        self.assertIn("  read: true", out)
        self.assertIn("  write: false", out)
        self.assertIn('"git push*": deny', out)
        self.assertIn("GENERADO por", out)

    def test_sin_bash_no_hay_permisos(self):
        out = s.convertir_agente(AGENTE.replace("Read, Bash", "Read"), "x")
        self.assertNotIn("permission:", out)

    def test_herramienta_desconocida_falla(self):
        with self.assertRaises(ValueError):
            s.convertir_agente(AGENTE.replace("Read, Bash", "Foo"), "x")


class TestDesfases(unittest.TestCase):
    def test_flujo_completo(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            montar(raiz)
            self.assertTrue(s.desfases(raiz))          # falta todo
            s.escribir(raiz)
            self.assertEqual(s.desfases(raiz), [])     # sincronizado
            (raiz / "AGENTS.md").write_text("editado a mano")
            self.assertEqual(s.desfases(raiz), ["desfasado AGENTS.md"])
            s.escribir(raiz)
            (raiz / ".claude" / "agents" / "x.md").unlink()
            self.assertTrue(any("sobra" in p for p in s.desfases(raiz)))


class TestRepoReal(unittest.TestCase):
    def test_el_repo_esta_sincronizado(self):
        self.assertEqual(s.desfases(), [], "Ejecuta: python3 scripts/sincronizar-agentes.py")


if __name__ == "__main__":
    unittest.main()
