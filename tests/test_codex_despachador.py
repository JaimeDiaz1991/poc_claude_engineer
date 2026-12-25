"""ARQ-288: reparto de trabajo entre Codex (sin Git ni sockets) y el despachador. Git real, motor doble."""

import json
import subprocess
from pathlib import Path
from unittest import mock

import pytest

import despachador as d

RAIZ = Path(__file__).resolve().parent.parent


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
    assert "no hagas commit" in prompts[0] and "NORMAS DE CONSUMO" not in prompts[0]


def test_lanzar_agente_rechaza_un_ok_de_codex_sin_cambios(worktree, ticket, tmp_path):
    def motor(t, ruta, prompt, talla, tope, log_agente, resultado, **kw):
        resultado.write_text(json.dumps({"resultado": "ok", "plan": "p", "resumen": "r"}), encoding="utf-8")
        return {}

    with pytest.raises(d.ErrorSinCambios):
        lanzar(ticket, worktree, tmp_path, motor)


def test_la_correccion_de_codex_tambien_la_confirma_el_despachador(worktree, ticket, tmp_path):
    def motor(t, ruta, prompt, talla, tope, log_agente, resultado, **kw):
        assert "no hagas commit" in prompt and "Haz commit de" not in prompt
        (ruta / "a.txt").write_text("corregido", encoding="utf-8")
        resultado.write_text(json.dumps({"resultado": "ok", "resumen": "r", "rechazados": []}), encoding="utf-8")

    antes = git(worktree, "rev-parse", "HEAD")
    with mock.patch.multiple(d, LOGS=tmp_path, CONSUMO=tmp_path / "c.jsonl", comentar_info=mock.DEFAULT):
        sha = d.corregir_con_programador(ticket, worktree, "falla x", 1, "tests", lanzar=motor,
                                         verificar_fn=lambda r: None)
    assert sha != antes and git(worktree, "status", "--porcelain") == ""


def motor_con_turnos(turnos, coste=0.01, cambia=True):
    """Doble de `_ejecutar_motor`: un resultado por turno y su fila de consumo."""
    llamadas = []

    def motor(t, ruta, prompt, talla, tope, log_agente, resultado, **kw):
        llamadas.append({"prompt": prompt, "tope": tope, **kw})
        if cambia:
            (ruta / "a.txt").write_text(f"turno {len(llamadas)}", encoding="utf-8")
        t.setdefault("inicio", "2026-01-01T00:00:00")
        d.anotar_consumo(d.CONSUMO, {"clave": t["clave"], "inicio": t["inicio"], "coste": coste})
        estado = turnos[len(llamadas) - 1]
        resultado.write_text(json.dumps({"resultado": estado, "plan": "plan previo", "resumen": "r",
                                         "veredicto": "APROBADO", "hallazgos": "", "skills": [],
                                         "motivo": "error de sintaxis sin corregir"}), encoding="utf-8")
        return {"total_cost_usd": coste}

    return motor, llamadas


def test_codex_continua_el_trabajo_a_medias_con_motivo_y_plan(worktree, ticket, tmp_path):
    motor, llamadas = motor_con_turnos(["bloqueado", "ok"])
    lanzar(ticket, worktree, tmp_path, motor)
    assert len(llamadas) == 2 and llamadas[1]["continuacion"] == 1
    assert "error de sintaxis sin corregir" in llamadas[1]["prompt"] and "plan previo" in llamadas[1]["prompt"]
    assert llamadas[1]["tope"] == pytest.approx(llamadas[0]["tope"] - 0.01)
    assert git(worktree, "show", "HEAD:a.txt") == "turno 2"


def test_codex_como_mucho_dos_continuaciones(worktree, ticket, tmp_path):
    motor, llamadas = motor_con_turnos(["bloqueado"] * 3)
    with pytest.raises(RuntimeError, match="error de sintaxis"):
        lanzar(ticket, worktree, tmp_path, motor)
    assert len(llamadas) == 3


