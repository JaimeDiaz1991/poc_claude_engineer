import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))
import cuadre  # noqa: E402
import gasto  # noqa: E402

T0 = dt.datetime(2026, 12, 18, 16, 30)   # semana que empieza el viernes 18 a las 16:00
SEMANA = gasto.semana_cuota(T0)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.raiz = Path(self.tmp.name) / "gasto"
        self.addCleanup(self.tmp.cleanup)

    def lectura(self, motor, pct, dias):
        return cuadre.anotar_lectura(motor, pct, T0 + dt.timedelta(days=dias), "test", self.raiz)

    def evento(self, motor, coste, dias, n=[0]):
        n[0] += 1
        ts = (T0 + dt.timedelta(days=dias, minutes=n[0])).isoformat(timespec="seconds")
        gasto.apuntar({"motor_pagador": motor, "ticket": f"ARQ-{n[0]}", "ts": ts, "fase": "completa",
                       "coste_nativo_micro": gasto.a_micro(coste), "fuente": "total_cost_usd"}, raiz=self.raiz)


class TestCuadre(Base):
    def test_sin_dato_con_una_lectura(self):
        self.lectura("claude", 10, 0)
        r = cuadre.cuadrar(SEMANA, self.raiz)
        self.assertEqual(r["claude"]["estado"], "sin dato")
        self.assertEqual(r["alertas"], [])
        self.assertIn("sin dato", cuadre.informe(r))

    def test_sin_dato_si_el_porcentaje_no_avanza(self):
        self.lectura("claude", 10, 0)
        self.lectura("claude", 10, 1)  # repetida: no se anota
        self.assertEqual(cuadre.cuadrar(SEMANA, self.raiz)["claude"]["estado"], "sin dato")

    def test_cuadra_dentro_de_tolerancia(self):
        self.lectura("claude", 10, 0)
        self.evento("claude", 11.4, 1)      # 10 % de 120 = 12 $eq; el libro explica 11.4 (5 % de residuo)
        self.lectura("claude", 20, 2)
        c = cuadre.cuadrar(SEMANA, self.raiz)["claude"]
        self.assertAlmostEqual(c["capacidad_observada_eq_por_pct"], 1.14)
        self.assertAlmostEqual(c["residuo_pct"], 5.0)
        self.assertEqual(cuadre.cuadrar(SEMANA, self.raiz)["alertas"], [])

    def test_residuo_alto_alerta_y_propone_tarifas_sin_aplicar(self):
        self.lectura("claude", 10, 0)
        self.evento("claude", 9.0, 1)       # explica 9 de 12 $eq: residuo 25 %
        self.lectura("claude", 20, 2)
        r = cuadre.cuadrar(SEMANA, self.raiz)
        self.assertAlmostEqual(r["claude"]["residuo_pct"], 25.0)
        self.assertGreater(r["claude"]["residuo_eur"], 0)
        self.assertTrue(any("cobertura" in a for a in r["alertas"]))
        self.assertEqual(r["propuesta_tarifas"]["capacidad_eq_semana"], 90.0)
        self.assertFalse(r["propuesta_tarifas"]["aplicada"])
        self.assertEqual(gasto.cargar_tarifas()["motores"]["claude"]["capacidad_eq_semana"], 120)

    def test_avisar_log_y_tracker(self):
        self.lectura("claude", 10, 0)
        self.lectura("claude", 20, 2)       # libro vacío: residuo 100 %
        r = cuadre.cuadrar(SEMANA, self.raiz)
        log, api = [], []
        cuadre.avisar(r, log.append, lambda c, t: api.append((c, t)), "ARQ-9")
        self.assertEqual(len(log), len(r["alertas"]))
        self.assertEqual(api[0][0], "ARQ-9")
        cuadre.avisar(r, log.append, None, None)  # sin tracker no falla

    def test_codex_manual_entra_en_el_cuadre(self):
        self.lectura("codex", 5, 0)
        self.evento("codex", 2.0, 1)
        self.lectura("codex", 15, 3)
        x = cuadre.cuadrar(SEMANA, self.raiz)["codex"]
        self.assertEqual(x["estado"], "ok")
        self.assertAlmostEqual(x["usd_por_pct"], 0.2)
        self.assertAlmostEqual(x["libro_eur"], 1.84)

    def test_codex_sin_lecturas_es_sin_dato(self):
        self.assertEqual(cuadre.cuadrar(SEMANA, self.raiz)["codex"]["estado"], "sin dato")


