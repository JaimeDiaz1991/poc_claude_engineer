"""ARQ-316: modelo y esfuerzo de Claude por fase. Nada de esto llama a Claude."""
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import config_despachador as cd  # noqa: E402
import despachador as d  # noqa: E402
import evaluar_factoria as ev  # noqa: E402
import gasto  # noqa: E402

RETROSPECTIVA = d.retrospectiva_de_fallo  # conftest la anula en cada test
FASES = ("refinado", "validacion", "correccion", "retrospectiva")
CRITERIOS = "## Criterios de aceptación\n\n- Dado x, cuando y, entonces z."
SALIDA = json.dumps({"total_cost_usd": 0.1, "result": "{}"})


def cargar(tmp_path, datos):
    ruta = tmp_path / "despachador.json"
    ruta.write_text(json.dumps(datos))
    return cd.cargar(ruta, {})


def configurar(monkeypatch, tmp_path, datos):
    config = cargar(tmp_path, datos)
    monkeypatch.setattr(d, "cargar_config", lambda: config)
    monkeypatch.setattr(d, "opciones_cli", lambda: {"--effort"})


def valor(cmd, opcion):
    return cmd[cmd.index(opcion) + 1] if opcion in cmd else None


def capturar(monkeypatch):
    comandos = []

    def correr(cmd, **kw):
        comandos.append(cmd)
        if "stdout" in kw:
            kw["stdout"].write(SALIDA)
        return subprocess.CompletedProcess(cmd, 0, SALIDA, "")

    monkeypatch.setattr(d.subprocess, "run", correr)
    return comandos


def test_por_defecto_todo_vacio(tmp_path):
    assert cargar(tmp_path, {}).fases == {}
    ruta = Path(__file__).resolve().parent.parent / "config" / "despachador.json"
    assert set(json.loads(ruta.read_text())["fases"]) == set(cd.FASES_CLAUDE)
    assert cd.cargar(ruta, {}).fases == {}


@pytest.mark.parametrize("fases", [
    {"validacion": {"modelo": "opus"}}, {"refinado": {"modelo": 3}}, {"correccion": {"esfuerzo": "mucho"}},
    {"retrospectiva": {"turnos": 3}}, {"construccion": {"modelo": "haiku"}},
])
def test_valor_no_admitido_se_rechaza(tmp_path, fases):
    with pytest.raises(cd.ErrorConfig, match="fases"):
        cargar(tmp_path, {"fases": fases})


def lanzar_principal(monkeypatch, tmp_path, fase, datos):
    configurar(monkeypatch, tmp_path, datos)
    comandos = capturar(monkeypatch)
    ticket = {"ajustes": d.cargar_config().tallas}
    d._ejecutar_claude_legacy({"ticket": ticket, "ruta": tmp_path, "talla": d.TALLAS["talla-s"], "prompt": "p",
                               "tope": 1.0, "log_agente": tmp_path / "a.log",
                               "resultado": tmp_path / "r.json", "fase": fase})
    return comandos[-1]


TALLA_S = {"tallas": {"s": {"roles": {"principal": {"modelo": "claude-sonnet-talla", "esfuerzo": "high"}}}}}


@pytest.mark.parametrize("fase", ["refinado", "correccion"])
def test_la_fase_pisa_a_la_talla(monkeypatch, tmp_path, fase):
    cmd = lanzar_principal(monkeypatch, tmp_path, fase,
                           {**TALLA_S, "fases": {fase: {"modelo": "haiku", "esfuerzo": "low"}}})
    assert (valor(cmd, "--model"), valor(cmd, "--effort")) == ("haiku", "low")


def test_fase_sin_valor_usa_la_talla_clave_a_clave(monkeypatch, tmp_path):
    cmd = lanzar_principal(monkeypatch, tmp_path, "correccion", TALLA_S)
    assert (valor(cmd, "--model"), valor(cmd, "--effort")) == ("claude-sonnet-talla", "high")
    cmd = lanzar_principal(monkeypatch, tmp_path, "correccion",
                           {**TALLA_S, "fases": {"correccion": {"esfuerzo": "low"}}})
    assert (valor(cmd, "--model"), valor(cmd, "--effort")) == ("claude-sonnet-talla", "low")


def test_la_construccion_no_usa_las_fases(monkeypatch, tmp_path):
    fases = {f: {"modelo": "haiku", "esfuerzo": "low"} for f in FASES}
    cmd = lanzar_principal(monkeypatch, tmp_path, "completa", {"fases": fases})
    assert (valor(cmd, "--model"), valor(cmd, "--effort")) == ("sonnet", None)


@pytest.mark.parametrize("ajuste,esperado", [
    ({}, ("sonnet", None)), ({"modelo": "haiku", "esfuerzo": "low"}, ("haiku", "low"))])
