"""Tests del motor opencode del despachador (CONV-51). Sin red ni opencode real."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

RAIZ = Path(__file__).resolve().parent.parent
if "despachador" in sys.modules:
    d = sys.modules["despachador"]
else:
    import importlib.util
    _spec = importlib.util.spec_from_file_location("despachador", RAIZ / "scripts" / "despachador.py")
    d = importlib.util.module_from_spec(_spec)
    sys.modules["despachador"] = d
    _spec.loader.exec_module(d)


def ok(*a, **k):
    return subprocess.CompletedProcess(a, 0)


class TestSeleccionDeMotor(unittest.TestCase):
    def test_por_defecto_claude(self):
        self.assertEqual(d.motor_de({}), "claude")
        self.assertEqual(d.motor_de({"DESPACHADOR_MOTOR": ""}), "claude")

    def test_opencode(self):
        self.assertEqual(d.motor_de({"DESPACHADOR_MOTOR": " OpenCode "}), "opencode")

    def test_motor_desconocido(self):
        with self.assertRaises(ValueError):
            d.motor_de({"DESPACHADOR_MOTOR": "gpt"})


class TestCalibracion(unittest.TestCase):
    def test_opencode_no_calibra(self):
        r = {"talla": "S", "coste": 1.0, "inicio": "2026-12-09T10:00:00", "clave": "CONV-1", "motor": "opencode"}
        self.assertEqual(d.muestras([r], d.TALLAS["talla-s"]), [])
        self.assertEqual(len(d.muestras([{**r, "motor": "claude"}], d.TALLAS["talla-s"])), 1)


class TestOllama(unittest.TestCase):
    def test_responde(self):
        resp = mock.MagicMock(status=200)
        resp.__enter__.return_value = resp
        self.assertTrue(d.ollama_responde(lambda *a, **k: resp))

    def test_no_responde(self):
        def falla(*a, **k):
            raise OSError("connection refused")
        self.assertFalse(d.ollama_responde(falla))


class TestSalidaNormalizada(unittest.TestCase):
    def test_forma_como_claude(self):
        s = d.salida_opencode({"revisor": 2})
        self.assertEqual(s["total_cost_usd"], 0)
        self.assertIsNone(s["api_error"])
        self.assertEqual(s["subagent_stats"]["by_type"], {"revisor": 2})


class TestLanzarOpencode(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ruta = Path(self.tmp.name)
        self.log = self.ruta / "agente.log"

    def test_tres_fases_en_orden(self):
        llamadas = []

        def correr(argv, **k):
            llamadas.append(argv)
            return ok()
        s = d.lanzar_opencode("PROMPT", self.ruta, self.log, correr=correr)
        agentes = [a[a.index("--agent") + 1] for a in llamadas]
        self.assertEqual(agentes, ["planificador", "programador", "revisor"])
        for a in llamadas:
            self.assertEqual(a[:5], ["opencode", "run", "--auto", "--format", "json"])
            self.assertIn(d.MODELO_OPENCODE, a)
        self.assertEqual(s["subagent_stats"]["by_type"], {"planificador": 1, "programador": 1, "revisor": 1})

    def test_cambios_necesarios_repite_hasta_dos_vueltas(self):
        hallazgos = self.ruta / "notas" / "hallazgos.md"
        agentes = []

        def correr(argv, **k):
            ag = argv[argv.index("--agent") + 1]
            agentes.append(ag)
            if ag == "revisor":
                hallazgos.write_text("CAMBIOS NECESARIOS: siempre")
            return ok()
        s = d.lanzar_opencode("P", self.ruta, self.log, correr=correr)
        self.assertEqual(agentes.count("revisor"), 1 + d.VUELTAS_REVISOR)
        self.assertEqual(agentes.count("programador"), 1 + d.VUELTAS_REVISOR)
        self.assertEqual(agentes.count("planificador"), 1)
        self.assertEqual(s["subagent_stats"]["by_type"]["revisor"], 3)

    def test_aprobado_no_repite(self):
        def correr(argv, **k):
            if "revisor" in argv:
                (self.ruta / "notas" / "hallazgos.md").write_text("APROBADO")
            return ok()
        s = d.lanzar_opencode("P", self.ruta, self.log, correr=correr)
        self.assertEqual(s["subagent_stats"]["by_type"]["revisor"], 1)

    def test_fallo_de_una_fase_propaga(self):
        def correr(argv, **k):
            return subprocess.CompletedProcess(argv, 3)
        with self.assertRaisesRegex(RuntimeError, "planificador.*código 3"):
            d.lanzar_opencode("P", self.ruta, self.log, correr=correr)

    def test_no_pasa_tokens_de_github(self):
        entornos = []

        def correr(argv, **k):
            entornos.append(k["env"])
            return ok()
        with mock.patch.dict("os.environ", {"GH_TOKEN": "x", "DESPACHADOR_MOTOR": "opencode"}):
            d.lanzar_opencode("P", self.ruta, self.log, correr=correr)
        self.assertTrue(entornos)
        for e in entornos:
            self.assertNotIn("GH_TOKEN", e)


class TestLanzarAgenteElige(unittest.TestCase):
    def _t(self, ruta):
        (ruta / "scripts").mkdir()
        (ruta / "scripts" / "prompt-agente.md").write_text("{clave}")
        return {"clave": "CONV-9", "talla": d.TALLAS["talla-s"]}

    def test_claude_no_llama_a_opencode(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict("os.environ", {"DESPACHADOR_MOTOR": "claude"}), \
                mock.patch.object(d, "exigir_guardarrailes"), mock.patch.object(d, "lanzar_opencode") as lo, \
                mock.patch.object(d.subprocess, "run", side_effect=ok) as run, \
                mock.patch.object(d, "anotar_consumo"), mock.patch.object(d, "leer_consumo", return_value=[]), \
                mock.patch.object(d, "aviso_talla"), mock.patch.object(d, "alertas_presupuesto"), \
                mock.patch.object(d, "comentar"), mock.patch.object(d, "log"):
            ruta = Path(tmp)
            res = ruta / "res.json"
            res.write_text("{}")
            with self.assertRaises(RuntimeError):  # el agente «no escribe» resultado ok: se borra y no existe
                d.lanzar_agente(self._t(ruta), ruta, res, ruta / "l.log")
            lo.assert_not_called()
            self.assertEqual(run.call_args[0][0][0], "claude")

    def test_opencode_registra_motor_y_coste_cero(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict("os.environ", {"DESPACHADOR_MOTOR": "opencode"}), \
                mock.patch.object(d, "exigir_guardarrailes"), \
                mock.patch.object(d, "lanzar_opencode", return_value=d.salida_opencode({"revisor": 1})), \
                mock.patch.object(d, "anotar_consumo") as anot, mock.patch.object(d, "leer_consumo", return_value=[]), \
                mock.patch.object(d, "aviso_talla"), mock.patch.object(d, "alertas_presupuesto"), \
                mock.patch.object(d, "comentar"), mock.patch.object(d, "log"):
            ruta = Path(tmp)
            res = ruta / "res.json"
            t = self._t(ruta)

            def escribe(*a, **k):
                res.write_text('{"resultado": "ok", "resumen": "hecho", "veredicto": "APROBADO"}')
                return d.salida_opencode({"revisor": 1})
            with mock.patch.object(d, "lanzar_opencode", side_effect=escribe):
                datos = d.lanzar_agente(t, ruta, res, ruta / "l.log")
            self.assertEqual(datos["resultado"], "ok")
            reg = anot.call_args[0][1]
            self.assertEqual(reg["motor"], "opencode")
            self.assertEqual(reg["coste"], 0)


if __name__ == "__main__":
    unittest.main()
