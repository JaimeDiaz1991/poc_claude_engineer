"""ARQ-105: cuadre entre los logs, `costes.py`, los campos de Jira, las sumas por épica y la media
móvil. Sin red: logs sintéticos y Jira en memoria. Los importes esperados están calculados a mano."""
import unittest

from tests.test_costes import (CUOTA, PRESUPUESTO, REAL, TOKENS, ConTmp, JiraFalso, c, d,
                               ejecucion, salida_claude)

# 12 EUR/mes sin IVA y 100 $eq/semana: cuota semanal = 12 / (365.25 / 84)
F = c.Factores(pro_eur_mes=12.0, iva=0.0, capacidad_semanal=100.0)
ENV = {"DESPACHADOR_PRO_EUR_MES": "12", "DESPACHADOR_IVA": "0", "DESPACHADOR_CAPACIDAD_SEMANAL": "100"}
TALLA = d.TALLAS["talla-s"]


class TestLogsContraJira(ConTmp):
    def registrar(self, jira, nombre, coste, env=ENV):
        ruta = self.tmp / f"{nombre}.log"
        ruta.write_text("aviso previo\n" + salida_claude(coste))
        c.registrar("ARQ-1", jira, ejecuciones=[c.ejecucion_desde_log(ruta)], talla=TALLA, env=env)

    def test_propiedad_y_campos_cuadran_con_los_logs(self):
        jira = JiraFalso()
        for nombre, coste in (("a", 0.5), ("b", 1.25), ("b", 1.25), ("c", 0.25)):  # «b» repetido no suma dos veces
            self.registrar(jira, nombre, coste)
        registro = jira.registro("ARQ-1")
        self.assertEqual({i: e["usd"] for i, e in registro["ejecuciones"].items()},
                         {"a": 0.5, "b": 1.25, "c": 0.25})
        self.assertEqual(c.totales(registro)["usd"], 2.0)
        campos = jira.valores["ARQ-1"]
        # 2 $eq de 100 = 2 % de 12 / (365.25/84) = 2.759753 EUR
        self.assertEqual(campos[REAL], 0.055195)
        self.assertEqual(campos[CUOTA], 2.0)
        self.assertEqual(campos[TOKENS], 300)  # (10+20+30+40) × 3 ejecuciones
        self.assertEqual(campos[PRESUPUESTO], 0.015179)  # previsto S: 0.55 $eq

    def test_la_conversion_usa_los_factores_del_presupuesto(self):
        jira = JiraFalso()
        self.registrar(jira, "a", 1.0)
        self.registrar(jira, "b", 1.0, env={**ENV, "DESPACHADOR_PRO_EUR_MES": "99"})
        self.assertEqual(jira.valores["ARQ-1"][REAL], 0.055195)


def issue(clave, padre=None, tipo="Epic"):
    campos = {"parent": {"key": padre, "fields": {"issuetype": {"name": tipo}}}} if padre else {}
    return {"key": clave, "fields": campos}


def registro(*usd, factores=None):
    r = c.fusionar(c.registro_vacio(), [ejecucion(str(i), u) for i, u in enumerate(usd)])
    return {**r, "presupuesto": {"factores": factores}} if factores else r


class TestSumasPorEpica(unittest.TestCase):
    def test_cada_epica_suma_sus_tickets(self):
        caros = {"pro_eur_mes": 24.0, "iva": 0.0, "capacidad_semanal": 100.0}
        sumas = c.sumas_por_epica([
            (issue("ARQ-1", "ARQ-100"), registro(0.5, 1.5)),
            (issue("ARQ-2", "ARQ-100"), registro(1.0, factores=caros)),
            (issue("ARQ-3", "ARQ-200"), registro(4.0)),
            (issue("ARQ-4"), registro(None)),
            (issue("ARQ-5", "ARQ-3", tipo="Tarea"), registro(3.0)),
        ], F)
        # 1 $eq = 0.027598 EUR con F y 0.055195 con los factores guardados (el doble)
        self.assertEqual(sumas, {
            "ARQ-100": {"tickets": 2, "sin_dato": 0, "usd": 3.0, "eur": 0.11039, "tokens": 30},
            "ARQ-200": {"tickets": 1, "sin_dato": 0, "usd": 4.0, "eur": 0.11039, "tokens": 10},
            None: {"tickets": 2, "sin_dato": 1, "usd": 3.0, "eur": 0.082793, "tokens": 10},
        })


def fila(clave, coste, dia, **extra):
    return {"clave": clave, "talla": "S", "coste": coste, "inicio": f"2026-12-{dia:02d}T10:00:00", **extra}


class TestMediaMovil(unittest.TestCase):
    def test_diez_tickets_recientes_y_elegibles(self):
        # ARQ-0 y ARQ-1 (antiguos, a 1.8) quedan fuera de la ventana; entran ARQ-2..ARQ-11 a 1.0
        historial = [fila(f"ARQ-{i}", 1.8 if i < 2 else 1.0, i + 1) for i in range(12)]
        historial[-1:] = [fila("ARQ-11", 0.2, 12), fila("ARQ-11", 1.5, 13)]  # solo la última del ticket
        historial += [fila("X-1", 9.0, 20, talla="M"), fila("X-2", 9.0, 20, limite=True),
                      fila("X-3", 0.0, 20), fila("X-4", 9.0, 20, motor="opencode")]
        historial += [fila(f"X-{f}", 9.0, 20, fase=f)
                      for f in ("correccion", "refinado", "retrospectiva", "validacion")]
        historial.reverse()  # el orden del fichero no importa, manda `inicio`
        self.assertEqual([r["clave"] for r in d.muestras(historial, TALLA)],
                         [f"ARQ-{i}" for i in range(2, 12)])
        self.assertAlmostEqual(d.coste_estimado(TALLA, historial), (9 * 1.0 + 1.5) / 10)

    def test_factor_de_tope_minimo_de_muestras_y_limite(self):
        dos = [fila("ARQ-1", 1.0, 1), fila("ARQ-2", 1.0, 2)]
        self.assertEqual(d.coste_estimado(TALLA, dos), 0.55)
        self.assertAlmostEqual(d.coste_estimado(TALLA, dos + [fila("ARQ-3", 0.5, 3, factor_tope=0.5)]), 1.0)
        caros = [fila(f"ARQ-{i}", 5.0, i) for i in range(1, 4)]
        self.assertEqual(d.coste_estimado(TALLA, caros), TALLA.tope)
