import re
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
SKILL = RAIZ / ".claude/skills/modern-web-guidance"
AGENTES = [RAIZ / ".claude/agents/programador.md", RAIZ / ".claude/agents/revisor.md"]
CONFIG = [RAIZ / ".mwgrc", RAIZ / ".claude/skills.lock.json", RAIZ / "scripts/prompt-agente.md",
          SKILL / "SKILL.md", *AGENTES]
DATOS_PERSONALES = re.compile(r"[\w.+-]+@[\w-]+\.[a-z]{2,}|/Users/\w+|/home/\w+", re.I)


class ModernWebGuidance(unittest.TestCase):
    def test_config_sin_datos_personales(self):
        for f in CONFIG:
            self.assertIsNone(DATOS_PERSONALES.search(f.read_text()), f.name)

    def test_version_fijada(self):
        for f in [SKILL / "SKILL.md", *AGENTES]:
            usos = re.findall(r"modern-web-guidance@([\w.]+)", f.read_text())
            self.assertTrue(usos, f.name)
            self.assertEqual(set(usos), {"1.0.4"}, f.name)


if __name__ == "__main__":
    unittest.main()
