"""ARQ-288: reparto de trabajo entre Codex (sin Git ni sockets) y el despachador. Git real, motor doble."""

import json
import subprocess
from pathlib import Path
from unittest import mock

import pytest

import despachador as d

RAIZ = Path(__file__).resolve().parent.parent
PROMPT = (RAIZ / "scripts" / "prompt-agente.md").read_text(encoding="utf-8")


def git(ruta, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                          cwd=ruta, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def worktree(tmp_path, monkeypatch):
    for quien in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{quien}_NAME", "t")
        monkeypatch.setenv(f"GIT_{quien}_EMAIL", "t@example.invalid")
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    (repo / "a.txt").write_text("a", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "inicio")
    ruta = tmp_path / "ARQ-1"
    git(repo, "worktree", "add", "-q", "-b", "ARQ-1-x", str(ruta))
    git(repo, "update-ref", "refs/remotes/origin/main", "main")
    return ruta


@pytest.fixture
def ticket():
    return {"clave": "ARQ-1", "tipo": "Tarea", "resumen": "Un  cambio\nraro", "descripcion": "d",
            "comentarios": "-", "talla": d.TALLAS["talla-s"], "etiquetas": ["talla-s"], "motor": "codex",
            "rama": "ARQ-1-x"}


def test_las_plantillas_no_piden_a_codex_commit_ni_suite_completa():
    for modo in ("completo", "hallazgos"):
        texto = d.adaptar_ordenes_codex(d.plantilla_de(PROMPT, modo))
        assert "Haz commit de" not in texto and "{verificacion}" not in texto
        assert "{resultado}" not in texto and "hiciste commit" not in texto
        assert "No hagas push" in texto
    assert "{verificacion}" in PROMPT  # los otros motores no cambian


def test_confirma_ficheros_nuevos_y_editados(worktree, ticket):
    puntero = d.puntero_git(worktree)
    (worktree / "a.txt").write_text("b", encoding="utf-8")
    (worktree / "nuevo.txt").write_text("n", encoding="utf-8")
    d.confirmar_trabajo_codex(ticket, worktree, puntero)
    assert git(worktree, "status", "--porcelain") == ""
    assert git(worktree, "log", "-1", "--format=%s") == "ARQ-1: Un cambio raro"
    assert git(worktree, "show", "--name-only", "--format=").split() == ["a.txt", "nuevo.txt"]


def test_sin_cambios_no_hay_nada_que_aprobar(worktree, ticket):
    with pytest.raises(d.ErrorSinCambios):
        d.confirmar_trabajo_codex(ticket, worktree, d.puntero_git(worktree))


def test_no_hace_commit_si_cambia_el_puntero_git(worktree, ticket):
    puntero = d.puntero_git(worktree)
    (worktree / ".git").write_text("gitdir: /otro/sitio", encoding="utf-8")
    with pytest.raises(RuntimeError, match="puntero .git"):
        d.confirmar_trabajo_codex(ticket, worktree, puntero)


def test_reintento_con_el_commit_ya_hecho_no_falla(worktree, ticket):
    (worktree / "a.txt").write_text("b", encoding="utf-8")
    d.confirmar_trabajo_codex(ticket, worktree, d.puntero_git(worktree))
    sha = git(worktree, "rev-parse", "HEAD")
    d.confirmar_trabajo_codex(ticket, worktree, d.puntero_git(worktree))
    assert git(worktree, "rev-parse", "HEAD") == sha


def test_rechaza_un_repositorio_anidado_sin_ejecutar_su_configuracion(worktree, ticket, tmp_path):
    sub, marca = worktree / "x" / "sub", tmp_path / "ejecutado"
    sub.mkdir(parents=True)
    git(sub, "init", "-q")
    (sub / "f.txt").write_text("f", encoding="utf-8")
    git(sub, "add", "-A")
    git(sub, "commit", "-qm", "x")
    git(sub, "config", "core.fsmonitor", f"touch {marca}")
    with pytest.raises(RuntimeError, match="x/sub/.git"):
        d.confirmar_trabajo_codex(ticket, worktree, d.puntero_git(worktree))
    assert not marca.exists()


def test_sin_presupuesto_util_no_lanza_la_correccion_de_codex(worktree, ticket, tmp_path):
    motor = mock.Mock()
    with mock.patch.object(d, "tope_restante", return_value=0.15), pytest.raises(d.ErrorTope):
        d.corregir_con_programador(ticket, worktree, "falla", 1, "tests", lanzar=motor)
    motor.assert_not_called()


def test_no_ejecuta_los_hooks_del_repo(worktree, ticket):
    hooks = Path(git(worktree, "rev-parse", "--path-format=absolute", "--git-common-dir")) / "hooks"
    hooks.mkdir(exist_ok=True)
    (hooks / "pre-commit").write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    (hooks / "pre-commit").chmod(0o755)
    (worktree / "a.txt").write_text("b", encoding="utf-8")
    d.confirmar_trabajo_codex(ticket, worktree, d.puntero_git(worktree))


def lanzar(ticket, worktree, tmp_path, motor):
    resultado = tmp_path / "resultado.json"
    with mock.patch.multiple(d, LOGS=tmp_path / "logs", CONSUMO=tmp_path / "c.jsonl", comentar_info=mock.DEFAULT,
                             exigir_guardarrailes=mock.DEFAULT, _ejecutar_motor=motor):
        return d.lanzar_agente(ticket, worktree, resultado, tmp_path / "a.log",
                               plantilla_path=RAIZ / "scripts" / "prompt-agente.md")


def test_lanzar_agente_hace_el_commit_por_codex(worktree, ticket, tmp_path):
    prompts = []

    def motor(t, ruta, prompt, talla, tope, log_agente, resultado, **kw):
        prompts.append(prompt)
        (ruta / "a.txt").write_text("b", encoding="utf-8")
        resultado.write_text(json.dumps({"resultado": "ok", "plan": "p", "resumen": "r", "veredicto": "APROBADO",
                                         "hallazgos": "", "skills": []}), encoding="utf-8")
        return {"total_cost_usd": 0.01}

    lanzar(ticket, worktree, tmp_path, motor)
    assert git(worktree, "log", "-1", "--format=%s").startswith("ARQ-1: ")
    assert prompts[0].endswith(d.NORMA_CODEX)


def test_lanzar_agente_rechaza_un_ok_de_codex_sin_cambios(worktree, ticket, tmp_path):
    def motor(t, ruta, prompt, talla, tope, log_agente, resultado, **kw):
        resultado.write_text(json.dumps({"resultado": "ok", "plan": "p", "resumen": "r"}), encoding="utf-8")
        return {}

    with pytest.raises(d.ErrorSinCambios):
        lanzar(ticket, worktree, tmp_path, motor)


def test_la_correccion_de_codex_tambien_la_confirma_el_despachador(worktree, ticket, tmp_path):
    def motor(t, ruta, prompt, talla, tope, log_agente, resultado, **kw):
        assert prompt.endswith(d.NORMA_CODEX) and "Haz commit de" not in prompt
        (ruta / "a.txt").write_text("corregido", encoding="utf-8")
        resultado.write_text(json.dumps({"resultado": "ok", "resumen": "r", "rechazados": []}), encoding="utf-8")

    antes = git(worktree, "rev-parse", "HEAD")
    with mock.patch.multiple(d, LOGS=tmp_path, CONSUMO=tmp_path / "c.jsonl", comentar_info=mock.DEFAULT):
        sha = d.corregir_con_programador(ticket, worktree, "falla x", 1, "tests", lanzar=motor,
                                         verificar_fn=lambda r: None)
    assert sha != antes and git(worktree, "status", "--porcelain") == ""
