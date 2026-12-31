"""ARQ-98: retrospectiva de tickets fallidos (claude, git y Jira simulados)."""
import datetime as dt
import json
import subprocess
from unittest import mock

import pytest

import despachador as d
import retrospectiva as r

AHORA = dt.datetime(2026, 1, 20, 12)
RESPUESTA = {"causa": "regla-ausente", "analisis": "Faltaba una regla. Ver a@b.com",
             "propuesta": {"fichero": "CLAUDE.md", "linea": "- Comprueba X"}}


def test_interpretar_valida_y_limpia():
    a = r.interpretar("texto " + json.dumps(RESPUESTA))
    assert a["propuesta"] == {"fichero": "CLAUDE.md", "linea": "Comprueba X"}
    assert "a@b.com" not in a["analisis"]
    malo = r.interpretar(json.dumps({"causa": "?", "propuesta": {"fichero": ".github/x", "linea": "y"}}))
    assert (malo["causa"], malo["propuesta"]) == ("otra", None)


def test_agrupa_una_vez_por_semana(tmp_path):
    cola, marca = tmp_path / "c", tmp_path / "m"
    r.encolar(cola, {"clave": "ARQ-1"}, r.interpretar(json.dumps(RESPUESTA)), "u", AHORA)
    assert not r.toca_publicar(cola, marca, AHORA + dt.timedelta(days=6))
    assert r.toca_publicar(cola, marca, AHORA + r.CADA)
    marca.write_text((AHORA + r.CADA).isoformat())
    assert not r.toca_publicar(cola, marca, AHORA + dt.timedelta(days=8))


def test_publica_pr_sin_fusionar(tmp_path):
    cola, marca, llamadas = tmp_path / "c", tmp_path / "m", []
    r.encolar(cola, {"clave": "ARQ-1"}, r.interpretar(json.dumps(RESPUESTA)), "u", AHORA)

    def sh(*args, **kw):
        llamadas.append(args)
        if args[1:3] == ("worktree", "add"):
            from pathlib import Path
            ruta = Path(args[5])
            (ruta / "docs").mkdir(parents=True)
            (ruta / "CLAUDE.md").write_text("# x\n")
        if args[1] == "commit":
            assert "Comprueba X (ARQ-1)" in (kw["cwd"] / "CLAUDE.md").read_text()
            assert "[ARQ-1](u)" in (kw["cwd"] / r.LECCIONES).read_text()
        return "url"

    assert r.publicar_semanal(tmp_path, cola, marca, AHORA + r.CADA, sh) == "url"
    assert not any("merge" in a for a in llamadas)
    assert r.leer_cola(cola) == []


def test_fallo_deja_retrospectiva_en_jira(tmp_path):
    salida = subprocess.CompletedProcess(["claude"], 0, json.dumps({
        "result": json.dumps(RESPUESTA), "total_cost_usd": 0.1,
    }), "")
    with mock.patch.multiple(d, LOGS=tmp_path, CONSUMO=tmp_path / "c.jsonl"), \
            mock.patch.object(d, "comentar_info") as comentar, mock.patch.object(d, "log"), \
            mock.patch.object(d.subprocess, "run", return_value=salida):
        clave = f"{next(iter(d.TODOS_LOS_PROYECTOS))}-1"
        d.retrospectiva_de_fallo({"clave": clave}, "boom", None, tmp_path / "no.log")
    assert "regla-ausente" in comentar.call_args[0][1]
    assert d.leer_consumo(tmp_path / "c.jsonl")[0]["fase"] == "retrospectiva"
    assert r.leer_cola(tmp_path / "lecciones.jsonl")[0]["clave"] == clave


@pytest.mark.parametrize("ticket,entorno", [("codex", "claude"), ("opencode", "claude"), (None, "codex"), (None, "opencode")])
def test_sin_claude_no_hay_retrospectiva(tmp_path, monkeypatch, ticket, entorno):
    monkeypatch.setenv("DESPACHADOR_MOTOR", entorno)
    with mock.patch.object(d.subprocess, "run") as run, mock.patch.object(d, "comentar_info") as comentar:
        d.retrospectiva_de_fallo({"clave": "ARQ-1", "motor": ticket}, "boom", None, tmp_path / "no.log")
    run.assert_not_called()
    comentar.assert_not_called()


def test_no_corta_la_racha_de_fallos():
    registros = [{"inicio": "1", "resultado": "fallo"}, {"inicio": "2", "fase": "retrospectiva"}]
    assert d.fallos_seguidos(registros) == 1


def test_linea_sin_llaves_secretos_ni_cola_rota(tmp_path):
    propuesta = {"fichero": "CLAUDE.md", "linea": "Usa {clave} en /home/x/y con AKIAABCDEFGHIJKLMNOP"}
    linea = r.interpretar(json.dumps({**RESPUESTA, "propuesta": propuesta}))["propuesta"]["linea"]
    assert linea == "Usa (clave) en [oculto] con [oculto]"
    cola = tmp_path / "c"
    cola.write_text('rota\n{"clave": "ARQ-1"}\n')
    assert r.leer_cola(cola) == [{"clave": "ARQ-1"}]
