"""ARQ-438: el agente y la verificación comparten intérprete."""

import os
import shlex
import sys
from pathlib import Path
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import despachador as d


@pytest.fixture
def proyecto(tmp_path, monkeypatch):
    ruta = tmp_path / "ABC-1"
    ruta.mkdir()
    config = mock.Mock()
    monkeypatch.setattr(d, "TODOS_LOS_PROYECTOS", {"ABC": config})
    monkeypatch.setattr(d, "_tickets_con_version_python", set())
    monkeypatch.setattr(d, "exigir_guardarrailes", mock.Mock())
    monkeypatch.setattr(d, "log", mock.Mock())
    return ruta, config


@pytest.mark.parametrize("nombre", ["python", "python3"])
def test_verifica_y_revisa_sin_usar_el_python_del_path(proyecto, monkeypatch, nombre):
    ruta, config = proyecto
    falso = ruta / nombre
    falso.write_text("#!/bin/sh\nexit 99\n")
    falso.chmod(0o755)
    monkeypatch.setenv("PATH", str(ruta) + os.pathsep + os.environ["PATH"])
    config.tests = (f"{nombre} -m pytest -q",)
    (ruta / "test_ejemplo.py").write_text("def test_ejemplo():\n    assert True\n")

    efectivo = f"`{shlex.quote(sys.executable)} -m pytest -q`"
    assert d.texto_verificacion(ruta.name) == efectivo
    ticket = {"clave": ruta.name}
    config.repo = ruta
    assert efectivo in d.prompt_codex(ticket)
    assert efectivo in d.prompt_codex_correccion(ticket, "hallazgo", "tests", 1, ruta / "resultado.json")
    d.ejecutar_tests(ruta)
    assert "1 passed" in d.salida_tests_para_revisor(ruta)
    d.log.assert_called_once()
    assert "ABC-1" in d.log.call_args.args[0]
    assert sys.version.split()[0] in d.log.call_args.args[0]


@pytest.mark.parametrize("esquema", ["tres_agentes", "constructor"])
def test_claude_traspasa_comandos_efectivos_al_delegar(proyecto, esquema):
    ruta, config = proyecto
    config.tests = ("python3 -m pytest -q",)
    ticket = dict(clave=ruta.name, tipo="Error", resumen="", descripcion="", comentarios="")
    plantilla = d.RUTA_PROMPT_AGENTE.read_text(encoding="utf-8")
    completa = d.plantilla_de(plantilla, "completo")
    if esquema == "constructor":
        completa = d.prompt_constructor(completa)
    efectivo = d.texto_verificacion(ruta.name)
    prompt = completa.format(**ticket, resultado=ruta / "r.json", verificacion=efectivo)
    assert f"Incluye en cada delegación de implementación los comandos efectivos de pruebas: {efectivo}." in prompt

    for correccion in (d.plantilla_de(plantilla, "hallazgos"), d.PROMPT_HALLAZGOS_POR_DEFECTO):
        prompt = d.prompt_hallazgos(correccion, ticket, "hallazgo", "tests", 1, ruta / "r.json")
        assert f"Si delegas la corrección, pasa al agente estos comandos efectivos: {efectivo}." in prompt


@pytest.mark.parametrize("fase", ["completa", "correccion"])
def test_opencode_traspasa_comandos_efectivos_al_programador(proyecto, monkeypatch, fase):
    ruta, config = proyecto
    config.repo = ruta
    config.tests = ("python3 -m pytest -q",)
    lanzar = mock.Mock(return_value={"plan": "Plan", "resumen": "", "veredicto": "APROBADO"})
    monkeypatch.setattr(d, "lanzar_opencode", lanzar)
    d._ejecutar_opencode_legacy({
        "ticket": {"clave": ruta.name, "plan": "Plan"}, "ruta": ruta, "fase": fase,
        "prompt": "", "log_agente": ruta / "agente.log", "resultado": ruta / "r.json",
    })
    prompt = lanzar.call_args.args[0]
    assert f"comandos efectivos de pruebas del proyecto: {d.texto_verificacion(ruta.name)}." in prompt
    if fase == "correccion":
        assert lanzar.call_args.kwargs["fases"][0] == "programador"

    config_dir = d.preparar_agentes_opencode(ruta)
    rol = (config_dir / "agents/factory-programador.md").read_text(encoding="utf-8")
    assert "Usa los comandos efectivos de pruebas del encargo" in rol
    assert "python3 -m" not in rol


