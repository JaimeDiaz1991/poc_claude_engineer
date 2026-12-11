"""ARQ-24: franjas horarias, reserva de cuota, pausa manual y sesión interactiva."""
import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import config_despachador as cfg  # noqa: E402
import despachador as d  # noqa: E402
import horarios as h  # noqa: E402

MADRID = ZoneInfo("Europe/Madrid")
NOCHES = {"permitidas": [{"desde": "00:00", "hasta": "08:00"}, {"dias": ["sab", "dom"]}]}
LABORAL = {"prohibidas": [{"dias": ["lun", "mar", "mie", "jue", "vie"], "desde": "09:00", "hasta": "18:00"}]}


def madrid(dia, hora, minuto=0):
    """Diciembre de 2026: el 7 es lunes y el 12 sábado."""
    return dt.datetime(2026, 12, dia, hora, minuto, tzinfo=MADRID)


class TestFranjas(unittest.TestCase):
    def test_noches_y_findes(self):
        casos = {(7, 0, 0): True, (7, 7, 59): True, (7, 8, 0): False, (11, 23, 59): False,
                 (12, 12, 0): True, (13, 23, 59): True}
        for momento, esperado in casos.items():
            self.assertEqual(h.en_franja(madrid(*momento), NOCHES), esperado, momento)

    def test_horario_laboral(self):
        self.assertTrue(h.en_franja(madrid(7, 8, 59), LABORAL))
        self.assertFalse(h.en_franja(madrid(7, 9), LABORAL))
        self.assertTrue(h.en_franja(madrid(7, 18), LABORAL))
        self.assertTrue(h.en_franja(madrid(12, 12), LABORAL))

    def test_cruce_de_medianoche_cuenta_el_dia_de_inicio(self):
        f = {"permitidas": [{"dias": ["vie"], "desde": "22:00", "hasta": "06:00"}]}
        self.assertTrue(h.en_franja(madrid(11, 23), f))
        self.assertTrue(h.en_franja(madrid(12, 5, 59), f))
        self.assertFalse(h.en_franja(madrid(12, 6), f))
        self.assertFalse(h.en_franja(madrid(11, 5), f))

    def test_utc_se_convierte_a_madrid(self):
        utc = dt.timezone.utc
        self.assertFalse(h.en_franja(dt.datetime(2026, 12, 7, 7, 0, tzinfo=utc), NOCHES))  # 08:00
        self.assertTrue(h.en_franja(dt.datetime(2026, 12, 7, 6, 59, tzinfo=utc), NOCHES))
        self.assertFalse(h.en_franja(dt.datetime(2026, 7, 6, 6, 0, tzinfo=utc), NOCHES))   # 08:00 verano

    def test_sin_franjas_no_hay_restriccion(self):
        self.assertTrue(h.en_franja(madrid(7, 12), {}))


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.ruta = self.dir / "despachador.json"

    def config(self, **datos):
        self.ruta.write_text(json.dumps(datos))
        return cfg.cargar(self.ruta, {})


class TestReserva(Base):
    def presupuesto(self, **datos):
        return d.presupuesto_de_config(self.config(**datos))

    def test_por_defecto_no_recorta_ni_impide_ninguna_talla(self):
        p = self.presupuesto()
        self.assertEqual(p, d.Presupuesto(dia_dinamico=True))
        for talla in d.TALLAS.values():
            self.assertEqual(d.cabe(talla, [], dt.datetime(2026, 12, 7, 12), p),
                             d.cabe(talla, [], dt.datetime(2026, 12, 7, 12), d.Presupuesto()))
        self.assertTrue(d.cabe(d.TALLAS["talla-m"], [], dt.datetime(2026, 12, 7, 12), p)[0])

    def test_recorta_un_presupuesto_alto(self):
        p = self.presupuesto(presupuestos={"5h": 50, "semana": 500, "dia": 500})
        self.assertAlmostEqual(p.reserva_5h, 4.8)
        self.assertAlmostEqual(p.reserva_semana, 66)

    def test_cero_deja_la_cuota_entera(self):
        p = self.presupuesto(presupuestos={"5h": 50}, reserva_pct=0)
        self.assertAlmostEqual(p.reserva_5h, 8)

    def test_cien_no_arranca_nada_y_lo_dice(self):
        p = self.presupuesto(reserva_pct=100)
        ok, motivo = d.cabe(d.TALLAS["talla-xs"], [], dt.datetime(2026, 12, 7, 12), p)
        self.assertFalse(ok)
        self.assertIn("reserva alcanzada (5 h", motivo)

    def test_reserva_semanal(self):
        p = self.presupuesto(presupuestos={"semana": 500, "dia": 500}, reserva_pct=99)
        p = d.replace(p, reserva_5h=None, ventana_5h=None)
        ok, motivo = d.cabe(d.TALLAS["talla-l"], [], dt.datetime(2026, 12, 7, 12), p)
        self.assertFalse(ok)
        self.assertIn("reserva alcanzada (semana", motivo)

    def test_api_sin_reserva(self):
        p = self.presupuesto(plan="api", reserva_pct=100)
        self.assertIsNone(p.reserva_5h)
        self.assertIsNone(p.reserva_semana)


