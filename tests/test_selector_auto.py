"""ARQ-410: selector real con dobles del tracker y el app-server."""
import datetime as dt
import json
from contextlib import nullcontext
from dataclasses import replace
from http.client import IncompleteRead
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

import pytest

from tests.test_motor_auto import d

AHORA = dt.datetime(2026, 12, 30, 12)
MOTOR_FUERA = d.motor_fuera
API_REAL = d.api
RECLAMAR_SEGURO = d.reclamar_seguro


def issue(n, talla="s", *, epica=False, listo=True, proyecto="ARQ", prioridad="Medium"):
    return {"key": f"{proyecto}-{n}", "fields": {
        "labels": [f"talla-{talla}"] + (["spec-ok"] if listo else []),
        "issuetype": {"name": "Epic" if epica else "Task"},
        "priority": {"name": prioridad},
    }}


@pytest.fixture
def cola(monkeypatch, tmp_path):
    c = SimpleNamespace(issues=[issue(1, "m"), issue(2)], llamadas=[], checks=[], cuota={
        "sesion": {"pct": 10}, "semana": {"pct": 10}}, paginas={},
        ajustes={("completa", "M"): {"modelo": "no-apto"}})
    monkeypatch.setattr(d, "LOGS", tmp_path)
    monkeypatch.setenv("DESPACHADOR_MOTOR", "auto")
    for nombre in ("nitro_activo", "opencode_frenado", "requiere_claude_web"):
        monkeypatch.setattr(d, nombre, lambda *a: False)
    monkeypatch.setattr(d, "motores_frenados", lambda *a: {})
    monkeypatch.setattr(d, "enfoque_configurado", lambda: ())
    monkeypatch.setattr(d, "mensaje_sin_candidatos", lambda: d.SIN_PENDIENTES)
    monkeypatch.setattr(d, "filtrar_main_en_rojo", lambda candidatos: candidatos)
    monkeypatch.setattr(d, "dependencias_textuales_pendientes", lambda *a: [])
    monkeypatch.setattr(d, "motor_empezado", lambda *a: "")
    monkeypatch.setattr(d, "motor_fuera", lambda *a: "")
    monkeypatch.setattr(d, "leer_limites_codex", lambda: c.cuota)
    monkeypatch.setattr(d, "ajuste_codex", lambda fase, talla: c.ajustes.get((fase, talla), {}))
    monkeypatch.setattr(d, "reclamar_seguro", lambda *a: pytest.fail("claim durante la selección"))

    def api(metodo, ruta, *, params, esperas=None, timeout=None):
        assert metodo == "GET" and ruta.endswith("/search/jql")
        if timeout is not None:
            assert esperas == () and 0 < timeout <= d.PAGINACION_SEGUNDOS
        cursor = params.get("nextPageToken")
        c.llamadas.append(cursor)
        pagina = c.paginas.get(cursor, {"issues": c.issues})
        if isinstance(pagina, Exception):
            raise pagina
        return pagina

    class Probe:
        model = "personal"
        avisos = ()

        def __init__(self, _):
            pass

        def list_models(self):
            return {"apto": [], "personal": []}

        def connect_and_start_thread(self, *args, antes_del_hilo=None, **kwargs):
            if antes_del_hilo:
                antes_del_hilo()
            if getattr(c, "caido", False):
                raise TimeoutError("app-server caído")

        def close(self):
            pass

    codex = d.CodexAppServerAdapter(process_factory=object, probe_factory=Probe, binary_exists=lambda: True)
    monkeypatch.setattr(codex, "_version_cli", lambda: "fixture")
    monkeypatch.setattr(codex, "_precios_de", lambda modelo: ({}, 1))
    preflight = d.preflight_ticket_motor

    def comprobar(motor, **kwargs):
        c.checks.append((motor, kwargs["talla"], kwargs.get("refinar", False)))
        if motor == "codex":
            return preflight(motor, **kwargs)

    monkeypatch.setattr(d, "preflight_ticket_motor", comprobar)
    adaptador = d.contrato_motores.CONTRATOS["codex"].adaptador
    monkeypatch.setattr(d, "ADAPTADORES_EJECUCION", {adaptador: codex})
    monkeypatch.setattr(d, "api", api)
    monkeypatch.setattr(d, "_detalle_ticket", lambda t, _: {**t, "talla": (
        d.TALLAS["talla-xs"] if t.get("refinar") else d.talla_de(t["etiquetas"]))})
    return c