def test_pytest_ausente_es_un_fallo_de_entorno_sin_correccion(proyecto, monkeypatch):
    ruta, config = proyecto
    config.tests = ("python3 -m pytest -q",)
    falso = ruta / "interprete-sin-pytest"
    falso.write_text("#!/bin/sh\nexit 1\n")
    falso.chmod(0o755)
    monkeypatch.setattr(d.sys, "executable", str(falso))
    alternativo = ruta / "python3"
    marca = ruta / "fallback-usado"
    alternativo.write_text(f"#!/bin/sh\ntouch {shlex.quote(str(marca))}\n")
    alternativo.chmod(0o755)
    monkeypatch.setenv("PATH", str(ruta) + os.pathsep + os.environ["PATH"])
    monkeypatch.setattr(d, "recuperar_turno_codex", mock.Mock())
    monkeypatch.setattr(d, "integrar_antes_de_verificar", mock.Mock())
    monkeypatch.setattr(d, "abandonar_conflicto", mock.Mock())
    corregir = mock.Mock()
    ticket = {"clave": ruta.name}

    with pytest.raises(RuntimeError, match="pytest") as error:
        d.verificar_con_correccion(ticket, ruta, verificar_fn=d.ejecutar_tests, corregir_fn=corregir)

    assert str(falso) in str(error.value)
    assert d.es_fallo_motor(ticket, error.value)
    corregir.assert_not_called()
    assert not marca.exists()


@pytest.mark.parametrize("fase", ["completa", "correccion"])
def test_el_motor_detecta_pytest_ausente_antes_de_lanzar_agente(proyecto, monkeypatch, fase):
    ruta, config = proyecto
    config.tests = ("python3 -m pytest -q",)
    monkeypatch.setattr(d.sys, "executable", str(ruta / "python-ausente"))
    adaptador = mock.Mock()
    monkeypatch.setitem(d.ADAPTADORES_EJECUCION, d.contrato_motores.CONTRATOS["claude"].adaptador, adaptador)
    ticket = {"clave": ruta.name, "motor": "claude"}
    talla = d.TALLAS["talla-s"]

    with pytest.raises(d.ErrorEntornoTests, match="pytest"):
        d._ejecutar_motor(ticket, ruta, "", talla, talla.tope, ruta / "agente.log",
                         ruta / "resultado.json", fase=fase)

    adaptador.ejecutar.assert_not_called()


def test_un_test_rojo_sigue_siendo_un_fallo_de_verificacion(proyecto):
    ruta, config = proyecto
    config.tests = ("python3 -m pytest -q",)
    (ruta / "test_ejemplo.py").write_text("def test_ejemplo():\n    assert False\n")

    with pytest.raises(d.ErrorTestsPython) as error:
        d.ejecutar_tests(ruta)

    assert d.causa_de_fallo(error.value) == "verificacion"
    assert not d.es_fallo_motor({"clave": ruta.name}, error.value)


def test_respeta_el_python_explicito_y_los_comandos_js(proyecto, monkeypatch):
    ruta, config = proyecto
    ejecutable = ruta / "entorno con espacios" / "bin" / "python3"
    config.tests = (f'"{ejecutable}" -m pytest -q', "npm test", "node --test ejemplo.js")
    (ruta / "package.json").touch()
    (ruta / "package-lock.json").touch()
    correr = mock.Mock(return_value="Python 3.12.0")
    monkeypatch.setattr(d, "sh", correr)

    assert d.texto_verificacion(ruta.name).startswith(f"`{shlex.quote(str(ejecutable))} -m pytest -q`")
    d.ejecutar_tests(ruta)

    assert correr.call_args_list == [
        mock.call(str(ejecutable), "--version", cwd=ruta, timeout=30),
        mock.call(str(ejecutable), "-m", "pytest", "-q", cwd=ruta, timeout=900),
        mock.call("npm", "ci", cwd=ruta, timeout=900),
        mock.call("npm", "test", cwd=ruta, timeout=900),
        mock.call("node", "--test", "ejemplo.js", cwd=ruta, timeout=900),
    ]
