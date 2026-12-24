import os
import shutil
import subprocess
from pathlib import Path

import pytest

from scripts import escaneo_secretos as es

RAIZ = Path(__file__).resolve().parents[1]
GITLEAKS = os.environ.get("GITLEAKS_BIN") or shutil.which("gitleaks")
# Valores falsos montados en ejecución para que la propia puerta no los vea en este fichero.
CLAVE = "gh" + "p_" + "aB3dE5fG7hJ9kL1mN3pQ5rS7tU9vW1xY3zA5"
CORREO = "persona.real" + "@" + "proveedor.es"
RUTA = "/Us" + "ers/" + "mariaperez/proyecto"
RUTA_LINUX = "ruta = '/ho" + "me/" + "mariaperez/proyecto'"


def git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        check=True, capture_output=True, text=True).stdout.strip()


def commit(repo, texto, nombre="datos.txt"):
    (repo / nombre).write_text(texto, encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "c")
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path):
    git(tmp_path, "init", "-q")
    commit(tmp_path, "inicio\n")
    return tmp_path


def test_el_informe_no_incluye_el_valor():
    h = {"RuleID": "r", "File": "f", "StartLine": 3, "Commit": "a" * 40,
         "Secret": CLAVE, "Match": CLAVE, "Line": CLAVE, "Message": CLAVE}
    assert es.informar([h]) == ['- r: "f", línea 3, commit aaaaaaaaaaaa']


def test_commit_inexistente_falla(repo):
    assert es.main(["--repo", str(repo), "--base", "0" * 40, "--head", "HEAD"]) == 2


def test_gitleaksignore_no_se_admite(repo):
    (repo / ".gitleaksignore").write_text("x\n")
    assert es.main(["--repo", str(repo), "--base", "HEAD", "--head", "HEAD"]) == 2


def test_la_puerta_esta_en_el_check_tests():
    ci = (RAIZ / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "scripts/escaneo_secretos.py" in ci and "sha256sum -c" in ci and "fetch-depth: 0" in ci


@pytest.mark.skipif(not GITLEAKS, reason="sin gitleaks instalado")
@pytest.mark.parametrize("texto", [f"token = {CLAVE}\n", f"{CORREO}\n", f"{RUTA}\n", f"{RUTA_LINUX}\n", f"{CLAVE} # gitleaks:allow\n"])
def test_dato_falso_bloquea_sin_mostrarlo(repo, capsys, texto):
    base = git(repo, "rev-parse", "HEAD")
    commit(repo, texto)
    head = commit(repo, "borrado\n")  # quitarlo después no lo saca del historial
    assert es.main(["--repo", str(repo), "--base", base, "--head", head, "--gitleaks", GITLEAKS]) == 1
    salida = capsys.readouterr().out
    assert "datos.txt" in salida
    for valor in (CLAVE, CORREO, "mariaperez"):
        assert valor not in salida


@pytest.mark.skipif(not GITLEAKS, reason="sin gitleaks instalado")
def test_datos_de_ejemplo_pasan(repo):
    base = git(repo, "rev-parse", "HEAD")
    datos = ["a@example.com", "noreply@anthropic.com", "git@github.com", "icono@2x.png", "/home/runner/work"]
    head = commit(repo, "\n".join(datos))
    assert es.main(["--repo", str(repo), "--base", base, "--head", head, "--gitleaks", GITLEAKS]) == 0


@pytest.mark.skipif(not GITLEAKS, reason="sin gitleaks instalado")
def test_dato_anadido_al_resolver_una_fusion(repo):
    base = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-qb", "otra")
    commit(repo, "a\n", "a.txt")
    git(repo, "checkout", "-q", "-")
    commit(repo, "b\n", "b.txt")
    git(repo, "merge", "-q", "--no-commit", "otra")
    head = commit(repo, f"{CORREO}\n", "fusion.txt")
    assert es.main(["--repo", str(repo), "--base", base, "--head", head, "--gitleaks", GITLEAKS]) == 1
