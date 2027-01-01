"""ARQ-423: un límite en Auto no desperdicia el turno de los demás motores."""
import datetime as dt
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.test_despachador import d


class TestRelevoLimite(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.logs = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.config = SimpleNamespace(modelo="sonnet", tallas={}, notificar=False,
                                      aceptar_talla_auto=False, motores_auto=["codex", "claude"])
        self.stack.enter_context(mock.patch.multiple(
            d, LOGS=self.logs, PAUSA=self.logs / "pausa-hasta", LIMITE_USO=self.logs / "limite.json",
            CONSUMO=self.logs / "consumo.jsonl", cargar_config=mock.Mock(return_value=self.config),
            log=mock.Mock(), anotar_estado=mock.Mock(), jira=mock.Mock(), claude_vetado=mock.Mock(return_value=False)))
        self.stack.enter_context(mock.patch("informe_consumo.notificar"))

    def ticket(self, motor, **extra):
        return {"clave": "ARQ-1", "motor": motor, "modo_auto": True,
                "resumen": "prueba", "tipo": "Task", "talla": d.TALLAS["talla-s"], **extra}

    def limite(self, motor, hasta=None):
        e = d.ErrorLimiteUso("usage_limit_reached", hasta or dt.datetime.now() + dt.timedelta(hours=1))
        e.motor = motor
        return e

    def dobles_ticket(self, e):
        dobles = {n: mock.DEFAULT for n in (
            "aplicar_enrutado_coste", "preflight_ticket_motor", "anotar_presupuesto", "_marca", "_traza",
            "proponer_division", "cerrar_turno_reintento", "anotar_resultado", "anotar_coste_real", "_cerrar_gasto",
            "limpiar", "continuar_pr_si_hay", "exigir_guardarrailes", "contexto_jira", "prompt_refinado")}
        dobles.update({n: mock.Mock(return_value=False) for n in
                       ("cerrar_si_ya_fusionado", "falta_aprobacion", "cortar_reintentos")})
        dobles.update({n: mock.Mock(return_value=None) for n in
                       ("_traza_iniciar", "reintento_de", "_reanudar_trabajo")})
        dobles.update(reclamar_seguro=mock.Mock(return_value=True),
                      preparar_worktree=mock.Mock(return_value=(self.logs, "rama")),
                      motor_fuera=mock.Mock(return_value=""),
                      preparar_motor_auto=mock.Mock(return_value=(d.Presupuesto(), "")),
                      lanzar_agente=mock.Mock(side_effect=e), _ejecutar_motor=mock.Mock(side_effect=e),
                      ruta_resultado=mock.Mock(return_value=self.logs / "resultado.json"),
                      nitro_activo=mock.Mock(return_value=False), presupuesto_de_config=mock.Mock(return_value=d.Presupuesto()))
        return mock.patch.multiple(d, **dobles)

    def test_limite_en_implementacion_auto_conserva_afinidad_y_permite_otro_ticket(self):
        for motor in ("codex", "claude", "opencode"):
            with self.subTest(motor=motor), self.dobles_ticket(self.limite(motor)):
                t = self.ticket(motor)
                self.assertEqual(d.procesar_ticket(t, self.config, []), (0, True))
                self.assertTrue(t["relevo_limite"])
                self.assertTrue(d.en_pausa_o_vetado(motor, dt.datetime.now()))
                self.assertEqual(d.ruta_motor_ticket(t["clave"]).read_text(), motor)
                d.jira.assert_called_with("issue", "move", t["clave"], d.T_POR_HACER)
                d.anotar_resultado.assert_called_once_with(t, "limite", False, [], "")
                d.limpiar.assert_called_once_with(t, self.logs, "rama", rescatar=True)

    def test_refinado_sin_reclamar_puede_encadenar(self):
        t = self.ticket("codex", refinar=True)
        with self.dobles_ticket(self.limite("codex")):
            self.assertEqual(d.procesar_ticket(t, self.config, []), (0, True))
            self.assertTrue(t["relevo_limite"])
            d.reclamar_seguro.assert_not_called()
            d.jira.assert_not_called()

    def test_relevo_se_detiene_si_jira_falla_o_el_modo_es_fijo(self):
        for auto, falla in ((True, True), (False, False)):
            with self.subTest(auto=auto, falla=falla), self.dobles_ticket(self.limite("codex")):
                t = self.ticket("codex", modo_auto=auto)
                d.jira.side_effect = RuntimeError("Jira no confirma") if falla else None
                self.assertEqual(d.procesar_ticket(t, self.config, []), (0, False))
                self.assertNotIn("relevo_limite", t)

    def test_relevo_denegado_si_motor_incierto_pausa_vencida_o_pr_iniciado(self):
        futuro = dt.datetime.now() + dt.timedelta(hours=1)
        d.ruta_pausa_motor("codex").write_text(futuro.isoformat())
        for extra in ({"motor": "claude"}, {"publicacion_iniciada": True}, {"pr_abierto": ("url", "rama")},
                      {"url_pr": "url"}, {"pr_fusionado": True}):
            with self.subTest(extra=extra):
                t = self.ticket("codex", **extra) if "motor" not in extra else self.ticket(extra["motor"])
                self.assertFalse(d.relevo_tras_limite(t, self.limite("codex"), True))
                self.assertNotIn("relevo_limite", t)
        d.ruta_pausa_motor("codex").write_text((dt.datetime.now() - dt.timedelta(minutes=1)).isoformat())
        self.assertFalse(d.relevo_tras_limite(self.ticket("codex"), self.limite("codex"), True))
        d.ruta_pausa_motor("codex").unlink()
        self.assertFalse(d.relevo_tras_limite(self.ticket("codex"), self.limite("codex"), True))

    def test_veto_de_claude_tiene_que_seguir_vigente(self):
        t = self.ticket("claude")
        e = d.ErrorVetoClaude()
        self.assertTrue(d.soltar_por_limite(t, e, mover=False))
        self.assertFalse(d.relevo_tras_limite(t, e, True))
        d.claude_vetado.return_value = True
        self.assertTrue(d.relevo_tras_limite(t, e, True))
        self.assertFalse(d.PAUSA.exists())

    def test_limite_en_publicacion_no_permite_encadenar(self):
        t = self.ticket("codex")
        e = self.limite("codex")
        with self.dobles_ticket(e), mock.patch.multiple(
            d, lanzar_agente=mock.Mock(return_value={}), _traza_datos=mock.Mock(), _traza_commits=mock.Mock(),
            verificar_con_correccion=mock.Mock(), validar_con_correccion=mock.Mock(), publicar=mock.Mock(side_effect=e)
        ):
            self.assertEqual(d.procesar_ticket(t, self.config, []), (0, False))
            self.assertTrue(t["publicacion_iniciada"])
            self.assertNotIn("relevo_limite", t)

    def test_pasada_reelige_otro_ticket_y_motor_tras_limite_y_respeta_frenos(self):
        for primero, refinar, freno in (("codex", False, ""), ("claude", True, ""),
                                        ("codex", True, "pausa manual"), ("claude", False, "freno global"),
                                        ("codex", False, "sin motores")):
            with self.subTest(primero=primero, refinar=refinar, freno=freno):
                for motor in ("codex", "claude"):
                    d.ruta_pausa_motor(motor).unlink(missing_ok=True)
                segundo = "claude" if primero == "codex" else "codex"
                self.config.motores_auto = [primero, segundo]
                t, otro = self.ticket(primero, refinar=refinar), self.ticket(segundo, clave="ARQ-2")
                ejecuciones, selecciones = [], []
                real_procesar = d.procesar_ticket

                def procesar(ticket, config, registros):
                    ejecuciones.append((ticket["clave"], ticket["motor"]))
                    return real_procesar(ticket, config, registros) if ticket is t else (0, False)

                def preparar(motor, presupuesto, ahora, nitro=False):
                    fuera = d.en_pausa_o_vetado(motor, ahora) or (freno == "sin motores" and bool(ejecuciones))
                    return presupuesto, "no disponible" if fuera else ""

                def siguiente(*args, motor, excluidos, **kwargs):
                    selecciones.append((motor, excluidos))
                    return t if not ejecuciones else otro

                dobles_pasada = {n: mock.DEFAULT for n in (
                    "_resolver_gasto_humano", "avisar_runtime_descartado", "refrescar_cuota_claude", "cargar_token",
                    "resolver_atascos", "recoger_huerfanos", "conciliar_revisiones", "atender_prs_abiertos",
                    "liberar_fallos_validacion", "revisar_senales", "vigilar_atascos", "publicar_lecciones", "proponer_tallas")}
                p = d.Presupuesto()
                dobles_pasada.update(atender_innovacion_github=mock.Mock(return_value=None),
                    resolver_motor=mock.Mock(return_value=d.MODO_AUTO), con_cuota_codex=mock.Mock(return_value=p),
                    con_ventanas_reales=mock.Mock(return_value=p), con_ajustes_manuales=mock.Mock(return_value=p),
                    motivo_de_pausa=mock.Mock(side_effect=lambda *a, **k: freno if freno == "pausa manual" and ejecuciones else ""),
                    freno_motor=mock.Mock(side_effect=lambda *a: freno if freno == "freno global" and ejecuciones else ""),
                    freno_pr_abiertos=mock.Mock(return_value=""), diagnosticar_fallos=mock.Mock(return_value=True),
                    desviar_a_opencode=mock.Mock(return_value=None), preparar_motor_auto=preparar, procesar_ticket=procesar,
                    orden_auto=mock.Mock(return_value=(self.config.motores_auto, p)), motores_frenados=mock.Mock(return_value={}),
                    _issues_pendientes=mock.Mock(return_value=[]), siguiente_ticket=siguiente,
                    opencode_frenado=mock.Mock(return_value=False))
                with self.dobles_ticket(self.limite(primero)), mock.patch.multiple(d, **dobles_pasada), \
                        mock.patch.object(d.sys, "argv", ["despachador"]), mock.patch.dict(d.os.environ):
                    ahora = dt.datetime.now()
                    self.assertEqual(d._pasada_con_cerrojo(ahora.astimezone(), ahora, 0), 0)
                if freno:
                    self.assertEqual(ejecuciones, [("ARQ-1", primero)])
                else:
                    self.assertEqual(ejecuciones, [("ARQ-1", primero), ("ARQ-2", segundo)])
                    self.assertEqual(selecciones[-1], (segundo, frozenset({"ARQ-1"})))
