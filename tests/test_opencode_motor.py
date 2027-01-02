"""Tests del motor opencode del despachador (ARQ-51). Sin red ni opencode real."""
import contextlib
import json
import os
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
    def test_pytest_aisla_motor_heredado(self):
        resultado = subprocess.run(
            [sys.executable, "-c", """
import os
import runpy

runpy.run_path("tests/conftest.py")
import despachador
print(despachador.motor_de(os.environ))
"""],
            cwd=RAIZ,
            env={**os.environ, "DESPACHADOR_MOTOR": "opencode"},
            capture_output=True, text=True, check=True, timeout=15,
        )
        self.assertEqual(resultado.stdout.strip(), "claude")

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
        def api(metodo, ruta, cuerpo=None, params=None, **_):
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

    def test_rechaza_contradicciones_con_formato(self):
        for aviso in ("- CAMBIOS NECESARIOS", "Estado: CAMBIOS NECESARIOS", "> BLOQUEADO",
                      "CAMBIOS NECESARIOS — faltan pruebas", "## CAMBIOS", "1. RECHAZADO",
                      '**Veredicto:** CAMBIOS', '{"veredicto": "CAMBIOS"}'):
            with self.subTest(aviso=aviso):
                self.assertIsNone(d.veredicto_revisor(aviso + "\nAPROBADO"))

    def test_frase_con_la_subcadena_no_cuenta(self):
        self.assertIsNone(d.veredicto_revisor("No hay cambios necesarios, pero revisa esto."))
        self.assertIsNone(d.veredicto_revisor("CAMBIOS NECESARIOS: x\nAPROBADO"))

    def test_vacio(self):
        self.assertIsNone(d.veredicto_revisor("  \n"))


