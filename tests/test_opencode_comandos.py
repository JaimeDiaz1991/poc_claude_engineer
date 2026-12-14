"""Tests del comando /dispatcher y la skill dispatcher-launch de opencode (ARQ-180). Solo leen texto."""
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
COMANDO = RAIZ / ".opencode" / "command" / "dispatcher.md"
SKILL = RAIZ / ".opencode" / "skill" / "dispatcher-launch" / "SKILL.md"
DOC = RAIZ / "docs" / "despachador.md"

# Cadenas que delatarían que el modelo hace a mano pasos del despachador
PROHIBIDAS = ("claude -p", "git push", "gh pr", "jira issue", "modo autónomo")


class TestComandoDispatcher(unittest.TestCase):
    def setUp(self):
        self.comando = COMANDO.read_text(encoding="utf-8")
        self.skill = SKILL.read_text(encoding="utf-8")

    def test_comando_delega_en_la_skill(self):
        self.assertIn("dispatcher-launch", self.comando)
        self.assertIn("$ARGUMENTS", self.comando)

    def test_skill_invoca_el_despachador_real_con_opencode(self):
        self.assertIn("DESPACHADOR_MOTOR=opencode", self.skill)
        self.assertIn("scripts/despachador.py", self.skill)

    def test_skill_simula_por_defecto_y_comprueba_ollama(self):
        self.assertIn("--simular", self.skill)
        self.assertIn("ejecutar", self.skill)
        self.assertIn("127.0.0.1:11434/api/version", self.skill)

    def test_skill_avisa_del_presupuesto_de_claude(self):
        # Con «espero» en la simulación hay que explicar la alternativa motor-opencode
        self.assertIn("espero", self.skill)
        self.assertIn("motor-opencode", self.skill)

    def test_sin_pasos_manuales_del_ciclo(self):
        for nombre, texto in (("comando", self.comando), ("skill", self.skill)):
            for cadena in PROHIBIDAS:
                with self.subTest(fichero=nombre, cadena=cadena):
                    self.assertNotIn(cadena, texto.lower())

    def test_toda_invocacion_lleva_el_motor_opencode(self):
        for linea in self.skill.splitlines():
            if "despachador.py" in linea:
                with self.subTest(linea=linea):
                    self.assertIn("DESPACHADOR_MOTOR=opencode", linea)


class TestDocumentacion(unittest.TestCase):
    def test_doc_menciona_el_comando(self):
        doc = DOC.read_text(encoding="utf-8")
        self.assertIn("/dispatcher", doc)
        self.assertIn("/dispatcher ejecutar", doc)
        self.assertIn("motor-opencode", doc)


if __name__ == "__main__":
    unittest.main()
