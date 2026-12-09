"""CONV-25: descanso por talla, topes, reparto, corte, reintentos, README e intervalo de launchd."""
import datetime as dt
import json
import os
import re
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.test_ritmo import T, d

r = d.ritmo
c = d.config_despachador
RAIZ = Path(__file__).resolve().parent.parent


def reg(clave, inicio, resultado=None):
    x = {"clave": clave, "inicio": inicio.isoformat(), "coste": 0.1}
    if resultado:
        x["resultado"] = resultado
    return x


class TestConfigRitmo(unittest.TestCase):
    def cargar(self, datos):
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "c.json"
            ruta.write_text(json.dumps(datos))
            return c.cargar(ruta, {})

    def test_valores_por_defecto(self):
        cfg = self.cargar({})
        self.assertEqual(cfg.descanso_por_talla, {"xs": 2, "s": 10, "m": 20, "l": 30})
        self.assertEqual((cfg.tope_total, cfg.tope_proyecto, cfg.corte_fallos), (12, {}, 3))
        self.assertEqual(cfg.reintentos, {"max": 3, "espera_base_s": 30, "factor": 4})
        self.assertEqual(cfg.pesos_proyectos, {"CONV": 1, "BOLO": 1})

    def test_descanso_minutos_solo_vale_para_todas(self):
        cfg = self.cargar({"descanso_minutos": 5, "descanso_por_talla": {"xs": 1}})
        self.assertEqual(cfg.descanso_por_talla, {"xs": 1, "s": 5, "m": 5, "l": 5})

    def test_errores_claros(self):
        for datos, texto in (({"descanso_por_talla": {"xl": 5}}, "xl"),
                             ({"descanso_por_talla": {"s": -1}}, "descanso_por_talla.s"),
                             ({"tope_diario": {"total": 0}}, "tope_diario.total"),
                             ({"tope_diario": {"por_proyecto": {"ZZZ": 1}}}, "ZZZ"),
                             ({"corte_fallos": 1.5}, "corte_fallos"),
                             ({"reintentos": {"factor": 0}}, "reintentos.factor"),
                             ({"pesos_proyectos": {"CONV": 0, "BOLO": 0}}, "al menos un proyecto")):
            with self.assertRaises(c.ErrorConfig, msg=datos) as e:
                self.cargar(datos)
            self.assertIn(texto, str(e.exception))


class TestDescansoYTope(unittest.TestCase):
    P = d.Presupuesto(dia=99, semana=99, ventana_5h=None)

    def test_xs_cabe_a_los_3_min_y_l_no(self):
        regs = [reg("CONV-1", T(2026, 12, 8, 10, 0))]
        ahora = T(2026, 12, 8, 10, 3)
        self.assertTrue(d.cabe(d.TALLAS["talla-xs"], regs, ahora, self.P)[0])
        self.assertEqual(d.cabe(d.TALLAS["talla-l"], regs, ahora, self.P)[1], "descanso entre tickets")

    def test_elegir_salta_el_que_no_cabe_por_descanso(self):
        regs = [reg("CONV-1", T(2026, 12, 8, 10, 0))]
        cands = [{"clave": "CONV-5", "etiquetas": ["talla-l"]}, {"clave": "CONV-6", "etiquetas": ["talla-xs"]}]
        elegido, _ = d.elegir_ticket(cands, regs, T(2026, 12, 8, 10, 3), self.P)
        self.assertEqual(elegido["clave"], "CONV-6")

    def test_tope_total_por_proyecto_y_cambio_de_dia(self):
        p = d.Presupuesto(dia=99, semana=99, ventana_5h=None, tope_total=3, topes_proyecto=(("CONV", 2),))
        regs = [reg("CONV-1", T(2026, 12, 8, 8)), reg("CONV-2", T(2026, 12, 8, 9))]
        ahora = T(2026, 12, 8, 12)
        ok, motivo = d.cabe(d.TALLAS["talla-xs"], regs, ahora, p, "CONV-3")
        self.assertEqual((ok, motivo), (False, "tope diario de CONV: 2/2"))
        self.assertTrue(d.cabe(d.TALLAS["talla-xs"], regs, ahora, p, "BOLO-1")[0])
        regs.append(reg("BOLO-1", T(2026, 12, 8, 10)))
        self.assertIn("tope diario: 3/3", d.cabe(d.TALLAS["talla-xs"], regs, ahora, p, "BOLO-2")[1])
        self.assertTrue(d.cabe(d.TALLAS["talla-xs"], regs, T(2026, 12, 9, 8), p, "CONV-3")[0])


