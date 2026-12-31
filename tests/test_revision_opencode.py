"""Fallback cerrado de revision-claude ante cuota de Claude (ARQ-184)."""

import importlib.util
import sys
from pathlib import Path

import pytest

from scripts.revision_opencode import comprobar, cuerpo_comentario, evaluar_comentarios, main


_spec = importlib.util.spec_from_file_location(
    "despachador_arq184", Path(__file__).resolve().parents[1] / "scripts" / "despachador.py"
)
d = importlib.util.module_from_spec(_spec)
sys.modules["despachador_arq184"] = d
_spec.loader.exec_module(d)


SHA = "a" * 40
OTRO_SHA = "b" * 40
OWNER = "JaimeDiaz1991"


def comentario(usuario=OWNER, sha=SHA, veredicto="APROBADO", creado="2026-12-18T10:00:00Z"):
    return {
        "user": {"login": usuario},
        "body": f"<!-- revision-opencode sha={sha} -->\nVeredicto: {veredicto}\n\nHallazgos locales.",
        "created_at": creado,
    }


def test_acepta_aprobacion_del_propietario_para_cabeza_actual():
    assert evaluar_comentarios([comentario(usuario="contribuidor")], OWNER, SHA)[0] == ""
    assert evaluar_comentarios([comentario(usuario=OWNER.lower())], OWNER, SHA) == ("APROBADO", "")


def test_rechaza_autor_ajeno_sha_viejo_o_sin_comentario():
    for comentarios in ([comentario(usuario="contribuidor")], [comentario(sha=OTRO_SHA)], []):
        veredicto, motivo = evaluar_comentarios(comentarios, OWNER, SHA)
        assert veredicto == ""
        assert motivo


def test_ultimo_veredicto_del_propietario_para_el_sha_prevalece():
    veredicto, _ = evaluar_comentarios(
        [
            comentario(veredicto="CAMBIOS NECESARIOS", creado="2026-12-18T11:00:00Z"),
            comentario(veredicto="APROBADO", creado="2026-12-18T10:00:00Z"),
        ],
        OWNER,
        SHA,
    )
    assert veredicto == "CAMBIOS NECESARIOS"


def test_rechaza_comentario_local_sin_fecha():
    candidato = comentario()
    del candidato["created_at"]
    assert evaluar_comentarios([candidato], OWNER, SHA) == ("", "el comentario local no tiene fecha válida")


def test_rechaza_fecha_local_sin_zona_horaria():
    candidato = comentario(creado="2026-12-18T10:00:00")
    assert evaluar_comentarios([candidato], OWNER, SHA) == ("", "el comentario local no tiene fecha válida")


def test_rechaza_veredictos_duplicados_o_no_reconocidos():
    doble = comentario()
    doble["body"] += "\nVeredicto: APROBADO"
    assert evaluar_comentarios([doble], OWNER, SHA)[0] == ""
    assert evaluar_comentarios([comentario(veredicto="APROBADO CON RESERVAS")], OWNER, SHA)[0] == ""


def test_publica_marca_y_veredicto_atados_a_sha():
    body = cuerpo_comentario("APROBADO", SHA, "Revisión completada.")
    assert f"<!-- revision-opencode sha={SHA} -->" in body
    assert "Veredicto: APROBADO" in body


def test_acepta_revision_codex_local_para_el_sha_actual():
    body = cuerpo_comentario("APROBADO", SHA, "Revisión Codex completada.", motor="codex")
    assert f"<!-- revision-codex sha={SHA} -->" in body
    assert evaluar_comentarios([{"user": {"login": OWNER}, "body": body,
                                 "created_at": "2026-12-18T10:00:00Z"}], OWNER, SHA) == ("APROBADO", "")