class TestConfig(Base):
    def test_claves_mal_escritas(self):
        malas = [{"reserva_pct": 101}, {"reserva_pct": "40"}, {"pausa_sesion_interactiva": 1},
                 {"franjas": []}, {"franjas": {"permitida": []}}, {"franjas": {"permitidas": {}}},
                 {"franjas": {"permitidas": [{"dias": ["lunes?"]}]}},
                 {"franjas": {"permitidas": [{"dias": []}]}},
                 {"franjas": {"prohibidas": [{"desde": "9:00"}]}},
                 {"franjas": {"prohibidas": [{"desde": "24:00"}]}},
                 {"franjas": {"prohibidas": [{"desde": "09:00", "hasta": "09:00"}]}}]
        for datos in malas:
            with self.subTest(datos), self.assertRaises(cfg.ErrorConfig):
                self.config(**datos)

    def test_validas(self):
        c = self.config(franjas={"permitidas": [{"desde": "18:00", "hasta": "24:00"}]})
        self.assertEqual((c.reserva_pct, c.pausa_sesion_interactiva), (40, False))


class TestSesion(unittest.TestCase):
    def test_deteccion(self):
        self.assertTrue(h.hay_sesion_interactiva("  10 ttys001  claude\n"))
        self.assertTrue(h.hay_sesion_interactiva("10 pts/0 /opt/bin/claude --resume\n"))
        self.assertTrue(h.hay_sesion_interactiva("10 ttys001 node /opt/bin/claude\n"))
        ajenos = ("1 ttys001 claude -p hola\n2 ttys002 claude --print x\n3 ??  claude\n"
                  "4 ttys003 vim claude\n5 ttys004 /Applications/Claude.app/Contents/MacOS/Claude\n")
        self.assertFalse(h.hay_sesion_interactiva(ajenos))