def test_validacion_comando_y_libro(monkeypatch, tmp_path, ajuste, esperado):
    configurar(monkeypatch, tmp_path, {"fases": {"validacion": ajuste}})
    monkeypatch.setattr(d, "LOGS", tmp_path / "logs")
    monkeypatch.setattr(d, "CONSUMO", tmp_path / "logs" / "consumo.jsonl")
    (tmp_path / "logs").mkdir()
    monkeypatch.setattr(d, "motor_auxiliar", lambda t: "claude")
    monkeypatch.setattr(d, "tope_calibrado", lambda *a: 0.5)
    monkeypatch.setattr(d.validador, "preparar_copia", lambda ruta, sha, destino: destino)
    monkeypatch.setattr(d.validador, "instalar_dependencias", lambda *a: False)
    monkeypatch.setattr(d.validador, "notas_excluidas", lambda *a: {})
    eventos = []
    monkeypatch.setattr(gasto, "apuntar", lambda evento, **kw: eventos.append(evento))
    comandos = capturar(monkeypatch)
    d.validar({"clave": "ARQ-1", "descripcion": CRITERIOS}, tmp_path, "abc")
    cmd = next(c for c in comandos if c[:2] == ["claude", "-p"])
    assert (valor(cmd, "--model"), valor(cmd, "--effort")) == esperado
    assert (eventos[-1]["modelo"], eventos[-1]["esfuerzo"]) == esperado
    registro = json.loads(d.CONSUMO.read_text().splitlines()[-1])
    assert (registro["modelo"], registro["esfuerzo"]) == esperado


@pytest.mark.parametrize("ajuste,esperado", [
    ({}, ("sonnet", None)), ({"modelo": "haiku", "esfuerzo": "medium"}, ("haiku", "medium"))])
def test_retrospectiva_comando_y_libro(monkeypatch, tmp_path, ajuste, esperado):
    configurar(monkeypatch, tmp_path, {"fases": {"retrospectiva": ajuste}})
    monkeypatch.setattr(d, "motor_auxiliar", lambda t: "claude")
    monkeypatch.setattr(d, "tope_calibrado", lambda *a: 0.4)
    monkeypatch.setattr(d, "anotar_consumo", lambda *a: None)
    monkeypatch.setattr(d, "comentar_info", lambda *a: None)
    monkeypatch.setattr(d.retrospectiva, "interpretar", lambda *a: (_ for _ in ()).throw(ValueError("fin")))
    eventos = []
    monkeypatch.setattr(gasto, "apuntar", lambda evento, **kw: eventos.append(evento))
    comandos = capturar(monkeypatch)
    RETROSPECTIVA({"clave": "ARQ-1"}, "motivo", None, tmp_path / "no.log")
    cmd = comandos[0]
    assert (valor(cmd, "--model"), valor(cmd, "--effort")) == esperado
    assert eventos and all((e["modelo"], e["esfuerzo"]) == esperado for e in eventos)


def test_el_libro_conserva_el_esfuerzo():
    assert "esfuerzo" in gasto.CAMPOS


@pytest.mark.parametrize("fase,esperado", [(None, ("sonnet", None)), ("validacion", ("haiku", "low"))])
def test_evaluar_factoria_usa_la_fase(monkeypatch, tmp_path, fase, esperado):
    configurar(monkeypatch, tmp_path, {"fases": {"validacion": {"modelo": "haiku", "esfuerzo": "low"}}})
    comandos, eventos = [], []
    monkeypatch.setattr(gasto, "apuntar", lambda evento, **kw: eventos.append(evento))

    def correr(cmd, **kw):
        comandos.append(cmd)
        salida = "abc\n" if "rev-parse" in cmd else "1\n" if "rev-list" in cmd else SALIDA
        return SimpleNamespace(returncode=0, stdout=salida, stderr="")

    ev.ejecutor_real(tmp_path, correr=correr, fase=fase)(ev.cargar_dorados()[0])
    cmd = next(c for c in comandos if c[0] == "claude")
    assert (valor(cmd, "--model"), valor(cmd, "--effort")) == esperado
    assert (eventos[-1]["modelo"], eventos[-1]["esfuerzo"]) == esperado


@pytest.mark.parametrize("motor", ["codex", "opencode"])
def test_las_fases_no_afectan_a_otros_motores(monkeypatch, tmp_path, motor):
    configurar(monkeypatch, tmp_path, {"fases": {f: {"modelo": "haiku", "esfuerzo": "low"} for f in FASES}})
    monkeypatch.setattr(d, "LOGS", tmp_path / "logs")
    monkeypatch.setattr(d, "CONSUMO", tmp_path / "logs" / "consumo.jsonl")
    (tmp_path / "logs").mkdir()
    monkeypatch.setattr(d, "motor_auxiliar", lambda t: motor)
    monkeypatch.setattr(d, "tope_calibrado", lambda *a: 0.5)
    monkeypatch.setattr(d.validador, "preparar_copia", lambda ruta, sha, destino: destino)
    monkeypatch.setattr(d.validador, "instalar_dependencias", lambda *a: False)
    monkeypatch.setattr(d, "validar_con_opencode", lambda *a: "")
    monkeypatch.setattr(d, "validar_con_codex", lambda *a: ("", 0.1, "1"))
    eventos = []
    monkeypatch.setattr(gasto, "apuntar", lambda evento, **kw: eventos.append(evento))
    comandos = capturar(monkeypatch)
    ticket = {"clave": "ARQ-1", "descripcion": CRITERIOS}
    d.validar(ticket, tmp_path, "abc")
    RETROSPECTIVA(ticket, "motivo", None, tmp_path / "no.log")
    assert not [c for c in comandos if c[0] == "claude"]
    assert (eventos[-1]["modelo"], eventos[-1]["esfuerzo"]) == (None, None)


def test_fase_sin_real_se_rechaza(tmp_path):
    with pytest.raises(SystemExit):
        ev.main(["ejecutar", "--fase", "validacion", "--salida", str(tmp_path / "s.jsonl")])
