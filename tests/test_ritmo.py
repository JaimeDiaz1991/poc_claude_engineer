"""Tests del ritmo y presupuesto del despachador."""
import datetime as dt
import json
import os
from tests.agente_simulado import completar_fases
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import sys

RAIZ = Path(__file__).resolve().parent.parent
if "despachador" in sys.modules:
    d = sys.modules["despachador"]
else:
    import importlib.util
    _spec = importlib.util.spec_from_file_location("despachador", RAIZ / "scripts" / "despachador.py")
    d = importlib.util.module_from_spec(_spec)
    sys.modules["despachador"] = d
    _spec.loader.exec_module(d)

T = dt.datetime


def reg(inicio, coste, clave="BOLO-1"):
    return {"inicio": inicio.isoformat(), "coste": coste, "clave": clave}


class TestTallas(unittest.TestCase):
    def test_talla_de(self):
        self.assertEqual(d.talla_de(["ux", "talla-m"]).nombre, "M")
        self.assertEqual(d.talla_de(["Talla-XS"]).nombre, "XS")
        self.assertIsNone(d.talla_de(["talla-xl"]))
        self.assertIsNone(d.talla_de([]))

    def test_jql_exige_talla_y_excluye_bloqueados(self):
        jql = d.construir_jql(["BOLO"])
        self.assertIn("labels IN (talla-xs, talla-s, talla-m, talla-l)", jql)
        self.assertIn("NOT IN (bloqueado, manual, aplazado, atasco)", jql)
        self.assertNotIn("talla-xl", jql)


class TestPresupuesto(unittest.TestCase):
    P = d.Presupuesto(dia=6, semana=35, ventana_5h=4, reinicio=(4, 9), descanso=20 * 60)

    def test_inicio_semana(self):
        # sábado 5 dic 2026 → viernes 4 dic 09:00
        self.assertEqual(d.inicio_semana(T(2026, 12, 5, 8), (4, 9)), T(2026, 12, 4, 9))
        # viernes antes de las 9 → viernes anterior
        self.assertEqual(d.inicio_semana(T(2026, 12, 11, 8), (4, 9)), T(2026, 12, 4, 9))
        self.assertEqual(d.inicio_semana(T(2026, 12, 11, 9), (4, 9)), T(2026, 12, 11, 9))

    def test_cabe_sin_consumo(self):
        self.assertEqual(d.cabe(d.TALLAS["talla-l"], [], T(2026, 12, 5, 10), self.P), (True, "ok"))

    def test_descanso_entre_tickets(self):
        ok, motivo = d.cabe(d.TALLAS["talla-xs"], [reg(T(2026, 12, 5, 9, 50), 0.2)], T(2026, 12, 5, 10), self.P)
        self.assertFalse(ok)
        self.assertIn("descanso", motivo)

    def test_ventana_5h(self):
        r = [reg(T(2026, 12, 5, 7), 3.5)]
        ok, motivo = d.cabe(d.TALLAS["talla-m"], r, T(2026, 12, 5, 10), self.P)
        self.assertFalse(ok)
        self.assertIn("5 h", motivo)
        # pasadas 5 h ya cabe
        self.assertTrue(d.cabe(d.TALLAS["talla-m"], r, T(2026, 12, 5, 12, 1), self.P)[0])

    def test_dia(self):
        r = [reg(T(2026, 12, 5, h), 1.4) for h in (1, 2, 3, 4)]  # 5,6 hoy
        ok, motivo = d.cabe(d.TALLAS["talla-l"], r, T(2026, 12, 5, 23), self.P)
        self.assertFalse(ok)
        self.assertIn("día", motivo)

    def test_semana(self):
        r = [reg(T(2026, 12, 4, 10) + dt.timedelta(hours=8 * i), 2.04) for i in range(17)]  # 34 $eq
        ok, motivo = d.cabe(d.TALLAS["talla-s"], r, T(2026, 12, 10, 23), self.P)
        self.assertFalse(ok)
        self.assertIn("semana", motivo)
        # tras el reinicio del viernes, vuelve a caber
        self.assertTrue(d.cabe(d.TALLAS["talla-s"], r, T(2026, 12, 11, 9, 30), self.P)[0])

    def test_elegir_prueba_uno_mas_pequeno(self):
        r = [reg(T(2026, 12, 5, 6), 3.3)]
        cands = [{"clave": "BOLO-1", "etiquetas": ["talla-l"]}, {"clave": "BOLO-2", "etiquetas": ["talla-xs"]}]
        t, _ = d.elegir_ticket(cands, r, T(2026, 12, 5, 10), self.P)
        self.assertEqual(t["clave"], "BOLO-2")

    def test_presupuesto_desde_env(self):
        p = d.presupuesto_desde_env({"DESPACHADOR_PRESUPUESTO_DIA": "8,5", "DESPACHADOR_REINICIO": "jue 18"})
        self.assertEqual(p.dia, 8.5)
        self.assertEqual(p.reinicio, (3, 18))
        self.assertEqual(d.presupuesto_desde_env({}), d.Presupuesto(dia_dinamico=True))


