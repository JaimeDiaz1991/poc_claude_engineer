"""Tests del ritmo y presupuesto del despachador."""
import datetime as dt
import json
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
        self.assertIn("NOT IN (bloqueado)", jql)
        self.assertNotIn("talla-xl", jql)


class TestPresupuesto(unittest.TestCase):
    P = d.Presupuesto(dia=6, semana=35, ventana_5h=4, reinicio=(4, 9))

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
        self.assertEqual(d.presupuesto_desde_env({}), d.Presupuesto())


class TestNitro(unittest.TestCase):
    """ARQ-113: con logs/nitro se ignora el presupuesto de ritmo; sin él, todo igual."""
    P = d.Presupuesto(dia=6, semana=35, ventana_5h=4, reinicio=(4, 9), reserva_5h=3, reserva_semana=30)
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
            viejo = time.time() - d.NITRO_SEGUNDOS - 5
            os.utime(f, (viejo, viejo))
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
                resultado.write_text('{"resultado": "ok", "resumen": "hecho"}')
            return mock.Mock(returncode=0 if escribe_resultado else 1)

        consumo = ruta / "consumo.jsonl"
        with mock.patch.object(d.subprocess, "run", side_effect=falso) as run, \
                mock.patch.object(d, "CONSUMO", consumo), mock.patch.object(d, "comentar") as com:
            try:
                d.lanzar_agente({"clave": "BOLO-9", "talla": d.TALLAS["talla-s"]}, ruta, resultado, log_agente)
                err = None
            except Exception as e:  # noqa: BLE001
                err = e
        return err, run, com, d.leer_consumo(consumo)

    def test_lanza_con_sonnet_tope_y_normas(self):
        err, run, com, regs = self._lanzar({"total_cost_usd": 0.5}, True)
        self.assertIsNone(err)
        args = run.call_args.args[0]
        self.assertEqual(args[args.index("--model") + 1], "sonnet")
        self.assertEqual(args[args.index("--max-budget-usd") + 1], "1.10")
        self.assertIn("NORMAS DE CONSUMO", args[2])
        self.assertEqual(regs[0]["coste"], 0.5)
        self.assertEqual(regs[0]["talla"], "S")
        com.assert_called_once()  # el resumen lo publica el despachador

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