def elegir(*motores):
    return d.elegir_auto(SimpleNamespace(motores_auto=motores), [], d.Presupuesto(), AHORA)


def test_codex_salta_modelo_incompatible_sin_probar_claude(cola):
    cola.issues.insert(1, issue(3, "m"))
    t, motor, _, _ = elegir("codex", "claude")
    assert t["clave"] == "ARQ-2" and motor == "codex"
    assert cola.checks == [("codex", "M", False), ("codex", "S", False)]
    assert cola.llamadas == [None]


def test_refinado_comprueba_solo_ajuste_xs_de_su_fase(cola):
    cola.issues = [issue(1, "m", listo=False)]
    cola.ajustes = {("completa", "XS"): {"modelo": "no-apto"}, ("refinado", "XS"): {"modelo": "apto"}}
    t, motor, _, _ = elegir("codex")
    assert motor == "codex" and t["refinar"]
    assert cola.checks == [("codex", "XS", True)]


def test_pagina_siguiente(cola):
    cola.paginas = {None: {"issues": [issue(n, epica=True) for n in range(100)], "nextPageToken": "b"},
                    "b": {"issues": [issue(101)]}}
    t, motor, _, _ = elegir("codex")
    assert t is not None and t["clave"] == "ARQ-101" and motor == "codex"
    assert cola.llamadas == [None, "b"]


@pytest.mark.parametrize("pct", [None, 90])
def test_cuota_inadmisible_no_consulta_tickets_ni_preflight(cola, pct):
    cola.cuota["sesion"]["pct"] = pct
    assert elegir("codex")[0] is None
    assert cola.llamadas == cola.checks == []


def test_fallo_global_pasa_al_siguiente_motor(cola):
    cola.issues = [issue(2), issue(1, "m")]
    cola.caido = True
    assert elegir("codex", "claude")[1] == "claude"
    assert cola.checks == [("codex", "S", False), ("claude", "S", False)]
    assert cola.llamadas == [None]


@pytest.mark.parametrize("talla_siguiente", ["m", "s"])
def test_fallo_global_de_preflight_se_reutiliza_al_encadenar(cola, talla_siguiente):
    cola.issues = [issue(1, "m"), issue(2, talla_siguiente)]
    cola.ajustes = {("completa", "M"): {"modelo": "apto"}}
    cola.caido = True
    config = SimpleNamespace(motores_auto=("codex", "claude"))
    comprobados = {}

    primero, motor, _, _ = d.elegir_auto(config, [], d.Presupuesto(), AHORA, frozenset(), comprobados)
    assert primero["clave"] == "ARQ-1" and motor == "claude"
    siguiente, motor, _, _ = d.elegir_auto(
        config, [], d.Presupuesto(), AHORA, frozenset({primero["clave"]}), comprobados
    )
    assert siguiente["clave"] == "ARQ-2" and motor == "claude"
    assert [check for check in cola.checks if check[0] == "codex"] == [("codex", "M", False)]


def test_afinidad_y_veto_evitan_despachos_prohibidos(cola, monkeypatch):
    cola.issues = [issue(1), issue(2)]
    monkeypatch.setattr(d, "motor_empezado", lambda clave, _: "claude" if clave == "ARQ-1" else "")
    monkeypatch.setattr(d, "claude_vetado", lambda: True)
    monkeypatch.setattr(d, "motor_fuera", lambda motor, ahora: MOTOR_FUERA(motor, ahora) if motor == "claude" else "")
    t, _, _, _ = elegir("claude", "codex")
    assert t["clave"] == "ARQ-2"
    assert cola.checks == [("codex", "S", False)]


def test_descanso_global_no_prueba_otro_motor(cola, monkeypatch):
    monkeypatch.setattr(d, "cabe", lambda *a: (False, d.MOTIVO_DESCANSO))
    assert elegir("codex", "claude") == (None, "", d.MOTIVO_DESCANSO, True)
    assert cola.checks == [] and cola.llamadas == [None]


