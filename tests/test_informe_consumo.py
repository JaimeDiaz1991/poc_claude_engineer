"""Tests del informe de consumo y alertas (ARQ-29). Sin red ni jira: la API se simula."""
import datetime as dt
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))
import config_despachador  # noqa: E402
import costes  # noqa: E402
import informe_consumo as ic  # noqa: E402

T = dt.datetime
D0, D1 = T(2026, 12, 4, 9), T(2026, 12, 11, 9)  # semana de cuota
TOPES = {"XS": 0.6, "S": 1.1, "M": 1.8, "L": 3.0}


def reg(dia, coste, clave="ARQ-1", talla="M", limite=False):
    return {"inicio": T(2026, 12, dia, 12).isoformat(), "clave": clave, "talla": talla,
            "coste": coste, "limite": limite}


REGS = [reg(5, 1.0, "BOLO-1", "S"), reg(6, 2.0, "ARQ-2", "M"), reg(6, 0.5, "ARQ-2", "M"),
        reg(3, 9.0, "ARQ-9"), reg(7, None, "ARQ-3", "M"), reg(8, 1.0, "ARQ-4", None)]


class TestNucleo(unittest.TestCase):
    def test_agrupar(self):
        a = ic.agrupar(REGS, D0, D1)
        self.assertEqual(a["por_ticket"]["ARQ-2"], 2.5)
        self.assertEqual(a["por_proyecto"], {"BOLO": 1.0, "ARQ": 3.5})
        self.assertEqual(a["por_talla"], {"S": 1.0, "M": 2.5})
        self.assertNotIn("ARQ-9", a["por_ticket"])         # fuera de la semana
        self.assertEqual(a["sin_dato"], ["ARQ-3", "ARQ-4"])  # nunca como 0

    def test_gasto_vs_presupuesto(self):
        self.assertEqual(ic.gasto_vs_presupuesto(0, 35)["pct_presupuesto"], 0)
        v = ic.gasto_vs_presupuesto(42, 35, 20)
        self.assertEqual((v["pct_presupuesto"], v["limite"], v["pct_limite"]), (120, 20, 210))
        self.assertEqual(ic.gasto_vs_presupuesto(7, 35)["pct_limite"], 20)

    def test_topes(self):
        r = ic.topes_superados([reg(5, 1.8), reg(5, 1.79), reg(5, 1, talla="Z"), reg(5, None)], TOPES)
        self.assertEqual([x["coste"] for x in r["superados"]], [1.8])
        self.assertEqual(len(r["sin_dato"]), 2)

    def test_umbrales(self):
        u = ic.umbrales
        self.assertEqual(u(27.9, 35, []), [])
        self.assertEqual(u(28, 35, []), [80])
        self.assertEqual(u(35, 35, []), [80, 100])
        self.assertEqual(u(35, 35, [80, 100]), [])
        self.assertEqual(u(36.75, 35, []), [80, 100])  # salta de 70 a 105
        self.assertEqual(u(30, 35, [80]), [])

    def test_semanas_y_fallidas(self):
        s = ic.semanas(REGS, (4, 9), 2, T(2026, 12, 9))
        self.assertEqual([x["gasto"] for x in s], [9.0, 4.5])  # sin coste no suma
        f = ic.fallidas([reg(5, 1, "A-1", limite=True), reg(5, 1, "A-2"), reg(5, 1, "A-3")],
                        {"A-2": "error", "A-3": "ok"})
        self.assertEqual([(x["clave"], x["estado"]) for x in f], [("A-1", "limite"), ("A-2", "error")])


