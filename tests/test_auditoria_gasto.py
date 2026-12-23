import datetime as dt
import io
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import auditoria_gasto as a
import gasto
import informe_consumo as ic

E = dict(ticket="T-1", ts="2026-12-21T11:00:00", fase="completa", resultado="ok",
         motor_pagador="claude", talla="M", departamentos=["costes", "factoria"], eur_micro=1000000,
         coste_nativo_micro=1200000, tokens=dict(entrada=3, cache_lectura=1), fuente="tope_supuesto")
C = dict(ticket="T-1", ts=E["ts"], origen="cierre", resultado="fusionado", estimacion_micro=1000000)
SEMANA = gasto.semana_cuota(dt.datetime.fromisoformat(E["ts"]))


class Auditoria(unittest.TestCase):
    def informe(self, libro):
        return a.informe(libro, SEMANA, gasto.cargar_tarifas(), {"claude": {"residuo_eur": 2}})["secciones"]

    def test_departamentos_en_registro(self):
        from unittest.mock import patch
        import despachador as d
        with tempfile.TemporaryDirectory() as tmp, patch.object(d, "LOGS", Path(tmp)):
            d._apuntar_gasto(dict(clave="T-1", etiquetas=["agente", "talla-s", "costes", "costes"]))
            evento, = gasto.leer_libro(Path(tmp) / "gasto")
            self.assertEqual(evento["departamentos"], ["costes"])

    def test_departamentos_historicos(self):
        for etiquetas, esperado in [
            (["agente", "talla-s", "costes"], {"costes": 1}),
            (["costes", "costes", "factoria", "agente"], {"costes": 0.5, "factoria": 0.5}),
            (["agente", "talla-s"], {"sin departamento": 1}),
            ([], {"sin departamento": 1}),
        ]:
            with self.subTest(etiquetas=etiquetas):
                filas = self.informe([dict(E, departamentos=etiquetas)])["departamento"]
                self.assertEqual({f["grupo"]: f["EUR"] for f in filas}, esperado)

    def test_muestra_por_pr(self):
        libro = [dict(E, ticket=f"T-{i}") for i in range(1, 14)]
        fila, = self.informe([*libro, C])["motor y talla"]
        self.assertEqual((fila["tickets"], fila["PR"]), (13, 1))
        self.assertIn("insuficiente", fila["muestra"])
        cierres = [dict(C, ticket=f"T-{i}") for i in range(1, 6)]
        fila, = self.informe([*libro, *cierres])["motor y talla"]
        self.assertEqual(fila["muestra"], "≥5")

    def test_intentos(self):
        for causa in ("limite", "tope", "caída", "abandonado", "fallo"):
            filas = a.clasificar([E, dict(C, resultado=causa), E, dict(E, fase="validacion"),
                                  dict(E, vuelta=1), dict(E, resultado="timeout"), C, E])
            self.assertEqual([e["cubo"] for e in filas],
                             ["perdido", "entregado", "retrabajo", "retrabajo", "perdido", "pendiente"])
            self.assertEqual(filas[0]["motivo"], causa)

    def test_metricas(self):
        s = self.informe([dict(E, roles=[dict(rol="a", coste_nativo_micro=4),
                                         dict(rol="b", coste_nativo_micro=1)]), C])
        m = s["motor"][0]
        self.assertEqual((m["estimados"], m["% entrada en caché"], m["residuo EUR"]), (1, 25, 2))
        self.assertIn("insuficiente", m["muestra"])
        r = s["motor y talla"][0]
        self.assertEqual((r["EUR/PR"], r["% cuota/PR"], r["% error estimación"]), (1, 1, 20))
        self.assertEqual(s["fase y rol"][0]["EUR"], 0.8)
        self.assertEqual(s["departamento"][0]["EUR"], 0.5)

    def test_pr_repartido_entre_semanas(self):
        anterior = dict(E, ts="2026-12-14T11:00:00")
        pendiente = dict(E, ticket="T-2", eur_micro=500000, coste_nativo_micro=600000)
        r, = self.informe([anterior, E, C, pendiente])["motor y talla"]
        self.assertEqual((r["EUR"], r["PR"]), (1.5, 1))
        self.assertEqual((r["EUR/PR"], r["% cuota/PR"], r["% error estimación"]), (2, 2, 140))

    def test_pareto(self):
        libro = []
        for i in range(12):
            libro.extend([dict(E, ticket=str(i), eur_micro=i), dict(C, ticket=str(i), resultado="fallo", causa=str(i))])
        s = self.informe(libro)
        self.assertEqual((len(s["ticket"]), len(s["causa"]), s["causa"][0]["grupo"]), (10, 5, "11"))
        self.assertEqual(s["motor"][0]["% perdido"], 100)
        self.assertEqual(s["motor"][0]["muestra"], "≥5")

    def test_cli(self):
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()) as texto:
            ruta = Path(tmp) / "informe.html"
            for e in [dict(E, fase="<etiqueta>"), C]:
                gasto.apuntar(e, raiz=Path(tmp) / "gasto")
            for por in a.DIMENSIONES:
                args = ["--logs", tmp, "--por", por]
                ahora = dt.datetime.fromisoformat(E["ts"])
                ic.main(args, ahora)
                ic.main(args + ["--html", str(ruta)], ahora)
                self.assertIn("&lt;etiqueta&gt;", ruta.read_text())
                self.assertIn("por " + por, texto.getvalue())

    def test_codex_y_cierre_posterior(self):
        libro = [dict(E, motor_pagador="codex", fase="correccion"), dict(C, ts="2026-12-29T11:00:00")]
        s = a.informe(libro, SEMANA, gasto.cargar_tarifas(), {"codex": {"usd_por_pct": 0.6}})["secciones"]
        self.assertEqual(s["motor"][0]["% retrabajo"], 100)
        self.assertEqual(s["motor y talla"][0]["% cuota/PR"], 2)
        self.assertEqual(s["motor y talla"][0]["% error estimación"], 20)

    def test_cierre_real_y_revision_humana(self):
        from unittest.mock import patch
        import despachador as d
        with tempfile.TemporaryDirectory() as tmp, patch.object(d, "LOGS", Path(tmp)):
            t = dict(clave="T-1", talla=d.TALLAS["talla-m"], motor="claude")
            d._cerrar_gasto(dict(t, revision_humana=True), "ok", [])
            d._cerrar_gasto(dict(t, pr_fusionado=True), "fallo", [], "publicacion")
            cierre, = gasto.leer_libro(Path(tmp) / "gasto")
            self.assertEqual(cierre["resultado"], "fusionado")
            self.assertGreater(cierre["estimacion_micro"], 0)

    def test_estimacion_entre_semanas(self):
        s = self.informe([dict(E, ts="2026-12-14T11:00:00"), E, dict(C, estimacion_micro=2400000)])
        fila = s["motor y talla"][0]
        self.assertEqual((fila["EUR"], fila["% error estimación"]), (1, 0))

    def test_resolver_revision(self):
        from unittest.mock import patch
        import despachador as d
        for estado, cubo in [("MERGED", "entregado"), ("CLOSED", "perdido")]:
            with tempfile.TemporaryDirectory() as tmp, patch.object(d, "LOGS", Path(tmp)):
                raiz = Path(tmp) / "gasto"
                gasto.apuntar(dict(E, ts="2020-01-01T00:00:00"), raiz=raiz)
                d._cerrar_gasto(dict(clave="T-1", talla=d.TALLAS["talla-m"], revision_humana=True,
                                     pr_revision="https://github.com/org/repo/pull/42"), "ok", [])
                with patch.object(d, "sh_resultado", side_effect=[
                        (1, "", ""), (0, '{"state":"OPEN"}', ""), (0, '{"state":"' + estado + '"}', "")]) as gh:
                    d._resolver_gasto_humano()
                    d._resolver_gasto_humano()
                    self.assertEqual(a.clasificar(gasto.leer_libro(raiz))[0]["cubo"], "pendiente")
                    d._resolver_gasto_humano()
                    d._resolver_gasto_humano()
                    self.assertEqual(gh.call_count, 3)
                fila, = a.clasificar(gasto.leer_libro(raiz))
                self.assertEqual(fila["cubo"], cubo)


