"""ARQ-261: conciliar los tickets «En revisión» cuyo PR se fusionó o cerró a mano."""
import json
import subprocess
import sys
from pathlib import Path
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import despachador as d  # noqa: E402


class Mundo:
    """gh y git falsos, más un registro de lo que se hace en Jira."""

    def __init__(self, prs, versiones=None, tags=(), cambios=(), issues=("BOLO-1",)):
        self.prs, self.versiones, self.tags = prs, versiones or {}, list(tags)
        self.cambios = list(cambios)  # commits posteriores que tocan VERSION
        self.issues = [{"key": k, "fields": {"summary": f"resumen {k}"}} for k in issues]
        self.acciones, self.releases, self.logs = [], [], []
        self.falla_release = False
        self.falla_ls_remote = False

    def ejecutar(self, *args, cwd=None, timeout=120):
        if args[:3] == ("gh", "pr", "list"):
            return 0, json.dumps(self.prs), ""
        if args[:3] == ("gh", "release", "create"):
            if self.falla_release:
                return 1, "", "boom"
            self.releases.append(args)
            self.tags.append(args[3])
            return 0, "", ""
        if args[:2] == ("git", "show"):
            return 0, self.versiones[args[2].split(":")[0]], ""
        if args[:2] == ("git", "ls-remote"):
            if self.falla_ls_remote:
                return 128, "", "sin red"
            return 0, "\n".join(f"abc\trefs/tags/{t}" for t in self.tags), ""
        if args[:2] == ("git", "log"):
            return 0, "\n".join(self.cambios), ""
        if args[:2] == ("git", "rev-parse"):
            return 0, "sha-de-main" if args[2] == "origin/main" else "padre-de-" + args[2].rstrip("^"), ""
        raise AssertionError(args)

    def conciliar(self):
        with mock.patch.object(d, "log", self.logs.append):
            return d.conciliar_revisiones(
                buscar=lambda: self.issues, ejecutar=self.ejecutar, fetch=lambda *a: None,
                mover=lambda k, t: self.acciones.append(("mover", k, t)),
                etiquetar=lambda k: self.acciones.append(("etiquetar", k)),
                comentar_fn=lambda k, t: self.acciones.append(("comentar", k, t)),
                cerrar=lambda t, v, u: self.acciones.append(("cerrar", t["clave"], v, u)))


def pr(numero=1, clave="BOLO-1", estado="MERGED", sha="s1", fork=False, base="main"):
    return {"number": numero, "url": f"https://x/pull/{numero}", "headRefName": f"{clave}-algo",
            "baseRefName": base, "state": estado, "closedAt": "2026-12-20T10:00:00Z", "isCrossRepository": fork,
            "mergeCommit": {"oid": sha} if estado == "MERGED" else None}


@pytest.fixture(autouse=True)
def proyectos(tmp_path, monkeypatch):
    monkeypatch.setattr(d, "PROYECTOS", {
        "BOLO": d.Proyecto("BOLO", tmp_path, "", autonomia=1),
        "ARQ": d.Proyecto("ARQ", tmp_path, "", autonomia=2)})
    return tmp_path


def test_fusionado_cierra_el_ticket_y_crea_la_release():
    m = Mundo([pr()], {"s1": "1.2.0"}, tags=["v1.1.0"])
    assert m.conciliar() == ["BOLO-1"]
    assert m.acciones == [("cerrar", "BOLO-1", "1.2.0", "https://x/pull/1")]
    (release,) = m.releases
    assert release[3] == "v1.2.0"
    assert release[release.index("--target") + 1] == "sha-de-main"
    assert release[release.index("--notes-start-tag") + 1] == "v1.1.0"
    assert "--generate-notes" in release and "--latest=false" not in release
    assert any("BOLO-1" in linea for linea in m.logs)


def test_con_etiqueta_existente_no_crea_release_pero_cierra():
    m = Mundo([pr()], {"s1": "1.2.0"}, tags=["v1.2.0"])
    m.conciliar()
    assert m.releases == []
    assert m.acciones[0][0] == "cerrar"


def test_dos_pr_con_la_misma_version_una_release_sobre_el_ultimo_commit():
    m = Mundo([pr(1, "BOLO-1", sha="s1"), pr(2, "BOLO-2", sha="s2")],
              {"s1": "1.2.0", "s2": "1.2.0", "s3": "1.3.0"}, cambios=["s3"],
              issues=("BOLO-1", "BOLO-2"))
    assert m.conciliar() == ["BOLO-1", "BOLO-2"]
    (release,) = m.releases
    assert release[release.index("--target") + 1] == "padre-de-s3"


def test_version_antigua_no_queda_como_ultima():
    m = Mundo([pr()], {"s1": "1.2.0"}, tags=["v1.3.0"])
    m.conciliar()
    assert "--latest=false" in m.releases[0]


def test_cerrado_sin_fusionar_vuelve_a_por_hacer_bloqueado():
    m = Mundo([pr(estado="CLOSED")])
    m.conciliar()
    assert [a[0] for a in m.acciones] == ["etiquetar", "comentar", "mover"]
    assert "https://x/pull/1" in m.acciones[1][2] and m.acciones[2][2] == d.T_POR_HACER
    assert m.releases == []