class TestAlertas(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.estado = self.dir / "alertas.json"
        self.regs = [reg(5, 30.0)]
        self.logs = []

    def evaluar(self, regs=None, api=None, clave="ARQ-7", inicio=D0):
        return ic.evaluar_alertas(regs or self.regs, 35, inicio, self.estado, clave, api, self.logs.append)

    def test_una_vez_por_umbral_y_semana(self):
        api = mock.Mock()
        self.assertEqual(self.evaluar(api=api), [80])
        self.assertEqual(self.evaluar(api=api), [])
        api.assert_called_once()
        self.assertEqual(self.evaluar(regs=[reg(5, 36)], api=api), [100])
        # semana nueva: el estado se reinicia
        r = [reg(12, 30.0)]
        self.assertEqual(self.evaluar(regs=r, inicio=D1), [80])

    def test_errores_y_sin_tracker(self):
        api = mock.Mock(side_effect=RuntimeError("jira caido"))
        self.assertEqual(self.evaluar(api=api), [80])  # no propaga
        sin = mock.Mock()
        self.estado.unlink()
        self.evaluar(api=sin, clave=None)
        sin.assert_not_called()
        self.assertTrue(self.logs)  # siempre queda en el log

    def test_notificar(self):
        ej = mock.Mock()
        self.assertFalse(ic.notificar("t", "x", False, ej, "darwin"))
        self.assertFalse(ic.notificar("t", "x", True, ej, "linux"))
        ej.assert_not_called()
        self.assertTrue(ic.notificar('a"b', 'di "hola"', True, ej, "darwin"))
        self.assertIn('\\"hola\\"', ej.call_args[0][0][2])
        ej.side_effect = OSError("sin osascript")
        self.assertFalse(ic.notificar("t", "x", True, ej, "darwin"))


class TestInforme(unittest.TestCase):
    def setUp(self):
        self.cfg = config_despachador.cargar(None, {})
        self.f = costes.Factores()
        self.inf = ic.informe(REGS, self.cfg, T(2026, 12, 9), self.f, {"ARQ-2": "error"})

    def test_aviso_de_gasto_acumulado(self):
        for coste in (5.0, 1000.0):  # un solo día de datos; el segundo supera la cuota
            inf = ic.informe([reg(5, coste)], self.cfg, T(2026, 12, 5, 18), self.f)
            cuota = inf["presupuesto"]["presupuesto"]
            self.assertIn(f"Gasto acumulado de la semana: {coste:.2f} $eq de una cuota semanal de "
                          f"{cuota:.2f} $eq ({coste / cuota * 100:.0f} %)", ic.a_texto(inf))
        self.assertGreater(inf["presupuesto"]["pct_presupuesto"], 100)

    def test_cuadra_con_el_calculo(self):
        self.assertEqual(self.inf["total_usd"], 4.5)
        self.assertEqual(self.inf["total_eur"], round(costes.a_eur(4.5, self.f), 4))
        self.assertEqual(self.inf["sin_dato"], ["ARQ-3", "ARQ-4"])
        self.assertEqual(self.inf["fallidas"][0]["estado"], "error")

    def test_json(self):
        d = json.loads(json.dumps(self.inf))
        for k in ("total_usd", "por_talla", "por_proyecto", "semanas", "fallidas", "sin_dato", "presupuesto"):
            self.assertIn(k, d)

    def test_texto(self):
        t = ic.a_texto(self.inf)
        self.assertNotIn("Proyección al reinicio", t)
        self.assertNotIn("proyeccion_usd", self.inf)
        self.assertIn("EUR", t)
        self.assertIn("ARQ-3", t)

    def test_html_sin_urls_externas(self):
        h = ic.a_html(self.inf, self.f)
        self.assertNotIn("<script", h)
        self.assertNotIn("<link", h)
        urls = re.findall(r"https?://[^\s\"'<>]+", h)
        self.assertEqual(set(urls), {"http://www.w3.org/2000/svg"})
        self.assertEqual(h.count("<table>"), 5)
        self.assertIn(f"{costes.a_eur(2.5, self.f):.3f}", h)  # EUR de ARQ-2
        sec = h.split("Sin presupuesto / sin dato")[1]
        self.assertIn("ARQ-3", sec)  # sin dato aparte, no como 0

    def test_html_escapa(self):
        inf = dict(self.inf, por_ticket={"<b>X-1": 1.0}, sin_dato=["<i>"])
        h = ic.a_html(inf, self.f)
        self.assertNotIn("<b>X-1", h)
        self.assertIn("&lt;b&gt;X-1", h)

    def test_cli_html_por_defecto_en_logs(self):
        d = Path(tempfile.mkdtemp())
        (d / "consumo.jsonl").write_text("\n".join(json.dumps(r) for r in REGS))
        with mock.patch("builtins.print"):
            self.assertEqual(ic.main(["--logs", str(d), "--html"], T(2026, 12, 9)), 0)
        self.assertTrue((d / "informe-semanal.html").exists())


if __name__ == "__main__":
    unittest.main()
