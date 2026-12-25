"""ARQ-304: la factoría mira la cuota real de Codex antes de reclamar. Todo con respuestas simuladas."""

import datetime as dt
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import config_despachador  # noqa: E402
import despachador as d  # noqa: E402
import motor_codex  # noqa: E402

AHORA = dt.datetime(2026, 12, 24, 10, 0)
FIN_5H = AHORA + dt.timedelta(hours=3)
FIN_SEMANA = AHORA + dt.timedelta(days=4)


def respuesta(sesion, semana):
    """Las ventanas van cruzadas a propósito: manda la duración, no la posición."""
    return {"rateLimits": {
        "primary": {"usedPercent": semana, "windowDurationMins": 10080, "resetsAt": FIN_SEMANA.timestamp()},
        "secondary": {"usedPercent": sesion, "windowDurationMins": 300, "resetsAt": FIN_5H.timestamp()}}}


def presupuesto(sesion, semana):
    return d.Presupuesto(cuota_codex=motor_codex.extraer_limites_codex(respuesta(sesion, semana)))


class Servidor:
    def __init__(self, resultado):
        self.enviado = io.StringIO()
        self.stdin = self.enviado
        self.stdout = io.StringIO("".join(json.dumps(m) + "\n" for m in (
            {"id": 1, "result": {}}, {"method": "account/rateLimits/updated", "params": {}},
            {"id": 2, "result": resultado})))
        self.killed = False

    def kill(self):
        self.killed = True


class TestLectura(unittest.TestCase):
    def test_lee_ambas_ventanas_por_duracion_sin_iniciar_turno(self):
        servidor = Servidor(respuesta(12, 34))
        limites = motor_codex.leer_limites_codex(lambda: servidor)
        self.assertEqual(limites["sesion"], {"pct": 12.0, "reinicio": FIN_5H.timestamp()})
        self.assertEqual(limites["semana"], {"pct": 34.0, "reinicio": FIN_SEMANA.timestamp()})
        metodos = [json.loads(x)["method"] for x in servidor.enviado.getvalue().splitlines()]
        self.assertEqual(metodos, ["initialize", "initialized", "account/rateLimits/read"])
        self.assertTrue(servidor.killed)

    def test_sin_dato_o_con_fallo_devuelve_vacio(self):
        self.assertEqual(motor_codex.leer_limites_codex(lambda: Servidor({"rateLimits": {}})), {})

        def falla():
            raise FileNotFoundError("codex")
        self.assertEqual(motor_codex.leer_limites_codex(falla), {})


class TestFreno(unittest.TestCase):
    TALLA = d.TALLAS["talla-s"]

    def test_por_encima_de_la_reserva_dice_ventana_y_reinicio(self):
        ok, motivo = d.cabe(self.TALLA, [], AHORA, presupuesto(90, 10))
        self.assertFalse(ok)
        self.assertIn("sesión (5 h) al 90 %", motivo)
        self.assertIn(d.texto_momento(FIN_5H, AHORA), motivo)
        ok, motivo = d.cabe(self.TALLA, [], AHORA, presupuesto(10, 70))
        self.assertFalse(ok)
        self.assertIn("semana al 70 %", motivo)

    def test_por_debajo_de_la_reserva_cabe(self):
        self.assertEqual(d.cabe(self.TALLA, [], AHORA, presupuesto(84, 59)), (True, "ok"))

    def test_nitro_solo_frena_al_100(self):
        self.assertEqual(d.cabe(self.TALLA, [], AHORA, presupuesto(99, 99), nitro=True), (True, "nitro"))
        ok, motivo = d.cabe(self.TALLA, [], AHORA, presupuesto(100, 10), nitro=True)
        self.assertFalse(ok)
        self.assertIn("agotada", motivo)

    def test_no_elige_ticket(self):
        ticket = {"clave": "ARQ-1", "etiquetas": ["talla-s"]}
        self.assertIsNone(d.elegir_ticket([ticket], [], AHORA, presupuesto(100, 100), nitro=True)[0])


class TestCarga(unittest.TestCase):
    def cargar(self, motor, limites):
        with mock.patch.dict(d.os.environ, {"DESPACHADOR_MOTOR": motor}), \
                mock.patch.object(d, "leer_limites_codex", return_value=limites) as leer, \
                mock.patch.object(d, "log") as log:
            return d.con_cuota_codex(d.Presupuesto()), leer, log

    def test_sin_dato_todo_sigue_igual_y_se_anota(self):
        p, _, log = self.cargar("codex", {})
        self.assertEqual(p, d.Presupuesto())
        self.assertIn("no pude leer la cuota", log.call_args[0][0])

    def test_con_claude_no_se_lee(self):
        _, leer, _ = self.cargar("claude", {})
        leer.assert_not_called()

    def test_no_escribe_la_cuota_de_claude(self):
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "cuota.json"
            ruta.write_text("{}")
            with mock.patch.object(d, "CUOTA_REAL", ruta):
                p, _, _ = self.cargar("codex", motor_codex.extraer_limites_codex(respuesta(50, 50)))
            self.assertEqual(ruta.read_text(), "{}")
        self.assertIsNone(p.cuota_sesion_pct)


