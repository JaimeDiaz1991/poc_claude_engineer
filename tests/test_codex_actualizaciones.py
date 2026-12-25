"""ARQ-306: trazas con novedades de la CLI de Codex; sin red, CLI ni turnos reales."""

import json
import logging
from unittest import mock
from types import SimpleNamespace

import pytest

import despachador as d
import motor_codex
from poc import arq191_codex_guard as guard
from tests.test_motor_codex import PRECIOS, FakeProcess, usage

NUEVO = {"method": "item/novedad/delta", "params": {"threadId": "thread-1", "turnId": "turn-1"}}


@pytest.fixture(autouse=True)
def avisos_limpios(monkeypatch):
    monkeypatch.setattr(guard, "_versiones_avisadas", set())


def ejecutar(tmp_path, extra=(), *, version="0.179.0", contadores=None):
    """Turno simulado que intercala los mensajes `extra` tras el acuse de turn/start."""
    proceso = FakeProcess("completed")
    original = proceso.stdout.push

    def push(message):
        if contadores and message.get("method") == "thread/tokenUsage/updated":
            message["params"]["tokenUsage"]["total"].update(contadores)
        original(message)
        if message.get("method") == "turn/started":
            for nuevo in extra:
                original(nuevo)

    proceso.stdout.push = push
    motor = motor_codex.CodexAppServerAdapter(
        process_factory=lambda: proceso, binary_exists=lambda: True, cwd=tmp_path,
        version_reader=lambda: version)
    return motor.ejecutar(roles=("programador",), prompt="prueba", presupuesto_usd=0.30,
                          contexto={"rol": "programador", "resultado": tmp_path / "resultado.json"})


def test_aviso_desconocido_se_ignora_y_se_anota_una_vez_por_ejecucion(tmp_path, caplog):
    sin_params = {"method": "cuenta/novedad"}
    for _ in range(2):
        caplog.clear()
        resultado = ejecutar(tmp_path, [NUEVO, NUEVO, sin_params])
        assert resultado.estado == "ok", resultado.error
        assert caplog.text.count("item/novedad/delta") == 1
        assert caplog.text.count("cuenta/novedad") == 1


@pytest.mark.parametrize("mensaje", [
    {**NUEVO, "id": 99},
    {"method": "item/completed", "id": 99, "params": {}},
    {"method": "item/novedad", "params": {"threadId": "otro"}},
    {"method": "item/novedad", "params": {"threadId": "thread-1", "turnId": "otro"}},
    {"method": "item/novedad", "params": {"turn": {"id": "otro"}}},
])
def test_peticiones_y_avisos_ajenos_fallan_cerrado(tmp_path, mensaje):
    resultado = ejecutar(tmp_path, [mensaje])
    assert resultado.estado == "error"
    assert "[codex-cli 0.179.0]" in resultado.error
    assert not (tmp_path / "resultado.json").exists()


def test_protocolo_tolera_avisos_pero_no_peticiones():
    protocolo = guard.AppServerProtocol(guard.BudgetGuard(PRECIOS), "t", "u")
    trazas = [json.dumps({"method": "item/novedad"})]
    assert list(guard.read_events(trazas, protocolo)) == []
    with pytest.raises(guard.GuardError, match="request"):
        protocolo.consume({"method": "item/novedad", "id": 1})


def test_contador_nuevo_se_acepta_si_los_conocidos_cuadran(tmp_path):
    resultado = ejecutar(tmp_path, contadores={"audioTokens": 3})
    assert resultado.estado == "ok", resultado.error
    assert "audioTokens" not in resultado.uso["contadores"]


@pytest.mark.parametrize("cambios", [
    {"audioTokens": 3, "totalTokens": 999}, {"audioTokens": -1}, {"audioTokens": "3"},
    {"audioTokens": True}, {"inputTokens": None},
])
def test_contador_nuevo_con_uso_descuadrado_o_mal_formado_falla(cambios):
    with pytest.raises(guard.GuardError):
        guard.Usage.parse({**usage(output=5), **cambios})


def test_version_queda_en_el_resultado_y_fuera_de_rango_avisa_una_vez(tmp_path, caplog):
    with caplog.at_level(logging.WARNING):
        primero = ejecutar(tmp_path, version="0.200.0")
        ejecutar(tmp_path, version="0.200.0")
    assert primero.estado == "ok"
    assert primero.uso["version_cli"] == primero.metadatos["version_cli"] == "0.200.0"
    assert caplog.text.count("fuera del rango probado") == 1


@pytest.mark.parametrize("version", ["0.177.4", "0.179.0"])
def test_version_probada_no_avisa(caplog, version):
    guard.avisar_version_no_probada(version)
    assert not caplog.text


def test_preflight_informa_la_version_sin_iniciar_turno(tmp_path):
    proceso = FakeProcess()
    motor = motor_codex.CodexAppServerAdapter(
        process_factory=lambda: proceso, binary_exists=lambda: True, cwd=tmp_path,
        version_reader=lambda: "0.179.0")
    assert "codex-cli 0.179.0" in repr(motor.diagnosticar())
    assert "turn/start" not in [r.get("method") for r in proceso.requests]


@pytest.mark.parametrize(("stdout", "codigo", "esperada"), [
    ("codex-cli 0.179.0\n", 0, "0.179.0"),
    ("codex-cli 0.180.0-alpha.1\n", 0, "0.180.0-alpha.1"),
    ("", 0, "desconocida"),
    ("codex-cli 0.179.0\n", 1, "desconocida"),
])
def test_lee_la_version_solo_con_version(monkeypatch, stdout, codigo, esperada):
    def run(orden, **_):
        assert orden == ["codex", "--version"]
        return SimpleNamespace(stdout=stdout, returncode=codigo)

    monkeypatch.setattr(guard.subprocess, "run", run)
    assert guard.leer_version_cli() == esperada


def test_la_version_llega_al_registro_de_consumo(tmp_path):
    motor = motor_codex.CodexAppServerAdapter(
        process_factory=lambda: FakeProcess("completed"), binary_exists=lambda: True, cwd=tmp_path,
        version_reader=lambda: "0.179.0")
    contrato = motor_codex.CONTRATO_CODEX
    ticket = {"clave": "ARQ-1", "motor": "codex"}
    with mock.patch.dict(d.ADAPTADORES_EJECUCION, {contrato.adaptador: motor}), \
            mock.patch.object(d.contrato_motores, "preflight", return_value=contrato), \
            mock.patch.multiple(d, CONSUMO=tmp_path / "consumo.jsonl", _apuntar_gasto=mock.DEFAULT,
                                aviso_talla=mock.DEFAULT, alertas_presupuesto=mock.DEFAULT):
        d._ejecutar_motor(ticket, tmp_path, "prueba", d.TALLAS["talla-s"], 0.30, tmp_path / "agente.log",
                          tmp_path / "resultado.json")
    registro = json.loads((tmp_path / "consumo.jsonl").read_text(encoding="utf-8"))
    assert registro["version_cli"] == "0.179.0"