def test_main_no_atribuye_el_fallback_a_un_motor_especifico(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr("scripts.revision_opencode.comprobar", lambda *_args: ("APROBADO", ""))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary.md"))

    assert main(["--repo", "owner/repo", "--pr", "7", "--owner", OWNER, "--sha", SHA]) == 0
    salida = capsys.readouterr().out
    assert "Revisión local aprobada" in salida
    assert "OpenCode" not in salida


def test_no_publica_veredicto_o_sha_no_validos():
    import pytest

    with pytest.raises(ValueError):
        cuerpo_comentario("APROBADO CON RESERVAS", SHA, "")
    with pytest.raises(ValueError):
        cuerpo_comentario("APROBADO", "sha-viejo", "")
    with pytest.raises(ValueError):
        cuerpo_comentario("APROBADO", SHA, "", motor="claude")


def test_comprobar_confirma_sha_actual_antes_de_leer_comentarios():
    llamadas = []

    def gh_json(endpoint, *, paginar=False):
        llamadas.append((endpoint, paginar))
        if endpoint.endswith(f"/pulls/7"):
            return {"head": {"sha": SHA}}
        return [comentario()]

    assert comprobar("JaimeDiaz1991/agentes-lab", "7", OWNER, SHA, gh_json) == ("APROBADO", "")
    assert llamadas == [
        ("repos/JaimeDiaz1991/agentes-lab/pulls/7", False),
        ("repos/JaimeDiaz1991/agentes-lab/issues/7/comments?per_page=100", True),
    ]

    llamadas.clear()

    def sha_obsoleto(endpoint, *, paginar=False):
        llamadas.append(endpoint)
        return {"head": {"sha": OTRO_SHA}}

    assert comprobar("JaimeDiaz1991/agentes-lab", "7", OWNER, SHA, sha_obsoleto)[0] == ""
    assert len(llamadas) == 1


def test_comprobar_falla_cerrado_con_respuestas_api_invalidas():
    assert comprobar("JaimeDiaz1991/agentes-lab", "7", OWNER, SHA, lambda *_a, **_k: [])[0] == ""

    def api_incompleta(endpoint, *, paginar=False):
        return {"head": {"sha": SHA}} if not paginar else {"comentarios": []}

    veredicto, motivo = comprobar("JaimeDiaz1991/agentes-lab", "7", OWNER, SHA, api_incompleta)
    assert veredicto == ""
    assert "respuesta de GitHub inválida" in motivo


def test_workflow_solo_usa_fallback_tras_cuota_y_codigo_de_la_base():
    raiz = Path(__file__).resolve().parents[1]
    workflow = (raiz / ".github/workflows/revision-claude.yml").read_text(encoding="utf-8")
    assert "steps.diagnostico.outputs.rate_limit == 'true'" in workflow
    assert "ref: ${{ inputs.repo_motor && inputs.ref_motor || github.event.pull_request.base.sha }}" in workflow
    assert ".revision-base/scripts/revision_opencode.py" in workflow
    assert "\n  pull_request_target:" not in workflow


def test_despachador_publica_comentario_atado_al_sha_del_pr(tmp_path, monkeypatch):
    (tmp_path / "VERSION").write_text("1.2.3\n", encoding="utf-8")
    llamadas = []

    def sh(*args, **kwargs):
        llamadas.append(args)
        if args[:3] == ("git", "rev-parse", "HEAD"):
            return SHA
        if args[:3] == ("gh", "pr", "create"):
            return "https://github.com/owner/repo/pull/7"
        return ""

    monkeypatch.setattr(d, "sh", sh)
    version, url = d.publicar_pr_abierto(
        {"clave": "ARQ-7", "tipo": "Task", "resumen": "Tarea"}, tmp_path, "ARQ-7-x",
        {"veredicto": "APROBADO", "resumen": "Sin hallazgos."},
    )

    assert version == "1.3.0"
    assert url.endswith("/pull/7")
    comentar = next(args for args in llamadas if args[:3] == ("gh", "pr", "comment"))
    assert f"<!-- revision-opencode sha={SHA} -->" in comentar[comentar.index("--body") + 1]
    assert "Veredicto: APROBADO" in comentar[comentar.index("--body") + 1]


def test_auto_merge_opencode_exige_tests_y_revision(monkeypatch, tmp_path):
    llamada = {}

    def fusionar(url, ruta, sha, rama, **kwargs):
        llamada.update(url=url, ruta=ruta, sha=sha, rama=rama, **kwargs)
        return "c" * 40

    monkeypatch.setattr(d, "fusionar_con_puerta", fusionar)
    assert d.fusionar_pr_opencode("https://github.com/owner/repo/pull/7", tmp_path, SHA, "ARQ-7-x") == "c" * 40
    assert llamada["checks_requeridos"] == ("tests", "revision-claude")


def test_pr_opencode_reutiliza_publicacion_y_cierre_normales(monkeypatch, tmp_path):
    orden = []
    monkeypatch.setattr(d, "fusionar_pr_opencode", lambda *a, **k: orden.append("fusionar") or "c" * 40)
    monkeypatch.setattr(d, "_publicar_lo_fusionado", lambda *a: orden.append("publicar"))
    monkeypatch.setattr(d, "cerrar_en_jira", lambda *a: orden.append("cerrar"))

    assert d.publicar_pr_opencode({}, tmp_path, "ARQ-7-x", "1.3.0", "https://pr", SHA) == "c" * 40
    assert orden == ["fusionar", "publicar", "cerrar"]


def test_pr_opencode_envuelve_fallo_de_publicacion_como_error_post_merge(monkeypatch, tmp_path):
    monkeypatch.setattr(d, "fusionar_pr_opencode", lambda *a, **k: "c" * 40)

    def falla_publicacion(*_args):
        raise RuntimeError("falló Actions")

    monkeypatch.setattr(d, "_publicar_lo_fusionado", falla_publicacion)
    cerrado = []
    monkeypatch.setattr(d, "cerrar_en_jira", lambda *a: cerrado.append(True))

    with pytest.raises(d.ErrorPublicacion, match="falló Actions"):
        d.publicar_pr_opencode({}, tmp_path, "ARQ-7-x", "1.3.0", "https://pr", SHA)
    assert not cerrado