def test_alterna_en_prioridad_completa_y_para_antes_de_la_tercera_pagina(cola):
    cola.paginas = {
        None: {"issues": [issue(1, prioridad="High")], "nextPageToken": "b"},
        "b": {"issues": [issue(2, proyecto="BOLO", prioridad="High"), issue(3)], "nextPageToken": "c"},
        "c": HTTPError("https://example.test", 429, "", {}, None),
    }
    registros = [{"clave": "ARQ-4", "inicio": AHORA.isoformat(), "resultado": "ok"}]
    t, _, _, _ = d.elegir_auto(SimpleNamespace(motores_auto=("codex",)), registros, d.Presupuesto(), AHORA)
    assert t["clave"] == "BOLO-2" and cola.llamadas == [None, "b"]


def test_limite_de_llamadas(cola, monkeypatch):
    monkeypatch.setattr(d, "PAGINAS_MAX", 1)
    cola.paginas = {None: {"issues": [], "nextPageToken": "b"}}
    assert "Búsqueda parcial" in elegir("codex")[2]
    assert cola.llamadas == [None]


@pytest.mark.parametrize("fallo", ["app-server", "presupuesto"])
def test_revalida_antes_del_claim_y_reutiliza_preflight_al_encadenar(cola, monkeypatch, fallo):
    cola.issues = [issue(1), issue(1), issue(2)]
    config = SimpleNamespace(motores_auto=("codex",), modelo="", tallas={})
    comprobados = {}
    t, _, _, _ = d.elegir_auto(config, [], d.Presupuesto(), AHORA, frozenset(), comprobados)
    siguiente, _, _, _ = d.elegir_auto(config, [], d.Presupuesto(), AHORA, frozenset({t["clave"]}), comprobados)
    assert siguiente["clave"] == "ARQ-2"
    assert cola.checks == [("codex", "S", False)]

    if fallo == "app-server":
        cola.caido = True
    else:
        t["talla"] = replace(t["talla"], tope=0)
    for nombre in ("cerrar_si_ya_fusionado", "falta_aprobacion", "_marca",
                   "anotar_fallo_motor", "anotar_resultado"):
        monkeypatch.setattr(d, nombre, lambda *a: False)
    monkeypatch.setattr(d, "_PASADA", {})
    assert d.procesar_ticket(t, config, []) == (0, False)
    assert cola.checks == [("codex", "S", False)] * 2


@pytest.mark.parametrize(("ventana", "pct", "motivo"), [
    ("sesion", 85, "reserva 15 %"),
    ("semana", 60, "reserva 40 %"),
    ("sesion", None, "cuota de Codex no verificable"),
    (None, None, "límite de uso hasta"),
])
def test_auto_revalida_cuota_y_pausa_antes_del_claim(cola, monkeypatch, ventana, pct, motivo):
    config = d.config_despachador.Config(
        plan="", dia=0, ventana_5h=None, semana=0, reinicio=(0, 0), descanso_minutos=0,
        modelo="", motores_auto=("codex",),
    )
    t, _, _, _ = d.elegir_auto(config, [], d.presupuesto_de_config(config), AHORA)
    assert t["clave"] == "ARQ-2"
    monkeypatch.setattr(d, "cerrar_si_ya_fusionado", lambda t: False)
    monkeypatch.setattr(d, "cortar_reintentos", lambda t: False)
    monkeypatch.setattr(d, "_PASADA", {})
    marca = Mock()
    monkeypatch.setattr(d, "_marca", marca)
    monkeypatch.setattr(d, "motor_fuera", MOTOR_FUERA)
    if ventana is None:
        monkeypatch.setattr(d, "leer_pausa", lambda ruta: dt.datetime.now() + dt.timedelta(hours=1))
    else:
        monkeypatch.setattr(d, "leer_pausa", lambda ruta: None)
        cola.cuota[ventana]["pct"] = pct

    assert d.procesar_ticket(t, config, []) == (0, False)
    estado, detalle, clave = marca.call_args.args
    assert estado == "espera" and motivo in detalle and clave == t["clave"]


