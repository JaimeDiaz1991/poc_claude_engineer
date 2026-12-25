"""ARQ-324: entregas por periodo, con casos sintéticos y con los datos reales de Jira del 18 al 25/12/2026."""
import datetime as dt
import json
import sys
from email.message import Message
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import oficina  # noqa: E402
import ritmo_entregas as r  # noqa: E402

REALES = Path(__file__).parent / "datos" / "entregas-jira-2026-12.json"

D = dt.date


def issue(clave, cerrado, etiquetas=(), tipo="Tarea", estado="Finalizada"):
    return {"key": clave, "fields": {"summary": "Título", "status": {"name": estado, "statusCategory": {"key": "done" if estado == "Finalizada" else "new"}}, "labels": list(etiquetas),
                                     "statuscategorychangedate": cerrado, "issuetype": {"name": tipo},
                                     "fixVersions": [{"name": "v1.0.0"}]}}


def evento(ts, msg):
    return {"ts": dt.datetime.fromisoformat(ts), "msg": msg}


def agregar(issues, registros=(), eventos=(), propios=(), desde=D(2026, 12, 18), hasta=D(2026, 12, 25),
            agrupacion="semana"):
    return r.agregar([r.ticket_de_jira(i) for i in issues], list(registros), list(eventos), list(propios),
                     desde, hasta, agrupacion, ["ARQ", "BOLO"], "https://jira.example/")["periodos"]


def test_recuento_por_proyecto_clase_y_semana_de_lunes_a_domingo():
    a, b = agregar([issue("ARQ-1", "2026-12-20T23:30:00.000+0100"),
                    issue("BOLO-1", "2026-12-20T23:30:00.000+0000"),  # ya es lunes 21 en Madrid
                    issue("BOLO-2", "2026-12-21T10:00:00.000+0100", ["factoria"])])
    assert (a["desde"], a["hasta"], b["desde"], b["hasta"]) == ("2026-12-18", "2026-12-20", "2026-12-21", "2026-12-25")
    assert a["entregas"] == {"ARQ": {"producto": 0, "factoria": 1}, "BOLO": {"producto": 0, "factoria": 0}}
    assert b["entregas"]["BOLO"] == {"producto": 1, "factoria": 1}
    assert a["tickets"][0] == {"clave": "ARQ-1", "titulo": "Título", "version": "v1.0.0", "clase": "factoria",
                               "enlace": "https://jira.example/browse/ARQ-1", "fecha": "2026-12-20",
                               "intervenciones": "sin dato"}


@pytest.mark.parametrize("agrupacion", r.AGRUPACIONES)
def test_los_sustituidos_no_son_entregas(agrupacion):
    periodos = agregar([issue("ARQ-1", "2026-12-22T10:00:00.000+0100", ["sustituido"]),
                        issue("ARQ-2", "2026-12-22T10:00:00.000+0100")], agrupacion=agrupacion)
    assert sum(p["total_entregas"] for p in periodos) == 1


def test_reabierto_una_vez_con_el_ultimo_cierre_y_abierto_no_cuenta():
    viejo = issue("ARQ-1", "2026-12-19T10:00:00.000+0100")
    nuevo = issue("ARQ-1", "2026-12-23T10:00:00.000+0100")
    periodos = agregar([viejo, nuevo, issue("ARQ-2", "2026-12-23T10:00:00.000+0100", estado="En curso")],
                       agrupacion="dia")
    assert {p["desde"]: p["total_entregas"] for p in periodos if p["total_entregas"]} == {"2026-12-23": 1}


def test_hitos_costes_tiempos_e_intervenciones():
    (p,) = agregar(
        [issue("ARQ-1", "2026-12-22T12:00:00.000+0100"), issue("ARQ-9", "2026-12-22T12:00:00.000+0100", tipo="Epic")],
        registros=[{"clave": "ARQ-1", "inicio": "2026-12-22T10:00:00", "coste": 1.0},
                   {"clave": "ARQ-2", "inicio": "2026-12-22T10:00:00", "coste": 0.5}],
        eventos=[evento("2026-12-22T11:00:00", "PR abierto ARQ-1 → https://example/1"),
                 evento("2026-12-22T11:05:00", "ARQ-1: 👤 Revisión humana necesaria: x")],
        propios=[{"fecha": "2026-12-23", "texto": "Hito"}], desde=D(2026, 12, 21), agrupacion="mes")
    assert p["total_entregas"] == 1
    assert [h["tipo"] for h in p["hitos"]] == ["epica", "propio"]
    assert (p["coste_total"], p["coste_por_entrega"], p["gasto_en_abiertos"]) == (1.5, 1.5, 0.5)
    assert p["ciclo_minutos"] == {"mediana": 120.0, "p90": 120.0, "n": 1}
    assert p["espera_pr_minutos"]["mediana"] == 60.0
    assert p["intervenciones_por_entrega"] == 1 and p["intervenciones_sin_dato"] == 0


def test_sin_datos_nunca_es_cero():
    (p,) = agregar([issue("ARQ-1", "2026-12-22T12:00:00.000+0100")], desde=D(2026, 12, 21))
    assert p["intervenciones_por_entrega"] == p["minutos_parados"] == "sin dato"
    assert p["coste_total"] == p["coste_por_entrega"] == p["gasto_en_abiertos"] == "sin dato"
    assert p["ciclo_minutos"]["mediana"] == p["espera_pr_minutos"]["p90"] == "sin dato"


