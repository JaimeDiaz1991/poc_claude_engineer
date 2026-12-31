"""Prueba de humo del producto (ARQ-62): repo vacío + proyecto de Jira nuevo → init → doctor → un ticket.

git, los tests del repo y las plantillas son reales; Jira, GitHub y el agente se simulan.
"""
import importlib.util
import json
from tests.agente_simulado import completar_fases
import subprocess
from pathlib import Path

import pytest

import config_despachador
import config_proyecto
import despachador
import doctor

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
spec = importlib.util.spec_from_file_location("init_humo", SCRIPTS / "init-proyecto.py")
init = importlib.util.module_from_spec(spec)
spec.loader.exec_module(init)


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.mark.parametrize("modo", ["ninguna", "script", "cloudflare"])
def test_humo_de_repo_vacio_a_ticket_publicado(tmp_path, monkeypatch, modo):
    for variable in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
        monkeypatch.setenv(variable, "Humo")
    for variable in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
        monkeypatch.setenv(variable, "humo@example.com")
    origen, repo, motor = tmp_path / "origen.git", tmp_path / "repo", tmp_path / "motor"
    git(tmp_path, "init", "--bare", "-b", "main", str(origen))
    git(tmp_path, "clone", str(origen), str(repo))
    # init necesita las plantillas del motor y escribe su config/proyecto.json en él
    motor.mkdir()
    for carpeta in ("plantillas", "scripts"):
        (motor / carpeta).symlink_to(SCRIPTS.parent / carpeta)

    assert init.main(["--sitio", "https://humo.atlassian.net", "--clave", "HUM", "--repo", str(repo),
                      "--publicacion", modo], raiz=motor) == 0
    if modo == "script":  # el paso manual que pide init
        (repo / "scripts/publish.sh").write_text(f"#!/bin/sh\ncat VERSION > '{tmp_path}/publicado'\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-m", "plantillas")
    git(repo, "push", "-u", "origin", "HEAD:main")
    cfg = config_proyecto.cargar(motor / "config/proyecto.json")

    def run(orden, cwd=None):
        if orden[:2] == ["gh", "secret"]:
            return 0, json.dumps([{"name": n} for n in ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID")])
        if orden[:2] == ["gh", "api"]:
            return 0, json.dumps([{"type": "required_status_checks",
                                   "parameters": {"required_status_checks": [{"context": "tests"}]}}])
        return 0, ""

    def pedir(url, login, token):
        if url.endswith("/transitions"):
            return {"transitions": [{"name": n} for n in doctor.TRANSICIONES]}
        return {"issues": [{"key": "HUM-1"}]}

    resultados = doctor.comprobar(cfg, cfg.proyectos, run=run, pedir=pedir, plataforma="darwin", raiz=motor,
                                  env={"JIRA_API_TOKEN": "x", "JIRA_LOGIN": "humo@example.com"})
    assert [r for r in resultados if not r[1]] == []

    proyectos = {"HUM": despachador.Proyecto("HUM", repo, "", cfg.proyectos[0].tests, modo)}
    monkeypatch.setattr(despachador, "PROYECTOS", proyectos)
    monkeypatch.setattr(despachador, "TODOS_LOS_PROYECTOS", proyectos)
    monkeypatch.setattr(despachador, "CONSUMO", tmp_path / "consumo.jsonl")
    worktrees = tmp_path / "worktrees"
    worktrees.mkdir()
    monkeypatch.setattr(despachador, "preparar_raiz_worktrees", lambda _p: worktrees)
    monkeypatch.setattr(despachador, "ruta_resultado", lambda clave, sufijo="": tmp_path / "resultado.json")
    monkeypatch.setattr(despachador, "reclamar_seguro", lambda t: True)
    monkeypatch.setattr(despachador, "exigir_sin_rama_previa", lambda rama, cwd: None)
    jira, comentarios, gh, bloqueos = [], [], [], []
    monkeypatch.setattr(despachador, "jira", lambda *a, **k: jira.append(a) or "")
    monkeypatch.setattr(despachador, "api", lambda *a, **k: {"id": "1", "versions": []})
    monkeypatch.setattr(despachador, "comentar_info", lambda clave, texto: comentarios.append(texto))
    monkeypatch.setattr(despachador, "bloquear", lambda t, motivo, log, devolver=True: bloqueos.append(motivo))
    monkeypatch.setattr(despachador, "esperar_publicacion", lambda *a, **k: "https://example.com/run/1")

    def agente(t, ruta, prompt, talla, tope, log_agente, resultado):
        assert "HUM-1" in prompt
        (ruta / "saludo.py").write_text("def saludar():\n    return 'hola'\n")
        (ruta / "tests").mkdir(exist_ok=True)
        (ruta / "tests/test_saludo.py").write_text(
            "from saludo import saludar\n\n\ndef test_saludar():\n    assert saludar() == 'hola'\n")
        (ruta / "conftest.py").write_text("")
        subprocess.run(["python3", "-m", "pytest", "-q"], cwd=ruta, check=True)  # deja cachés, como un agente
        git(ruta, "add", "-A")
        git(ruta, "commit", "-m", "HUM-1: saludo")
        completar_fases(despachador, t["clave"], "saludar")
        resultado.write_text(json.dumps({"resultado": "ok", "plan": "saludar", "resumen": "hecho"}))
        return {"total_cost_usd": 0.1}

    monkeypatch.setattr(despachador, "_ejecutar_motor", agente)
    sh_real = despachador.sh

    def sh(*args, **kwargs):
        if args[0] == "gh":
            gh.append(args[1:3])
            return "https://github.com/humo/repo/pull/1"
        return sh_real(*args, **kwargs)

    def fusionar(url_pr, cwd, sha, rama, *, checks_requeridos=None, version_libre=None, avisar_preview=None,
                 conservar_pr=False):  # el CI del PR: los tests sobre la rama, y fusión en origin
        assert checks_requeridos == proyectos["HUM"].checks
        despachador.ejecutar_tests(cwd)
        git(cwd, "push", "origin", f"{sha}:refs/heads/main")
        return sha

    resultado_real = despachador.sh_resultado

    def sh_resultado(*args, **kwargs):
        if args[:3] == ("gh", "pr", "list") and "--head" in args:  # ARQ-347: aún no hay PR de versión
            return 0, "[]", ""
        return resultado_real(*args, **kwargs)

    monkeypatch.setattr(despachador, "sh", sh)
    monkeypatch.setattr(despachador, "sh_resultado", sh_resultado)
    monkeypatch.setattr(despachador, "fusionar_con_puerta", fusionar)

    ticket = {"clave": "HUM-1", "tipo": "Tarea", "resumen": "Saludo", "descripcion": "Un saludo",
              "comentarios": "", "etiquetas": [], "talla": despachador.TALLAS["talla-xs"], "inicio": ""}
    assert despachador.procesar_ticket(ticket, config_despachador.cargar(None, {}), []) == (0, True), bloqueos

    assert git(origen, "show", "main:VERSION") == "0.2.0"
    assert ("pr", "create") in gh
    assert (("release", "create") in gh) == (modo != "cloudflare")  # en cloudflare la crea publicar.yml
    assert (tmp_path / "publicado").exists() == (modo == "script")
    assert ("issue", "move", "HUM-1", despachador.T_LISTO) in jira
    assert any("Plan del equipo" in c for c in comentarios)


@pytest.fixture(autouse=True)
def _riesgo_fusionable(monkeypatch):
    """ARQ-96: estos tests no van de la puerta de riesgo (ver test_riesgo.py)."""
    monkeypatch.setattr(despachador.riesgo, "decidir", lambda *a: (True, "test"))
