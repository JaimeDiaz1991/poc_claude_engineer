"""ARQ-227: el fallo del motor no es fallo del ticket y dos seguidos paran el despachador. Sin red ni Jira."""
import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))
import despachador as d  # noqa: E402


def reg(n, causa="motor", resultado="fallo", clave="ARQ-1", **extra):
    return {"inicio": f"2026-12-0{n}T10:00:00", "clave": clave, "talla": "S", "coste": 0.0,
            "resultado": resultado, "causa_fallo": causa, **extra}


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.logs = Path(tmp.name)
        self.consumo = self.logs / "consumo.jsonl"
        self.consumo.write_text("")
        self.jira, self.bloquear = mock.Mock(), mock.Mock()
        self.parchear(LOGS=self.logs, CONSUMO=self.consumo, jira=self.jira, bloquear=self.bloquear,
                      comentar_info=mock.Mock(), anotar_estado=mock.Mock())

    def parchear(self, **valores):
        for nombre, valor in valores.items():
            p = mock.patch.object(d, nombre, valor)
            p.start()
            self.addCleanup(p.stop)


class TestProcesar(Base):
    def setUp(self):
        super().setUp()
        self.talla = d.TALLAS["talla-s"]
        self.preflight, self.worktree = mock.Mock(), mock.Mock()
        self.retro = mock.Mock()
        self.parchear(preflight_ticket_motor=self.preflight, preparar_worktree=self.worktree,
                      reclamar_seguro=mock.Mock(return_value=True), anotar_presupuesto=mock.Mock(),
                      aplicar_enrutado_coste=mock.Mock(), _traza_iniciar=mock.Mock(return_value=None),
                      reintento_de=mock.Mock(return_value=None), cerrar_turno_reintento=mock.Mock(),
                      _reanudar_trabajo=mock.Mock(return_value=None), anotar_coste_real=mock.Mock(),
                      _cerrar_gasto=mock.Mock(), retrospectiva_de_fallo=self.retro,
                      _traza_datos=mock.Mock(), _traza_datos_publicados=mock.Mock(return_value={}))

    def procesar(self):
        t = {"clave": "ARQ-1", "resumen": "x", "talla": self.talla}
        salida = d.procesar_ticket(t, mock.Mock(modelo="m", tallas={}), [])
        return salida, d.leer_consumo(self.consumo)

    def comprobar_motor(self, registros):
        self.assertEqual([(r["resultado"], r["causa_fallo"]) for r in registros], [("fallo", "motor")])
        self.assertEqual(d.racha_del_ticket(registros, "ARQ-1"), [])

    def test_error_de_registro_anota_motor_y_no_bloquea(self):
        self.worktree.side_effect = d.traspasos.ErrorRegistro("registro incompleto")
        _, registros = self.procesar()
        self.comprobar_motor(registros)
        self.bloquear.assert_not_called()
        self.retro.assert_not_called()
        self.jira.assert_called_once_with("issue", "move", "ARQ-1", d.T_POR_HACER)

    def test_fallo_del_worktree_antes_de_lanzar_es_del_motor(self):
        self.worktree.side_effect = RuntimeError("falló `git worktree add`")
        _, registros = self.procesar()
        self.comprobar_motor(registros)
        self.bloquear.assert_not_called()

    def test_fallo_del_rescate_bloquea_al_primer_intento(self):
        motivo = "No pude guardar el checkpoint en rescate/"
        self.worktree.side_effect = d.ErrorRescateCheckpoint(motivo)
        borrar = mock.Mock()
        self.parchear(borrar_trabajo_tope=borrar)

        salida, _ = self.procesar()

        self.assertEqual(salida, (1, True))
        self.assertEqual(d._cerrar_gasto.call_args.args[-1], "registro")
        self.bloquear.assert_called_once()
        self.assertEqual(self.bloquear.call_args.args[1], motivo)
        self.jira.assert_not_called()
        self.retro.assert_not_called()
        borrar.assert_not_called()

    def test_preflight_anota_motor_sin_tocar_jira(self):
        self.preflight.side_effect = d.contrato_motores.ErrorPreflightMotor("sin CLI")
        salida, registros = self.procesar()
        self.assertEqual(salida, (0, False))
        self.comprobar_motor(registros)
        self.jira.assert_not_called()

    def test_tercer_fallo_de_motor_del_mismo_ticket_bloquea(self):
        self.consumo.write_text("".join(json.dumps(reg(n, devuelto_motor=True)) + "\n" for n in (1, 2)))
        self.worktree.side_effect = d.traspasos.ErrorRegistro("otra vez")
        self.procesar()
        self.bloquear.assert_called_once()


    def test_refinado_anota_motor_y_no_bloquea(self):
        self.worktree.side_effect = RuntimeError("falló `git worktree add`")
        t = {"clave": "ARQ-1", "talla": self.talla, "refinar": True}
        with mock.patch.object(d, "limpiar"):
            self.assertEqual(d.refinar_ticket(t, self.logs / "a.log", self.logs / "r.json"), (1, True))
        self.comprobar_motor(d.leer_consumo(self.consumo))
        self.bloquear.assert_not_called()

    def test_preflight_sin_sesion_no_reclama_ni_activa_freno(self):
        self.preflight.side_effect = d.ErrorAutenticacionClaude(d._SESION_CLAUDE)
        salida, registros = self.procesar()
        self.assertEqual(salida, (0, True))
        self.comprobar_motor(registros)
        self.assertTrue(registros[0]["fallo_autenticacion"])
        self.assertEqual(d.freno_motor(registros * 3), "")
        self.assertEqual(d.espera_por_fallos(registros, d.Presupuesto()), ("", None))
        self.jira.assert_not_called()
        self.bloquear.assert_not_called()

    def test_devuelve_por_autenticacion_sin_limite_de_reintentos(self):
        self.consumo.write_text("".join(json.dumps(reg(n, devuelto_motor=True)) + "\n" for n in (1, 2)))
        self.worktree.side_effect = d.ErrorAutenticacionClaude(d._SESION_CLAUDE)
        salida, registros = self.procesar()
        self.assertEqual(salida, (0, True))
        self.assertTrue(registros[-1]["fallo_autenticacion"])
        self.jira.assert_called_once_with("issue", "move", "ARQ-1", d.T_POR_HACER)
        d.cerrar_turno_reintento.assert_called_once_with("ARQ-1", sin_contar=True)
        self.bloquear.assert_not_called()
        self.retro.assert_not_called()

    def test_retrospectiva_que_pierde_sesion_devuelve_el_ticket(self):
        traza = mock.Mock(side_effect=RuntimeError("fallo tras reclamar"))
        self.worktree.return_value = (self.logs, "ARQ-1-prueba")
        self.retro.side_effect = d.ErrorAutenticacionClaude(d._SESION_CLAUDE)
        self.parchear(_traza=traza, limpiar=mock.Mock())
        salida, registros = self.procesar()
        self.assertEqual(salida, (0, True))
        self.comprobar_motor(registros)
        self.assertTrue(registros[-1]["fallo_autenticacion"])
        self.jira.assert_called_once_with("issue", "move", "ARQ-1", d.T_POR_HACER)
        self.bloquear.assert_not_called()

    def test_refinado_sin_sesion_sigue_pendiente_sin_editar_jira(self):
        self.worktree.side_effect = d.ErrorAutenticacionClaude(d._SESION_CLAUDE)
        t = {"clave": "ARQ-1", "talla": self.talla, "refinar": True}
        self.assertEqual(d.refinar_ticket(t, self.logs / "a.log", self.logs / "r.json"), (0, True))
        registros = d.leer_consumo(self.consumo)
        self.comprobar_motor(registros)
        self.assertTrue(registros[-1]["fallo_autenticacion"])
        self.jira.assert_not_called()
        self.bloquear.assert_not_called()

    def test_opencode_anota_motor_sin_bloquear_ni_descartar(self):
        self.worktree.side_effect = d.traspasos.ErrorRegistro("registro incompleto")
        ticket = {"clave": "ARQ-1", "resumen": "x", "talla": self.talla}
        adaptador = mock.Mock()
        adaptador.diagnosticar.return_value = d.contrato_motores.DiagnosticoMotor(True, "ok")
        descartar = mock.Mock()
        with mock.patch.dict(d.ADAPTADORES_EJECUCION, {"legacy-opencode": adaptador}), \
                mock.patch.object(d.contrato_motores, "preflight"), \
                mock.patch.object(d, "siguiente_ticket", return_value=ticket), \
                mock.patch.object(d, "descartar_opencode", descartar):
            self.assertEqual(d.intentar_con_opencode(mock.Mock(modelo="m"), [], dt.datetime(2026, 12, 1)), 0)
        self.comprobar_motor(d.leer_consumo(self.consumo))
        self.bloquear.assert_not_called()
        descartar.assert_not_called()