class TestNitro(unittest.TestCase):
    """ARQ-113: con logs/nitro se ignora el presupuesto de ritmo; sin él, todo igual."""
    P = d.Presupuesto(dia=6, semana=35, ventana_5h=4, reinicio=(4, 9), reserva_5h=3, reserva_semana=30, descanso=20 * 60)
    AHORA = T(2026, 12, 5, 10)

    def agotados(self):
        return {
            "día": [reg(T(2026, 12, 5, h), 1.4) for h in (1, 2, 3, 4)],
            "5 h": [reg(T(2026, 12, 5, 7), 3.5)],
            "semana": [reg(T(2026, 12, 4, 10) + dt.timedelta(hours=i), 2.0) for i in range(17)],
            "descanso": [reg(T(2026, 12, 5, 9, 55), 0.1)],
        }

    def test_nitro_ignora_cada_limite(self):
        for nombre, r in self.agotados().items():
            with self.subTest(nombre):
                self.assertFalse(d.cabe(d.TALLAS["talla-l"], r, self.AHORA, self.P)[0])
                self.assertFalse(d.cabe(d.TALLAS["talla-l"], r, self.AHORA, self.P, nitro=False)[0])
                self.assertEqual(d.cabe(d.TALLAS["talla-l"], r, self.AHORA, self.P, nitro=True), (True, "nitro"))

    def test_sin_argumento_no_cambia(self):
        self.assertEqual(d.cabe(d.TALLAS["talla-l"], [], self.AHORA, self.P), (True, "ok"))

    def test_elegir_ticket_con_nitro(self):
        r = self.agotados()["día"]
        cands = [{"clave": "ARQ-1", "etiquetas": ["talla-l"]}]
        self.assertIsNone(d.elegir_ticket(cands, r, self.AHORA, self.P)[0])
        self.assertEqual(d.elegir_ticket(cands, r, self.AHORA, self.P, nitro=True)[0]["clave"], "ARQ-1")

    def test_nitro_caduca_a_las_2h(self):
        import os, time
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "nitro"
            f.touch()
            self.assertTrue(d.nitro_activo(f))
            viejo = time.time() - 7205
            os.utime(f, (viejo, viejo))
            config = Path(tmp) / "config.json"
            config.write_text("{}")
            with mock.patch.object(d, "RUTA_CONFIG", config):
                self.assertFalse(d.nitro_activo(f))
            self.assertFalse(f.exists())

    def test_nitro_activo_lee_el_fichero(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "nitro"
            self.assertFalse(d.nitro_activo(f))
            f.touch()
            self.assertTrue(d.nitro_activo(f))
            with mock.patch.object(d, "NITRO", f):
                self.assertTrue(d.nitro_activo())
            f.unlink()
            with mock.patch.object(d, "NITRO", f):
                self.assertFalse(d.nitro_activo())

    def test_informe_estado_muestra_nitro(self):
        import config_despachador as cfg
        Config = lambda: cfg.cargar(None, {})  # noqa: E731
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "nitro"
            ahora = dt.datetime(2026, 12, 5, 10)
            momento = ahora.astimezone()
            with mock.patch.object(d, "NITRO", f), mock.patch.object(d, "LOGS", Path(tmp)), \
                    mock.patch.object(d, "CONSUMO", Path(tmp) / "c.jsonl"), \
                    mock.patch.object(d, "PAUSA", Path(tmp) / "p"):
                self.assertIn("Modo Nitro: no", d.informe_estado(Config(), momento, ahora))
                f.touch()
                self.assertIn("NITRO", d.informe_estado(Config(), momento, ahora).split("Modo Nitro:")[1])

    def test_informe_estado_muestra_tope_informativo_con_opencode(self):
        import config_despachador as cfg
        config = cfg.cargar(None, {})
        ahora = dt.datetime(2026, 12, 19, 8, 6)
        p = d.Presupuesto(tope_diario_total=1)
        registros = [reg(ahora.replace(hour=1), 0.1, "ARQ-1")]
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(d, "LOGS", Path(tmp)), \
                mock.patch.object(d, "PAUSA", Path(tmp) / "p"), \
                mock.patch.object(d, "CONSUMO", Path(tmp) / "c.jsonl"), \
                mock.patch.object(d, "presupuesto_de_config", return_value=p), \
                mock.patch.object(d, "leer_consumo", return_value=registros), \
                mock.patch.dict(os.environ, {"DESPACHADOR_MOTOR": "opencode"}):
            texto = d.informe_estado(config, ahora.astimezone(), ahora)
        self.assertIn("Freno actual: tope diario de tickets total (1 de 1);", texto)
        self.assertIn("no frena con opencode", texto)

    def test_informe_estado_muestra_tope_informativo_con_nitro(self):
        import config_despachador as cfg
        config = cfg.cargar(None, {})
        ahora = dt.datetime(2026, 12, 19, 8, 6)
        p = d.Presupuesto(tope_diario_total=1)
        registros = [reg(ahora.replace(hour=1), 0.1, "ARQ-1")]
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(d, "LOGS", Path(tmp)), \
                mock.patch.object(d, "PAUSA", Path(tmp) / "p"), \
                mock.patch.object(d, "CONSUMO", Path(tmp) / "c.jsonl"), \
                mock.patch.object(d, "NITRO", Path(tmp) / "nitro"), \
                mock.patch.object(d, "presupuesto_de_config", return_value=p), \
                mock.patch.object(d, "leer_consumo", return_value=registros), \
                mock.patch.dict(os.environ, {"DESPACHADOR_MOTOR": "claude"}):
            d.NITRO.touch()
            texto = d.informe_estado(config, ahora.astimezone(), ahora)
        self.assertIn("Freno actual: tope diario de tickets total (1 de 1);", texto)
        self.assertIn("no frena en modo Nitro", texto)


class TestLimiteDeUso(unittest.TestCase):
    def test_hora_de_reinicio(self):
        ahora = T(2026, 12, 4, 11, 35)
        self.assertEqual(d.hora_de_reinicio("You've hit your 5-hour limit · resets 12:50pm (Europe/Madrid)", ahora),
                         T(2026, 12, 4, 12, 55))
        self.assertEqual(d.hora_de_reinicio("resets 3:50am", T(2026, 12, 5, 3, 1)), T(2026, 12, 5, 3, 55))
        self.assertEqual(d.hora_de_reinicio("resets 9pm", T(2026, 12, 5, 22)), T(2026, 12, 6, 21, 5))
        # ARQ-144: con fecha ya se entiende (antes caía en 6 h)
        self.assertEqual(d.hora_de_reinicio("resets Dec 11, 9am", ahora), T(2026, 12, 11, 9, 5))
        self.assertEqual(d.hora_de_reinicio("You've hit your weekly limit · resets Dec 18, 4pm (Europe/Madrid)", ahora),
                         T(2026, 12, 18, 16, 5))
        self.assertEqual(d.hora_de_reinicio("???", ahora), ahora + dt.timedelta(hours=6))

    def _lanzar(self, salida_claude: dict, escribe_resultado: bool):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        ruta = Path(tmp.name)
        (ruta / "scripts").mkdir()
        (ruta / "scripts" / "prompt-agente.md").write_text("{clave} {resultado}")
        resultado, log_agente = ruta / "res.json", ruta / "a.log"

        def falso(args, **kw):
            kw["stdout"].write(json.dumps(salida_claude))
            if escribe_resultado:
                completar_fases(d, "BOLO-9")
                resultado.write_text('{"resultado": "ok", "plan": "Plan de prueba", "resumen": "hecho"}')
            return mock.Mock(returncode=0 if escribe_resultado else 1)

        consumo = ruta / "consumo.jsonl"
        with mock.patch.object(d.subprocess, "run", side_effect=falso) as run, \
                mock.patch.object(d, "exigir_guardarrailes"), \
                mock.patch.object(d, "comprobar_pytest"), \
                mock.patch.object(d, "LOGS", ruta / "logs"), \
                mock.patch.object(d, "CONSUMO", consumo), mock.patch.object(d, "comentar") as com:
            try:
                d.lanzar_agente({"clave": "BOLO-9", "rama": "prueba", "talla": d.TALLAS["talla-s"]},
                                ruta, resultado, log_agente,
                                plantilla_path=ruta / "scripts" / "prompt-agente.md")
                err = None
            except Exception as e:  # noqa: BLE001
                err = e
        return err, run, com, d.leer_consumo(consumo)

    def test_lanza_con_sonnet_tope_y_normas(self):
        err, run, com, regs = self._lanzar({"total_cost_usd": 0.5}, True)
        self.assertIsNone(err)
        args = run.call_args.args[0]
        self.assertEqual(args[args.index("--model") + 1], "sonnet")
        self.assertEqual(args[args.index("--max-budget-usd") + 1], "1.80")
        self.assertIn("NORMAS DE CONSUMO", args[2])
        self.assertEqual(regs[0]["coste"], 0.5)
        self.assertEqual(regs[0]["talla"], "S")
        self.assertEqual(com.call_count, 2)
        self.assertIn("Plan de prueba", com.call_args_list[0].args[1])
        self.assertIn("hecho", com.call_args_list[1].args[1])

    def test_limite_de_uso(self):
        err, _, com, regs = self._lanzar({"api_error": "usage_limit_reached", "total_cost_usd": 0,
                                          "result": "You've hit your 5-hour limit · resets 3:50am"}, False)
        self.assertIsInstance(err, d.ErrorLimiteUso)
        self.assertTrue(regs[0]["limite"])
        com.assert_not_called()

    def test_pausa(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "pausa"
            self.assertIsNone(d.leer_pausa(p))
            p.write_text("2026-12-05T12:55")
            self.assertEqual(d.leer_pausa(p), T(2026, 12, 5, 12, 55))


if __name__ == "__main__":
    unittest.main()


class TestDescansoReconocido(unittest.TestCase):
    """ARQ-160: el motivo del descanso lleva sufijo «; se libera…» y debe reconocerse igual."""
    MOTIVO = d.MOTIVO_DESCANSO + "; se libera a las 18:29"

    def test_elegir_ticket_corta_en_el_primero(self):
        llamadas = []

        def falso_cabe(talla, *a, **k):
            llamadas.append(talla)
            return False, self.MOTIVO
        cands = [{"clave": "A-1", "etiquetas": ["talla-s"]}, {"clave": "A-2", "etiquetas": ["talla-xs"]}]
        with mock.patch.object(d, "cabe", falso_cabe):
            t, motivo = d.elegir_ticket(cands, [], dt.datetime(2026, 12, 11, 18, 20), mock.MagicMock())
        self.assertIsNone(t)
        self.assertEqual(motivo, self.MOTIVO)
        self.assertEqual(len(llamadas), 1)

    def test_main_no_llama_a_opencode_en_descanso(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = mock.MagicMock()
            cfg.pausa_sesion_interactiva = False

            def siguiente(*a, salida=None, **k):
                salida.update({"hay_candidatos": True, "motivo": self.MOTIVO})
                return None
            with mock.patch.multiple(d, LOGS=Path(tmp), PAUSA=Path(tmp) / "pausa", CONSUMO=Path(tmp) / "c.jsonl",
                                     cargar_token=mock.DEFAULT, proponer_tallas=mock.DEFAULT, log=mock.DEFAULT), \
                    mock.patch.object(d, "siguiente_ticket", side_effect=siguiente), \
                    mock.patch.object(d, "intentar_con_opencode") as oc, \
                    mock.patch.object(d.config_despachador, "cargar", return_value=cfg), \
                    mock.patch.object(d, "presupuesto_de_config"), \
                    mock.patch.object(d, "con_ventanas_reales", side_effect=lambda p, a: p), \
                    mock.patch.object(d, "con_ajustes_manuales", side_effect=lambda p, a: p), \
                    mock.patch.object(d.horarios, "en_franja", return_value=True), \
                    mock.patch.object(d.horarios, "pausa_manual", return_value=None), \
                    mock.patch.object(d, "nitro_activo", return_value=False), \
                    mock.patch.object(d, "ollama_responde", return_value=True), \
                    mock.patch.object(d.sys, "argv", ["despachador.py"]), \
                    mock.patch.dict("os.environ", {"DESPACHADOR_MOTOR": "claude"}):
                self.assertEqual(d.main(), 0)
            oc.assert_not_called()


# --- ARQ-165: cuota real, día dinámico, descanso tras fallo, encadenar ----------------------
def reg_res(inicio, resultado, coste=0.1):
    return {**reg(inicio, coste), "resultado": resultado}


class TestCuotaReal(unittest.TestCase):
    AHORA = T(2026, 12, 11, 12)

    def cuota(self, minutos=5, origen="claude-code", sesion=50, semana=10):
        return {"origen": origen, "sesion": sesion, "semana": semana,
                "anotado": (self.AHORA - dt.timedelta(minutes=minutos)).isoformat()}

    def p(self, cuota):
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "cuota.json"
            ruta.write_text(json.dumps(cuota))
            base = d.Presupuesto(dia=50, semana=500, ventana_5h=None)
            with mock.patch.object(d, "LIMITE_USO", Path(tmp) / "no-existe"):
                return d.con_ventanas_reales(base, self.AHORA, ruta)

    def test_fresca_se_lee(self):
        p = self.p(self.cuota(sesion=70, semana=30))
        self.assertEqual((p.cuota_sesion_pct, p.cuota_semana_pct), (70.0, 30.0))

    def test_vieja_o_de_otro_origen_se_ignora(self):
        for c in (self.cuota(minutos=21), self.cuota(origen="estimado")):
            p = self.p(c)
            self.assertEqual((p.cuota_sesion_pct, p.cuota_semana_pct), (None, None))
            self.assertTrue(d.cabe(d.TALLAS["talla-s"], [], self.AHORA, p)[0])

    def test_sesion_alta_frena_con_porcentaje(self):
        p = self.p(self.cuota(sesion=85))
        ok, motivo = d.cabe(d.TALLAS["talla-xs"], [], self.AHORA, p)
        self.assertFalse(ok)
        self.assertIn("cuota real", motivo)
        self.assertIn("85", motivo)
        self.assertTrue(d.cabe(d.TALLAS["talla-xs"], [], self.AHORA, self.p(self.cuota(sesion=84)))[0])

    def test_semana_alta_frena(self):
        ok, motivo = d.cabe(d.TALLAS["talla-xs"], [], self.AHORA, self.p(self.cuota(semana=60)))
        self.assertFalse(ok)
        self.assertIn("semana al 60", motivo)

    def test_se_libera_al_reinicio_real(self):
        p = d.Presupuesto(cuota_sesion_pct=90, inicio_5h=T(2026, 12, 11, 10))
        self.assertEqual(d.cuando_cabe(d.TALLAS["talla-xs"], [], self.AHORA, p), T(2026, 12, 11, 15))

    def test_nitro_la_ignora(self):
        p = d.Presupuesto(cuota_sesion_pct=99)
        self.assertEqual(d.cabe(d.TALLAS["talla-xs"], [], self.AHORA, p, nitro=True), (True, "nitro"))


class TestCuotaSustituyeEq(unittest.TestCase):
    """ARQ-171: con cuota real fresca, los topes en $eq no frenan."""
    AHORA = T(2026, 12, 11, 12)
    GASTO = [reg(T(2026, 12, 11, 9), 9.0)]  # supera día, 5 h y semana de abajo

    def p(self, **k):
        base = dict(dia=1, semana=2, ventana_5h=1, inicio_5h=T(2026, 12, 11, 8))
        return d.Presupuesto(**{**base, **k})

    def test_fresca_bajo_umbral_cabe_con_eq_por_encima(self):
        p = self.p(cuota_sesion_pct=54, cuota_semana_pct=16)
        self.assertEqual(d.cabe(d.TALLAS["talla-s"], self.GASTO, self.AHORA, p), (True, "ok"))
        self.assertIsNone(d.cuando_cabe(d.TALLAS["talla-s"], self.GASTO, self.AHORA, p))
        self.assertTrue(d.freno_actual(self.GASTO, self.AHORA, p).startswith("ninguno (cuota real (sesión 54 %, semana 16 %)"))

    def test_fresca_alta_no_cabe_y_cita_el_porcentaje(self):
        p = self.p(cuota_sesion_pct=90, cuota_semana_pct=16)
        ok, motivo = d.cabe(d.TALLAS["talla-s"], [], self.AHORA, p)
        self.assertFalse(ok)
        self.assertIn("90", motivo)
        self.assertIn("cuota real (sesión 90 %, semana 16 %)", d.freno_actual([], self.AHORA, p))
        self.assertEqual(d.cuando_cabe(d.TALLAS["talla-s"], [], self.AHORA, p), T(2026, 12, 11, 13))

    def test_dato_viejo_mandan_los_eq(self):
        p = self.p()
        self.assertFalse(d.cabe(d.TALLAS["talla-s"], self.GASTO, self.AHORA, p)[0])
        self.assertIn("$eq (dato de cuota viejo o ausente)", d.freno_actual(self.GASTO, self.AHORA, p))

    def test_solo_sesion_la_semana_la_cubre_el_eq(self):
        p = self.p(cuota_sesion_pct=10)
        ok, motivo = d.cabe(d.TALLAS["talla-s"], self.GASTO, self.AHORA, p)
        self.assertFalse(ok)
        self.assertIn("semana", motivo)
        self.assertTrue(d.freno_actual(self.GASTO, self.AHORA, p).startswith("semana"))

    def test_solo_semana_dia_y_5h_los_cubre_el_eq(self):
        p = self.p(cuota_semana_pct=10)
        ok, motivo = d.cabe(d.TALLAS["talla-s"], self.GASTO, self.AHORA, p)
        self.assertFalse(ok)
        self.assertNotIn("semana", motivo)

    def test_nitro_descanso_y_fallos_siguen(self):
        p = self.p(cuota_sesion_pct=1, cuota_semana_pct=1, descanso=3600)
        self.assertFalse(d.cabe(d.TALLAS["talla-s"], [reg(T(2026, 12, 11, 11, 30), 0.1)], self.AHORA, p)[0])
        fallo = [reg_res(T(2026, 12, 11, 11, 55), "fallo")]
        self.assertFalse(d.cabe(d.TALLAS["talla-s"], fallo, self.AHORA, self.p(cuota_sesion_pct=1, cuota_semana_pct=1))[0])


class TestDiaDinamico(unittest.TestCase):
    # reinicio vie 16: semana desde vie 4 dic 16:00; ahora vie 11 dic 12:00 -> quedan 4 h = 1 día mínimo
    def p(self, **k):
        return d.Presupuesto(dia=6, semana=35, ventana_5h=None, reinicio=(4, 16), dia_dinamico=True, **k)

    def test_calculo(self):
        ahora = T(2026, 12, 8, 12)  # quedan 3 d 4 h -> 4 días
        r = [reg(T(2026, 12, 7, 10), 11.0)]
        self.assertAlmostEqual(d.tope_dia(r, ahora, self.p()), (35 - 11) / 4)

    def test_minimo_un_dia(self):
        self.assertAlmostEqual(d.tope_dia([], T(2026, 12, 11, 12), self.p()), 35.0)

    def test_gasto_de_hoy_no_reduce_el_tope(self):
        ahora = T(2026, 12, 8, 12)  # 4 días por delante
        antes = d.tope_dia([], ahora, self.p())
        hoy = d.tope_dia([reg(T(2026, 12, 8, 8), 4.0)], ahora, self.p())
        self.assertAlmostEqual(hoy, 4.0 + (35 - 4.0) / 4)
        self.assertAlmostEqual(antes, 35 / 4)

    def test_dia_explicito_se_respeta(self):
        p = d.Presupuesto(dia=6, semana=35, reinicio=(4, 16), dia_dinamico=False)
        self.assertEqual(d.tope_dia([], T(2026, 12, 8, 12), p), 6)

    def test_sin_tope_dia(self):
        self.assertIsNone(d.tope_dia([], T(2026, 12, 8, 12), self.p(sin_tope_dia=True)))

    def test_cabe_usa_el_tope_dinamico(self):
        ahora = T(2026, 12, 8, 12)
        r = [reg(T(2026, 12, 8, 1), 34.9)]  # queda 0,1 de semana: tope de hoy = 34,9 + 0,025
        ok, motivo = d.cabe(d.TALLAS["talla-xs"], r, ahora, self.p())
        self.assertFalse(ok)
        self.assertIn("día", motivo)

    def test_config_marca_dinamico_solo_sin_dia(self):
        c = d.config_despachador
        self.assertTrue(d.presupuesto_de_config(c.cargar(None, {})).dia_dinamico)
        self.assertFalse(d.presupuesto_de_config(c.cargar(None, {"DESPACHADOR_PRESUPUESTO_DIA": "3"})).dia_dinamico)


class TestDescansoFallo(unittest.TestCase):
    P = d.Presupuesto(dia=50, semana=500, ventana_5h=None)
    TALLA = d.TALLAS["talla-xs"]

    def test_sin_descanso_por_defecto(self):
        self.assertEqual(d.DESCANSO_ENTRE_TICKETS, 0)
        r = [reg_res(T(2026, 12, 8, 11, 59), "ok")]
        self.assertTrue(d.cabe(self.TALLA, r, T(2026, 12, 8, 12), self.P)[0])

    def test_tras_fallo_espera_15_min(self):
        r = [reg_res(T(2026, 12, 8, 11, 50), "fallo")]
        ok, motivo = d.cabe(self.TALLA, r, T(2026, 12, 8, 12), self.P)
        self.assertFalse(ok)
        self.assertTrue(motivo.startswith(d.MOTIVO_DESCANSO))
        self.assertTrue(d.cabe(self.TALLA, r, T(2026, 12, 8, 12, 5), self.P)[0])

    def test_tres_fallos_pausa_60_min_con_corte(self):
        r = [reg_res(T(2026, 12, 8, 10, m), "fallo") for m in (0, 20, 40)]
        self.assertEqual(d.fallos_seguidos(r), 3)
        ok, motivo = d.cabe(self.TALLA, r, T(2026, 12, 8, 11, 30), self.P)
        self.assertFalse(ok)
        self.assertIn("corte por fallos", motivo)
        self.assertTrue(d.cabe(self.TALLA, r, T(2026, 12, 8, 11, 41), self.P)[0])

    def test_un_exito_corta_la_racha(self):
        r = [reg_res(T(2026, 12, 8, 8), "fallo"), reg_res(T(2026, 12, 8, 9), "ok"), reg_res(T(2026, 12, 8, 10), "fallo")]
        self.assertEqual(d.fallos_seguidos(r), 1)


class TestTopesYPesosDiarios(unittest.TestCase):
    AHORA = T(2026, 12, 19, 8, 6)

    def test_freno_tope_total_agotado(self):
        registros = [reg(T(2026, 12, 19, 1), 0.1, "ARQ-1"),
                     {**reg(T(2026, 12, 19, 2), 0.1, "BOLO-2"), "fase": "refinado"}]
        p = d.Presupuesto(tope_diario_total=2)
        self.assertEqual(d.freno_actual(registros, self.AHORA, p, con_topes=True),
                         "tope diario de tickets total (2 de 2); se libera mañana a las 00:00")
        self.assertEqual(d.freno_actual(registros[:1], self.AHORA, p), "ninguno")
        self.assertEqual(d.freno_actual(registros, self.AHORA, p, con_topes=False), "ninguno")

    def test_freno_tope_por_proyecto_agotado(self):
        registros = [reg(T(2026, 12, 19, 1), 0.1, "ARQ-1"),
                     {**reg(T(2026, 12, 19, 2), 0.0, "BOLO-2"), "motor": "opencode"}]
        p = d.Presupuesto(tope_diario_total=12, tope_diario_por_proyecto={"ARQ": 1, "BOLO": 1})
        self.assertEqual(d.freno_actual(registros, self.AHORA, p, con_topes=True),
                         "tope diario de tickets de ARQ (1 de 1); se libera mañana a las 00:00")

    # Líneas reales de logs/consumo.jsonl (ARQ-239), recortadas a los campos que se leen.
    MUESTRAS = [json.loads(linea) for linea in """
{"inicio": "2026-12-26T11:54:53", "clave": "ARQ-110", "motor": "claude", "coste": 0.2228}
{"inicio": "2026-12-26T07:37:27", "clave": "ARQ-331", "motor": "claude", "fase": "refinado", "coste": 0.234}
{"inicio": "2026-12-26T08:53:39", "clave": "ARQ-102", "fase": "retrospectiva", "coste": 0.0484}
{"inicio": "2026-12-26T11:58:55", "clave": "THERMO-10", "motor": "codex", "coste": 0.0537}
{"inicio": "2026-12-26T11:59:27", "clave": "THERMO-10", "motor": "codex", "fase": "validacion", "coste": 0.0505}
{"inicio": "2026-12-17T18:11:20", "clave": "ARQ-63", "motor": "opencode", "fase": "correccion", "coste": 0.0}
""".strip().splitlines()]

    def test_freno_tope_con_muestras_reales(self):
        p = d.Presupuesto(tope_diario_total=4, tope_diario_por_proyecto={"ARQ": 3})
        self.assertEqual(d.freno_actual(self.MUESTRAS, T(2026, 12, 26, 12), p, con_topes=True),
                         "tope diario de tickets de ARQ (3 de 3); se libera mañana a las 00:00")
        solo_opencode = d.Presupuesto(tope_diario_total=1)
        self.assertEqual(d.frenos_tope_diario(self.MUESTRAS, T(2026, 12, 17, 20), solo_opencode), [])

    def test_freno_tope_a_cero_no_promete_liberacion(self):
        p = d.Presupuesto(tope_diario_total=0)
        self.assertEqual(d.freno_actual([], self.AHORA, p, con_topes=True),
                         "tope diario de tickets total (0 de 0); no se libera hasta cambiar tope_diario")

    def test_freno_tope_se_suma_a_otro_freno(self):
        p = d.Presupuesto(tope_diario_total=1, cuota_sesion_pct=99)
        texto = d.freno_actual([reg(T(2026, 12, 19, 1), 0.1)], self.AHORA, p, con_topes=True)
        self.assertIn("cuota real", texto)
        self.assertIn(" | tope diario de tickets total (1 de 1)", texto)

    def test_cuenta_claves_unicas_hoy_y_permite_reintentar_la_misma(self):
        ahora = T(2026, 12, 18, 12)
        registros = [reg(T(2026, 12, 18, 8), 0.2, "ARQ-1"),
                     reg(T(2026, 12, 18, 9), 0.1, "ARQ-1"),
                     reg(T(2026, 12, 17, 23), 0.1, "BOLO-2")]
        p = d.Presupuesto(tope_diario_total=1, tope_diario_por_proyecto={"ARQ": 1})
        candidatos = [{"clave": "ARQ-1"}, {"clave": "ARQ-2"}, {"clave": "BOLO-3"}]
        self.assertEqual([x["clave"] for x in d.aplicar_topes_diarios(candidatos, registros, ahora, p)], ["ARQ-1"])

    def test_cupo_total_y_por_proyecto(self):
        ahora = T(2026, 12, 18, 12)
        registros = [reg(T(2026, 12, 18, 8), 0.2, "ARQ-1")]
        p = d.Presupuesto(tope_diario_total=2, tope_diario_por_proyecto={"ARQ": 1})
        candidatos = [{"clave": "ARQ-2"}, {"clave": "BOLO-3"}]
        self.assertEqual([x["clave"] for x in d.aplicar_topes_diarios(candidatos, registros, ahora, p)], ["BOLO-3"])

    def test_siguiente_ticket_se_pausa_al_agotar_el_tope_total(self):
        ahora = T(2026, 12, 18, 12)
        registros = [reg(T(2026, 12, 18, 8), 0.2, "ARQ-1")]
        issue = {"key": "BOLO-2", "fields": {"issuetype": {"name": "Tarea"}, "labels": ["talla-s"]}}
        salida = {}
        with mock.patch.object(d, "api", return_value={"issues": [issue]}), \
                mock.patch.object(d, "bloqueantes_pendientes", return_value=[]), \
                mock.patch.object(d, "filtrar_main_en_rojo", side_effect=lambda cs: cs):
            self.assertIsNone(d.siguiente_ticket(registros, d.Presupuesto(tope_diario_total=1), ahora, salida=salida))
        self.assertEqual(salida, {"motivo": "tope de tickets diario", "hay_candidatos": True})

    def test_lo_hecho_por_opencode_no_gasta_cupo_de_claude(self):
        ahora = T(2026, 12, 18, 12)
        local = {**reg(T(2026, 12, 18, 8), 0.0, "ARQ-1"), "motor": "opencode"}
        p = d.Presupuesto(tope_diario_total=1, tope_diario_por_proyecto={"ARQ": 1})
        self.assertEqual(d.aplicar_topes_diarios([{"clave": "ARQ-2"}], [local], ahora, p), [{"clave": "ARQ-2"}])
        mixto = [local, reg(T(2026, 12, 18, 9), 0.2, "ARQ-1")]
        self.assertEqual(d.aplicar_topes_diarios([{"clave": "ARQ-2"}], mixto, ahora, p), [])

    def test_nitro_ignora_ambos_topes_de_claude(self):
        ahora = T(2026, 12, 18, 12)
        registros = [reg(T(2026, 12, 18, 8), 0.1, f"ARQ-{i}") for i in range(1, 13)]
        issue = {"key": "ARQ-13", "fields": {
            "issuetype": {"name": "Tarea"}, "labels": ["talla-s"]}}
        with mock.patch.dict(os.environ, {"DESPACHADOR_MOTOR": "claude"}), \
                mock.patch.object(d, "api", return_value={"issues": [issue]}), \
                mock.patch.object(d, "bloqueantes_pendientes", return_value=[]), \
                mock.patch.object(d, "enfoque_configurado", return_value=()), \
                mock.patch.object(d, "_detalle_ticket", side_effect=lambda e, _: e), \
                mock.patch.object(d, "filtrar_main_en_rojo", side_effect=lambda cs: cs):
            for p in (d.Presupuesto(tope_diario_total=12),
                      d.Presupuesto(tope_diario_total=None, tope_diario_por_proyecto={"ARQ": 12})):
                self.assertIsNone(d.siguiente_ticket(registros, p, ahora))
                self.assertEqual(d.siguiente_ticket(registros, p, ahora, nitro=True)["clave"], "ARQ-13")

    def test_el_tope_agotado_por_claude_no_frena_a_opencode(self):
        ahora = T(2026, 12, 18, 12)
        registros = [reg(T(2026, 12, 18, 8), 0.2, "ARQ-1")]
        issue = {"key": "BOLO-2", "fields": {
            "issuetype": {"name": "Tarea"}, "labels": ["talla-s", "motor-opencode"],
            "description": "OBJETIVO: x\nFICHEROS: a.py\nHECHO CUANDO: y"}}
        p = d.Presupuesto(tope_diario_total=1)
        for motor, opciones in (("opencode", {"sin_cuota_claude": True}), ("claude", {"solo_opencode": True})):
            with self.subTest(opciones), mock.patch.dict(os.environ, {"DESPACHADOR_MOTOR": motor}), \
                    mock.patch.object(d, "api", return_value={"issues": [issue]}), \
                    mock.patch.object(d, "bloqueantes_pendientes", return_value=[]), \
                    mock.patch.object(d, "enfoque_configurado", return_value=()), \
                    mock.patch.object(d, "_detalle_ticket", side_effect=lambda e, _: e), \
                    mock.patch.object(d, "filtrar_main_en_rojo", side_effect=lambda cs: cs):
                self.assertEqual(d.siguiente_ticket(registros, p, ahora, **opciones)["clave"], "BOLO-2")

    def test_pesos_reparten_sin_cambiar_prioridades_y_excluyen_cero(self):
        c = [{"clave": "ARQ-1", "prioridad": "High"},
             {"clave": "BOLO-1", "prioridad": "High"},
             {"clave": "ARQ-2", "prioridad": "High"},
             {"clave": "BOLO-2", "prioridad": "Low"}]
        orden = d.alternar_proyecto(c, [], {"ARQ": 2, "BOLO": 1}, T(2026, 12, 18))
        self.assertEqual([x["clave"] for x in orden], ["ARQ-1", "BOLO-1", "ARQ-2", "BOLO-2"])
        sin_bolo = d.alternar_proyecto(c, [], {"ARQ": 1, "BOLO": 0}, T(2026, 12, 18))
        self.assertEqual([x["clave"] for x in sin_bolo], ["ARQ-1", "ARQ-2"])


class TestReintentosFetch(unittest.TestCase):
    def test_fetch_usa_espera_exponencial_y_se_recupera(self):
        esperas, llamadas = [], []
        def sh(*args, **kwargs):
            llamadas.append(args)
            if len(llamadas) < 3:
                raise RuntimeError("Falló `git fetch` (128): HTTP 503 Service Unavailable")
            return "ok"
        with mock.patch.object(d, "sh", sh), mock.patch.object(d.time, "sleep", esperas.append):
            self.assertEqual(d.git_fetch("main", Path("/tmp")), "ok")
        self.assertEqual(esperas, [30, 120])
        self.assertEqual(len(llamadas), 3)

    def test_fetch_no_reintenta_fallo_no_transitorio(self):
        llamadas = []
        def sh(*args, **kwargs):
            llamadas.append(args)
            raise RuntimeError("permission denied")
        with mock.patch.object(d, "sh", sh), mock.patch.object(d.time, "sleep") as dormir:
            with self.assertRaisesRegex(RuntimeError, "permission denied"):
                d.git_fetch("main", Path("/tmp"))
        self.assertEqual(len(llamadas), 1)
        dormir.assert_not_called()


class TestEncadenar(unittest.TestCase):
    def correr(self, tickets, relojes=None, cabe_tras=None, pausa=None):
        """Ejecuta main con N tickets simulados y devuelve cuántos se procesaron."""
        procesados, frenar = [], []  # «frenar» se llena al procesar el primero: desde ahí la pausa aplica
        cola = list(tickets)
        with tempfile.TemporaryDirectory() as tmp:
            cfg = mock.MagicMock()
            cfg.pausa_sesion_interactiva = pausa == "sesion"
            ts = iter(relojes) if relojes else None

            def procesar(t, config, registros):
                procesados.append(t["clave"])
                frenar.append(1)
                return 0, True

            self.excluidos = []

            def siguiente(*a, **k):
                self.excluidos.append(k.get("excluidos", frozenset()))
                return cola.pop(0) if cola else None
            ahora_real = dt.datetime

            class Reloj(dt.datetime):
                @classmethod
                def now(cls, tz=None):
                    return next(ts) if ts else ahora_real.now(tz)
            with mock.patch.multiple(d, LOGS=Path(tmp), PAUSA=Path(tmp) / "pausa", CONSUMO=Path(tmp) / "c.jsonl",
                                     cargar_token=mock.DEFAULT, proponer_tallas=mock.DEFAULT, log=mock.DEFAULT,
                                     recoger_huerfanos=mock.DEFAULT,
                                     conciliar_revisiones=mock.DEFAULT), \
                    mock.patch.object(d, "siguiente_ticket", side_effect=siguiente), \
                    mock.patch.object(d, "procesar_ticket", side_effect=procesar), \
                    mock.patch.object(d.config_despachador, "cargar", return_value=cfg), \
                    mock.patch.object(d, "presupuesto_de_config"), \
                    mock.patch.object(d, "con_ventanas_reales", side_effect=lambda p, a: p), \
                    mock.patch.object(d, "con_ajustes_manuales", side_effect=lambda p, a: p), \
                    mock.patch.object(d.horarios, "en_franja",
                                      side_effect=lambda *a: not (pausa == "franja" and frenar)), \
                    mock.patch.object(d.horarios, "pausa_manual",
                                      side_effect=lambda *a: T(2999, 1, 1) if pausa == "manual" and frenar else None), \
                    mock.patch.object(d, "sesion_abierta", side_effect=lambda *a: pausa == "sesion" and bool(frenar)), \
                    mock.patch.object(d, "leer_pausa",
                                      side_effect=lambda *a: dt.datetime(2999, 1, 1) if pausa == "limite" and frenar else None), \
                    mock.patch.object(d, "nitro_activo", return_value=False), \
                    mock.patch.object(d, "ollama_responde", return_value=True), \
                    mock.patch.object(d.sys, "argv", ["despachador.py"]), \
                    mock.patch.object(d.dt, "datetime", Reloj if ts else ahora_real), \
                    mock.patch.dict("os.environ", {"DESPACHADOR_MOTOR": "claude"}):
                d.main()
        return procesados

    def ticket(self, n):
        return {"clave": f"ARQ-{n}", "tipo": "Task", "resumen": "r", "talla": d.TALLAS["talla-xs"]}

    def test_no_repite_un_ticket_recien_procesado(self):
        base = {"tipo": "Tarea", "resumen": "x", "talla": d.TALLAS["talla-s"]}
        self.correr([{**base, "clave": "ARQ-1"}, {**base, "clave": "ARQ-2", "refinar": True}])
        self.assertEqual(self.excluidos, [frozenset(), {"ARQ-1"}, {"ARQ-1"}])

    def test_siguiente_ticket_salta_los_excluidos(self):
        issues = [{"key": k, "fields": {"issuetype": {"name": "Tarea"}, "labels": ["talla-s"]}}
                  for k in ("ARQ-1", "ARQ-2")]
        with mock.patch.object(d, "api", return_value={"issues": issues}), \
                mock.patch.object(d, "bloqueantes_pendientes", return_value=[]), \
                mock.patch.object(d, "enfoque_configurado", return_value=()), \
                mock.patch.object(d, "_detalle_ticket", side_effect=lambda e, _: e), \
                mock.patch.object(d, "filtrar_main_en_rojo", side_effect=lambda cs: cs):
            self.assertEqual(d.siguiente_ticket(excluidos=frozenset({"ARQ-1"}))["clave"], "ARQ-2")

    def test_encadena_hasta_cinco(self):
        self.assertEqual(len(self.correr([self.ticket(n) for n in range(8)])), 5)

    def test_para_si_no_hay_mas_o_no_caben(self):
        self.assertEqual(self.correr([self.ticket(1), self.ticket(2)]), ["ARQ-1", "ARQ-2"])
        self.assertEqual(self.correr([self.ticket(1)]), ["ARQ-1"])

    def test_corte_a_los_45_minutos(self):
        base = T(2026, 12, 11, 12)
        # now(): reloj de main, inicio_pasada, tras el 1.º (50 min: corta)
        relojes = [base, base, base + dt.timedelta(minutes=50), base + dt.timedelta(minutes=50)] + [base] * 20
        self.assertEqual(self.correr([self.ticket(n) for n in range(4)], relojes), ["ARQ-0"])

    def test_no_encadena_si_una_pausa_frena(self):
        for pausa in ("manual", "franja", "sesion", "limite"):
            with self.subTest(pausa):
                self.assertEqual(self.correr([self.ticket(n) for n in range(4)], pausa=pausa), ["ARQ-0"])

    def test_constantes_de_pasada(self):
        self.assertEqual(d.TICKETS_POR_PASADA, 5)
        self.assertEqual(d.PASADA_MAX, dt.timedelta(minutes=45))


class TestEstadoFreno(unittest.TestCase):
    AHORA = T(2026, 12, 8, 12)

    def test_ninguno(self):
        p = d.Presupuesto(dia=50, semana=500, ventana_5h=None)
        self.assertEqual(d.freno_actual([], self.AHORA, p), "ninguno")

    def test_cuota_real_manda(self):
        p = d.Presupuesto(cuota_sesion_pct=90)
        self.assertIn("cuota real", d.freno_actual([], self.AHORA, p))

    def test_fallos_seguidos(self):
        r = [reg_res(T(2026, 12, 8, 11, 55), "fallo")]
        self.assertIn("fallos seguidos", d.freno_actual(r, self.AHORA, d.Presupuesto(dia=50, semana=500)))

    def test_dia_5h_y_semana(self):
        casos = {"día": (d.Presupuesto(dia=1, semana=500, ventana_5h=None), [reg(T(2026, 12, 8, 8), 2.0)]),
                 "5 h": (d.Presupuesto(dia=50, semana=500, ventana_5h=1), [reg(T(2026, 12, 8, 8), 2.0)]),
                 "semana": (d.Presupuesto(dia=50, semana=1, ventana_5h=None), [reg(T(2026, 12, 7, 1), 2.0)])}
        for nombre, (p, r) in casos.items():
            with self.subTest(nombre):
                self.assertTrue(d.freno_actual(r, self.AHORA, p).startswith(nombre))

    def test_informe_estado_lo_muestra(self):
        cfg = d.config_despachador.cargar(None, {})
        with mock.patch.object(d, "CONSUMO", Path("/no/existe.jsonl")), \
                mock.patch.object(d, "nitro_activo", return_value=False), \
                mock.patch.object(d, "leer_pausa", return_value=None), \
                mock.patch.object(d, "con_ventanas_reales", side_effect=lambda p, a: p):
            texto = d.informe_estado(cfg, self.AHORA.astimezone(), self.AHORA)
        self.assertIn("Freno actual:", texto)


class TestConfigRitmo(unittest.TestCase):
    def test_valores_por_defecto(self):
        c = d.config_despachador.cargar(None, {})
        self.assertEqual((c.descanso_minutos, c.descanso_tras_fallo_minutos, c.reserva_sesion_pct, c.reserva_pct),
                         (0, 15, 15, 40))
        self.assertFalse(c.dia_explicito)
        c2 = d.config_despachador.cargar(d.RUTA_CONFIG, {})
        self.assertEqual((c2.descanso_minutos, c2.reserva_sesion_pct), (0, 15))

    def test_rangos(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "c.json"
            for dato in ({"reserva_sesion_pct": 101}, {"descanso_tras_fallo_minutos": -1}):
                f.write_text(json.dumps(dato))
                with self.assertRaises(d.config_despachador.ErrorConfig):
                    d.config_despachador.cargar(f, {})
            f.write_text(json.dumps({"presupuestos": {"dia": 3}}))
            self.assertTrue(d.config_despachador.cargar(f, {}).dia_explicito)


class TestOpencodeUnSoloIntento(unittest.TestCase):
    def test_no_encadena_ni_usa_el_pipeline_de_claude(self):
        t = {"clave": "ARQ-1", "descripcion": "", "talla": d.TALLAS["talla-xs"]}
        with mock.patch.object(d, "ollama_responde", return_value=True), \
                mock.patch.object(d, "siguiente_ticket", side_effect=[t, t]) as sig, \
                mock.patch.object(d, "reclamar_seguro", return_value=False), \
                mock.patch.object(d, "procesar_ticket") as proc, \
                mock.patch.object(d, "log"):
            self.assertEqual(d.intentar_con_opencode(mock.MagicMock(), [], T(2026, 12, 8, 12)), 1)
        self.assertEqual(sig.call_count, 1)
        proc.assert_not_called()
        self.assertEqual(sum(1 for n in dir(d) if n == "procesar_ticket"), 1)
