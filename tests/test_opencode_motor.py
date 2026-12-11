"""Tests del motor opencode del despachador (ARQ-51). Sin red ni opencode real."""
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
        r = {"talla": "S", "coste": 1.0, "inicio": "2026-12-09T10:00:00", "clave": "ARQ-1", "motor": "opencode"}
        self.assertEqual(d.muestras([r], d.TALLAS["talla-s"]), [])
        self.assertEqual(len(d.muestras([{**r, "motor": "claude"}], d.TALLAS["talla-s"])), 1)


class TestColaConOpencode(unittest.TestCase):
    def _api(self, etiquetas_por_clave):
        def api(metodo, ruta, cuerpo=None, params=None):
            if ruta.endswith("/search/jql"):
                return {"issues": [{"key": k, "fields": {"labels": e, "issuelinks": []}}
                                   for k, e in etiquetas_por_clave.items()]}
            return {"fields": {"summary": "x", "issuetype": {"name": "Tarea"}, "comment": {"comments": []}}}
        return api

    def test_talla_m_al_frente_no_paraliza_la_cola(self):
        cola = {"ARQ-1": ["talla-m"], "ARQ-2": ["talla-s"]}
        with mock.patch.object(d, "api", self._api(cola)), mock.patch.object(d, "log"), \
                mock.patch.dict("os.environ", {"DESPACHADOR_MOTOR": "opencode"}):
            self.assertEqual(d.siguiente_ticket()["clave"], "ARQ-2")

    def test_con_claude_se_respeta_el_orden(self):
        cola = {"ARQ-1": ["talla-m"], "ARQ-2": ["talla-s"]}
        with mock.patch.object(d, "api", self._api(cola)), mock.patch.object(d, "log"), \
                mock.patch.dict("os.environ", {"DESPACHADOR_MOTOR": "claude"}):
            self.assertEqual(d.siguiente_ticket()["clave"], "ARQ-1")

    def test_sin_tallas_validas_no_hay_ticket(self):
        cola = {"ARQ-1": ["talla-m"], "ARQ-3": []}
        with mock.patch.object(d, "api", self._api(cola)), mock.patch.object(d, "log"), \
                mock.patch.dict("os.environ", {"DESPACHADOR_MOTOR": "opencode"}):
            self.assertIsNone(d.siguiente_ticket())


class TestMainOllamaCaido(unittest.TestCase):
    def test_no_busca_ni_reclama_ni_bloquea(self):
        with tempfile.TemporaryDirectory() as tmp:
            nombres = ("cargar_token", "siguiente_ticket", "reclamar", "log", "proponer_tallas", "bloquear")
            cfg = mock.MagicMock()
            with mock.patch.multiple(d, LOGS=Path(tmp), PAUSA=Path(tmp) / "pausa", CONSUMO=Path(tmp) / "c.jsonl",
                                     **{n: mock.DEFAULT for n in nombres if hasattr(d, n)}) as m, \
                    mock.patch.object(d.config_despachador, "cargar", return_value=cfg), \
                    mock.patch.object(d, "presupuesto_de_config"), \
                    mock.patch.object(d.horarios, "en_franja", return_value=True), \
                    mock.patch.object(d.horarios, "pausa_manual", return_value=None), \
                    mock.patch.object(d, "ollama_responde", return_value=False), \
                    mock.patch.object(d.sys, "argv", ["despachador.py"]), \
                    mock.patch.dict("os.environ", {"DESPACHADOR_MOTOR": "opencode"}):
                cfg.pausa_sesion_interactiva = False
                codigo = d.main()
            self.assertEqual(codigo, 0)
            m["siguiente_ticket"].assert_not_called()
            m["reclamar"].assert_not_called()
            self.assertTrue(any("Ollama" in str(c) for c in m["log"].call_args_list))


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


class TestVeredicto(unittest.TestCase):
    def test_lee_la_ultima_linea(self):
        self.assertEqual(d.veredicto_revisor("bien\nAPROBADO\n"), "APROBADO")
        self.assertEqual(d.veredicto_revisor("x\n**CAMBIOS NECESARIOS**\n\n"), "CAMBIOS NECESARIOS")

    def test_frase_con_la_subcadena_no_cuenta(self):
        self.assertIsNone(d.veredicto_revisor("No hay cambios necesarios, pero revisa esto."))
        self.assertEqual(d.veredicto_revisor("CAMBIOS NECESARIOS: x\nAPROBADO"), "APROBADO")

    def test_vacio(self):
        self.assertIsNone(d.veredicto_revisor("  \n"))


