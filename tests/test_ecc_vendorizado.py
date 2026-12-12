import json
import re
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
SHA = "4adeee6732a12d1540f49a4d50a38ce8c97f9a53"
SKILLS = ["security-review", "accessibility", "python-testing", "search-first"]
AGENTES = ["python-reviewer", "security-reviewer"]
DATOS_PERSONALES = re.compile(r"[\w.+-]+@[\w-]+\.[a-z]{2,}|/Users/\w+|/home/\w+", re.I)


class EccVendorizado(unittest.TestCase):
    def test_skills_con_licencia_atribucion_y_sha(self):
        lock = json.loads((RAIZ / ".claude/skills.lock.json").read_text())
        for s in SKILLS:
            d = RAIZ / ".claude/skills" / s
            self.assertIn("MIT License", (d / "LICENSE-ECC").read_text(), s)
            self.assertIn(SHA, (d / "SKILL.md").read_text(), s)
            self.assertEqual(lock[s]["version"], SHA)

    def test_agentes_sin_escritura_y_en_espanol(self):
        for a in AGENTES:
            t = (RAIZ / ".claude/agents" / f"{a}.md").read_text()
            tools = re.search(r"^tools: (.*)$", t, re.M).group(1)
            self.assertFalse({"Write", "Edit"} & set(tools.split(", ")), a)
            self.assertIn(SHA, t)
            self.assertIn("en español", t)
            self.assertNotIn("MUST BE USED", t)

    def test_sin_hooks_ni_mcp_y_sin_datos_personales(self):
        self.assertFalse((RAIZ / ".mcp.json").exists())
        self.assertFalse((RAIZ / ".claude/hooks").exists())
        for f in [*(RAIZ / ".claude/ecc").glob("*"), *(RAIZ / ".claude/agents").glob("*.md")]:
            self.assertIsNone(DATOS_PERSONALES.search(f.read_text()), f.name)


if __name__ == "__main__":
    unittest.main()
