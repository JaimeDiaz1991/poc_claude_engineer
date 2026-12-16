"""ARQ-94: validador de aceptación (sin red ni claude real)."""
import json
import subprocess
from pathlib import Path
from unittest import mock

import pytest

import despachador as d
import validador

SPEC = "## Criterios de aceptación\n- Dado A, cuando B, entonces C"
ESC = {"nombre": "suma", "dado": "A", "cuando": "B", "entonces": "C"}


def ticket(**extra):
    return {"clave": "ARQ-1", "resumen": "r", "descripcion": SPEC, "talla": d.TALLAS["talla-s"],
            "comentarios": ["COMENTARIO-SECRETO"], **extra}


@pytest.fixture
def entorno(tmp_path, monkeypatch):
    monkeypatch.setattr(d, "LOGS", tmp_path / "logs")
    monkeypatch.setattr(d, "CONSUMO", tmp_path / "consumo.jsonl")
    monkeypatch.setattr(d, "comentar_info", lambda *a: None)
    d.LOGS.mkdir()
    repo = tmp_path / "repo"
    (repo / "notas").mkdir(parents=True)
    (repo / "notas" / "plan.md").write_text("plan")
    (repo / "app.py").write_text("x = 1\n")
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
    for orden in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "x"]):
        subprocess.run(git + orden, cwd=repo, check=True)
    return repo


def test_copia_sin_notas_ni_git(entorno, tmp_path):
    copia = validador.preparar_copia(entorno, "HEAD", tmp_path / "copia")
    assert (copia / "app.py").exists()
    assert not (copia / "notas").exists() and not (copia / ".git").exists()


@pytest.mark.parametrize("texto,estado", [
    (json.dumps({"escenarios": [{**ESC, "pasa": True}]}), "ok"),
    (json.dumps({"escenarios": [{**ESC, "pasa": False}]}), "fallo"),
    (json.dumps({"escenarios": [ESC]}), "error"),
    (json.dumps({"escenarios": []}), "error"),
    ("no es json", "error"),
])
def test_interpretar(texto, estado):
    assert validador.interpretar(texto)[0] == estado


def test_interpretar_exige_todos_los_reservados():
    texto = json.dumps({"escenarios": [{**ESC, "pasa": True}]})
    assert validador.interpretar(texto, ["suma", "resta"])[0] == "error"


def test_validar_aislado_y_guarda_escenarios(entorno):
    visto = {}
    real = subprocess.run

    def correr(args, **kw):
        if args[0] != "claude":
            return real(args, **kw)
        visto.update(prompt=args[2], cwd=Path(kw["cwd"]), args=args)
        resultado = Path(args[args.index("--add-dir") + 1]) / "resultado.json"
        resultado.write_text(json.dumps({"escenarios": [{**ESC, "pasa": True}]}))
        return subprocess.CompletedProcess(args, 0)

    with mock.patch.object(d.subprocess, "run", side_effect=correr), \
            mock.patch.object(d, "opciones_cli", return_value=set()):
        assert d.validar(ticket(), entorno, "HEAD") == ("ok", [])
    assert "COMENTARIO-SECRETO" not in visto["prompt"] and "plan.md" not in visto["prompt"]
    assert visto["cwd"] != entorno and not visto["cwd"].exists()
    assert f"Read(/{d.LOGS}/**)" in visto["args"]
    assert validador.leer_escenarios(d.LOGS, "ARQ-1") == [ESC]
    assert d.leer_consumo(d.CONSUMO)[-1]["validacion"] == "ok"


def test_sin_criterios_no_lanza_claude(entorno):
    with mock.patch.object(d.subprocess, "run", side_effect=AssertionError):
        assert d.validar(ticket(descripcion="vago"), entorno, "abc") == ("ok", [])
    assert d.leer_consumo(d.CONSUMO)[-1]["validacion"] == "sin_criterios"


@pytest.mark.parametrize("veredictos,final,vueltas", [(["fallo", "ok"], "ok", 1), (["fallo"] * 3, "fallo", 2),
                                                      (["error"], "error", 0)])
