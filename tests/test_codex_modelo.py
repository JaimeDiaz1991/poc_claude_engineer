"""ARQ-309: modelo y esfuerzo de Codex por talla y fase. App-server simulado, sin turnos reales."""

import datetime as dt
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).parent))  # reutiliza el app-server simulado

import config_despachador
import despachador
import oficina
from motor_codex import CodexAppServerAdapter
from poc.arq191_codex_probe import AppServerProbe
from test_codex_gasto_modelo import adaptador as adaptador_gasto, ejecutar, libro  # noqa: F401
from test_motor_codex import FakeProcess

CATALOGO = [{"model": "gpt-6-luna", "supportedReasoningEfforts": [{"reasoningEffort": "low"},
                                                                  {"reasoningEffort": "high"}]}]


def configurar(tmp_path, codex):
    ruta = tmp_path / "despachador.json"
    ruta.write_text(json.dumps({"codex": codex}), encoding="utf-8")
    return config_despachador.cargar(ruta, {})


class Sonda(AppServerProbe):
    """Sonda real; `model/list` lo contesta el simulador."""
    def request(self, method, params):
        if method != "model/list":
            return super().request(method, params)
        self.process.requests.append({"method": method, "params": params})
        return {"data": CATALOGO}


def adaptador(tmp_path, procesos, sonda=Sonda):
    def lanzar():
        procesos.append(FakeProcess())
        return procesos[-1]
    return CodexAppServerAdapter(process_factory=lanzar, probe_factory=sonda, binary_exists=lambda: True,
                                 cwd=tmp_path, version_reader=lambda: "1")


def test_la_configuracion_por_defecto_va_vacia():
    assert config_despachador.cargar(despachador.RUTA_CONFIG, {}).codex == {}


def test_lee_solo_lo_que_tiene_valor(tmp_path):
    c = configurar(tmp_path, {"tallas": {"xs": {"modelo": "gpt-6-luna", "esfuerzo": None}, "s": {}},
                              "fases": {"validacion": {"esfuerzo": "high"}}})
    assert c.codex == {"tallas": {"xs": {"modelo": "gpt-6-luna"}}, "fases": {"validacion": {"esfuerzo": "high"}}}
    assert c.fases == {}


@pytest.mark.parametrize("codex", [
    {"tallas": {"xs": {"modelo": "gpt-sin-precio"}}},
    {"fases": {"refinado": {"esfuerzo": "MUY alto"}}},
    {"fases": {"retrospectiva": {}}},
])
def test_rechaza_valores_no_validos(tmp_path, codex):
    with pytest.raises(config_despachador.ErrorConfig):
        configurar(tmp_path, codex)


def test_ajuste_por_fase_y_talla(tmp_path, monkeypatch):
    c = configurar(tmp_path, {"tallas": {"s": {"modelo": "gpt-6-luna", "esfuerzo": "low"}},
                              "fases": {"correccion": {"esfuerzo": "high"}}})
    monkeypatch.setattr(despachador, "cargar_config", lambda: c)
    assert despachador.ajuste_codex("completa", "S") == {"modelo": "gpt-6-luna", "esfuerzo": "low"}
    assert despachador.ajuste_codex("correccion", "S") == {"modelo": "gpt-6-luna", "esfuerzo": "high"}
    assert despachador.ajuste_codex("refinado", "S") == {}


@pytest.mark.parametrize("ajuste, esperado", [
    ({"modelo": "gpt-6-sol"}, "hay: gpt-6-luna"),
    ({"modelo": "gpt-6-luna", "esfuerzo": "max"}, "admite: low, high"),
])
def test_preflight_rechaza_y_dice_las_opciones(tmp_path, ajuste, esperado):
    procesos = []
    d = adaptador(tmp_path, procesos).diagnosticar((ajuste,))
    assert not d.disponible and esperado in d.detalle
    assert "turn/start" not in [r.get("method") for r in procesos[0].requests]


def test_preflight_consulta_el_catalogo_sin_iniciar_turno(tmp_path, monkeypatch):
    class SondaLuna(Sonda):
        def connect_and_start_thread(self, *args, **kwargs):
            hilo = super().connect_and_start_thread(*args, **kwargs)
            self.model = "gpt-6-luna"
            return hilo
    procesos = []
    assert adaptador(tmp_path, procesos, SondaLuna).diagnosticar(
        ({"modelo": "gpt-6-luna", "esfuerzo": "high"},)).disponible
    metodos = [r.get("method") for r in procesos[0].requests]
    assert metodos.index("model/list") < metodos.index("thread/start")
    assert "turn/start" not in metodos
    hilo = next(r["params"] for r in procesos[0].requests if r.get("method") == "thread/start")
    assert hilo["model"] == "gpt-6-luna"  # todo configurado: el personal no interviene


