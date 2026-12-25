"""ARQ-325: vista «Entregas»: mismo tramo del periodo anterior, rango de la vista y página en un Chrome real."""
import datetime as dt

import pytest

import oficina
import ritmo_entregas as r
from tests.test_oficina_navegador import Navegador, oficina_en_marcha, pytestmark as con_chrome  # noqa: F401
from tests.test_ritmo_entregas import D, agregar, evento, issue


def tramos(cierres, ahora, etiquetas=()):
    tickets = [r.ticket_de_jira(issue(f"ARQ-{i}", c + "+0100", etiquetas)) for i, c in enumerate(cierres)]
    return r.mismo_tramo(tickets, dt.datetime.fromisoformat(ahora), ["ARQ"])


def test_compara_con_el_mismo_tramo_no_con_el_periodo_entero():
    # martes 22 a las 11:00: cuenta el martes 15 hasta las 11:00, no la semana entera
    t = tramos(["2026-11-01T09:00:00", "2026-12-15T10:00:00", "2026-12-15T12:00:00", "2026-12-18T10:00:00",
                "2026-12-22T10:00:00"], "2026-12-22T11:00:00")
    assert t["semana"] == {"actual": 1, "anterior": 1}
    assert t["dia"] == {"actual": 1, "anterior": 0}
    assert t["mes"] == {"actual": 4, "anterior": 1}


def test_semana_que_cruza_de_ano_y_mes_mas_corto():
    assert tramos(["2026-12-29T09:00:00", "2027-01-05T09:00:00"], "2027-01-05T10:00:00")["semana"] == {
        "actual": 1, "anterior": 1}
    # 31 de marzo frente a febrero: el tramo anterior acaba con febrero
    assert tramos(["2027-02-28T23:00:00", "2027-03-01T00:00:00"], "2027-03-31T10:00:00")["mes"] == {
        "actual": 1, "anterior": 1}


def test_cambio_de_hora_compara_horas_de_reloj():
    # 28/03/2027 salta de las 2:00 a las 3:00; el lunes 29 a las 10:00 se compara con el domingo 28 a las 10:00
    # 08:30+01:00 son las 09:30 de verano
    assert tramos(["2027-03-28T08:30:00"], "2027-03-29T10:00:00")["dia"]["anterior"] == 1


def test_sin_entregas_y_sustituido_es_sin_dato():
    vacio = {"actual": "sin dato", "anterior": "sin dato"}
    assert tramos([], "2026-12-22T11:00:00")["dia"] == vacio
    assert tramos(["2026-12-22T09:00:00"], "2026-12-22T11:00:00", ["sustituido"])["mes"] == vacio


def test_periodo_anterior_a_la_primera_entrega_trabajo_y_espera():
    antes, despues = agregar([issue("ARQ-1", "2026-12-23T12:00:00+0100")], eventos=[
        evento("2026-12-23T10:00:00", "Lanzando agente [S] en x"),
        evento("2026-12-23T10:30:00", "PR abierto ARQ-1 url")])
    assert not antes["con_entregas"] and despues["con_entregas"]
    assert despues["minutos_trabajo"] == 30 and despues["espera_pr_total_minutos"] == 90
    assert antes["minutos_trabajo"] == antes["espera_pr_total_minutos"] == "sin dato"


def test_coste_desconocido_no_es_cero():
    entrega = [issue("ARQ-1", "2026-12-23T12:00:00+0100")]
    viejo = {"inicio": "2026-12-01T10:00:00", "clave": "ARQ-9", "coste": 1.0}
    sin_verificar = {"inicio": "2026-12-23T10:00:00", "clave": "ARQ-1", "coste": 2.0, "coste_verificado": False}
    p = agregar(entrega, [viejo, sin_verificar])[-1]
    assert p["coste_por_entrega"] == {"eq_usd": "sin dato", "usd": "sin dato"}
    codex = {"inicio": "2026-12-23T10:00:00", "clave": "ARQ-1", "coste": 2.0, "motor": "codex"}
    assert agregar(entrega, [codex])[-1]["coste_por_entrega"] == {"eq_usd": "sin dato", "usd": 2.0}


def test_rango_de_la_vista():
    hoy = D(2026, 12, 25)
    assert r.inicio_ultimos(hoy, "dia") == D(2026, 12, 12)
    assert r.inicio_ultimos(hoy, "semana") == D(2026, 10, 5)
    assert r.inicio_ultimos(hoy, "mes") == D(2026, 1, 1)
    assert r.inicio_ultimos(D(2027, 3, 1), "mes") == D(2026, 4, 1)


@pytest.fixture
def vista(tmp_path, monkeypatch, oficina_en_marcha):  # noqa: F811
    url, _ = oficina_en_marcha
    hoy = dt.datetime.now(r.ZONA).date()
    tickets = [r.ticket_de_jira(issue("BOLO-7", f"{hoy}T00:00:01+0100"))]

    def falsas(consulta):
        agr = dict(p.split("=") for p in consulta.split("&"))["agrupacion"]
        datos = r.agregar(tickets, [], [], [], r.inicio_ultimos(hoy, agr), hoy, agr, ["ARQ", "BOLO"],
                          "https://jira.example")
        return {**datos, "desactualizado": False, "consumo_integro": True,
                "tramos": r.mismo_tramo(tickets, dt.datetime.now(r.ZONA), ["ARQ", "BOLO"])}

    monkeypatch.setattr(oficina, "entregas", falsas)
    navegador = Navegador(tmp_path / "perfil")
    yield navegador, url
    navegador.cerrar()


@con_chrome
def test_portada_y_vista_de_entregas(vista):
    n, url = vista
    assert {"/entregas.js", "/entregas.css"} <= set(oficina.ESTATICOS)
    n.orden("Page.navigate", url=url)
    n.espera("document.getElementById('entregas-linea')?.textContent.includes('hoy: 1')")
    assert "sin dato" in n.js("document.getElementById('entregas-linea').textContent")
    n.js("location.hash='entregas'")
    n.espera("document.querySelectorAll('#e-barras [data-elige]').length === 14")
    assert "1 entrega (1 producto, 0 factoría)" in n.js("document.getElementById('e-barras').textContent")
    assert n.js("document.querySelector('#e-detalle a').href") == "https://jira.example/browse/BOLO-7"
    assert n.js("document.querySelectorAll('#entregas details.alt table').length") == 4
    # la barra elegida con el botón sobrevive a un repintado
    n.js("document.querySelector('#e-barras [data-elige]').click(); cargar(); pedirEntregas()")
    n.espera("document.querySelector('#e-barras [data-elige]').getAttribute('aria-pressed') === 'true'")
    assert "Sin dato" in n.js("document.getElementById('e-detalle').textContent")
    n.js("document.querySelector('[data-agrupacion=mes]').click()")
    n.espera("document.querySelectorAll('#e-barras [data-elige]').length === 12")
    n.js("location.hash='consumo'")
    n.espera("document.getElementById('entregas').hidden && !document.getElementById('consumo').hidden")
    assert not n.errores