def test_explicito_conserva_lectura_fresca_del_claim(cola, monkeypatch):
    monkeypatch.setenv("DESPACHADOR_MOTOR", "codex")
    cola.issues = [issue(2)]
    t = d.siguiente_ticket(ahora=AHORA)
    api = Mock(return_value={"fields": {"status": {"name": "In Progress"}}})
    monkeypatch.setattr(d, "api", api)
    monkeypatch.setattr(d, "jira", lambda *a: pytest.fail("el ticket ya está en curso"))
    monkeypatch.setattr(d, "reclamar_seguro", RECLAMAR_SEGURO)
    monkeypatch.setattr(d, "cerrar_si_ya_fusionado", lambda t: False)
    monkeypatch.setattr(d, "cortar_reintentos", lambda t: False)
    monkeypatch.setattr(d, "_PASADA", {})
    monkeypatch.setattr(d, "leer_limites_codex", lambda: pytest.fail("cuota de selección Auto"))
    config = SimpleNamespace(modelo="", tallas={})

    assert d.procesar_ticket(t, config, []) == (0, True)
    assert t["no_disponible"]
    api.assert_called_once_with("GET", f"/rest/api/3/issue/{t['clave']}",
                                params={"fields": "status,assignee,labels"})


def test_todos_incompatibles(cola):
    cola.issues = [issue(1, "m"), issue(3, "m")]
    t, _, motivo, espera = elegir("codex")
    assert t is None and espera and "no-apto" in motivo
    assert cola.checks == [("codex", "M", False)]


@pytest.mark.parametrize("fallo", ["cursor", "429", "tiempo"])
def test_busqueda_parcial(cola, monkeypatch, fallo):
    segunda = {"issues": [], "nextPageToken": "b"}
    if fallo == "429":
        segunda = HTTPError("https://example.test", 429, "", {}, None)
    if fallo == "tiempo":
        tiempos = iter([0, 0, 0, 100])
        monkeypatch.setattr(d.time, "monotonic", lambda: next(tiempos))
    cola.paginas = {None: {"issues": [], "nextPageToken": "b"}, "b": segunda}
    t, _, motivo, espera = elegir("codex", "claude")
    assert t is None and espera and "búsqueda parcial" in motivo.lower()
    assert cola.llamadas == ([None] if fallo == "tiempo" else [None, "b"])
    assert cola.checks == []


def test_busqueda_parcial_en_modo_explicito(cola, monkeypatch):
    cola.paginas = {None: {"issues": [issue(1)], "nextPageToken": "b"},
                    "b": HTTPError("https://example.test", 429, "", {}, None)}
    monkeypatch.setenv("DESPACHADOR_MOTOR", "codex")
    monkeypatch.setattr(d, "mensaje_sin_candidatos", lambda: pytest.fail("búsqueda incompleta"))
    espera = {}
    assert d.siguiente_ticket(ahora=AHORA, salida=espera) is None
    assert espera["parcial"] and "Búsqueda parcial" in espera["motivo"]
    assert cola.llamadas == [None, "b"] and cola.checks == []


def test_busqueda_parcial_al_agotar_el_tope_de_paginas(cola, monkeypatch):
    monkeypatch.setattr(d, "PAGINAS_MAX", 2)
    cola.paginas = {None: {"issues": [], "nextPageToken": "b"},
                    "b": {"issues": [], "nextPageToken": "c"},
                    "c": {"issues": [issue(1)]}}
    t, _, motivo, espera = elegir("codex", "claude")
    assert t is None and espera and "Búsqueda parcial" in motivo
    assert cola.llamadas == [None, "b"] and cola.checks == []


def test_busqueda_parcial_si_se_corta_el_cuerpo_http(cola, monkeypatch):
    monkeypatch.setattr(d, "api", API_REAL)
    monkeypatch.setattr(d, "leer_config_jira", lambda: {})
    monkeypatch.setenv("JIRA_LOGIN", "fixture")
    monkeypatch.setenv("JIRA_API_TOKEN", "fixture")
    primera = Mock()
    primera.read.return_value = json.dumps({"issues": [], "nextPageToken": "b"}).encode()
    segunda = Mock()
    segunda.read.side_effect = IncompleteRead(b'{"issues":', 20)
    respuestas = iter([primera, segunda])

    def abrir(req, *, timeout):
        cursor = parse_qs(urlsplit(req.full_url).query).get("nextPageToken", [None])[0]
        cola.llamadas.append(cursor)
        return nullcontext(next(respuestas))

    monkeypatch.setattr(d.urllib.request, "urlopen", abrir)
    t, _, motivo, espera = elegir("codex", "claude")
    assert t is None and espera and "Búsqueda parcial" in motivo
    assert cola.llamadas == [None, "b"] and cola.checks == []
