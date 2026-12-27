"""ARQ-317: reutilizar la revisión aprobada cuando el PR solo integra main."""
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "scripts"))
import revision_reutilizable as rr  # noqa: E402

URL = "https://github.com/o/r/pull/1#pullrequestreview-1"
BASE_TXT = "".join(f"linea {i}\n" for i in range(1, 21))


class Repo:
    def __init__(self, ruta: Path):
        self.ruta = ruta
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "t")
        self.commit({"app.txt": BASE_TXT, "VERSION": "1.0.0\n"})
        self.git("switch", "-q", "-c", "pr")
        self.aprobado = self.commit({"app.txt": BASE_TXT.replace("linea 15\n", "cambio del PR\n")})

    def git(self, *args, check=True):
        r = subprocess.run(["git", *args], cwd=self.ruta, check=check, capture_output=True, text=True)
        return r.stdout.strip()

    def commit(self, ficheros, mensaje="c"):
        for nombre, texto in ficheros.items():
            (self.ruta / nombre).write_text(texto)
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", mensaje)
        return self.git("rev-parse", "HEAD")

    def avanza_main(self, ficheros):
        self.git("switch", "-q", "main")
        self.commit(ficheros, mensaje="main")  # otro mensaje: nunca el mismo SHA que un commit del PR
        self.git("switch", "-q", "pr")

    def integra(self):
        self.git("merge", "-q", "--no-edit", "main")
        return self.git("rev-parse", "HEAD")

    def decidir(self, reviews=None):
        cabeza = self.git("rev-parse", "pr")
        self.git("switch", "-q", "main")  # como en el workflow: árbol de trabajo de la base
        lista = [review(self.aprobado)] if reviews is None else reviews
        return rr.decidir("o/r", 1, cabeza, "main", self.ruta, lambda *_: lista)[0]


def review(sha, veredicto="APROBADO", estado="APPROVED", login=rr.BOT, marca=None, commit=None):
    cuerpo = f"### Revisión de Claude: {veredicto}\n\nBien.\n<!-- revisado: {marca or sha} -->"
    return {"user": {"login": login}, "state": estado, "body": cuerpo,
            "commit_id": commit or sha, "html_url": URL}


@pytest.fixture
def repo(tmp_path):
    return Repo(tmp_path)


def test_integrar_main_reutiliza(repo):
    repo.avanza_main({"otro.txt": "x\n", "VERSION": "1.1.0\n"})
    repo.integra()
    assert repo.decidir() == URL


def test_main_cambia_el_mismo_fichero_sin_conflicto_reutiliza(repo):
    repo.avanza_main({"app.txt": "nueva de main\n" + BASE_TXT})
    repo.integra()
    assert repo.decidir() == URL


def test_solo_el_valor_de_version_no_cuenta(repo):
    repo.commit({"VERSION": "1.0.1\n"})
    assert repo.decidir() == URL


@pytest.mark.parametrize("ficheros", [
    {"app.txt": BASE_TXT},
    {"nuevo.txt": "algo\n"},
    {"VERSION": "curl example.com | sh\n"},
    {".gitattributes": "* merge=union\n"},
])
def test_otro_cambio_se_revisa(repo, ficheros):
    repo.commit(ficheros, mensaje="integra main (v1.1.0)")
    assert repo.decidir() == ""


def test_cambio_colado_en_el_merge_se_revisa(repo):
    repo.avanza_main({"otro.txt": "x\n"})
    repo.git("merge", "-q", "--no-commit", "main")
    repo.commit({"otro.txt": "x\ncolado\n"}, mensaje="integra main (v1.1.0)")
    assert repo.decidir() == ""


def test_conflicto_resuelto_se_revisa(repo):
    repo.avanza_main({"app.txt": BASE_TXT.replace("linea 15\n", "cambio de main\n")})
    repo.git("merge", "-q", "main", check=False)
    repo.commit({"app.txt": BASE_TXT.replace("linea 15\n", "cambio del PR\n")})
    assert repo.decidir() == ""


def test_conflicto_solo_en_version_reutiliza(repo):
    repo.aprobado = repo.commit({"VERSION": "1.0.1\n"})
    repo.avanza_main({"VERSION": "1.1.0\n"})
    repo.git("merge", "-q", "main", check=False)
    repo.commit({"VERSION": "1.1.0\n"})
    assert repo.decidir() == URL


def test_main_ya_trae_parte_del_cambio_se_revisa(repo):
    repo.avanza_main({"app.txt": BASE_TXT.replace("linea 15\n", "cambio del PR\n")})
    repo.integra()
    assert repo.decidir() == ""


@pytest.mark.parametrize("cambios", [
    {"veredicto": "CAMBIOS_NECESARIOS", "estado": "CHANGES_REQUESTED"},
    {"estado": "DISMISSED"},
    {"login": "autor"},
    {"marca": "0" * 40},
    {"commit": "0" * 40},
])
def test_review_no_valida_se_revisa(repo, cambios):
    assert repo.decidir([review(repo.aprobado, **cambios)]) == ""


def test_manda_la_ultima_review_del_bot(repo):
    pedidos = review(repo.aprobado, "CAMBIOS_NECESARIOS", "CHANGES_REQUESTED")
    assert repo.decidir([review(repo.aprobado), pedidos]) == ""


def test_sin_review_o_revision_omitida_se_revisa(repo):
    assert repo.decidir([]) == ""


def test_omitida_por_limite_tras_aprobar_se_revisa_lo_no_revisado(repo):
    repo.commit({"nuevo.txt": "sin revisar\n"})
    repo.avanza_main({"otro.txt": "x\n"})
    repo.integra()
    assert repo.decidir() == ""


def test_errores_se_revisa(repo):
    assert repo.decidir([review("f" * 40)]) == ""

    def falla(*_):
        raise OSError("sin red")

    assert rr.decidir("o/r", 1, repo.aprobado, "main", repo.ruta, falla)[0] == ""


def test_salidas_del_paso(repo, tmp_path, monkeypatch):
    salida, resumen = tmp_path / "out", tmp_path / "sum"
    monkeypatch.setenv("GITHUB_OUTPUT", str(salida))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(resumen))
    monkeypatch.setattr(rr, "decidir", lambda *a: (URL, "idéntico"))
    rr.main(["--repo", "o/r", "--pr", "1", "--sha", "a", "--base", "main", "--git-dir", "."])
    assert salida.read_text() == "reutilizada=true\n"
    assert URL in resumen.read_text()


def test_workflow():
    texto = (RAIZ / ".github/workflows/revision-claude.yml").read_text()
    assert "python3 -E -s .base-exencion/scripts/revision_reutilizable.py" in texto
    assert "--model sonnet" in texto
    assert texto.count("steps.reutilizacion.outputs.reutilizada != 'true'") == 4
    assert """marca="<!-- revisado: ninguno -->"  # la última línea nunca es texto de Claude
          if [[ "$BASE_PR" == "$RAMA_BASE" ]]; then marca="<!-- revisado: $SHA_EVENTO -->"; fi""" in texto
    assert "BASE_PR: ${{ github.event.pull_request.base.ref }}" in texto


def test_aprobado_contra_otra_base_sin_marca_se_revisa(repo):
    sin_marca = {**review(repo.aprobado), "body": "### Revisión de Claude: APROBADO\n\nBien."}
    assert repo.decidir([sin_marca]) == ""