class TestReparto(unittest.TestCase):
    def cands(self, *claves):
        return [{"clave": k, "etiquetas": []} for k in claves]

    def test_pesos_2_a_1(self):
        cands = self.cands("CONV-1", "BOLO-1", "CONV-2", "BOLO-2", "CONV-3")
        orden = r.ordenar_por_pesos(cands, [], {"CONV": 2, "BOLO": 1}, T(2026, 12, 8, 9))
        self.assertEqual([x["clave"] for x in orden][:3], ["CONV-1", "CONV-2", "BOLO-1"])

    def test_sin_candidatos_de_uno_se_coge_el_otro_y_peso_cero_no_se_despacha(self):
        ahora = T(2026, 12, 8, 9)
        orden = r.ordenar_por_pesos(self.cands("BOLO-1", "CONV-1"), [], {"CONV": 0, "BOLO": 1}, ahora)
        self.assertEqual([x["clave"] for x in orden], ["BOLO-1"])
        orden = r.ordenar_por_pesos(self.cands("BOLO-1"), [], {"CONV": 5, "BOLO": 1}, ahora)
        self.assertEqual([x["clave"] for x in orden], ["BOLO-1"])

    def test_tiene_en_cuenta_lo_arrancado_hoy(self):
        regs = [reg("CONV-9", T(2026, 12, 8, 8))]
        orden = r.ordenar_por_pesos(self.cands("CONV-1", "BOLO-1"), regs, {"CONV": 1, "BOLO": 1}, T(2026, 12, 8, 9))
        self.assertEqual(orden[0]["clave"], "BOLO-1")


class TestCorte(unittest.TestCase):
    def regs(self, *resultados):
        return [reg(f"CONV-{i}", T(2026, 12, 8, 8 + i), x) for i, x in enumerate(resultados)]

    def test_racha(self):
        self.assertEqual(len(r.racha_fallos(self.regs("fallo", "fallo"))), 2)
        self.assertEqual(len(r.racha_fallos(self.regs("fallo", "fallo", "fallo"))), 3)
        self.assertEqual(len(r.racha_fallos(self.regs("fallo", "fallo", "ok", "fallo"))), 1)
        self.assertEqual(len(r.racha_fallos(self.regs("fallo", "limite", "fallo", None))), 2)
        desde = T(2026, 12, 8, 9, 30)
        self.assertEqual(len(r.racha_fallos(self.regs("fallo", "fallo", "fallo", "fallo"), desde)), 2)

    def test_main_corta_y_reanuda(self):
        with tempfile.TemporaryDirectory() as tmp:
            logs = Path(tmp)
            consumo = logs / "consumo.jsonl"
            consumo.write_text("".join(json.dumps(x) + "\n" for x in self.regs("fallo", "fallo", "fallo")))
            with mock.patch.multiple(d, LOGS=logs, CONSUMO=consumo, log=mock.DEFAULT) as m:
                d.revisar_corte(3, T(2026, 12, 8, 12))
                self.assertIn("CORTE: 3 fallos seguidos (CONV-2, CONV-1, CONV-0)", r.leer_corte(logs / "corte"))
                self.assertIn("CORTE", m["log"].call_args.args[0])
                with mock.patch.object(d.sys, "argv", ["d", "--reanudar"]):
                    self.assertEqual(d.main(reloj=lambda: dt.datetime(2026, 12, 8, 13).astimezone()), 0)
                self.assertIsNone(r.leer_corte(logs / "corte"))
                d.revisar_corte(3, T(2026, 12, 8, 14))
                self.assertIsNone(r.leer_corte(logs / "corte"))

    def test_main_no_arranca_con_corte(self):
        with tempfile.TemporaryDirectory() as tmp:
            logs = Path(tmp)
            r.escribir_corte(logs / "corte", T(2026, 12, 8), "CORTE: 3 fallos seguidos (A-1)")
            ruta = logs / "c.json"
            ruta.write_text("{}")
            with mock.patch.multiple(d, LOGS=logs, CONSUMO=logs / "c.jsonl", PAUSA=logs / "p", RUTA_CONFIG=ruta,
                                     log=mock.DEFAULT, cargar_token=mock.DEFAULT,
                                     siguiente_ticket=mock.DEFAULT) as m, \
                    mock.patch.object(d.sys, "argv", ["d"]):
                self.assertEqual(d.main(reloj=lambda: dt.datetime(2026, 12, 8, 12).astimezone()), 0)
            m["siguiente_ticket"].assert_not_called()
            self.assertIn("CORTE activo", m["log"].call_args.args[0])

    def test_fallo_previo_al_agente_no_cuenta(self):
        with tempfile.TemporaryDirectory() as tmp:
            logs = Path(tmp)
            with mock.patch.multiple(d, LOGS=logs, CONSUMO=logs / "consumo.jsonl", log=mock.DEFAULT):
                d.anotar_resultado({"clave": "CONV-1"}, "fallo", False, [])  # sin «inicio»: no hay registro
                d.revisar_corte(1, T(2026, 12, 8))
            self.assertIsNone(r.leer_corte(logs / "corte"))


