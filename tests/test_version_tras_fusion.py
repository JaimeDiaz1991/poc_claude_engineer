"""ARQ-322: la versión se asigna después de fusionar (repos git reales, gh simulado)."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import despachador as d  # noqa: E402


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class Repo:
    """Origin con main en 1.0.0; `squash` hace lo que GitHub al fusionar un PR."""

    def __init__(self, base: Path):
        self.origen, self.ruta, self.servidor = base / "origen.git", base / "trabajo", base / "servidor"
        git(base, "init", "--bare", "-b", "main", str(self.origen))
        git(base, "clone", str(self.origen), str(self.ruta))
        git(self.ruta, "checkout", "-b", "main")
        (self.ruta / "VERSION").write_text("1.0.0\n")
        flujos = self.ruta / ".github" / "workflows"
        flujos.mkdir(parents=True)
        (flujos / "publicar.yml").write_text("name: Publicar\n")
        git(self.ruta, "add", "-A")
        git(self.ruta, "commit", "-m", "base")
        git(self.ruta, "push", "origin", "main")
        git(base, "clone", str(self.origen), str(self.servidor))

    def rama(self, nombre: str, version: str = "") -> None:
        git(self.ruta, "checkout", "-b", nombre, "main")
        (self.ruta / f"{nombre}.txt").write_text("cambio\n")
        if version:
            (self.ruta / "VERSION").write_text(version + "\n")
        git(self.ruta, "add", "-A")
        git(self.ruta, "commit", "-m", nombre)
        git(self.ruta, "push", "origin", nombre)

    def squash(self, rama: str, titulo: str) -> str:
        git(self.servidor, "fetch", "origin")
        git(self.servidor, "reset", "--hard", "origin/main")
        git(self.servidor, "merge", "--squash", f"origin/{rama}")  # falla si hay conflicto
        git(self.servidor, "commit", "-m", titulo)
        git(self.servidor, "push", "origin", "HEAD:main")
        return git(self.servidor, "rev-parse", "HEAD")

    def version(self) -> str:
        git(self.ruta, "fetch", "origin")
        return git(self.ruta, "show", "origin/main:VERSION")


@pytest.fixture
def repo(tmp_path, monkeypatch):
    for variable in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
        monkeypatch.setenv(variable, "prueba")
    for variable in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
        monkeypatch.setenv(variable, "prueba@example.com")
    r = Repo(tmp_path)
    r.prs = []
    real_sh, real_resultado = d.sh, d.sh_resultado

    def sh(*args, **kw):
        if args[:3] == ("gh", "pr", "create"):
            r.prs.append((args[args.index("--head") + 1], args[args.index("--title") + 1]))
            return f"https://x/pull/{len(r.prs)}"
        return "" if args[0] == "gh" else real_sh(*args, **kw)

    def resultado(*args, **kw):
        return (0, "[]", "") if args[0] == "gh" else real_resultado(*args, **kw)

    monkeypatch.setattr(d, "sh", sh)
    monkeypatch.setattr(d, "sh_resultado", resultado)
    monkeypatch.setattr(d, "fusionar_con_puerta", lambda url, cwd, sha, rama, **kw: r.squash(*r.prs[-1]))
    monkeypatch.setattr(d, "TODOS_LOS_PROYECTOS", {})
    monkeypatch.setattr(d, "log", lambda *a: None)
    return r


def ticket(n, tipo="Tarea"):
    return {"clave": f"ARQ-{n}", "tipo": tipo, "resumen": "algo"}


def test_dos_pr_abiertos_se_fusionan_sin_commits_nuevos_y_con_versiones_crecientes(repo):
    repo.rama("ARQ-1-a")
    repo.rama("ARQ-2-b")
    primero = repo.squash("ARQ-1-a", "ARQ-1")
    assert d.asignar_version(ticket(1), repo.ruta, primero)[0] == "1.1.0"
    segundo = repo.squash("ARQ-2-b", "ARQ-2")  # la rama no se ha tocado desde que se abrió
    assert d.asignar_version(ticket(2, "Error"), repo.ruta, segundo)[0] == "1.1.1"
    assert repo.version() == "1.1.1"


def test_repetir_la_asignacion_no_gasta_otra_version(repo):
    repo.rama("ARQ-1-a")
    sha = repo.squash("ARQ-1-a", "ARQ-1")
    primera = d.asignar_version(ticket(1), repo.ruta, sha)
    assert d.asignar_version(ticket(1), repo.ruta, sha) == primera
    assert len(repo.prs) == 1 and repo.version() == "1.1.0"
    assert len(git(repo.ruta, "worktree", "list").splitlines()) == 1


def test_salta_un_tag_ya_usado(repo):
    git(repo.ruta, "tag", "v1.1.0")
    git(repo.ruta, "push", "origin", "v1.1.0")
    repo.rama("ARQ-1-a")
    assert d.asignar_version(ticket(1), repo.ruta, repo.squash("ARQ-1-a", "ARQ-1"))[0] == "1.2.0"


def test_un_pr_del_sistema_anterior_conserva_su_version(repo):
    repo.rama("ARQ-1-a", "1.1.0")
    repo.rama("ARQ-2-b")
    viejo = repo.squash("ARQ-1-a", "ARQ-1")
    nuevo = repo.squash("ARQ-2-b", "ARQ-2")
    git(repo.ruta, "fetch", "origin")
    assert not d.merge_sin_version(repo.ruta, viejo)
    assert d.merge_sin_version(repo.ruta, nuevo)


@pytest.mark.parametrize("con_flujo, esperada", [(True, "1.0.0"), (False, "1.1.0")])
def test_al_abrir_el_pr_solo_sube_version_sin_publicar_yml(repo, monkeypatch, con_flujo, esperada):
    if not con_flujo:
        git(repo.ruta, "rm", "-q", ".github/workflows/publicar.yml")
        git(repo.ruta, "commit", "-m", "sin flujo")
        git(repo.ruta, "push", "origin", "main")
    git(repo.ruta, "checkout", "-b", "ARQ-1-a")
    (repo.ruta / "a.txt").write_text("a\n")
    git(repo.ruta, "add", "-A")
    git(repo.ruta, "commit", "-m", "a")
    monkeypatch.setattr(d, "anotar_estado", lambda *a, **k: None)
    monkeypatch.setattr(d, "fusionar_y_publicar", lambda t, ruta, rama, url, nueva: (nueva, url))
    version, _ = d.publicar(ticket(1), repo.ruta, "ARQ-1-a", {"resumen": "x"})
    assert version == esperada
    assert git(repo.ruta, "show", "ARQ-1-a:VERSION") == esperada
    assert repo.prs[0][1].endswith("(v1.1.0)") is not con_flujo


def test_la_fusion_a_mano_recibe_version_y_el_ticket_queda_con_ella(repo, monkeypatch):
    repo.rama("BOLO-1-a")
    sha = repo.squash("BOLO-1-a", "BOLO-1")
    proyecto = d.replace(d.proyecto_de("ARQ-1"), repo=repo.ruta, autonomia=2)
    monkeypatch.setattr(d, "proyecto_de", lambda k: proyecto)
    prs = [{"number": 1, "url": "https://x/pull/1", "headRefName": "BOLO-1-a", "baseRefName": "main",
            "state": "MERGED", "closedAt": "2026-12-20T10:00:00Z", "isCrossRepository": False,
            "mergeCommit": {"oid": sha}}]
    cerrados = []

    def ejecutar(*args, **kw):
        if args[0] == "gh":
            return 0, json.dumps(prs), ""
        return d.sh_resultado(*args, **kw)

    d.conciliar_revisiones(buscar=lambda: [{"key": "BOLO-1", "fields": {"summary": "s"}}], ejecutar=ejecutar,
                           cerrar=lambda t, v, u: cerrados.append(v))
    assert cerrados == ["1.1.0"] and repo.version() == "1.1.0"
