import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "scripts"))
import despachador
import gasto
import gasto_actions
import recoger_gasto


class GastoActions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.libro = Path(tmp.name) / "gasto"

    def test_revision(self):
        ruta = self.libro.parent / "resultado"
        ruta.write_text(json.dumps([{"type": "result", "total_cost_usd": 0.25, "result": "privado",
                                     "modelUsage": {"modelo": {"inputTokens": 100}}}]))
        env = dict(ARCHIVO_EJECUCION=str(ruta), GITHUB_RUN_ID="42", GITHUB_RUN_ATTEMPT="1",
                   GITHUB_HEAD_REF="ARQ-248-gasto")
        e = gasto_actions.revision(self.libro, env)
        self.assertEqual((e["origen"], e["ticket"], e["coste_nativo_micro"]), ("revision_pr", "ARQ-248", 250000))
        self.assertEqual(e["tokens"]["entrada"], 100)
        self.assertNotIn("privado", str(e))
        api = Mock()
        gasto_actions.publicar(self.libro, api)
        api.assert_called_once_with("PUT", "/rest/api/3/issue/ARQ-248/properties/gasto-" + e["id"], e, esperas=[])

    def test_sin_archivo_ni_ticket(self):
        with self.assertLogs("gasto"):
            e = gasto_actions.revision(self.libro, dict(GITHUB_RUN_ID="42", GITHUB_RUN_ATTEMPT="2"))
        self.assertIsNone(e["coste_nativo_micro"])
        self.assertEqual(e["ticket"], "sin-ticket")
        api = Mock()
        gasto_actions.publicar(self.libro, api)
        api.assert_not_called()

    def test_nube(self):
        with patch.dict(os.environ, DESPACHADOR_EN_ACTIONS="1"), patch.object(despachador, "LOGS", self.libro.parent):
            despachador._apuntar_gasto({"clave": "ARQ-1", "motor": "claude"}, origen="ejecucion")
        self.assertEqual(gasto.leer_libro(self.libro)[0]["origen"], "nube")
        with self.assertLogs("gasto"):
            gasto_actions.publicar(self.libro, Mock(side_effect=OSError))

    @patch("recoger_gasto.gh")
    def test_recoger(self, gh):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("2026-W51.jsonl", 'mal\n{"id":"abc","ts":"2026-12-22","origen":"nube"}')
        pagina = json.dumps([{"artifacts": [{"name": "gasto-nube-12-1", "id": 1}]}])
        gh.side_effect = [pagina, buf.getvalue()] * 2 + [OSError()]
        with self.assertLogs("gasto"):
            for _ in range(3):
                recoger_gasto.recoger(self.libro)
        self.assertEqual([e["id"] for e in gasto.leer_libro(self.libro)], ["abc"])

    def test_workflows(self):
        for nombre, origen in (("revision-claude", "revision_pr"), ("despachador", "nube")):
            texto = (RAIZ / ".github/workflows" / (nombre + ".yml")).read_text().split("Registrar gasto en Jira")[1]
            self.assertIn("scripts/gasto_actions.py", texto)
            self.assertIn("name: gasto-" + origen, texto)
            self.assertIn("retention-days: 7", texto)
            self.assertEqual(texto.count("continue-on-error: true"), 2)
