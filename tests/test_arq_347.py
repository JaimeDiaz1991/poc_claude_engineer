"""ARQ-347: exención de revisión para PR de solo VERSION y espera sin cuota (gh simulado, git real)."""
import base64
import datetime as dt
import json
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import despachador as d  # noqa: E402
import pr_solo_version as psv  # noqa: E402
from tests.test_version_tras_fusion import git, repo, ticket  # noqa: E402,F401


# --- Comprobador ----------------------------------------------------------------------------
def api_de(antes=b"1.0.0\n", despues=b"1.1.0\n", modo="100644", estado="modified", nombre="VERSION",
           otro=False, total=1, head="cabeza", truncado=False, previo=None):
    ficheros = [{"filename": nombre, "status": estado, "previous_filename": previo}]
    if otro:
        ficheros.append({"filename": "a.py", "status": "modified"})
    blobs = {"v1": antes, "v2": despues}

    def api(ruta):
        if "/files" in ruta:
            return ficheros
        if "/pulls/" in ruta:
            return {"head": {"sha": head}, "base": {"sha": "base"}, "changed_files": len(ficheros) if otro else total}
        if "/compare/" in ruta:
            return {"merge_base_commit": {"sha": "comun"}}
        if "/trees/" in ruta:
            nuevo = ruta.endswith("cabeza")
            return {"truncated": truncado, "tree": [
                {"path": "VERSION", "mode": modo if nuevo else "100644", "type": "blob", "sha": "v2" if nuevo else "v1"},
                {"path": "a", "mode": "040000", "type": "tree", "sha": "igual"}]}
        return {"encoding": "base64", "content": base64.b64encode(blobs[ruta.rsplit("/", 1)[1]]).decode()}
    return api


def test_exento_si_solo_sube_version():
    exento, motivo = psv.decidir("o/r", 1, "cabeza", api_de())
    assert exento and "1.0.0 a 1.1.0" in motivo


@pytest.mark.parametrize("cambios", [
    {"otro": True}, {"total": 2}, {"despues": b"1.0.0\n"}, {"despues": b"0.9.0\n"},
    {"despues": b"1.1.0\nrm -rf\n"}, {"despues": b"1.1.0 \n"}, {"despues": b"1.1.0"}, {"antes": b"x\n"},
    {"modo": "100755"}, {"modo": "120000"}, {"estado": "added"}, {"estado": "removed"},
    {"estado": "renamed", "previo": "V"}, {"nombre": "web/VERSION"}, {"head": "otra"}, {"truncado": True},
])
def test_sin_exencion(cambios):
    assert not psv.decidir("o/r", 1, "cabeza", api_de(**cambios))[0]


def test_api_caida_no_exime(tmp_path, monkeypatch):
    def caida(ruta):
        raise RuntimeError("502")
    assert not psv.decidir("o/r", 1, "cabeza", caida)[0]
    salida = tmp_path / "salida"
    monkeypatch.setenv("GITHUB_OUTPUT", str(salida))
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setattr(psv.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(OSError("sin gh")))
    assert psv.main(["--repo", "o/r", "--pr", "1", "--sha", "cabeza"]) == 0
    assert salida.read_text() == "exento=false\n"


def test_el_workflow_usa_el_comprobador_de_la_base():
    texto = (Path(__file__).resolve().parents[1] / ".github/workflows/revision-claude.yml").read_text()
    assert "python3 -E -s .base-exencion/scripts/pr_solo_version.py" in texto
    assert ("ref: ${{ inputs.repo_motor && inputs.ref_motor || github.event.pull_request.base.sha }}"
            "\n          path: .base-exencion") in texto
    assert texto.count("steps.exencion.outputs.exento != 'true'") == 4


# --- Espera en el despachador ----------------------------------------------------------------
class Servidor:
    """Un PR de versión como mucho; `modo` decide qué pasa al intentar fusionarlo."""

    def __init__(self, repo, monkeypatch, tmp_path):
        self.repo, self.modo, self.abierto, self.intentos = repo, "cuota", False, 0
        previo = d.sh_resultado

        def resultado(*args, **kw):
            if args[:3] == ("gh", "pr", "list"):
                return 0, json.dumps([{"url": "https://x/pull/1"}] if self.abierto else []), ""
            if args[:3] == ("gh", "pr", "checks"):
                return 0, json.dumps([{"name": "revision-claude", "bucket": "fail",
                                       "link": "https://x/actions/runs/9/job/1"}]), ""
            if args[:3] == ("gh", "run", "view"):
                categoria = "rate_limit_or_quota" if self.modo == "cuota" else "other_or_unreported"
                return 0, f"Claude error diagnostics: category={categoria}, http_status=429", ""
            return previo(*args, **kw)

        def fusionar(url, cwd, sha, rama, **kw):
            assert kw["conservar_pr"]
            self.abierto, self.intentos = True, self.intentos + 1
            if self.modo != "ok":
                raise d.ErrorFusion("la revisión externa falló sin revisar")
            self.abierto = False
            return repo.squash(*repo.prs[-1])

        monkeypatch.setattr(d, "sh_resultado", resultado)
        monkeypatch.setattr(d, "fusionar_con_puerta", fusionar)
        monkeypatch.setattr(d, "esperar_cabeza", lambda *a: None)
        monkeypatch.setattr(d, "LOGS", tmp_path / "logs")
        monkeypatch.setattr(d, "PAUSA", tmp_path / "pausa")
        monkeypatch.setattr(d, "ESPERA_CUOTA_REVISION", 0)