class TestPasada(unittest.TestCase):
    def test_al_100_no_reclama_ni_bloquea_y_el_latido_lo_cuenta(self):
        limites = motor_codex.extraer_limites_codex(respuesta(100, 10))
        ticket = {"clave": "ARQ-1", "etiquetas": ["talla-s"]}
        cfg = config_despachador.cargar(None, {})

        def siguiente(registros, p, ahora, *, nitro=False, salida=None, **k):
            elegido, motivo = d.elegir_ticket([ticket], registros, ahora, p, nitro)
            salida.update(motivo=motivo, hay_candidatos=True)
            return elegido

        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.multiple(d, LOGS=Path(tmp), PAUSA=Path(tmp) / "pausa", CONSUMO=Path(tmp) / "c.jsonl",
                                    cargar_token=mock.DEFAULT, proponer_tallas=mock.DEFAULT, log=mock.DEFAULT,
                                    recoger_huerfanos=mock.DEFAULT, revisar_senales=mock.DEFAULT,
                                    publicar_lecciones=mock.DEFAULT, _resolver_gasto_humano=mock.DEFAULT,
                                    intentar_con_opencode=mock.DEFAULT, procesar_ticket=mock.DEFAULT,
                                    jira=mock.DEFAULT, _marca=mock.DEFAULT) as m, \
                mock.patch.object(d, "siguiente_ticket", side_effect=siguiente), \
                mock.patch.object(d, "cargar_config", return_value=cfg), \
                mock.patch.object(d, "leer_limites_codex", return_value=limites), \
                mock.patch.object(d.contrato_motores, "preflight"), \
                mock.patch.object(d.horarios, "en_franja", return_value=True), \
                mock.patch.object(d.horarios, "pausa_manual", return_value=None), \
                mock.patch.object(d, "nitro_activo", return_value=True), \
                mock.patch.object(d.sys, "argv", ["despachador.py"]), \
                mock.patch.dict(d.os.environ, {"DESPACHADOR_MOTOR": "codex"}):
            d.main()
        m["procesar_ticket"].assert_not_called()
        m["jira"].assert_not_called()
        resultado, motivo = m["_marca"].call_args[0]
        self.assertEqual(resultado, "espera")
        self.assertIn("sesión (5 h) al 100 %", motivo)
        self.assertIn("se reinicia", motivo)


class TestLimiteAMitadDeTurno(unittest.TestCase):
    TEXTO = "usage limit reached, try again at 11:00 pm"

    def error(self, limites):
        with mock.patch.object(d, "leer_limites_codex", return_value=limites), mock.patch.object(d, "log"):
            return d.error_limite_uso(self.TEXTO, "codex", AHORA)

    def test_usa_el_reinicio_de_la_api(self):
        e = self.error(motor_codex.extraer_limites_codex(respuesta(100, 40)))
        self.assertEqual((e.tipo, e.reinicio, e.hasta), ("5h", FIN_5H, FIN_5H + dt.timedelta(minutes=5)))
        self.assertEqual(d.ventanas_de_limite({"tipo": e.tipo, "motor": e.motor,
                                               "reinicio": e.reinicio.isoformat()}, AHORA), {})

    def test_el_texto_es_el_respaldo(self):
        e = self.error({})
        self.assertEqual(e.reinicio, AHORA.replace(hour=23))


class TestConfig(unittest.TestCase):
    def test_reservas_de_codex_independientes(self):
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "c.json"
            ruta.write_text(json.dumps({"reserva_codex_sesion_pct": 30, "reserva_codex_semana_pct": 50}))
            p = d.presupuesto_de_config(config_despachador.cargar(ruta, {}))
            self.assertEqual((p.reserva_codex_sesion_pct, p.reserva_codex_semana_pct,
                              p.reserva_sesion_pct, p.reserva_pct), (30, 50, 15, 40))
            ruta.write_text(json.dumps({"reserva_codex_semana_pct": 101}))
            with self.assertRaises(config_despachador.ErrorConfig):
                config_despachador.cargar(ruta, {})


if __name__ == "__main__":
    unittest.main()
