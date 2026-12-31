import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.test_ritmo import T, d, reg

c = d.config_despachador


class TestConfig(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ruta = Path(tmp.name) / "despachador.json"

    def cargar(self, datos, env={}):
        self.ruta.write_text(datos if isinstance(datos, str) else json.dumps(datos))
        return c.cargar(self.ruta, env)

    def test_fichero_del_repo_es_el_perfil_pro(self):
        cfg = c.cargar(d.RUTA_CONFIG, {})
        self.assertEqual(cfg.plan, "pro")
        self.assertEqual(d.presupuesto_de_config(cfg), d.Presupuesto(dia_dinamico=True, aprovechar_horas=36))
        self.assertEqual(cfg.modelo, d.MODELO_AGENTE)

    def test_notificar_y_ticket_tracker(self):
        cfg = self.cargar({})
        self.assertFalse(cfg.notificar)
        self.assertIsNone(cfg.ticket_tracker)
        cfg = self.cargar({"notificar": True, "ticket_tracker": "ARQ-9"})
        self.assertTrue(cfg.notificar)
        self.assertEqual(cfg.ticket_tracker, "ARQ-9")

    def test_notificar_y_ticket_tracker_invalidos(self):
        with self.assertRaises(c.ErrorConfig):
            self.cargar({"notificar": "si"})
        with self.assertRaises(c.ErrorConfig):
            self.cargar({"ticket_tracker": "nada"})

    def test_topes_pesos_y_reintentos_tienen_defaults_y_son_configurables(self):
        cfg = self.cargar({})
        self.assertEqual((cfg.tope_diario_total, cfg.tope_diario_por_proyecto), (12, {}))
        self.assertEqual(cfg.pesos_proyectos, {"ARQ": 1, "BOLO": 1})
        self.assertEqual(cfg.reintentos_fetch, {"max": 3, "espera_base_s": 30, "factor": 4})
        cfg = self.cargar({"tope_diario": {"total": 8, "por_proyecto": {"BOLO": 3}},
                           "pesos_proyectos": {"ARQ": 2, "BOLO": 1},
                           "reintentos": {"max": 2, "espera_base_s": 5, "factor": 3}})
        self.assertEqual((cfg.tope_diario_total, cfg.tope_diario_por_proyecto), (8, {"BOLO": 3}))
        self.assertEqual(cfg.pesos_proyectos, {"ARQ": 2, "BOLO": 1})
        self.assertEqual(cfg.reintentos_fetch, {"max": 2, "espera_base_s": 5, "factor": 3.0})

    def test_topes_pesos_y_reintentos_invalidos(self):
        for datos in ({"tope_diario": {"total": True}},
                      {"tope_diario": {"por_proyecto": {"ARQ": 0}}},
                      {"pesos_proyectos": {"ARQ": 0, "BOLO": 0}},
                      {"reintentos": {"factor": 1}}):
            with self.subTest(datos=datos), self.assertRaises(c.ErrorConfig):
                self.cargar(datos)

    def test_sin_fichero_es_pro(self):
        self.assertEqual(c.cargar(self.ruta, {}).plan, "pro")

    def test_perfil_fichero_y_entorno(self):
        datos = {"plan": "max5", "presupuestos": {"dia": 10}, "descanso_minutos": 5,
                 "modelo": "haiku", "tareas": {"resumen": {"horario": "08:30", "tope": 0.5}}}
        cfg = self.cargar(datos, {"DESPACHADOR_PRESUPUESTO_SEMANA": "50,5", "DESPACHADOR_REINICIO": "jue 18"})
        self.assertEqual((cfg.dia, cfg.ventana_5h, cfg.semana, cfg.reinicio), (10, 20, 50.5, (3, 18)))
        self.assertEqual((cfg.descanso_minutos, cfg.modelo), (5, "haiku"))
        self.assertEqual(self.cargar(datos, {"DESPACHADOR_PRESUPUESTO_DIA": "2"}).dia, 2)

    def test_api_sin_ventana_de_5h(self):
        p = d.presupuesto_de_config(self.cargar({"plan": "api", "reinicio": "vie 09", "presupuestos": {"dia": 5}}))
        self.assertIsNone(p.ventana_5h)
        self.assertEqual(p.reinicio, (0, 0))
        ahora = T(2026, 12, 8, 12)
        gasto = [reg(T(2026, 12, 8, 11), 4.0)]
        self.assertEqual(d.cabe(d.TALLAS["talla-s"], gasto, ahora, p), (True, "ok"))
        self.assertNotIn("5 h", d.estado_presupuesto(gasto, ahora, p))

    def test_descanso_configurable(self):
        r, ahora = [reg(T(2026, 12, 8, 11, 50), 0.1)], T(2026, 12, 8, 12)
        self.assertTrue(d.cabe(d.TALLAS["talla-s"], r, ahora, d.Presupuesto(descanso=5 * 60))[0])
        self.assertFalse(d.cabe(d.TALLAS["talla-s"], r, ahora, d.Presupuesto(descanso=20 * 60))[0])

    def test_errores_legibles(self):
        casos = [
            ({"presupuestos": {"dia": -1}}, "presupuestos.dia"),
            ({"presupuestos": {"dia": "6"}}, "presupuestos.dia"),
            ('{"presupuestos": {"dia": NaN}}', "presupuestos.dia"),
            ({"descanso_minutos": -5}, "descanso_minutos"),
            ({"tareas": {"x": {"tope": -1}}}, "tareas.x.tope"),
            ({"tareas": {"x": {"horario": "25:00"}}}, "horario"),
            ({"presupesto": {}}, "clave desconocida «presupesto»"),
            ({"presupuestos": {"mes": 1}}, "clave desconocida «mes»"),
            ({"plan": "gratis"}, "plan desconocido"),
            ({"plan": []}, "plan desconocido"),
            ({"plan": "api", "presupuestos": {"5h": 1}}, "ventanas de cuota"),
            ({"reinicio": "viernez 09"}, "reinicio mal escrito"),
            ({"reinicio": "vie 24"}, "reinicio mal escrito"),
            ({"reinicio": "vie"}, "reinicio mal escrito"),
            ({"modelo": "opus"}, "modelo"),
            ("{plan: pro}", "línea 1"),
            ("[]", "objeto"),
        ]
        for datos, mensaje in casos:
            with self.subTest(datos=datos):
                with self.assertRaisesRegex(c.ErrorConfig, mensaje):
                    self.cargar(datos)

    def test_entorno_mal_escrito(self):
        for env in ({"DESPACHADOR_PRESUPUESTO_DIA": "-1"}, {"DESPACHADOR_PRESUPUESTO_5H": "mucho"},
                    {"DESPACHADOR_REINICIO": "viernes a las 9"}):
            with self.subTest(env=env):
                with self.assertRaisesRegex(c.ErrorConfig, next(iter(env))):
                    self.cargar({}, env)

    def test_reinicio_admite_nombre_completo_y_acentos(self):
        self.assertEqual(c.leer_reinicio("Miércoles 9:00", "x"), (2, 9))

    def test_main_falla_con_mensaje_legible(self):
        self.ruta.write_text('{"plam": "pro"}')
        salida = io.StringIO()
        with mock.patch.object(d, "RUTA_CONFIG", self.ruta), mock.patch.object(d, "LOGS", self.ruta.parent), \
                mock.patch.object(d, "PAUSA", self.ruta.parent / "pausa-hasta"), \
                mock.patch.object(d.sys, "argv", ["despachador.py", "--estado"]), \
                contextlib.redirect_stdout(salida):
            self.assertEqual(d.main(), 1)
        self.assertIn("clave desconocida «plam»", salida.getvalue())


if __name__ == "__main__":
    unittest.main()