class TestMain(Base):
    def lanzar(self, args, momento=None, **datos):
        self.config(**datos)
        momento = momento or madrid(7, 12)
        self.salida = self.dir / "salida"
        nombres = ("cargar_token", "siguiente_ticket", "reclamar", "log", "proponer_tallas")
        with mock.patch.multiple(d, RUTA_CONFIG=self.ruta, LOGS=self.dir, PAUSA=self.dir / "pausa-hasta",
                                 CONSUMO=self.dir / "consumo.jsonl",
                                 **{n: mock.DEFAULT for n in nombres}) as m, \
                mock.patch.object(d.sys, "argv", ["despachador.py", *args]), \
                mock.patch.dict(d.os.environ, {"GITHUB_OUTPUT": str(self.salida)}), \
                mock.patch("builtins.print") as imprimir:
            m["siguiente_ticket"].return_value = None
            codigo = d.main(reloj=lambda: momento)
        self.mocks = m
        self.texto = "\n".join(str(c.args[0]) for c in m["log"].call_args_list + imprimir.call_args_list)
        return codigo

    def no_arranca(self):
        for n in ("cargar_token", "siguiente_ticket", "reclamar"):
            self.mocks[n].assert_not_called()

    def test_fuera_de_franja(self):
        self.assertEqual(self.lanzar([], franjas=NOCHES), 0)
        self.no_arranca()
        self.assertIn("fuera de franja", self.texto.lower())

    def test_nitro_se_loguea_y_se_pasa_a_siguiente_ticket(self):
        (self.dir / "nitro").touch()
        with mock.patch.object(d, "NITRO", self.dir / "nitro"):
            self.lanzar([], madrid(7, 3), franjas=NOCHES)
        self.assertIn("Modo Nitro: ignoro presupuesto", self.texto)
        self.assertTrue(self.mocks["siguiente_ticket"].call_args.kwargs["nitro"])

    def test_sin_nitro_no_se_loguea(self):
        with mock.patch.object(d, "NITRO", self.dir / "nitro"):
            self.lanzar([], madrid(7, 3), franjas=NOCHES)
        self.assertNotIn("Modo Nitro", self.texto)
        self.assertFalse(self.mocks["siguiente_ticket"].call_args.kwargs["nitro"])

    def test_nitro_no_salta_la_pausa_manual(self):
        (self.dir / "nitro").touch()
        h.escribir_pausa(self.dir / "pausa-manual", madrid(7, 3) + dt.timedelta(hours=2))
        with mock.patch.object(d, "NITRO", self.dir / "nitro"):
            self.lanzar([], madrid(7, 3), franjas=NOCHES)
        self.no_arranca()

    def test_dentro_de_franja_sigue(self):
        self.lanzar([], madrid(7, 3), franjas=NOCHES)
        self.mocks["siguiente_ticket"].assert_called_once()

    def test_simular_fuera_de_franja_no_publica_ticket(self):
        self.assertEqual(self.lanzar(["--simular"], franjas=NOCHES), 0)
        self.no_arranca()
        self.assertIn("hay_ticket=false", self.salida.read_text())

    def test_pausar_y_reanudar(self):
        self.assertEqual(self.lanzar(["--pausar", "1,5"]), 0)
        self.assertEqual(h.pausa_manual(self.dir / "pausa-manual", madrid(7, 13, 29)), madrid(7, 13, 30))
        self.assertIsNone(h.pausa_manual(self.dir / "pausa-manual", madrid(7, 13, 30)))
        self.lanzar([])
        self.no_arranca()
        self.assertIn("pausa manual hasta", self.texto)
        self.lanzar(["--estado"])
        self.assertIn("Pausa manual: hasta", self.texto)
        self.assertEqual(self.lanzar(["--reanudar"]), 0)
        self.lanzar([])
        self.mocks["siguiente_ticket"].assert_called_once()

    def test_pausar_invalido(self):
        for args in (["--pausar"], ["--pausar", "0"], ["--pausar", "-1"], ["--pausar", "x"],
                     ["--pausar", "nan"], ["--pausar", "1e12"]):
            self.assertEqual(self.lanzar(args), 1, args)
            self.assertFalse((self.dir / "pausa-manual").exists())

    def test_pausa_corrupta_o_sin_zona_se_ignora(self):
        for texto in ("basura", "2099-01-01T00:00:00"):
            (self.dir / "pausa-manual").write_text(texto)
            self.assertIsNone(h.pausa_manual(self.dir / "pausa-manual", madrid(7, 12)))

    def test_sesion_interactiva(self):
        with mock.patch.object(d, "salida_ps", return_value="1 ttys001 claude\n") as ps:
            self.lanzar([])
            ps.assert_not_called()
            self.lanzar([], pausa_sesion_interactiva=True)
            self.no_arranca()
            self.assertIn("sesión interactiva", self.texto)

    def test_si_ps_falla_se_sigue(self):
        with mock.patch.object(d, "salida_ps", side_effect=OSError("sin ps")):
            self.lanzar([], pausa_sesion_interactiva=True)
        self.mocks["siguiente_ticket"].assert_called_once()

    def test_estado(self):
        self.assertEqual(self.lanzar(["--estado"], franjas=NOCHES), 0)
        for parte in ("Consumo:", "Reserva: 40 %", "fuera de franja", "Pausa manual: no",
                      "Pausa por límite: no", "desactivada"):
            self.assertIn(parte, self.texto)
        self.no_arranca()


if __name__ == "__main__":
    unittest.main()