class TestLanzarOpencode(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ruta = Path(self.tmp.name)
        self.log = self.ruta / "agente.log"
        self.hall = self.ruta / "notas" / "hallazgos.md"

    def correr_con(self, veredictos, llamadas):
        """Simula opencode: el revisor escribe el siguiente veredicto de la lista."""
        it = iter(veredictos)

        def correr(argv, **k):
            llamadas.append(argv)
            if argv[argv.index("--agent") + 1] == "revisor":
                v = next(it)
                if v is not None:
                    self.hall.write_text("Notas\n" + v)
            return ok()
        return correr

    def test_tres_fases_en_orden(self):
        ll = []
        s = d.lanzar_opencode("PROMPT", self.ruta, self.log, correr=self.correr_con(["APROBADO"], ll))
        self.assertEqual([a[a.index("--agent") + 1] for a in ll], ["planificador", "programador", "revisor"])
        for a in ll:
            self.assertEqual(a[:5], ["opencode", "run", "--auto", "--format", "json"])
            self.assertIn(d.MODELO_OPENCODE, a)
        self.assertEqual(s["subagent_stats"]["by_type"], {"planificador": 1, "programador": 1, "revisor": 1})

    def test_la_vuelta_pasa_los_hallazgos_al_programador(self):
        ll = []
        s = d.lanzar_opencode("P", self.ruta, self.log,
                              correr=self.correr_con(["CAMBIOS NECESARIOS", "APROBADO"], ll))
        progs = [a[-1] for a in ll if a[a.index("--agent") + 1] == "programador"]
        self.assertEqual(len(progs), 2)
        self.assertNotIn("hallazgos.md", progs[0])
        self.assertIn("hallazgos.md", progs[1])
        self.assertEqual(s["subagent_stats"]["by_type"]["revisor"], 2)

    def test_agotar_vueltas_con_cambios_pendientes_falla(self):
        ll = []
        with self.assertRaisesRegex(RuntimeError, "sigue pidiendo cambios"):
            d.lanzar_opencode("P", self.ruta, self.log,
                              correr=self.correr_con(["CAMBIOS NECESARIOS"] * 5, ll))
        self.assertEqual(sum("revisor" in a for a in ll), 1 + d.VUELTAS_REVISOR)

    def test_hallazgos_obsoletos_no_valen(self):
        self.hall.parent.mkdir()
        self.hall.write_text("APROBADO")  # de otra ejecución
        with self.assertRaisesRegex(RuntimeError, "veredicto claro"):
            d.lanzar_opencode("P", self.ruta, self.log, correr=self.correr_con([None], []))

    def test_veredicto_ambiguo_falla(self):
        with self.assertRaisesRegex(RuntimeError, "veredicto claro"):
            d.lanzar_opencode("P", self.ruta, self.log,
                              correr=self.correr_con(["No hay cambios necesarios."], []))

    def test_fallo_de_una_fase_propaga(self):
        with self.assertRaisesRegex(RuntimeError, "planificador.*código 3"):
            d.lanzar_opencode("P", self.ruta, self.log,
                              correr=lambda argv, **k: subprocess.CompletedProcess(argv, 3))

    def test_no_pasa_tokens_de_github(self):
        entornos = []

        def correr(argv, **k):
            entornos.append(k["env"])
            if "revisor" in argv:
                self.hall.write_text("APROBADO")
            return ok()
        with mock.patch.dict("os.environ", {"GH_TOKEN": "x"}):
            d.lanzar_opencode("P", self.ruta, self.log, correr=correr)
        self.assertTrue(entornos)
        for e in entornos:
            self.assertNotIn("GH_TOKEN", e)


class TestLanzarAgenteElige(unittest.TestCase):
    def _t(self, ruta):
        (ruta / "scripts").mkdir()
        (ruta / "scripts" / "prompt-agente.md").write_text("{clave}")
        return {"clave": "ARQ-9", "talla": d.TALLAS["talla-s"]}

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


DESC = "OBJETIVO: x\nFICHEROS: `src/a.py`, scripts/b.py\nHECHO CUANDO: pasa"


class TestFallbackOpencode(unittest.TestCase):
    """ARQ-35: opencode solo con la etiqueta, descripción completa y ficheros acotados."""

    def test_apto(self):
        self.assertTrue(d.apto_opencode(["motor-opencode"], DESC))
        self.assertFalse(d.apto_opencode([], DESC))
        self.assertFalse(d.apto_opencode(["motor-opencode"], "OBJETIVO: x"))

    def test_ficheros(self):
        self.assertEqual(d.ficheros_permitidos(DESC), ["src/a.py", "scripts/b.py"])
        self.assertEqual(d.fuera_de_ficheros(["src/a.py", "tests/t.py", "notas/p.md", "VERSION", "src/c.py"],
                                             ["src/a.py"]), ["VERSION", "src/c.py"])

    def test_cola_solo_opencode(self):
        def api(metodo, ruta, cuerpo=None, params=None):
            if ruta.endswith("/search/jql"):
                return {"issues": [
                    {"key": "ARQ-1", "fields": {"labels": ["talla-s"], "issuelinks": [], "description": DESC}},
                    {"key": "ARQ-2", "fields": {"labels": ["talla-s", "motor-opencode"], "issuelinks": [], "description": DESC}},
                    {"key": "ARQ-3", "fields": {"labels": ["talla-m", "motor-opencode"], "issuelinks": [], "description": DESC}}]}
            return {"fields": {"summary": "x", "issuetype": {"name": "Tarea"}, "comment": {"comments": []}}}
        with mock.patch.object(d, "api", api), mock.patch.object(d, "log"):
            self.assertEqual(d.siguiente_ticket(solo_opencode=True)["clave"], "ARQ-2")

    def test_pr_sin_automerge(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "VERSION").write_text("1.0.0\n")
            llamadas = []
            with mock.patch.object(d, "sh", lambda *a, **k: llamadas.append(a) or "https://pr"):
                v, url = d.publicar_pr_abierto({"clave": "ARQ-9", "tipo": "Tarea", "resumen": "r"}, Path(tmp), "rama", {})
            self.assertEqual(url, "https://pr")
            self.assertFalse(any("merge" in x for a in llamadas for x in a))