@pytest.fixture
def servidor(repo, monkeypatch, tmp_path):  # noqa: F811
    repo.rama("ARQ-1-a")
    s = Servidor(repo, monkeypatch, tmp_path)
    s.sha = repo.squash("ARQ-1-a", "ARQ-1")
    return s


def asignar(s):
    return d.asignar_version(ticket(1), s.repo.ruta, s.sha)


def test_dos_pasadas_sin_cuota_y_vuelta_de_la_cuota_usan_un_solo_pr(servidor):
    for _ in range(5):  # más que el tope: la cuota no cuenta
        with pytest.raises(d.ErrorVersionPendiente, match="espera cuota") as error:
            asignar(servidor)
        assert not error.value.avisar
    servidor.modo = "ok"
    assert asignar(servidor)[0] == "1.1.0"
    assert len(servidor.repo.prs) == 1 and servidor.intentos == 6
    assert not list((d.LOGS / "versiones").iterdir())


def test_con_pausa_por_limite_no_relanza(servidor):
    with pytest.raises(d.ErrorVersionPendiente):
        asignar(servidor)
    d.PAUSA.write_text("2999-01-01T00:00:00")
    with pytest.raises(d.ErrorVersionPendiente):
        asignar(servidor)
    assert servidor.intentos == 1


def test_numero_ocupado_se_recalcula_en_el_mismo_pr(servidor):
    with pytest.raises(d.ErrorVersionPendiente):
        asignar(servidor)
    ruta = servidor.repo.ruta
    git(ruta, "tag", "v1.1.0", "origin/main")
    git(ruta, "push", "origin", "v1.1.0")
    servidor.modo = "ok"
    servidor.repo.prs.append(servidor.repo.prs[0])  # el squash del mismo PR
    assert asignar(servidor)[0] == "1.2.0"


def test_al_tope_de_fallos_avisa_una_vez_y_no_abre_mas(servidor):
    servidor.modo = "roto"
    avisos = []
    for _ in range(d.TOPE_FALLOS_VERSION + 2):
        with pytest.raises(d.ErrorVersionPendiente) as error:
            asignar(servidor)
        if error.value.avisar:
            avisos.append(str(error.value))
            error.value.confirmar_aviso()
    assert len(avisos) == 1 and "no se reintenta más" in avisos[0]
    assert servidor.intentos == d.TOPE_FALLOS_VERSION and len(servidor.repo.prs) == 1


def test_conciliacion_reintenta_aunque_entrase_en_revision_tras_la_fusion(servidor, monkeypatch):
    proyecto = d.replace(d.proyecto_de("ARQ-1"), repo=servidor.repo.ruta, autonomia=2)
    monkeypatch.setattr(d, "proyecto_de", lambda k: proyecto)
    with pytest.raises(d.ErrorVersionPendiente):
        asignar(servidor)
    prs = [{"number": 1, "url": "https://x/pull/1", "headRefName": "ARQ-1-a", "baseRefName": "main",
            "state": "MERGED", "closedAt": "2026-12-20T10:00:00Z", "isCrossRepository": False,
            "mergeCommit": {"oid": servidor.sha}}]
    previo = d.sh_resultado

    def resultado(*args, **kw):
        if args[:3] == ("gh", "pr", "list") and "--head" not in args:
            return 0, json.dumps(prs), ""
        return previo(*args, **kw)

    issue = {"key": "ARQ-1", "fields": {"summary": "algo", "labels": [], "status": {"name": "In Review"}},
             "changelog": {"histories": [{"created": "2026-12-21T10:00:00.000+0000",
                                          "items": [{"field": "status", "toString": "In Review"}]}]}}
    servidor.modo = "ok"
    cerrados = []
    hechos = d.conciliar_revisiones(buscar=lambda: [issue], ejecutar=resultado, comentar_fn=lambda *a: None,
                                    cerrar=lambda t, v, u: cerrados.append(v))
    assert hechos == ["ARQ-1"] and cerrados == ["1.1.0"]


# --- Caminos de publicación ------------------------------------------------------------------
def pendiente(monkeypatch, tmp_path):
    monkeypatch.setattr(d, "LOGS", tmp_path / "logs")
    return d.ErrorVersionPendiente("ARQ-1", "a" * 40, {"sin_cuota": 1, "url": "https://x/pull/2"})