def test_bucle_de_correccion(veredictos, final, vueltas):
    t, hallazgos, pendientes = ticket(), [], list(veredictos)
    with mock.patch.object(d, "sh", return_value="abc"):
        d.validar_con_correccion(
            t, Path("/x"), validar_fn=lambda *a: (pendientes.pop(0), [{**ESC, "pasa": False}]),
            corregir_fn=lambda t_, r, h, v, o: hallazgos.append(h))
    assert t["validacion"] == final and len(hallazgos) == vueltas
    assert all("Escenario: suma" in h for h in hallazgos)


@pytest.mark.parametrize("estado,github", [("ok", "success"), ("fallo", "failure"), ("error", "error")])
def test_publicar_status_antes_de_fusionar(tmp_path, monkeypatch, estado, github):
    (tmp_path / "VERSION").write_text("1.0.0\n")
    llamadas = []

    def sh(*args, **kw):
        llamadas.append(args)
        return {"rev-parse": "shafinal"}.get(args[1], "https://github.com/o/r/pull/1")

    monkeypatch.setattr(d, "sh", sh)
    monkeypatch.setattr(d, "comentar_info", lambda *a: None)
    fusion = mock.Mock(return_value="m")
    monkeypatch.setattr(d, "fusionar_con_puerta", fusion)
    monkeypatch.setattr(d, "_publicar_lo_fusionado", lambda *a: None)
    t = ticket(tipo="Tarea", validacion=estado)
    if estado == "ok":
        d.publicar(t, tmp_path, "rama", {})
    else:
        with pytest.raises(d.ErrorRevisionRechaza):
            d.publicar(t, tmp_path, "rama", {})
        assert t["pr_abierto"]
    assert fusion.called == (estado == "ok")
    status = next(a for a in llamadas if a[:2] == ("gh", "api"))
    assert status[2] == "repos/o/r/statuses/shafinal"
    assert "context=validacion-aceptacion" in status and f"state={github}" in status


@pytest.mark.parametrize("estado", ['{"state":"OPEN","autoMergeRequest":null}',
                                    '{"state":"OPEN","autoMergeRequest":{}}', '{"state":"OPEN"}', ''])
def test_vuelta_de_revision_revalida_el_sha_nuevo(monkeypatch, estado):
    orden = []

    def ejecutar(*args, **kwargs):
        orden.append(args[-1])
        return 0, estado, ""

    monkeypatch.setattr(d, "sh_resultado", ejecutar)
    cambios = d.ErrorCambiosPedidos.__new__(d.ErrorCambiosPedidos)
    cambios.url_review, cambios.head, cambios.cuerpo = "u", "viejo", ""
    monkeypatch.setattr(d, "sh", lambda *a, **k: orden.append("push") if a[1] == "push" else "viejo")
    monkeypatch.setattr(d, "fusionar_con_puerta", mock.Mock(side_effect=[cambios, "m"]))
    monkeypatch.setattr(d, "hallazgos_de_pr", lambda *a: "h")
    monkeypatch.setattr(d, "corregir_con_programador", lambda *a: "nuevo")
    monkeypatch.setattr(d, "validar", lambda *a: (orden.append(("validar", a[-1])) or "ok", []))
    monkeypatch.setattr(d, "validar_contra_preview", lambda *a: orden.append(("preview", a[-1])))
    monkeypatch.setattr(d, "puerta_de_riesgo", lambda *a: orden.append(("riesgo", a[0]["validacion"])))
    publicado = mock.Mock(side_effect=lambda *a: orden.append("check"))
    monkeypatch.setattr(d, "publicar_validacion", publicado)
    t = ticket(validacion="fallo")
    previo = ["--disable-auto", "state,autoMergeRequest"]
    if "null" not in estado:
        with pytest.raises(d.ErrorRevisionHumana):
            d.fusionar_con_revision(t, Path("/x"), "rama", "url")
        assert orden == previo and t["pr_abierto"] == ("url", "rama")
        return
    assert d.fusionar_con_revision(t, Path("/x"), "rama", "url") == "m"
    assert orden == previo + ["push", ("validar", "nuevo"), ("preview", "nuevo"), "check", ("riesgo", "ok")]
    assert publicado.call_args.args[-1] == "nuevo"


def test_status_requerido_sin_workflow():
    check = {"name": validador.CONTEXTO, "bucket": "fail", "state": "FAILURE", "workflow": ""}
    assert d.clasificar_checks([check], (validador.CONTEXTO,))[0] == "fallo"