@pytest.mark.parametrize("fallo", ["rev-parse", "auto-merge"])
def test_opencode_pr_abierto_espera_cierre(tmp_path, monkeypatch, fallo):
    from unittest.mock import Mock
    import despachador as d

    url = "https://github.com/org/repo/pull/42"
    t = dict(clave="T-1", descripcion="", talla=d.TALLAS["talla-xs"])
    monkeypatch.setattr(d, "LOGS", tmp_path)
    for nombre in ("log", "jira", "comentar", "verificar", "limpiar", "lanzar_agente", "anotar_resultado"):
        monkeypatch.setattr(d, nombre, Mock())
    monkeypatch.setattr(d, "ollama_responde", lambda: True)
    monkeypatch.setattr(d, "siguiente_ticket", Mock(return_value=t))
    monkeypatch.setattr(d, "reclamar_seguro", lambda t: True)
    monkeypatch.setattr(d, "preparar_worktree", lambda t: (tmp_path, "rama"))

    def git(*args, **kwargs):
        if fallo == "rev-parse" and args == ("git", "rev-parse", "HEAD"):
            raise RuntimeError("HEAD no disponible")
        return ""

    monkeypatch.setattr(d, "sh", git)
    monkeypatch.setattr(d, "publicar_pr_abierto", Mock(return_value=("1.0", url)))
    monkeypatch.setattr(d, "publicar_pr_opencode", Mock(side_effect=RuntimeError("CI pendiente")))
    assert d.intentar_con_opencode(Mock(), [], dt.datetime.now()) == 0
    raiz = tmp_path / "gasto"
    assert not list(gasto.leer_libro(raiz))
    gh = Mock(return_value=(0, '{"state":"MERGED"}', ""))
    monkeypatch.setattr(d, "sh_resultado", gh)
    d._resolver_gasto_humano()
    d._resolver_gasto_humano()
    gh.assert_called_once_with("gh", "pr", "view", url, "--json", "state", timeout=10)
    cierre, = gasto.leer_libro(raiz)
    assert cierre["resultado"] == "fusionado"
