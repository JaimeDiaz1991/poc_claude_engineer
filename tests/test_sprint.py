"""Tests del sprint semanal (ARQ-81). Sin red ni jira: las consultas se inyectan."""
import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))
import sprint as sp  # noqa: E402

T = dt.datetime


def inf(total=3.0, fallidas=(), regs=4, ini="2026-12-04T16:00", fin="2026-12-11T16:00"):
    return {"semana_inicio": ini, "semana_fin": fin, "total_usd": total, "total_eur": total * 0.9,
            "presupuesto": {"presupuesto": 10.0, "pct_presupuesto": total * 10},
            "por_proyecto": {"ARQ": total}, "por_talla": {"M": total}, "por_ticket": {"ARQ-1": total},
            "topes_superados": {"superados": [{"clave": "ARQ-2", "coste": 2.0, "tope": 1.8}], "sin_dato": []},
            "fallidas": list(fallidas), "ejecuciones": regs}


TICKETS = [
    {"clave": "ARQ-1", "resumen": "Uno", "estado": "Finalizada", "version": "1.2.0", "etiquetas": []},
    {"clave": "BOLO-3", "resumen": "Tres", "estado": "Finalizada", "version": "0.4.0", "etiquetas": []},
    {"clave": "ARQ-2", "resumen": "Dos", "estado": "En curso", "version": None, "etiquetas": ["bloqueado"]},
    {"clave": "ARQ-4", "resumen": "Cuatro", "estado": "Tareas por hacer", "version": None, "etiquetas": []},
]


class TestSprint(unittest.TestCase):
    def test_clasificacion_y_dias(self):
        s = sp.construir_sprint(inf(), None, TICKETS, T(2026, 12, 8, 16))
        self.assertEqual(s["dias_restantes"], 3)
        self.assertEqual([t["clave"] for t in s["abordados"]], ["ARQ-1", "BOLO-3"])
        self.assertEqual([t["clave"] for t in s["bloqueados"]], ["ARQ-2"])
        self.assertEqual([t["clave"] for t in s["arrastrados"]], ["ARQ-4"])
        self.assertEqual(s["gastado"], 3.0)
        self.assertEqual(s["presupuesto"], 10.0)

    def test_dias_no_negativos(self):
        s = sp.construir_sprint(inf(), None, [], T(2026, 12, 20))
        self.assertEqual(s["dias_restantes"], 0)

    def test_markdown(self):
        s = sp.construir_sprint(inf(3.0), inf(2.0), TICKETS, T(2026, 12, 11, 16))
        md = sp.a_markdown(s)
        for txt in ("Hecho", "Gasto", "Incidencias", "ARQ-1", "1.2.0", "BOLO", "0.4.0",
                    "+1.00", "<!-- diagnostico ARQ-128 -->", "Éxito a la primera"):
            self.assertIn(txt, md)

    def test_semana_vacia(self):
        s = sp.construir_sprint(inf(0.0, regs=0), None, [], T(2026, 12, 11, 16))
        md = sp.a_markdown(s)
        self.assertIn("Nada finalizado", md)

    def test_exito_primera(self):
        fall = [{"clave": "ARQ-1", "inicio": "x", "estado": "error"}]
        s = sp.construir_sprint(inf(fallidas=fall), None, TICKETS, T(2026, 12, 11))
        self.assertEqual(s["exito_primera"], 1)  # BOLO-3 sí; ARQ-1 tuvo un fallo
        self.assertIn("aproximado", sp.a_markdown(s))

    def test_exito_exacto_con_ejecuciones_por_ticket(self):
        i = inf()
        i["ejecuciones_por_ticket"] = {"ARQ-1": 1, "BOLO-3": 2}
        s = sp.construir_sprint(i, None, TICKETS, T(2026, 12, 11))
        self.assertEqual(s["exito_primera"], 1)
        self.assertNotIn("aproximado", sp.a_markdown(s))

    def test_estado_done_equivale_a_finalizada(self):
        ts = [{"clave": "ARQ-9", "resumen": "x", "estado": "Done", "version": None, "etiquetas": []}]
        s = sp.construir_sprint(inf(), None, ts, T(2026, 12, 11))
        self.assertEqual(len(s["abordados"]), 1)

    def test_jql_acotado_a_la_ventana(self):
        q = sp.jql_sprint("2026-12-04T16:00", "2026-12-11T16:00")
        self.assertIn('resolved >= "2026-12-04 16:00"', q)
        self.assertIn('resolved < "2026-12-11 16:00"', q)
        self.assertNotIn("-7d", q)
        self.assertIn("resolution = EMPTY", q)

    def test_parseo_raw(self):
        crudo = json.dumps([
            {"key": "ARQ-1", "fields": {"summary": "Uno", "status": {"name": "Finalizada"},
                                        "labels": ["a", "b"], "fixVersions": [{"name": "v1.2.0"}]}},
            {"key": "ARQ-2", "fields": {"summary": "Dos", "status": {"name": "En curso"},
                                        "labels": ["bloqueado"], "fixVersions": []}},
            {"fields": {"summary": "sin clave"}}])
        r = sp.parsear_issues(crudo)
        self.assertEqual([x["clave"] for x in r], ["ARQ-1", "ARQ-2"])
        self.assertEqual(r[0]["version"], "1.2.0")
        self.assertEqual(r[0]["etiquetas"], ["a", "b"])
        self.assertIsNone(r[1]["version"])
        self.assertEqual(sp.parsear_issues("no es json"), [])

    def test_comentar_usa_template(self):
        with mock.patch.object(sp.subprocess, "run") as run:
            sp.comentar_jira("ARQ-66", "TEXTO LARGO")
        args = run.call_args[0][0]
        self.assertIn("--template", args)
        self.assertNotIn("TEXTO LARGO", args)

    def test_main_semana_pasada(self):
        llamadas = []

        def informe_fn(ref, pasada):
            llamadas.append((ref, pasada))
            return inf(total=2.0 if len(llamadas) == 1 else 1.0)
        enviados = []
        with tempfile.TemporaryDirectory() as d:
            rc = sp.main(["--semana-pasada", "--comentar"], T(2026, 12, 11, 17), informe_fn=informe_fn,
                         salida=Path(d), consulta=lambda i, f: TICKETS,
                         comentar=lambda c, x: enviados.append(x))
            self.assertEqual(len(list(Path(d).glob("*.md"))), 1)
        self.assertEqual(rc, 0)
        self.assertEqual(llamadas, [(T(2026, 12, 11, 17), True), (T(2026, 12, 4, 17), True)])
        self.assertIn("+1.00", enviados[0])

    def test_idempotente_y_tolera_fallos(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            def roto(*a):
                raise RuntimeError("jira caído")
            for _ in range(2):
                rc = sp.generar(inf(), None, T(2026, 12, 11, 16), out, roto, roto)
                self.assertEqual(rc, 0)
            ficheros = list(out.glob("*.md"))
            self.assertEqual(len(ficheros), 1)
            self.assertRegex(ficheros[0].name, r"^2026-W\d\d\.md$")

    def test_comentar_ok(self):
        enviados = []
        with tempfile.TemporaryDirectory() as d:
            sp.generar(inf(), None, T(2026, 12, 11, 16), Path(d), lambda i, f: TICKETS,
                       lambda clave, texto: enviados.append((clave, texto)))
        self.assertEqual(enviados[0][0], "ARQ-66")
        self.assertIn("ARQ-1", enviados[0][1])


if __name__ == "__main__":
    unittest.main()