class TestLecturas(Base):
    def test_valores_invalidos_no_se_anotan(self):
        for malo in (None, True, "5", -1, 101):
            self.assertIsNone(cuadre.anotar_lectura("claude", malo, T0, "t", self.raiz))
        self.assertEqual(cuadre.leer_lecturas(self.raiz), [])

    def test_copia_cuota_json_y_no_duplica(self):
        ruta = Path(self.tmp.name) / "cuota.json"
        ruta.write_text(json.dumps({"semana": 12.5, "anotado": T0.isoformat(), "origen": "claude-code"}))
        self.assertIsNotNone(cuadre.anotar_desde_cuota_json(ruta, self.raiz))
        self.assertIsNone(cuadre.anotar_desde_cuota_json(ruta, self.raiz))
        self.assertEqual(len(cuadre.leer_lecturas(self.raiz)), 1)

    def test_lineas_corruptas_se_ignoran(self):
        self.lectura("claude", 1, 0)
        with open(self.raiz / "cuota-lecturas.jsonl", "a") as f:
            f.write("basura\n")
        self.assertEqual(len(cuadre.leer_lecturas(self.raiz)), 1)




class _Proc:
    def __init__(self, respuestas):
        import io
        self.stdin = io.StringIO()
        self.stdout = io.StringIO("".join(json.dumps(r) + "\n" for r in respuestas))
        self.killed = False

    def kill(self):
        self.killed = True


class TestCodexAppServer(unittest.TestCase):
    def test_proceso_mudo_respeta_el_plazo(self):
        # ARQ-249 (revisión): un app-server que no responde no debe colgar el cuadre
        import time as _t
        lanzar = lambda: subprocess.Popen(["sleep", "30"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        ini = _t.monotonic()
        self.assertIsNone(cuadre.leer_codex_app_server(lanzar, timeout=0.5))
        self.assertLess(_t.monotonic() - ini, 5)

    def test_extrae_la_ventana_semanal(self):
        r = {"rateLimits": {"primary": {"usedPercent": 5, "windowDurationMins": 300},
                            "secondary": {"usedPercent": 42.5, "windowDurationMins": 10080}}}
        self.assertEqual(cuadre.extraer_pct_codex(r), 42.5)

    def test_sin_pct_es_none(self):
        self.assertIsNone(cuadre.extraer_pct_codex({"rateLimits": {}}))
        self.assertIsNone(cuadre.extraer_pct_codex(None))

    def test_lee_del_app_server(self):
        proc = _Proc([{"id": 1, "result": {}},
                      {"id": 2, "result": {"rateLimits": {"primary": {"usedPercent": 30, "windowDurationMins": 10080}}}}])
        self.assertEqual(cuadre.leer_codex_app_server(lambda: proc), 30.0)
        self.assertTrue(proc.killed)

    def test_si_no_lo_expone_es_none(self):
        proc = _Proc([{"id": 1, "result": {}}, {"id": 2, "error": {"message": "x"}}])
        self.assertIsNone(cuadre.leer_codex_app_server(lambda: proc))

    def test_sin_codex_no_lanza(self):
        def falla():
            raise FileNotFoundError("codex")
        self.assertIsNone(cuadre.leer_codex_app_server(falla))


if __name__ == "__main__":
    unittest.main()