def test_minutos_parados_por_causa():
    eventos = [evento("2026-12-22T10:00:00", "En pausa por límite de uso hasta 2026-12-22 11:00."),
               evento("2026-12-22T10:10:00", "Despachador en pausa manual hasta 2026-12-22 12:00."),
               evento("2026-12-22T10:20:00", "Nada que despachar: 12 abiertos (filtros del despachador)"),
               evento("2026-12-22T10:30:00", "Pasada terminada sin encadenar: nada"),
               evento("2026-12-22T15:00:00", "Motor: claude (logs/motor)")]
    (p,) = agregar([], eventos=eventos, desde=D(2026, 12, 22), hasta=D(2026, 12, 22), agrupacion="dia")
    assert p["minutos_parados"] == {"cuota": 10, "pausa": 10, "sin_tickets": 10, "temporizador": 60}


def test_percentil_y_consulta_invalida():
    assert r.percentil(list(range(1, 11)), 90) == 9
    for consulta in ("agrupacion=anio", "desde=ayer", "desde=2026-12-25&hasta=2026-12-18"):
        with pytest.raises(ValueError):
            oficina.entregas(consulta)


def test_cache_incremental(tmp_path, monkeypatch):
    llamadas, respuestas = [], [[issue("ARQ-1", "2026-12-22T12:00:00.000+0100")],
                                [issue("ARQ-1", "2026-12-23T12:00:00.000+0100", estado="En curso")]]

    def buscar(jql, env, limite, campos):
        llamadas.append(jql)
        if not respuestas:
            raise OSError("sin red")
        return respuestas.pop(0)

    monkeypatch.setattr(oficina, "_buscar_jira", buscar)
    monkeypatch.setattr(oficina, "_entorno_jira", dict)
    ruta = tmp_path / "cache.json"
    assert oficina.tickets_entregas(ruta, 1000.0)[0][0]["hecho"]
    assert oficina.tickets_entregas(ruta, 1100.0)[0][0]["hecho"] and len(llamadas) == 1
    assert not oficina.tickets_entregas(ruta, 2200.0)[0][0]["hecho"]
    assert "statusCategory = Done" in llamadas[0] and 'updated >= "-35m"' in llamadas[1]
    tickets, viejo = oficina.tickets_entregas(ruta, 3000.0)
    assert viejo and len(tickets) == 1
    with pytest.raises(oficina.EntregasSinDatos):  # sin caché no se inventan ceros
        oficina.tickets_entregas(tmp_path / "otra.json", 3000.0)


def test_datos_reales_dan_las_cifras_de_jira():
    """Cifras esperadas: recuentos de Jira con `statusCategory = Done AND statusCategoryChangedDate` por tramo,
    sin épicas ni `sustituido` (el 25, hasta las 15:00)."""
    reales = json.loads(REALES.read_text())
    por_dia = {p["desde"]: p for p in agregar(reales, agrupacion="dia")}

    def suma(proyecto, desde, hasta):
        return sum(sum(p["entregas"][proyecto].values()) for d, p in por_dia.items() if desde <= d <= hasta)

    assert suma("ARQ", "2026-12-18", "2026-12-20") == 32
    assert suma("ARQ", "2026-12-21", "2026-12-21") == 16
    assert suma("ARQ", "2026-12-18", "2026-12-24") == 69
    assert suma("ARQ", "2026-12-25", "2026-12-25") == 45
    assert suma("BOLO", "2026-12-18", "2026-12-20") == 11
    assert suma("BOLO", "2026-12-18", "2026-12-24") == 11
    assert suma("BOLO", "2026-12-25", "2026-12-25") == 6
    assert sum(len(p["hitos"]) for p in por_dia.values()) == 2
    assert sum("sustituido" in t["fields"]["labels"] for t in reales) == 20
    assert len(reales) == 131 + 2 + 20
    for agrupacion, periodos in (("semana", [43, 88]), ("mes", [131])):
        assert [p["total_entregas"] for p in agregar(reales, agrupacion=agrupacion)] == periodos


def test_estado_por_categoria_y_no_por_idioma():
    i = issue("ARQ-1", "2026-12-22T12:00:00.000+0100")
    i["fields"]["status"]["name"] = "Done"
    assert r.ticket_de_jira(i)["hecho"]


@pytest.mark.parametrize("consulta, error, codigo", [
    ("desde=9999-12-01&hasta=9999-12-31", None, 400), ("hasta=0001-01-01", None, 400),
    ("agrupacion=mes", oficina.EntregasSinDatos, 503)])
def test_errores_http(monkeypatch, consulta, error, codigo):
    def tickets():
        if error:
            raise error
        return [], False

    monkeypatch.setattr(oficina, "tickets_entregas", tickets)
    m = object.__new__(oficina.Manejador)
    m.path, codigos = f"/ritmo-entregas.json?{consulta}", []
    m.client_address, m.headers = ("127.0.0.1", 1), Message()
    m.headers["Host"] = "127.0.0.1"
    m.send_error = codigos.append
    m.do_GET()
    assert codigos == [codigo]
