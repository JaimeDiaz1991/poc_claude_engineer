"""ARQ-294: un ticket recién bloqueado no se vuelve a coger."""
import datetime as dt
from unittest import mock

import pytest

import despachador as d
from tests.test_opencode_motor import TestMotorOpencodeSinLimitesClaude

AHORA = dt.datetime(2026, 12, 22, 22, 36, 27)


@pytest.mark.parametrize("estado,etiquetas", [
    ("Tareas por hacer", ["bloqueado"]), ("To Do", ["manual"]),
    ("To Do", ["aplazado"]), ("En curso", []),
])
def test_no_reclama_lo_que_el_ticket_dice_que_no_esta_disponible(monkeypatch, estado, etiquetas):
    api = mock.Mock(return_value={"fields": {"status": {"name": estado}, "labels": etiquetas}})
    jira = mock.Mock()
    monkeypatch.setattr(d, "api", api)
    monkeypatch.setattr(d, "jira", jira)
    t = {"clave": "ARQ-276"}
    assert not d.reclamar_seguro(t)
    assert t["no_disponible"]
    assert api.call_args.args[1] == "/rest/api/3/issue/ARQ-276"
    assert "labels" in api.call_args.kwargs["params"]["fields"]
    jira.assert_not_called()


def _fallos(n):
    return [{"inicio": (AHORA - dt.timedelta(minutes=n - i)).isoformat(), "resultado": "fallo"}
            for i in range(n)]


@pytest.mark.parametrize("motor,fallos,cabe", [
    ("opencode", 3, False), ("codex", 3, False), ("codex", 2, True), ("claude", 3, True),
])
def test_corte_por_fallos_con_nitro(monkeypatch, motor, fallos, cabe):
    monkeypatch.setenv("DESPACHADOR_MOTOR", motor)
    ok, motivo = d.cabe(d.TALLAS["talla-s"], _fallos(fallos), AHORA, d.Presupuesto(), nitro=True,
                        sin_cuota_claude=motor == "opencode")
    assert ok is cabe
    assert cabe or "corte por fallos" in motivo


def _t(clave, **extra):
    return {"clave": clave, "resumen": "r", "tipo": "Tarea", "talla": d.TALLAS["talla-s"], **extra}


@pytest.mark.parametrize("primero", ["fallido", "no_disponible", "refinado_fallido"])
def test_encadenado_con_nitro_no_repite_el_ticket(primero):
    cola = [_t("ARQ-1", refinar=primero == "refinado_fallido"), _t("ARQ-2")]
    excluidos, hechos = [], []

    def siguiente(*a, **k):
        excluidos.append(k.get("excluidos", frozenset()))
        return cola.pop(0) if cola else None

    def procesar(t, *a):
        hechos.append(t["clave"])
        if t["clave"] != "ARQ-1":
            return 0, True
        if primero == "no_disponible":
            t["no_disponible"] = True
            return 0, True
        return 1, True

    correr = TestMotorOpencodeSinLimitesClaude().correr_main
    with mock.patch.object(d, "TICKETS_POR_PASADA", 1 if primero == "no_disponible" else 5):
        correr("claude", nitro=True, siguiente=siguiente, procesar=procesar, motivos=lambda *a, **k: "")
    assert hechos == ["ARQ-1", "ARQ-2"]  # el saltado no cuenta para el tope de la pasada
    assert all("ARQ-1" in e for e in excluidos[1:])


def test_via_opencode_prueba_el_siguiente(monkeypatch):
    cola, pedidos = [_t("ARQ-1"), _t("ARQ-2")], []

    def siguiente(*a, **k):
        pedidos.append(k["excluidos"])
        return cola.pop(0) if cola else None

    def reclamar(t):
        t["no_disponible"] = True
        return False

    adaptador = mock.Mock()
    adaptador.diagnosticar.return_value.disponible = True
    monkeypatch.setitem(d.ADAPTADORES_EJECUCION, "legacy-opencode", adaptador)
    monkeypatch.setattr(d.contrato_motores, "preflight", mock.Mock())
    monkeypatch.setattr(d, "siguiente_ticket", siguiente)
    monkeypatch.setattr(d, "cortar_reintentos", lambda t: False)
    monkeypatch.setattr(d, "reclamar_seguro", reclamar)
    monkeypatch.setattr(d, "ruta_resultado", mock.Mock())
    salida = {}
    assert d.intentar_con_opencode(mock.Mock(), [], AHORA, salida) == 0
    assert pedidos == [set(), {"ARQ-1"}, {"ARQ-1", "ARQ-2"}]
    assert salida == {}


def test_procesar_ticket_saltado_deja_probar_el_siguiente(monkeypatch):
    def reclamar(t):
        t["no_disponible"] = True
        return False

    for nombre in ("ruta_resultado", "aplicar_enrutado_coste", "preflight_ticket_motor", "_marca"):
        monkeypatch.setattr(d, nombre, mock.Mock())
    monkeypatch.setattr(d, "cortar_reintentos", lambda t: False)
    monkeypatch.setattr(d, "reclamar_seguro", reclamar)
    assert d.procesar_ticket(_t("ARQ-1"), mock.Mock(), []) == (0, True)
    d._marca.assert_not_called()