def test_tasa_y_metricas_no_cambian_con_validaciones():
    registros = [{"fase": "validacion", "validacion": v, "talla": "talla-s", "coste": 9, "clave": "ARQ-1",
                  "inicio": "2026-01-01T00:00:00"} for v in ("ok", "fallo", "error")]
    assert d.tasa_validador(registros) == 0.5
    assert d.tasa_validador([]) is None
    assert d.muestras(registros, d.TALLAS["talla-s"]) == []
    assert "50%" in d.tabla_consumo(registros)


def test_refinado_reserva_los_escenarios(entorno, tmp_path, monkeypatch):
    resultado = tmp_path / "resultado.json"
    comentarios = []

    def motor(*a, **k):
        resultado.write_text(json.dumps({"resultado": "ok", "spec": SPEC,
                                         "escenarios": [{**ESC, "nombre": "RESERVADO"}]}))

    for nombre, falso in {"preparar_worktree": lambda t: (entorno, "rama"), "exigir_guardarrailes": lambda r: None,
                          "_ejecutar_motor": motor, "comentar": lambda c, texto: comentarios.append(texto),
                          "jira": lambda *a: "", "_marca": lambda *a: None, "limpiar": lambda *a: None,
                          "anotar_coste_real": lambda *a: None}.items():
        monkeypatch.setattr(d, nombre, falso)
    d.refinar_ticket(ticket(), tmp_path / "log", resultado)
    assert validador.leer_escenarios(d.LOGS, "ARQ-1")[0]["nombre"] == "RESERVADO"
    assert comentarios and "RESERVADO" not in comentarios[0]
    assert entorno not in validador.ruta_escenarios(d.LOGS, "ARQ-1").parents


def test_fallo_al_publicar_el_check_deja_el_pr_abierto(tmp_path, monkeypatch):
    intentos = []

    def falla(*a, **k):
        intentos.append(a)
        raise RuntimeError("403")

    monkeypatch.setattr(validador, "publicar_status", falla)
    monkeypatch.setattr(d, "comentar_info", lambda *a: None)
    monkeypatch.setattr(d, "repo_de_url_pr", lambda u: "o/r")
    t = ticket(validacion="ok")
    with pytest.raises(d.ErrorValidacionRechaza):
        d.publicar_validacion(t, tmp_path, "rama", "url", "abc")
    assert len(intentos) == 3 and t["pr_abierto"] == ("url", "rama")


def test_refinado_sin_escenarios_borra_los_anteriores(tmp_path):
    validador.guardar_escenarios(tmp_path, "X-1", [{"nombre": "a"}])
    validador.guardar_escenarios(tmp_path, "X-1", [])
    assert validador.leer_escenarios(tmp_path, "X-1") == []


@pytest.fixture(autouse=True)
def _riesgo_fusionable(monkeypatch):
    """ARQ-96: estos tests no van de la puerta de riesgo (ver test_riesgo.py)."""
    monkeypatch.setattr(d.riesgo, "decidir", lambda *a: (True, "test"))


@pytest.mark.parametrize("bucket,segundo,final", [("pass", "fallo", "fallo"), ("pass", "error", "ok"),
                                                  ("fail", "fallo", "ok"), (None, "fallo", "ok")])
def test_validar_contra_preview(monkeypatch, bucket, segundo, final):
    t, urls = {**ticket(), "validacion": "ok", "validacion_nota": "previa"}, []
    monkeypatch.setattr(d, "proyecto_de", lambda clave: {})
    monkeypatch.setattr(d.config_proyecto, "url_preview", lambda p, n: f"https://bolo-pr-{n}.x.workers.dev")
    monkeypatch.setattr(d, "sh_resultado", lambda *a, **k: ())
    monkeypatch.setattr(d, "_leer_json", lambda *a: [{"name": "preview", "bucket": bucket}] if bucket else [])

    def validar(t_, ruta, sha):
        urls.append(t_["preview_url"])
        t_["validacion_nota"] = "nueva"
        return segundo, []

    monkeypatch.setattr(d, "validar", validar)
    d.validar_contra_preview(t, Path("/x"), "https://github.com/o/r/pull/7", "abc", dormir=lambda s: None)
    assert t["validacion"] == final and "preview_url" not in t
    assert urls == (["https://bolo-pr-7.x.workers.dev"] if bucket == "pass" else [])
    assert t["validacion_nota"] == ("nueva" if final == "fallo" else "previa")