@pytest.mark.parametrize("prs", [
    [pr(estado="OPEN")],
    [pr(1), pr(2, estado="OPEN")],
    [],
    [pr(fork=True)],
    [pr(base="otra")],
    [pr(clave="BOLO-10")],
])
def test_sin_pr_decisivo_no_se_toca(prs):
    m = Mundo(prs, {"s1": "1.2.0"})
    assert m.conciliar() == []
    assert m.acciones == [] and m.releases == []


def test_autonomia_2_cierra_sin_release():
    m = Mundo([pr(clave="ARQ-1")], {"s1": "1.2.0"}, issues=("ARQ-1",))
    m.conciliar()
    assert m.releases == [] and m.acciones[0][0] == "cerrar"


def test_con_publicar_yml_no_crea_release(proyectos):
    flujo = proyectos / ".github" / "workflows"
    flujo.mkdir(parents=True)
    (flujo / "publicar.yml").write_text("")
    m = Mundo([pr()], {"s1": "1.2.0", "s1^": "1.1.0"})
    m.conciliar()
    assert m.releases == [] and m.acciones[0][0] == "cerrar"


@pytest.mark.parametrize("fallo", ["falla_release", "falla_ls_remote"])
def test_si_falla_la_release_el_ticket_se_queda_para_reintentar(fallo):
    m = Mundo([pr()], {"s1": "1.2.0"})
    setattr(m, fallo, True)
    assert m.conciliar() == []
    assert m.acciones == [] and m.releases == []


def test_spec_propuesta_no_se_toca():
    m = Mundo([pr(estado="CLOSED")])
    m.issues[0]["fields"]["labels"] = [d.ETIQUETA_SPEC_PROPUESTA]
    assert m.conciliar() == []


def test_solo_busca_en_revision():
    """«En curso» queda fuera por la propia consulta."""
    with mock.patch.object(d, "api", return_value={"issues": []}) as api:
        d.conciliar_revisiones()
    jql = api.call_args.kwargs["params"]["jql"]
    assert 'status = "In Review"' in jql and "In Progress" not in jql


@pytest.mark.parametrize("estado", ["MERGED", "CLOSED"])
@pytest.mark.parametrize("entrada, decide", [("2026-12-20T10:30:00.000+0100", True),
                                             ("2026-12-21T09:00:00.000+0100", False)])
def test_un_pr_anterior_a_la_entrada_en_revision_no_decide(estado, entrada, decide):
    m = Mundo([pr(estado=estado)], {"s1": "1.2.0"})
    m.issues[0]["changelog"] = {"histories": [
        {"created": entrada, "items": [{"field": "status", "toString": "En revisión"}]}]}
    assert bool(m.conciliar()) is decide
    assert bool(m.acciones) is decide


@pytest.mark.parametrize("version", ["v1.2.0", "1.2"])
def test_version_no_valida_no_toca_nada(version):
    m = Mundo([pr()], {"s1": version})
    assert m.conciliar() == []
    assert m.acciones == [] and m.releases == []


def test_el_destino_es_el_ultimo_commit_con_la_version_en_git_real(tmp_path):
    def git(*args):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
                               *args], cwd=tmp_path, check=True, capture_output=True, text=True).stdout.strip()

    def commit(version, fichero):
        (tmp_path / "VERSION").write_text(version + "\n")
        (tmp_path / fichero).write_text(fichero)
        git("add", "-A")
        git("commit", "-qm", fichero)
        return git("rev-parse", "HEAD")

    git("init", "-q")
    fusion = commit("1.2.0", "a")
    esperado = commit("1.2.0", "b")
    commit("1.3.0", "c")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    creadas = []

    def ejecutar(*args, cwd=None, timeout=120):
        if args[0] == "gh":
            creadas.append(args)
            return 0, "", ""
        if args[1] == "ls-remote":
            return 0, "", ""
        r = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
        return r.returncode, r.stdout.strip(), r.stderr

    with mock.patch.object(d, "log"):
        d._release_si_falta("1.2.0", fusion, tmp_path, ejecutar)
    assert creadas[0][creadas[0].index("--target") + 1] == esperado


def test_spec_ya_aprobada_si_se_concilia():
    m = Mundo([pr()], {"s1": "1.2.0"}, tags=["v1.2.0"])
    m.issues[0]["fields"]["labels"] = [d.ETIQUETA_SPEC_PROPUESTA, d.ETIQUETA_SPEC_OK]
    assert m.conciliar() == ["BOLO-1"]


def _bloqueado(m, devuelto):
    m.issues[0]["fields"].update(status={"name": "Tareas por hacer"}, labels=[d.ETIQUETA_BLOQUEO])
    m.issues[0]["changelog"] = {"histories": [
        {"created": devuelto, "items": [{"field": "status", "toString": "Tareas por hacer"}]}]}


@pytest.mark.parametrize("estado,devuelto,cierra", [
    ("MERGED", "2026-12-19T10:00:00.000+0000", True),    # fusionado después de volver a la cola
    ("MERGED", "2026-12-21T10:00:00.000+0000", False),   # reabierto después de la fusión
    ("CLOSED", "2026-12-19T10:00:00.000+0000", False),   # PR cerrado: ya está bloqueado, no se repite
])
def test_bloqueado_en_por_hacer_solo_se_cierra_con_fusion_posterior(estado, devuelto, cierra):
    m = Mundo([pr(estado=estado)], {"s1": "1.2.0"}, tags=["v1.2.0"])
    _bloqueado(m, devuelto)
    assert m.conciliar() == (["BOLO-1"] if cierra else [])
    assert [a[0] for a in m.acciones] == (["cerrar"] if cierra else [])