def test_el_turno_envia_modelo_y_esfuerzo_por_protocolo(tmp_path):
    class SondaTurno(Sonda):
        def connect_and_start_thread(self, *args, **kwargs):
            hilo = super().connect_and_start_thread(*args, **kwargs)
            self.model = "gpt-6-luna"
            return hilo
    procesos, avisos = [], []
    r = adaptador(tmp_path, procesos, SondaTurno).ejecutar(
        roles=("programador",), prompt="hola", presupuesto_usd=0.2,
        contexto={"rol": "programador", "cwd": str(tmp_path), "resultado": tmp_path / "r.json",
                  "modelo": "gpt-6-luna", "esfuerzo": "high", "anotar_modelo": avisos.append})
    assert procesos, r.error
    peticiones = {p.get("method"): p.get("params") for p in procesos[0].requests}
    assert peticiones["thread/start"]["model"] == "gpt-6-luna"
    assert (peticiones["turn/start"]["model"], peticiones["turn/start"]["effort"]) == ("gpt-6-luna", "high")
    assert (r.metadatos["modelo"], r.metadatos["esfuerzo"]) == ("gpt-6-luna", "high")
    assert "Codex: modelo gpt-6-luna, esfuerzo high" in avisos


def test_la_oficina_muestra_el_modelo_del_turno_en_curso():
    t = dt.datetime(2026, 12, 26, 10, 0)
    d = oficina.estado_despachador([{"ts": t, "msg": m} for m in (
        "Motor: codex (logs/motor)",
        "Lanzando agente [S, tope 1.80 $eq] en /x/repo-worktrees/ARQ-7 (log: /l)",
        "Codex: modelo gpt-6.1-terra, esfuerzo medium")])
    assert d["modelo"] == "gpt-6.1-terra"
    assert oficina.viaje(d, [], [], True)["modelo"] == "gpt-6.1-terra"


@pytest.mark.parametrize("refinar, esperados", [
    (False, ({"modelo": "gpt-6-luna"}, {"modelo": "gpt-6-luna", "esfuerzo": "high"}, {"esfuerzo": "low"})),
    (True, ({"modelo": "gpt-6-sol"},)),
])
def test_preflight_del_ticket_comprueba_lo_que_puede_lanzar(tmp_path, monkeypatch, refinar, esperados):
    c = configurar(tmp_path, {"tallas": {"s": {"modelo": "gpt-6-luna"}},
                              "fases": {"refinado": {"modelo": "gpt-6-sol"}, "correccion": {"esfuerzo": "high"},
                                        "validacion": {"esfuerzo": "low"}}})
    monkeypatch.setattr(despachador, "cargar_config", lambda: c)
    vistos = []

    def diagnosticar(ajustes=()):  # rechaza: así el ticket no llega a reclamarse
        vistos.append(ajustes)
        return despachador.contrato_motores.DiagnosticoMotor(False, "hay: gpt-6-luna")

    monkeypatch.setitem(despachador.ADAPTADORES_EJECUCION, "codex-app-server",
                        SimpleNamespace(diagnosticar=diagnosticar))
    with pytest.raises(despachador.contrato_motores.ErrorPreflightMotor, match="hay: gpt-6-luna"):
        despachador.preflight_ticket_motor("codex", talla="S", presupuesto_usd=0.2, refinar=refinar)
    assert vistos == [esperados]


@pytest.mark.parametrize("fase", ["completa", "validacion"])
def test_libro_y_consumo_anotan_modelo_y_esfuerzo_usados(tmp_path, monkeypatch, libro, fase):
    filas, consumo = libro
    pedido = {"modelo": "gpt-6.2-sol", "esfuerzo": "high"}
    c = configurar(tmp_path, {"tallas": {"s": pedido}, "fases": {"validacion": pedido}})
    monkeypatch.setattr(despachador, "cargar_config", lambda: c)
    motor, procesos = adaptador_gasto("gpt-6.2-sol")
    if fase == "completa":
        ejecutar(monkeypatch, tmp_path, motor)
        assert (filas[0]["modelo"], filas[0]["esfuerzo"]) == ("gpt-6.2-sol", "high")
        assert (consumo[0]["modelo"], consumo[0]["esfuerzo"]) == ("gpt-6.2-sol", "high")
    else:
        monkeypatch.setitem(despachador.ADAPTADORES_EJECUCION, "codex-app-server", motor)
        medida = {}
        with pytest.raises(despachador.ErrorValidadorCodex):  # el simulador no responde escenarios
            despachador.validar_con_codex(tmp_path, "valida", tmp_path / "r.json", tmp_path / "v.log", medida)
        assert (medida["modelo"], medida["esfuerzo"]) == ("gpt-6.2-sol", "high")
    turno = next(r["params"] for r in procesos[0].requests if r.get("method") == "turn/start")
    assert (turno["model"], turno["effort"]) == ("gpt-6.2-sol", "high")