class TestReintentos(unittest.TestCase):
    def lanzar(self, fallos, error=OSError("connection reset")):
        esperas, llamadas = [], []

        def fn():
            llamadas.append(1)
            if len(llamadas) <= fallos:
                raise error
            return "ok"
        try:
            return r.con_reintentos(fn, r.es_transitorio, esperas.append, 3, 30, 4), esperas, llamadas
        except Exception as e:
            return e, esperas, llamadas

    def test_funciona_a_la_tercera(self):
        res, esperas, _ = self.lanzar(2)
        self.assertEqual((res, esperas), ("ok", [30, 120]))

    def test_falla_siempre(self):
        res, esperas, llamadas = self.lanzar(99)
        self.assertIsInstance(res, OSError)
        self.assertEqual((esperas, len(llamadas)), ([30, 120, 480], 4))

    def test_no_transitorio_no_reintenta(self):
        res, esperas, llamadas = self.lanzar(99, RuntimeError("tests fallan"))
        self.assertEqual((esperas, len(llamadas)), ([], 1))
        self.assertFalse(r.es_transitorio(d.ErrorLimiteUso("timeout", T(2026, 12, 9))))
        self.assertFalse(r.es_transitorio(d.ErrorCI("timed out esperando CI")))
        self.assertTrue(r.es_transitorio(RuntimeError("HTTP 503 Service Unavailable")))

    def test_preparar_worktree_reintenta_el_fetch(self):
        with tempfile.TemporaryDirectory() as tmp:
            llamadas = []

            def sh(*args, **kw):
                llamadas.append(args)
                if args[:2] == ("git", "fetch") and len(llamadas) < 3:
                    raise RuntimeError("fatal: Could not resolve host: github.com")
                return ""
            proyecto = mock.Mock(repo=Path(tmp), worktrees=Path(tmp) / "w")
            with mock.patch.object(d, "sh", sh), mock.patch.object(d, "proyecto_de", return_value=proyecto), \
                    mock.patch.object(d.time, "sleep") as dormir, mock.patch.object(d, "log"):
                d.preparar_worktree({"clave": "CONV-1", "resumen": "x"})
            self.assertEqual([x.args[0] for x in dormir.call_args_list], [30, 120])


class TestReadme(unittest.TestCase):
    def test_valores_por_defecto_documentados(self):
        readme = (RAIZ / "README.md").read_text()
        self.assertIn('`{"xs": 2, "s": 10, "m": 20, "l": 30}`', readme)
        self.assertIn(f"total {c.TOPE_DIARIO_TOTAL}, por proyecto sin tope", readme)
        self.assertIn(f"| `corte_fallos` | Fallos seguidos que activan el corte | {c.CORTE_FALLOS} |", readme)
        self.assertIn('`{"max": 3, "espera_base_s": 30, "factor": 4}`', readme)
        self.assertIn('`{"CONV": 1, "BOLO": 1}`', readme)
        self.assertEqual(c.DESCANSO_POR_TALLA, {"xs": 2, "s": 10, "m": 20, "l": 30})
        self.assertEqual(c.REINTENTOS, {"max": 3, "espera_base_s": 30, "factor": 4})


class TestIntervalo(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        bin = self.home / "bin"
        bin.mkdir()
        self.activo = self.home / "activo"
        # launchctl falso: «print» tiene éxito solo si existe el fichero «activo»
        falso = bin / "launchctl"
        falso.write_text(f'#!/bin/sh\necho "$@" >> "{self.home}/llamadas"\n'
                         f'[ "$1" = print ] && [ -e "{self.activo}" ]\nexit 0\n')
        falso.chmod(falso.stat().st_mode | stat.S_IXUSR)
        self.env = {**os.environ, "HOME": str(self.home), "PATH": f"{bin}:{os.environ['PATH']}"}
        self.logs = RAIZ / "logs"

    def correr(self, *args):
        # el script trabaja en logs/ del repo: se guarda y restaura el intervalo
        previo = (self.logs / "intervalo")
        guardado = previo.read_text() if previo.exists() else None
        self.addCleanup(lambda: previo.write_text(guardado) if guardado is not None else previo.unlink(missing_ok=True))
        return subprocess.run(["zsh", str(RAIZ / "scripts" / "despachador-control.sh"), *args],
                              env=self.env, capture_output=True, text=True)

    def plist(self):
        return (self.home / "Library/LaunchAgents/dev.agentes-lab.despachador.plist").read_text()

    def test_intervalo_apagado_se_guarda_y_encender_lo_respeta(self):
        p = self.correr("intervalo", "15")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("15 minutos", p.stdout)
        p = self.correr("encender")
        self.assertIn("StartInterval</key><integer>900</integer>", self.plist())
        self.assertIn("cada 15 minutos", p.stdout)

    def test_intervalo_encendido_regenera_y_recarga(self):
        self.activo.write_text("")
        p = self.correr("intervalo", "5")
        self.assertIn("StartInterval</key><integer>300</integer>", self.plist())
        self.assertIn("bootstrap", (self.home / "llamadas").read_text())
        self.assertIn("cada 5 minutos", p.stdout)
        self.assertIn("<integer>600</integer>", (RAIZ / "scripts" / "despachador.plist").read_text())

    def test_valores_invalidos(self):
        for v in ("0", "-3", "abc", "1.5", ""):
            p = self.correr("intervalo", v)
            self.assertEqual(p.returncode, 1, v)
            self.assertIn("Intervalo no válido", p.stdout)


if __name__ == "__main__":
    unittest.main()