class TestFreno(Base):
    def test_dos_fallos_de_motor_paran(self):
        self.assertEqual(d.freno_motor([reg(1)]), "")
        motivo = d.freno_motor([reg(1), reg(2, clave="ARQ-2", detalle_motor="registro roto")])
        self.assertIn("registro roto", motivo)
        self.assertEqual(d.freno_motor([reg(1), reg(2, None, "ok"), reg(3)]), "")

    def test_reanudar_rearma(self):
        (self.logs / "motor-rearme").write_text("2026-12-02T10:00:00")
        self.assertEqual(d.freno_motor([reg(1), reg(2), reg(3)]), "")

    def test_los_fallos_de_ticket_conservan_descanso_y_corte(self):
        registros = [reg(n, "verificacion") for n in (1, 2, 3)]
        self.assertEqual(d.freno_motor(registros), "")
        self.assertEqual(len(d.racha_del_ticket(registros, "ARQ-1")), 3)
        motivo, hasta = d.espera_por_fallos(registros, d.Presupuesto())
        self.assertIn("corte por fallos", motivo)
        self.assertEqual(hasta, dt.datetime(2026, 12, 3, 10) + dt.timedelta(seconds=d.PAUSA_POR_FALLOS))

    def test_la_pausa_del_piloto_no_se_extiende_por_aplazamientos(self):
        registros = [
            {"inicio": "2026-12-26T10:42:57", "resultado": "fallo"},
            {"inicio": "2026-12-26T10:44:28", "resultado": "fallo"},
            {"inicio": "2026-12-26T10:46:34", "resultado": "fallo"},
            {"inicio": "2026-12-26T11:51:37", "resultado": "espera"},
            {"inicio": "2026-12-26T11:54:53", "resultado": "espera"},
        ]
        _, hasta = d.espera_por_fallos(registros, d.Presupuesto())
        self.assertEqual(hasta, dt.datetime(2026, 12, 26, 11, 46, 34))

    def test_parado_no_coge_tickets_y_lo_dice_en_latido(self):
        self.consumo.write_text("".join(json.dumps(reg(n)) + "\n" for n in (1, 2)))
        siguiente = mock.Mock()
        self.parchear(siguiente_ticket=siguiente, intentar_con_opencode=siguiente, LATIDO=self.logs / "latido.json",
                      PAUSA=self.logs / "pausa-hasta", cargar_token=mock.Mock(), recoger_huerfanos=mock.Mock(),
                      conciliar_revisiones=mock.Mock(), liberar_fallos_validacion=mock.Mock(),
                      revisar_senales=mock.Mock(), publicar_lecciones=mock.Mock(), _resolver_gasto_humano=mock.Mock(),
                      motivo_de_pausa=mock.Mock(return_value=""), con_cuota_codex=lambda p: p,
                      resolver_motor=mock.Mock(return_value="claude"), log=mock.Mock())
        with mock.patch.object(d.contrato_motores, "preflight"), mock.patch.object(sys, "argv", ["despachador"]), \
                mock.patch.dict(d.os.environ, {"DESPACHADOR_MOTOR": "claude"}), \
                mock.patch.object(__import__("informe_consumo"),
                                  "notificar"):
            self.assertEqual(d.main_con_latido(), 0)
        siguiente.assert_not_called()
        latido = json.loads((self.logs / "latido.json").read_text())
        self.assertEqual(latido["resultado"], "error")
        self.assertIn("fallos seguidos del motor", latido["motivo"])
        self.assertTrue(any("fallos seguidos del motor" in c.args[0] for c in d.log.call_args_list))


if __name__ == "__main__":
    unittest.main()