def test_el_camino_claude_no_convierte_la_espera_en_fallo_de_publicacion(monkeypatch, tmp_path):
    error = pendiente(monkeypatch, tmp_path)

    def lanza(*a):
        raise error

    monkeypatch.setattr(d, "puerta_de_riesgo", lambda *a: None)
    monkeypatch.setattr(d, "fusionar_con_revision", lambda *a: "a" * 40)
    monkeypatch.setattr(d, "_publicar_lo_fusionado", lanza)
    monkeypatch.setattr(d, "log", lambda *a: None)
    with pytest.raises(d.ErrorVersionPendiente):  # ErrorRevisionHumana: el ticket va a revisión, sin bloquear
        d.fusionar_y_publicar(ticket(1), tmp_path, "rama", "https://x/pull/1", "1.0.0")


def test_el_camino_opencode_deja_el_ticket_en_revision(monkeypatch, tmp_path):
    error = pendiente(monkeypatch, tmp_path)
    t = dict(clave="ARQ-1", descripcion="", talla=d.TALLAS["talla-xs"])
    for nombre in ("log", "jira", "comentar", "verificar", "limpiar", "lanzar_agente", "anotar_resultado",
                   "esperar_humano", "bloquear"):
        monkeypatch.setattr(d, nombre, Mock())
    monkeypatch.setattr(d, "ollama_responde", lambda: True)
    monkeypatch.setattr(d, "siguiente_ticket", Mock(return_value=t))
    monkeypatch.setattr(d, "reclamar_seguro", lambda t: True)
    monkeypatch.setattr(d, "preparar_worktree", lambda t: (tmp_path, "rama"))
    monkeypatch.setattr(d, "sh", lambda *a, **k: "")
    monkeypatch.setattr(d, "publicar_pr_abierto", Mock(return_value=("1.0.0", "https://x/pull/1")))
    monkeypatch.setattr(d, "publicar_pr_opencode", Mock(side_effect=error))
    assert d.intentar_con_opencode(Mock(), [], dt.datetime.now()) == 0
    d.esperar_humano.assert_called_once_with(t, str(error))
    d.bloquear.assert_not_called()


# --- Puerta real con el PR conservado --------------------------------------------------------
def test_puerta_real_relanza_la_revision_y_conserva_el_pr(monkeypatch, tmp_path):
    monkeypatch.setattr(d.time, "sleep", lambda s: None)
    llamadas = []
    intento = {"n": 0}

    def resultado(*args, **kw):
        llamadas.append(args)
        if args[:3] == ("gh", "pr", "view"):
            return 0, json.dumps({"state": "OPEN", "headRefOid": "s"}), ""
        if args[:3] == ("gh", "pr", "checks"):
            intento["n"] += 1
            return 0, json.dumps([
                {"name": "tests", "bucket": "pass", "workflow": d._workflow_de("tests")},
                {"name": "revision-claude", "bucket": "fail", "startedAt": str(min(intento["n"], 2)),
                 "workflow": d._workflow_de("revision-claude"),
                 "link": "https://x/actions/runs/9/job/1"}]), ""
        if args[:2] == ("gh", "api"):  # la ruleset exige la revisión
            return 0, json.dumps([{"type": "required_status_checks", "parameters": {
                "required_status_checks": [{"context": "tests"}, {"context": "revision-claude"}]}}]), ""
        return 0, "", ""

    monkeypatch.setattr(d, "sh_resultado", resultado)
    monkeypatch.setattr(d, "esperar_cabeza", lambda *a: None)
    monkeypatch.setattr(d, "log", lambda *a: None)
    with pytest.raises(d.ErrorFusion, match="sin revisar"):
        d.fusionar_con_puerta("https://github.com/o/r/pull/2", tmp_path, "s", "version/x",
                              conservar_pr=True)
    assert ("gh", "run", "rerun", "9", "--failed") in llamadas
    assert any("--disable-auto" in a for a in llamadas)
    assert not any(a[:3] == ("gh", "pr", "close") or "--delete" in a for a in llamadas)


@pytest.mark.parametrize("extra, es_cuota", [([], True), ([{"name": "tests", "bucket": "fail"}], False)])
def test_solo_es_cuota_si_la_revision_es_lo_unico_en_rojo(monkeypatch, tmp_path, extra, es_cuota):
    rojos = [{"name": "revision-claude", "bucket": "fail", "link": "https://x/actions/runs/9/job/1"}] + extra

    def resultado(*args, **kw):
        if args[:3] == ("gh", "pr", "checks"):
            return 0, json.dumps(rojos), ""
        return 0, "Claude error diagnostics: category=rate_limit_or_quota, http_status=429", ""

    monkeypatch.setattr(d, "sh_resultado", resultado)
    assert d._fallo_por_cuota("https://x/pull/2", tmp_path) is es_cuota
