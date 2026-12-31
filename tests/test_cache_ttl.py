"""ARQ-315: duración de la caché de prompts configurable. Nada de esto llama a Claude."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import config_despachador as cd  # noqa: E402
import despachador as d  # noqa: E402
import gasto  # noqa: E402
import motor_codex  # noqa: E402

RETROSPECTIVA = d.retrospectiva_de_fallo  # conftest la anula en cada test
VAR = "CLAUDE_CODE_PROMPT_CACHE_TTL"
ENV = {"PATH": "/usr/bin", "JIRA_API_TOKEN": "x", "CLAUDE_CODE_OAUTH_TOKEN": "y"}


def cargar(tmp_path, datos):
    ruta = tmp_path / "despachador.json"
    ruta.write_text(json.dumps(datos))
    return cd.cargar(ruta, {})


def configurar(monkeypatch, tmp_path, datos):
    config = cargar(tmp_path, datos)
    monkeypatch.setattr(d, "cargar_config", lambda: config)


def test_por_defecto_null(tmp_path):
    c = cargar(tmp_path, {})
    assert c.cache_ttl is None and c.cache_ttl_fases == {}
    real = cd.cargar(Path(__file__).resolve().parent.parent / "config" / "despachador.json", {})
    assert real.cache_ttl is None and real.cache_ttl_fases == {}
    assert all("cache_ttl" not in t for t in real.tallas.values())


@pytest.mark.parametrize("datos", [
    {"cache_ttl": "10m"}, {"cache_ttl": 5}, {"tallas": {"s": {"cache_ttl": "5"}}},
    {"cache_ttl_fases": {"validacion": "2h"}}, {"cache_ttl_fases": {"otra": "5m"}},
])
def test_valor_no_admitido_se_rechaza(tmp_path, datos):
    with pytest.raises(cd.ErrorConfig, match="cache_ttl"):
        cargar(tmp_path, datos)


@pytest.mark.parametrize("fase", ["completa", "validacion", "correccion", "retrospectiva"])
def test_null_no_anade_la_variable(monkeypatch, tmp_path, fase):
    configurar(monkeypatch, tmp_path, {})
    env = {**ENV, "TMPDIR": str(tmp_path)}
    assert d.entorno_claude(env, fase, "S") == d.entorno_agente(env)


@pytest.mark.parametrize("fase", ["completa", "validacion", "correccion", "retrospectiva"])
def test_5m_anade_la_variable_sin_cambiar_secretos(monkeypatch, tmp_path, fase):
    configurar(monkeypatch, tmp_path, {"cache_ttl": "5m"})
    env = {**ENV, "TMPDIR": str(tmp_path)}
    assert d.entorno_claude(env, fase, "S") == {**d.entorno_agente(env), VAR: "5m"}


def test_precedencia_fase_talla_global(monkeypatch, tmp_path):
    configurar(monkeypatch, tmp_path, {"cache_ttl": "1h", "tallas": {"s": {"cache_ttl": "5m"}},
                                       "cache_ttl_fases": {"validacion": "1h"}})
    assert d.cache_ttl_de("completa", "S") == "5m"
    assert d.cache_ttl_de("completa", "M") == "1h"
    assert d.cache_ttl_de("validacion", "S") == "1h"


@pytest.mark.parametrize("fase", ["completa", "correccion"])
def test_construccion_y_correccion_lanzan_con_la_variable(monkeypatch, tmp_path, fase):
    configurar(monkeypatch, tmp_path, {"cache_ttl": "5m"})
    entornos = []
    monkeypatch.setattr(d.subprocess, "run", lambda *a, **kw: entornos.append(kw["env"])
                        or subprocess.CompletedProcess(a, 0))
    talla = d.TALLAS["talla-s"]
    d._ejecutar_claude_legacy({"ticket": {}, "ruta": tmp_path, "talla": talla, "prompt": "p", "tope": 1.0,
                               "log_agente": tmp_path / "a.log", "resultado": tmp_path / "r.json", "fase": fase})
    assert entornos[0][VAR] == "5m"


def test_retrospectiva_lanza_con_la_variable_y_apunta_tokens(monkeypatch, tmp_path):
    configurar(monkeypatch, tmp_path, {"cache_ttl_fases": {"retrospectiva": "5m"}})
    entornos, eventos = [], []

    def run(*a, **kw):
        entornos.append(kw["env"])
        salida = {"usage": {"cache_creation": {"ephemeral_5m_input_tokens": 7}}}
        return subprocess.CompletedProcess(a, 0, json.dumps(salida), "")

    monkeypatch.setattr(d.subprocess, "run", run)
    monkeypatch.setattr(d, "motor_auxiliar", lambda t: "claude")
    monkeypatch.setattr(d, "anotar_consumo", lambda *a: None)
    monkeypatch.setattr(d, "_apuntar_gasto", lambda t, *a, **kw: eventos.append(kw))
    monkeypatch.setattr(d.retrospectiva, "prompt", lambda *a: "p")
    monkeypatch.setattr(d.retrospectiva, "interpretar", lambda *a: None)
    monkeypatch.setattr(d, "comentar", lambda *a: None)
    monkeypatch.setattr(d, "comentar_info", lambda *a: None)
    RETROSPECTIVA({"clave": "ARQ-1"}, "m", None, tmp_path / "a.log")
    assert entornos[0][VAR] == "5m"
    assert eventos[0]["tokens"] == {"cache_creacion_5m": 7}


def test_codex_y_opencode_no_la_reciben():
    env = {**ENV, VAR: "5m"}
    assert VAR not in motor_codex.codex_child_environment(env)
    assert VAR not in d.entorno_opencode(env)


def test_libro_separa_5m_y_1h(tmp_path):
    salida = {"modelUsage": {"m": {"cacheCreationInputTokens": 30}},
              "usage": {"cache_creation": {"ephemeral_5m_input_tokens": 10, "ephemeral_1h_input_tokens": 0}}}
    e = gasto.apuntar({"motor_pagador": "claude", "tokens": gasto.tokens_de_claude(salida)}, raiz=tmp_path)
    assert e["tokens"]["cache_creacion"] == 30
    assert e["tokens"]["cache_creacion_5m"] == 10 and e["tokens"]["cache_creacion_1h"] == 0


def test_sin_informe_de_la_cli_no_hay_claves_por_ttl(tmp_path):
    assert gasto.tokens_de_claude({}) is None
    e = gasto.apuntar({"motor_pagador": "claude", "tokens": None}, raiz=tmp_path)
    assert "cache_creacion_5m" not in e["tokens"]