@pytest.mark.parametrize("opciones", [{"cambia": False}, {"coste": 1.7}])
def test_codex_bloquea_sin_cambios_o_sin_presupuesto(worktree, ticket, tmp_path, opciones):
    motor, llamadas = motor_con_turnos(["bloqueado"], **opciones)
    with pytest.raises(RuntimeError, match="no pudo completar"):
        lanzar(ticket, worktree, tmp_path, motor)
    assert len(llamadas) == 1


def test_el_tope_suma_todos_los_turnos(worktree, ticket, tmp_path):
    ticket["talla"] = d.replace(d.TALLAS["talla-s"], tope=0.30)
    motor, llamadas = motor_con_turnos(["bloqueado", "bloqueado"], coste=0.06)
    with pytest.raises(RuntimeError, match="no pudo completar"):
        lanzar(ticket, worktree, tmp_path, motor)
    assert len(llamadas) == 2  # quedan 0,18 $: menos que la reserva de un turno


@pytest.mark.parametrize("otro", ["claude", "opencode"])
def test_claude_y_opencode_no_continuan(worktree, ticket, tmp_path, otro):
    ticket["motor"] = otro
    motor, llamadas = motor_con_turnos(["bloqueado"])
    with pytest.raises(RuntimeError, match="no pudo completar"):
        lanzar(ticket, worktree, tmp_path, motor)
    assert len(llamadas) == 1


def test_la_continuacion_no_cuenta_como_intento_nuevo(worktree, ticket, tmp_path):
    adaptador = mock.Mock()
    adaptador.ejecutar.return_value = d.contrato_motores.ResultadoMotor(
        1, "ok", 0.01, None, {}, metadatos={"returncode": 0})
    ticket.update(inicio="2026-01-01T00:00:00", inicio_ticket="2026-01-01T00:00:00")
    with mock.patch.multiple(d, LOGS=tmp_path, CONSUMO=tmp_path / "c.jsonl", alertas_presupuesto=mock.DEFAULT), \
            mock.patch.dict(d.ADAPTADORES_EJECUCION, {"codex-app-server": adaptador}), \
            mock.patch.object(d.contrato_motores, "preflight") as preflight:
        preflight.return_value.adaptador, preflight.return_value.roles = "codex-app-server", ("programador",)
        d._ejecutar_motor(ticket, worktree, "p", ticket["talla"], 0.25, tmp_path / "c1.log",
                          tmp_path / "r.json", continuacion=1)
        fila = d.leer_consumo(d.CONSUMO)[0]
    assert (fila["fase"], fila["vuelta"], fila["origen"]) == ("correccion", 1, "continuacion")
    assert ticket["inicio"] == "2026-01-01T00:00:00"
    assert adaptador.ejecutar.call_args.kwargs["contexto"]["fase"] == "completa"


def test_el_minimo_reservado_de_correccion_no_amplia_el_tope(worktree, ticket, tmp_path):
    ticket["talla"] = d.replace(d.TALLAS["talla-s"], tope=0.30)
    motor, llamadas = motor_con_turnos(["bloqueado"], coste=0.15)  # quedan 0,15 $; ARQ-314 reservaría 0,40
    with mock.patch.object(d, "minimo_correccion", return_value=0.40), \
            pytest.raises(RuntimeError, match="no pudo completar"):
        lanzar(ticket, worktree, tmp_path, motor)
    assert len(llamadas) == 1


def test_la_continuacion_que_acaba_en_espera_conserva_la_etiqueta(worktree, ticket, tmp_path):
    motor, llamadas = motor_con_turnos(["bloqueado", "manual"])
    with pytest.raises(d.ErrorEnEspera):
        lanzar(ticket, worktree, tmp_path, motor)
    assert len(llamadas) == 2 and ticket["continuaciones"] == 1