class TestLanzarOpencode(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ruta = Path(self.tmp.name)
        patch_logs = mock.patch.object(d, "LOGS", self.ruta / "logs")
        patch_logs.start()
        self.addCleanup(patch_logs.stop)
        self.log = self.ruta / "agente.log"
        for nombre, valor in (("diff_de_la_rama", "+linea nueva"), ("salida_tests_para_revisor", "854 passed")):
            parche = mock.patch.object(d, nombre, return_value=valor)
            setattr(self, nombre, parche.start())
            self.addCleanup(parche.stop)

    def correr_con(self, veredictos, llamadas):
        """Emite los mensajes de cada fase en el formato de OpenCode."""
        def textos():
            yield "Plan de prueba"
            for veredicto in veredictos:
                yield "Implementado"
                yield "Notas\n" + (veredicto or "")

        mensajes = textos()
        simular = self.jsonl(mensajes)

        def correr(argv, **kwargs):
            llamadas.append(argv)
            if len(llamadas) == 1 and argv[argv.index("--agent") + 1].endswith("programador"):
                next(mensajes)
            return simular(argv, **kwargs)
        return correr

    def jsonl(self, textos):
        respuestas = iter(textos)

        def correr(argv, **kwargs):
            respuesta = next(respuestas)
            eventos = [
                {"type": "text", "part": {"type": "text", "messageID": "anterior", "text": "OK"}},
                {"type": "tool_use", "part": {"type": "tool", "text": "APROBADO"}},
                {"type": "text", "part": {"type": "text", "messageID": "fin", "text": respuesta}},
                {"type": "step_finish", "part": {"messageID": "fin", "reason": "stop"}},
            ]
            for evento in eventos:
                print(json.dumps(evento), file=kwargs["stdout"])
            return ok()
        return correr

    def test_arq124_sin_fichero_de_revisor(self):
        simular = self.jsonl(["Plan", "Código", "CAMBIOS", "Corregido", "Informe\nOK"])
        salida = d.lanzar_opencode("P", self.ruta, self.log, correr=simular)
        self.assertEqual(salida["plan"], "Plan")
        self.assertEqual(salida["resumen"], "Corregido")
        self.assertEqual(salida["veredicto"], "APROBADO")
        self.assertEqual(salida["subagent_stats"]["by_type"]["revisor"], 2)

    def test_arq412_avisa_del_turno_antes_de_lanzarlo(self):
        simular, orden = self.jsonl(["Plan", "Código", "CAMBIOS", "Corregido", "OK"]), []

        def correr(argv, **kwargs):
            orden.append("lanza")
            return simular(argv, **kwargs)

        d.lanzar_opencode("P", self.ruta, self.log, correr=correr, al_empezar=lambda rol, n: orden.append((rol, n)))
        roles = ("planificador", "programador", "revisor", "programador", "revisor")
        self.assertEqual(orden, [x for n, rol in enumerate(roles, 1) for x in ((rol, n), "lanza")])

    SIN_MODELO = {"type": "error", "error": {"type": "provider.no-route", "message": "Model unavailable"}}

    def fallar_antes(self, veces, simular, eventos, llamadas):
        """Las primeras `veces` llamadas salen con código 1 tras escribir `eventos`."""
        def correr(argv, **kwargs):
            llamadas.append(argv)
            if len(llamadas) <= veces:
                for evento in eventos:
                    print(json.dumps(evento), file=kwargs["stdout"])
                return subprocess.CompletedProcess(argv, 1)
            return simular(argv, **kwargs)
        return correr

    def test_relevo_web_archiva_el_puntero_opencode(self):
        motivos = json.loads((RAIZ / "tests/fixtures/motivos_web_arq360.json").read_text())
        t = {"clave": "ARQ-0", "motor": "opencode", "modo_auto": True}
        mensaje = f"Resultado: BLOQUEADO\n{motivos['BOLO-259']}"
        with self.assertRaises(d.ErrorRelevoWeb):
            d.lanzar_opencode("P", self.ruta, self.log, correr=self.jsonl([mensaje]), ticket_auto=t)
        archivo, = (d.LOGS / "ejecuciones").glob("*/huerfana-*.json")
        self.assertFalse(archivo.with_name("incompleta.json").exists())

    def test_arranque_sin_modelo_se_repite(self):
        llamadas = []
        correr = self.fallar_antes(2, self.jsonl(["Plan", "Código", "OK"]), [self.SIN_MODELO], llamadas)
        with mock.patch.object(d.time, "sleep"), mock.patch.object(d, "log"):
            salida = d.lanzar_opencode("P", self.ruta, self.log, correr=correr)
        self.assertEqual((salida["veredicto"], len(llamadas)), ("APROBADO", 5))

    def test_validador_ignora_el_arranque_fallido_previo(self):
        veredicto = '{"escenarios": []}'
        correr = self.fallar_antes(1, self.jsonl([veredicto]), [self.SIN_MODELO], [])
        with mock.patch.object(d.time, "sleep"), mock.patch.object(d, "log"), \
                mock.patch.object(d, "preparar_config_opencode"), \
                mock.patch.object(d, "aislar_validador", side_effect=lambda argv, _: argv), \
                mock.patch.object(d.subprocess, "run", side_effect=correr):
            self.assertEqual(d.validar_con_opencode(self.ruta, "{}", self.log), veredicto)

    def test_arranque_sin_modelo_se_rinde(self):
        llamadas = []
        correr = self.fallar_antes(9, None, [self.SIN_MODELO], llamadas)
        with mock.patch.object(d.time, "sleep"), mock.patch.object(d, "log"), \
                self.assertRaisesRegex(RuntimeError, "terminó con código 1"):
            d.lanzar_opencode("P", self.ruta, self.log, correr=correr)
        self.assertEqual(len(llamadas), d.REINTENTOS_SIN_MODELO + 1)

    def test_otros_fallos_o_trabajo_empezado_no_se_repiten(self):
        for eventos in ([{"type": "error", "error": {"type": "otro"}}], [{"type": "step_start"}, self.SIN_MODELO], []):
            llamadas = []
            with self.subTest(eventos), mock.patch.object(d.time, "sleep"), mock.patch.object(d, "log"), \
                    self.assertRaisesRegex(RuntimeError, "terminó con código 1"):
                d.lanzar_opencode("P", self.ruta, self.log, correr=self.fallar_antes(9, None, eventos, llamadas))
            self.assertEqual(len(llamadas), 1)

    def test_ignora_aprobacion_previa_y_de_herramientas(self):
        with self.assertRaisesRegex(RuntimeError, "veredicto claro"):
            d.lanzar_opencode("P", self.ruta, self.log, correr=self.jsonl(["Plan", "Listo", ""]))

    def test_bloqueo_explicito_no_se_reanuda_como_aprobacion(self):
        for _ in range(2):
            with self.assertRaisesRegex(RuntimeError, "BLOQUEADO"):
                d.lanzar_opencode("P", self.ruta, self.log,
                                  correr=self.jsonl(["Plan", "Listo", "BLOQUEADO"]))

    def test_contradiccion_no_aprueba(self):
        for texto in ("CAMBIOS\nOK", "BLOQUEADO\nAPROBADO", "[GRAVE] fallo\nAPROBADO",
                      "¿APROBADO?", '{"resultado":"bloqueado"}\nOK'):
            self.assertNotEqual(d.veredicto_revisor(texto), "APROBADO")

    def test_veredicto_seguido_de_skills_o_con_prefijo(self):
        skills = "\n\nSkills usadas: docs, search-first"
        for texto, esperado in (("[GRAVE] x\n[OK] Veredicto: CAMBIOS NECESARIOS" + skills, "CAMBIOS NECESARIOS"),
                                ("[OK] bien\n**Veredicto final:** APROBADO" + skills, "APROBADO"),
                                ("[OK] bien\nAPROBADO", "APROBADO"),
                                ("[GRAVE] falla\nVeredicto: APROBADO" + skills, None),
                                ("CAMBIOS NECESARIOS\nVeredicto: APROBADO" + skills, None),
                                ("Veredicto: APROBADO\nOtra cosa" + skills, None),
                                ("Skills usadas: ninguna", None)):
            with self.subTest(texto):
                self.assertEqual(d.veredicto_revisor(texto), esperado)

    def test_correccion_externa_cierra_el_registro(self):
        salida = d.lanzar_opencode("P", self.ruta, self.log, correr=self.jsonl(["Corregido", "OK"]),
                                   fases=("programador", "revisor"), contexto_plan="Plan",
                                   contexto_hallazgos="Falta prueba")
        self.assertEqual(salida["veredicto"], "APROBADO")
        self.assertFalse(list(d.LOGS.rglob("incompleta.json")))

    def test_error_o_mensaje_truncado_no_aprueba(self):
        texto = json.dumps({"type": "text", "part": {"type": "text", "messageID": "m", "text": "OK"}})
        self.assertFalse(d.texto_final_opencode([texto]))
        with self.assertRaises(RuntimeError):
            d.texto_final_opencode([texto, '{"type":"error"}'])

    def test_rechazo_del_plan_detiene_el_programador(self):
        with self.assertRaisesRegex(RuntimeError, "RECHAZADO"):
            d.lanzar_opencode("P", self.ruta, self.log, correr=self.jsonl(["RECHAZADO: alcance"]))

    def test_bloqueo_del_programador_detiene_la_revision(self):
        with self.assertRaisesRegex(RuntimeError, "BLOQUEADO"):
            d.lanzar_opencode("P", self.ruta, self.log,
                              correr=self.jsonl(["Plan", '{"resultado":"bloqueado","motivo":"x"}']))

    def test_veredicto_previo_no_se_puede_contradecir(self):
        self.assertIsNone(d.veredicto_revisor("Veredicto: CAMBIOS NECESARIOS\nAPROBADO"))

    def test_fichero_plantado_sin_respuesta_no_aprueba(self):
        simular = self.jsonl(["Plan", "Código"])

        def correr(argv, **kwargs):
            if argv[argv.index("--agent") + 1].endswith("revisor"):
                estado = next(d.LOGS.glob("ejecuciones/*/*/estado.json"))
                estado.with_name("hallazgos.md").write_text("APROBADO")
                return ok()
            return simular(argv, **kwargs)

        with self.assertRaisesRegex(RuntimeError, "veredicto claro"):
            d.lanzar_opencode("P", self.ruta, self.log, correr=correr)

    def test_contradiccion_con_puntuacion_o_markdown(self):
        for linea in ("CAMBIOS NECESARIOS. Fallan los tests.", "**Veredicto:** CAMBIOS NECESARIOS"):
            self.assertIsNone(d.veredicto_revisor(linea + "\nAPROBADO"))

    def test_reanudar_no_concede_otras_dos_vueltas(self):
        with self.assertRaisesRegex(RuntimeError, "sigue pidiendo cambios"):
            d.lanzar_opencode("P", self.ruta, self.log, correr=self.correr_con(["CAMBIOS"] * 3, []))
        with self.assertRaisesRegex(RuntimeError, "sigue pidiendo cambios"):
            d.lanzar_opencode("P", self.ruta, self.log, correr=self.jsonl([]))

    def test_fases_explicitas_no_saltan_bloqueo(self):
        for _ in range(2):
            with self.assertRaisesRegex(RuntimeError, "BLOQUEADO"):
                d.lanzar_opencode("P", self.ruta, self.log, fases=("programador", "revisor"),
                                  contexto_plan="Plan", correr=self.jsonl(["Listo", "BLOQUEADO"] if not _ else []))

    def test_fases_explicitas_reanudan_desde_revision(self):
        with self.assertRaisesRegex(RuntimeError, "veredicto claro"):
            d.lanzar_opencode("P", self.ruta, self.log, fases=("programador", "revisor"),
                              contexto_plan="Plan", contexto_hallazgos="Fallo", correr=self.jsonl(["Listo", ""]))
        estado = json.loads(next(d.LOGS.glob("ejecuciones/*/*/estado.json")).read_text())
        self.assertEqual(estado["findings"], "Fallo")
        salida = d.lanzar_opencode("P", self.ruta, self.log, fases=("programador", "revisor"),
                                   correr=self.jsonl(["OK"]))
        self.assertEqual(salida["subagent_stats"]["by_type"], {"revisor": 1})
        self.assertEqual(salida["resumen"], "Listo")

    def test_mencion_descriptiva_no_bloquea(self):
        texto = "Se añadió una prueba para el estado BLOQUEADO"
        salida = d.lanzar_opencode("P", self.ruta, self.log, correr=self.jsonl(["Plan", texto, texto + "\nOK"]))
        self.assertEqual(salida["veredicto"], "APROBADO")

    def test_tres_fases_en_orden(self):
        ll = []
        s = d.lanzar_opencode("PROMPT", self.ruta, self.log, correr=self.correr_con(["APROBADO"], ll))
        self.assertEqual([a[a.index("--agent") + 1] for a in ll],
                         ["factory-planificador", "factory-programador", "factory-revisor"])
        for a in ll:
            self.assertEqual(a[:5], ["opencode", "run", "--auto", "--format", "json"])
            self.assertIn("--standalone", a)
            self.assertIn(d.MODELO_OPENCODE, a)
        self.assertEqual(s["subagent_stats"]["by_type"], {"planificador": 1, "programador": 1, "revisor": 1})

    def test_la_vuelta_pasa_los_hallazgos_al_programador(self):
        ll = []
        s = d.lanzar_opencode("P", self.ruta, self.log,
                              correr=self.correr_con(["CAMBIOS NECESARIOS", "APROBADO"], ll))
        progs = [a[-1] for a in ll if a[a.index("--agent") + 1] == "factory-programador"]
        self.assertEqual(len(progs), 2)
        self.assertNotIn("Hallazgos de esta ejecución", progs[0])
        self.assertIn("Hallazgos de esta ejecución", progs[1])
        self.assertEqual(s["subagent_stats"]["by_type"]["revisor"], 2)

    def test_reanuda_correccion_interrumpida_antes_de_revisar(self):
        llamadas = []
        correr = self.correr_con(["CAMBIOS NECESARIOS"], llamadas)

        def interrumpir(argv, **kwargs):
            if "Hallazgos de esta ejecución" in argv[-1]:
                raise InterruptedError()
            return correr(argv, **kwargs)

        with self.assertRaises(InterruptedError):
            d.lanzar_opencode("P", self.ruta, self.log, correr=interrumpir)
        llamadas.clear()
        d.lanzar_opencode("P", self.ruta, self.log, correr=self.correr_con(["APROBADO"], llamadas))
        self.assertEqual([a[a.index("--agent") + 1] for a in llamadas],
                         ["factory-programador", "factory-revisor"])
        self.assertIn("CAMBIOS NECESARIOS", llamadas[0][-1])

    def test_agotar_vueltas_con_cambios_pendientes_falla(self):
        ll = []
        with self.assertRaisesRegex(RuntimeError, "sigue pidiendo cambios"):
            d.lanzar_opencode("P", self.ruta, self.log,
                              correr=self.correr_con(["CAMBIOS NECESARIOS"] * 5, ll))
        self.assertEqual(sum(a[a.index("--agent") + 1].endswith("revisor") for a in ll),
                         1 + d.VUELTAS_REVISOR)

    def test_hallazgos_obsoletos_no_valen(self):
        self.hall = self.ruta / "notas" / "hallazgos.md"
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

        simular = self.correr_con(["APROBADO"], [])

        def correr(argv, **k):
            entornos.append(k["env"])
            return simular(argv, **k)
        with mock.patch.dict("os.environ", {"GH_TOKEN": "x"}):
            d.lanzar_opencode("P", self.ruta, self.log, correr=correr)
        self.assertTrue(entornos)
        for e in entornos:
            self.assertNotIn("GH_TOKEN", e)
            config = Path(e["OPENCODE_CONFIG_DIR"])
            for rol in ("planificador", "programador", "revisor"):
                generado = config / "agents" / f"factory-{rol}.md"
                self.assertEqual(generado.read_text(), (RAIZ / ".opencode" / "agent" / f"{rol}.md").read_text())


class TestLanzarAgenteElige(unittest.TestCase):
    def _t(self, ruta):
        (ruta / "scripts").mkdir()
        (ruta / "scripts" / "prompt-agente.md").write_text("{clave}")
        return {"clave": "ARQ-9", "talla": d.TALLAS["talla-s"]}

    def test_claude_no_llama_a_opencode(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict("os.environ", {"DESPACHADOR_MOTOR": "claude"}), \
                mock.patch.object(d, "exigir_guardarrailes"), mock.patch.object(d, "lanzar_opencode") as lo, \
                mock.patch.object(d, "comprobar_pytest"), \
                mock.patch.object(d.subprocess, "run", side_effect=ok) as run, \
                mock.patch.object(d, "anotar_consumo"), mock.patch.object(d, "leer_consumo", return_value=[]), \
                mock.patch.object(d, "aviso_talla"), mock.patch.object(d, "alertas_presupuesto"), \
                mock.patch.object(d, "comentar"), mock.patch.object(d, "log"):
            ruta = Path(tmp)
            res = ruta / "res.json"
            res.write_text("{}")
            with self.assertRaises(RuntimeError):  # el agente «no escribe» resultado ok: se borra y no existe
                d.lanzar_agente(self._t(ruta), ruta, res, ruta / "l.log",
                                plantilla_path=ruta / "scripts" / "prompt-agente.md")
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
                self.assertNotIn(str(res), a[0])
                return {**d.salida_opencode({"revisor": 1}), "plan": "plan de prueba",
                        "resumen": "hecho", "veredicto": "APROBADO"}
            with mock.patch.object(d, "lanzar_opencode", side_effect=escribe):
                datos = d.lanzar_agente(t, ruta, res, ruta / "l.log",
                                        plantilla_path=ruta / "scripts" / "prompt-agente.md")
            self.assertEqual(datos["resultado"], "ok")
            reg = anot.call_args[0][1]
            self.assertEqual(reg["motor"], "opencode")
            self.assertEqual(reg["coste"], 0)


class TestMotorOpencodeSinLimitesClaude(unittest.TestCase):
    """ARQ-181: con motor opencode no se aplican presupuesto, cuota ni pausa por límite de uso de Claude."""

    def correr_main(self, motor, argv=("despachador.py",), pausa_futura=False, manual=None, franja=True,
                    nitro=False, siguiente=None, procesar=None, motivos=None):
        nombres = ("cargar_token", "log", "proponer_tallas", "recoger_huerfanos", "conciliar_revisiones", "publicar_lecciones",
                   "intentar_con_opencode", "escribir_salida", "estado_presupuesto", "_marca")
        cfg = mock.MagicMock()
        cfg.pausa_sesion_interactiva = False
        with tempfile.TemporaryDirectory() as tmp:
            pausa = Path(tmp) / "pausa"
            if pausa_futura:
                pausa.write_text((d.dt.datetime.now() + d.dt.timedelta(hours=2)).isoformat())
            parches = [
                mock.patch.multiple(d, LOGS=Path(tmp), PAUSA=pausa, CONSUMO=Path(tmp) / "c.jsonl",
                                    **{n: mock.DEFAULT for n in nombres}),
                mock.patch.object(d.config_despachador, "cargar", return_value=cfg),
                mock.patch.object(d, "presupuesto_de_config"),
                mock.patch.object(d, "con_ventanas_reales"),
                mock.patch.object(d, "con_ajustes_manuales"),
                mock.patch.object(d.horarios, "en_franja", return_value=franja),
                mock.patch.object(d.horarios, "pausa_manual", return_value=manual),
                mock.patch.object(d, "ollama_responde", return_value=True),
                mock.patch.object(d, "nitro_activo", return_value=nitro),
                mock.patch.object(d, "siguiente_ticket", side_effect=siguiente or (lambda *a, **k: None)),
                mock.patch.object(d.sys, "argv", list(argv)),
                mock.patch.dict("os.environ", {"DESPACHADOR_MOTOR": motor}),
            ]
            if procesar is not None:
                parches.append(mock.patch.object(d, "procesar_ticket", side_effect=procesar))
            if motivos is not None:
                parches.append(mock.patch.object(d, "motivo_de_pausa", side_effect=motivos))
            with contextlib.ExitStack() as pila:
                m = pila.enter_context(parches[0])
                for p in parches[1:]:
                    valor = pila.enter_context(p)
                    if getattr(p, "attribute", None):
                        m[p.attribute] = valor
                codigo = d.main()
        return codigo, m

    def logs(self, m):
        return " ".join(str(c) for c in m["log"].call_args_list)

    def test_helper(self):
        self.assertTrue(d.sin_limites_claude({"DESPACHADOR_MOTOR": "opencode"}))
        self.assertFalse(d.sin_limites_claude({}))
        self.assertRaises(ValueError, d.sin_limites_claude, {"DESPACHADOR_MOTOR": "gpt"})

    def test_opencode_ignora_presupuesto(self):
        codigo, m = self.correr_main("opencode", argv=("despachador.py", "--simular"))
        self.assertEqual(codigo, 0)
        kw = m["siguiente_ticket"].call_args.kwargs
        self.assertTrue(kw["sin_cuota_claude"])
        self.assertFalse(kw["nitro"])  # no es Nitro: el corte por fallos sigue
        self.assertIn("ignoro presupuesto y cuota de Claude", self.logs(m))

    def test_claude_respeta_presupuesto(self):
        codigo, m = self.correr_main("claude", argv=("despachador.py", "--simular"))
        self.assertFalse(m["siguiente_ticket"].call_args.kwargs["nitro"])
        self.assertFalse(m["siguiente_ticket"].call_args.kwargs["sin_cuota_claude"])
        self.assertNotIn("cuota de Claude", self.logs(m))

    def test_opencode_ignora_pausa_por_limite(self):
        codigo, m = self.correr_main("opencode", pausa_futura=True)
        self.assertEqual(codigo, 0)
        m["intentar_con_opencode"].assert_not_called()
        m["siguiente_ticket"].assert_called_once()
        self.assertIn("ignoro la pausa por límite de uso de Claude", self.logs(m))
        self.assertNotIn("En pausa por límite de uso", self.logs(m))

    def test_claude_con_pausa_por_limite_va_a_alternativa(self):
        codigo, m = self.correr_main("claude", pausa_futura=True)
        m["intentar_con_opencode"].assert_called_once()
        m["siguiente_ticket"].assert_not_called()
        self.assertIn("En pausa por límite de uso", self.logs(m))

    def test_opencode_respeta_pausa_manual(self):
        _, m = self.correr_main("opencode", manual=d.dt.datetime(2030, 1, 1))
        m["siguiente_ticket"].assert_not_called()

    def test_opencode_respeta_franja(self):
        _, m = self.correr_main("opencode", franja=False, pausa_futura=True)
        m["siguiente_ticket"].assert_not_called()
        m["intentar_con_opencode"].assert_not_called()

    def _encadenado(self, motor):
        t = {"clave": "ARQ-9", "tipo": "Tarea", "talla": d.TALLAS["talla-s"], "resumen": "x"}
        siguientes = iter([t, None])
        motivos = mock.MagicMock(side_effect=lambda *a, **k: "")
        _, m = self.correr_main(motor, siguiente=lambda *a, **k: next(siguientes),
                                procesar=lambda *a, **k: (0, True), motivos=motivos)
        return m

    def test_encadenado_opencode_sin_limite_ni_presupuesto(self):
        m = self._encadenado("opencode")
        self.assertFalse(m["motivo_de_pausa"].call_args_list[-1].kwargs["con_limite"])
        self.assertTrue(m["siguiente_ticket"].call_args_list[-1].kwargs["sin_cuota_claude"])
        self.assertFalse(m["siguiente_ticket"].call_args_list[-1].kwargs["nitro"])

    def test_encadenado_claude_con_limite(self):
        m = self._encadenado("claude")
        self.assertTrue(m["motivo_de_pausa"].call_args_list[-1].kwargs["con_limite"])
        self.assertFalse(m["siguiente_ticket"].call_args_list[-1].kwargs["sin_cuota_claude"])


def registro(ahora, minutos, resultado="ok"):
    """Registro de consumo de hace «minutos» con coste alto (agota cualquier presupuesto)."""
    return {"inicio": (ahora - d.dt.timedelta(minutes=minutos)).isoformat(), "talla": "S",
            "coste": 5.0, "resultado": resultado, "clave": "ARQ-1"}


class TestCabeSinCuotaClaude(unittest.TestCase):
    """ARQ-181: sin_cuota_claude se salta cuota y presupuesto, pero no el corte por fallos."""
    AHORA = d.dt.datetime(2026, 12, 14, 12, 0)
    AGOTADO = d.Presupuesto(dia=0.01, semana=0.01, ventana_5h=0.01, cuota_sesion_pct=99, cuota_semana_pct=99)

    def reg(self, minutos, resultado="ok"):
        return registro(self.AHORA, minutos, resultado)

    def test_salta_cuota_presupuesto_y_descanso_normal(self):
        talla = d.TALLAS["talla-s"]
        registros = [self.reg(1)]  # dentro del descanso normal y con todo gastado
        self.assertFalse(d.cabe(talla, registros, self.AHORA, self.AGOTADO)[0])
        self.assertEqual(d.cabe(talla, registros, self.AHORA, self.AGOTADO, sin_cuota_claude=True), (True, "ok"))

    def test_mantiene_corte_por_fallos(self):
        registros = [self.reg(m, "fallo") for m in (30, 20, 10)]
        ok, motivo = d.cabe(d.TALLAS["talla-s"], registros, self.AHORA, d.Presupuesto(), sin_cuota_claude=True)
        self.assertFalse(ok)
        self.assertIn("corte por fallos", motivo)
        self.assertTrue(motivo.startswith(d.MOTIVO_DESCANSO))

    def test_mantiene_descanso_tras_fallo(self):
        ok, motivo = d.cabe(d.TALLAS["talla-s"], [self.reg(1, "fallo")], self.AHORA, d.Presupuesto(),
                            sin_cuota_claude=True)
        self.assertFalse(ok)
        self.assertIn("tras fallo", motivo)


class TestColaRealSinCuota(unittest.TestCase):
    """ARQ-181: siguiente_ticket, elegibles_para_motor y cabe reales; solo se simula Jira."""
    AHORA = TestCabeSinCuotaClaude.AHORA
    AGOTADO = TestCabeSinCuotaClaude.AGOTADO
    COLA = {"ARQ-1": ["talla-m", d.ETIQUETA_SPEC_OK], "ARQ-2": ["talla-s", d.ETIQUETA_SPEC_OK]}

    def elegir(self, motor, registros=()):
        jira = TestColaConOpencode._api(None, self.COLA)

        def api(metodo, ruta, cuerpo=None, params=None, **_):
            return {"accountId": "bot"} if ruta.endswith("/myself") else jira(metodo, ruta, cuerpo, params)
        with mock.patch.object(d, "api", api), mock.patch.object(d, "log"), \
                mock.patch.object(d, "filtrar_main_en_rojo", lambda c: c), \
                mock.patch.dict("os.environ", {"DESPACHADOR_MOTOR": motor}):
            t = d.siguiente_ticket(list(registros), self.AGOTADO, self.AHORA, exigir_spec=True,
                                   sin_cuota_claude=d.sin_limites_claude({"DESPACHADOR_MOTOR": motor}))
        return t and t["clave"]

    def test_opencode_elige_la_talla_s(self):
        self.assertEqual(self.elegir("opencode"), "ARQ-2")

    def test_claude_no_elige_ninguno(self):
        self.assertIsNone(self.elegir("claude"))

    def test_opencode_con_tres_fallos_seguidos_no_elige(self):
        fallos = [registro(self.AHORA, m, "fallo") for m in (30, 20, 10)]
        self.assertIsNone(self.elegir("opencode", fallos))


class TestResolverMotor(unittest.TestCase):
    """ARQ-182: precedencia DESPACHADOR_MOTOR > logs/motor > claude."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.ruta = Path(self._tmp.name) / "motor"

    def tearDown(self):
        self._tmp.cleanup()

    def test_sin_fichero_ni_variable_es_claude(self):
        self.assertEqual(d.resolver_motor({}, self.ruta), "claude")

    def test_fichero_opencode(self):
        self.ruta.write_text("opencode\n")
        self.assertEqual(d.resolver_motor({}, self.ruta), "opencode")
        self.assertEqual(d.resolver_motor({"DESPACHADOR_MOTOR": ""}, self.ruta), "opencode")

    def test_fichero_vacio_es_claude(self):
        self.ruta.write_text("  \n")
        self.assertEqual(d.resolver_motor({}, self.ruta), "claude")

    def test_la_variable_manda(self):
        self.ruta.write_text("opencode")
        self.assertEqual(d.resolver_motor({"DESPACHADOR_MOTOR": "claude"}, self.ruta), "claude")
        self.ruta.write_text("claude")
        self.assertEqual(d.resolver_motor({"DESPACHADOR_MOTOR": "opencode"}, self.ruta), "opencode")

    def test_fichero_desconocido_falla(self):
        self.ruta.write_text("gpt")
        with self.assertRaises(ValueError) as e:
            d.resolver_motor({}, self.ruta)
        self.assertIn("logs/motor", str(e.exception))

    def test_motor_efectivo_para_estado(self):
        with mock.patch.object(d, "MOTOR", self.ruta):
            self.assertEqual(d.motor_efectivo({}), "claude")
            self.ruta.write_text("gpt")
            self.assertIn("no válido", d.motor_efectivo({}))
            self.assertEqual(d.motor_efectivo({"DESPACHADOR_MOTOR": "opencode"}), "opencode")

    def test_variable_desconocida_sigue_fallando(self):
        with self.assertRaises(ValueError):
            d.resolver_motor({"DESPACHADOR_MOTOR": "gpt"}, self.ruta)


class TestMainConLogsMotor(unittest.TestCase):
    """ARQ-182: main() resuelve el motor una vez al principio de la pasada."""

    def correr(self, contenido, extra=None):
        nombres = ("cargar_token", "log", "proponer_tallas", "recoger_huerfanos", "conciliar_revisiones", "publicar_lecciones",
                   "intentar_con_opencode", "escribir_salida", "estado_presupuesto", "_marca")
        cfg = mock.MagicMock()
        cfg.pausa_sesion_interactiva = False
        visto = {}

        def siguiente(*a, **k):
            visto["motor"] = d.os.environ.get("DESPACHADOR_MOTOR")
            return None

        entorno = {k: v for k, v in d.os.environ.items() if k != "DESPACHADOR_MOTOR"}
        entorno.update(extra or {})
        with tempfile.TemporaryDirectory() as tmp:
            motor = Path(tmp) / "motor"
            motor.write_text(contenido)
            with mock.patch.multiple(d, LOGS=Path(tmp), PAUSA=Path(tmp) / "pausa", MOTOR=motor,
                                     CONSUMO=Path(tmp) / "c.jsonl", **{n: mock.DEFAULT for n in nombres}) as m, \
                    mock.patch.object(d.config_despachador, "cargar", return_value=cfg), \
                    mock.patch.object(d, "presupuesto_de_config"), \
                    mock.patch.object(d, "con_ventanas_reales"), \
                    mock.patch.object(d, "con_ajustes_manuales"), \
                    mock.patch.object(d.horarios, "en_franja", return_value=True), \
                    mock.patch.object(d.horarios, "pausa_manual", return_value=None), \
                    mock.patch.object(d, "ollama_responde", return_value=True), \
                    mock.patch.object(d, "nitro_activo", return_value=False), \
                    mock.patch.object(d, "siguiente_ticket", side_effect=siguiente) as sig, \
                    mock.patch.object(d.sys, "argv", ["despachador.py", "--simular"]), \
                    mock.patch.dict("os.environ", entorno, clear=True):
                codigo = d.main()
        return codigo, m, sig, visto

    def test_fichero_invalido_no_arranca(self):
        codigo, m, sig, _ = self.correr("gpt")
        self.assertEqual(codigo, 1)
        sig.assert_not_called()
        self.assertIn("logs/motor", " ".join(str(c) for c in m["log"].call_args_list))
        self.assertEqual(m["_marca"].call_args.args[0], "error")

    def test_variable_en_blanco_cuenta_como_no_definida(self):
        codigo, _, _, visto = self.correr("opencode", {"DESPACHADOR_MOTOR": "  "})
        self.assertEqual(codigo, 0)
        self.assertEqual(visto["motor"], "opencode")

    def test_fichero_opencode_se_exporta_al_entorno(self):
        codigo, m, sig, visto = self.correr("opencode\n")
        self.assertEqual(codigo, 0)
        self.assertEqual(visto["motor"], "opencode")
        self.assertIn("Motor: opencode", " ".join(str(c) for c in m["log"].call_args_list))

    def test_sin_fichero_sigue_con_claude(self):
        codigo, _, _, visto = self.correr("")
        self.assertEqual(codigo, 0)
        self.assertIn(visto["motor"], (None, "claude"))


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
                                             ["src/a.py"]), ["notas/p.md", "VERSION", "src/c.py"])

    def test_cola_solo_opencode(self):
        def api(metodo, ruta, cuerpo=None, params=None, **_):
            if ruta.endswith("/search/jql"):
                return {"issues": [
                    {"key": "ARQ-1", "fields": {"labels": ["talla-s"], "issuelinks": [], "description": DESC}},
                    {"key": "ARQ-2", "fields": {"labels": ["talla-s", "motor-opencode"], "issuelinks": [], "description": DESC}},
                    {"key": "ARQ-3", "fields": {"labels": ["talla-m", "motor-opencode"], "issuelinks": [], "description": DESC}}]}
            return {"fields": {"summary": "x", "issuetype": {"name": "Tarea"}, "comment": {"comments": []}}}
        with mock.patch.object(d, "api", api), mock.patch.object(d, "log"):
            self.assertEqual(d.siguiente_ticket(solo_opencode=True)["clave"], "ARQ-2")

    def test_pr_publica_revision_local_atada_al_sha(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "VERSION").write_text("1.0.0\n")
            llamadas = []
            sha = "a" * 40

            def sh(*args, **kwargs):
                llamadas.append(args)
                if args[:3] == ("git", "rev-parse", "HEAD"):
                    return sha
                if args[:3] == ("gh", "pr", "create"):
                    return "https://pr"
                return ""

            with mock.patch.object(d, "sh", sh):
                v, url = d.publicar_pr_abierto(
                    {"clave": "ARQ-9", "tipo": "Tarea", "resumen": "r"}, Path(tmp), "rama",
                    {"veredicto": "APROBADO", "resumen": "Sin hallazgos."},
                )
            self.assertEqual(url, "https://pr")
            comentario = next(a for a in llamadas if a[:3] == ("gh", "pr", "comment"))
            body = comentario[comentario.index("--body") + 1]
            self.assertIn(f"<!-- revision-opencode sha={sha} -->", body)
            self.assertIn("Veredicto: APROBADO", body)
