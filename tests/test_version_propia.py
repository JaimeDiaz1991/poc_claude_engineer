"""ARQ-256: dos PRs en paralelo no pueden publicar la misma versión (repos git reales, gh simulado)."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import despachador as d  # noqa: E402

URL = "https://github.com/dueno/repo/pull/2"


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def dos_prs(tmp_path, monkeypatch):
    """Origin con 1.0.0 y dos ramas que suben a 1.1.0; la primera ya está en main."""
    for variable in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
        monkeypatch.setenv(variable, "prueba")
    for variable in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
        monkeypatch.setenv(variable, "prueba@example.com")
    origen, uno, dos = tmp_path / "origen.git", tmp_path / "uno", tmp_path / "dos"
    git(tmp_path, "init", "--bare", "-b", "main", str(origen))
    git(tmp_path, "clone", str(origen), str(uno))
    git(uno, "checkout", "-b", "main")
    (uno / "VERSION").write_text("1.0.0\n")
    git(uno, "add", "VERSION")
    git(uno, "commit", "-m", "base")
    git(uno, "push", "origin", "main")
    git(tmp_path, "clone", str(origen), str(dos))
    for clon, rama in ((uno, "ARQ-1-a"), (dos, "ARQ-2-b")):
        git(clon, "checkout", "-b", rama)
        (clon / "VERSION").write_text("1.1.0\n")
        (clon / f"{rama}.txt").write_text("cambio\n")
        git(clon, "add", "-A")
        git(clon, "commit", "-m", rama)
        git(clon, "push", "origin", rama)
    git(uno, "push", "origin", "ARQ-1-a:main")  # el primer PR se fusiona antes

    real_sh, real_resultado = d.sh, d.sh_resultado

    def sh(*args, **kw):
        return "" if args[0] == "gh" else real_sh(*args, **kw)

    def resultado(*args, **kw):
        if args[:3] == ("gh", "pr", "view"):
            return 0, json.dumps({"state": "OPEN", "autoMergeRequest": None}), ""
        return (0, "", "") if args[0] == "gh" else real_resultado(*args, **kw)

    monkeypatch.setattr(d, "sh", sh)
    monkeypatch.setattr(d, "sh_resultado", resultado)
    return uno, dos


def fusionar_segundo(dos, shas):
    t = {"clave": "ARQ-2", "tipo": "Tarea", "resumen": "segundo", "version": "1.1.0"}

    def fusionar(sha, extra):
        assert extra["version_libre"]() is True
        return sha

    fin = d.fusionar_con_version_propia(t, dos, "ARQ-2-b", URL, git(dos, "rev-parse", "HEAD"), fusionar, shas.append)
    return t, fin


def test_el_segundo_pr_acaba_con_otra_version_sin_forzar(dos_prs):
    _, dos = dos_prs
    antes, shas = git(dos, "rev-parse", "HEAD"), []
    t, fin = fusionar_segundo(dos, shas)
    assert t["version"] == "1.2.0"
    assert shas == [fin]
    assert git(dos, "show", "origin/ARQ-2-b:VERSION") == "1.2.0"
    git(dos, "merge-base", "--is-ancestor", antes, "origin/ARQ-2-b")  # push sin --force
    git(dos, "merge-base", "--is-ancestor", "origin/main", "origin/ARQ-2-b")


def test_salta_un_numero_con_tag_aunque_main_no_haya_llegado(dos_prs):
    uno, dos = dos_prs
    git(uno, "tag", "-a", "v1.2.0", "-m", "usado", "ARQ-1-a")
    git(uno, "push", "origin", "v1.2.0")
    assert fusionar_segundo(dos, [])[0]["version"] == "1.3.0"


def test_tag_en_otro_commit_bloquea_tras_fusionar(dos_prs):
    uno, _ = dos_prs
    git(uno, "tag", "v1.1.0", "ARQ-1-a")
    git(uno, "push", "origin", "v1.1.0")
    sha = git(uno, "rev-parse", "HEAD")
    d.exigir_version_propia(uno, "1.1.0", sha)  # su propio tag: correcto
    with pytest.raises(d.ErrorPublicacion, match="otro commit"):
        d.exigir_version_propia(uno, "1.1.0", "f" * 40)


def test_merge_con_el_numero_del_commit_anterior_bloquea(dos_prs):
    _, dos = dos_prs
    git(dos, "fetch", "origin")
    git(dos, "merge", "--no-edit", "origin/main")  # mismo número en ambos: no hay conflicto
    with pytest.raises(d.ErrorPublicacion, match="ya llevaba"):
        d.exigir_version_propia(dos, "1.1.0", git(dos, "rev-parse", "HEAD"))


@pytest.mark.parametrize("fusion_auto", [True, False])
def test_la_espera_no_fusiona_si_la_version_se_ocupa(monkeypatch, fusion_auto):
    llamadas = []

    def ejecutar(*args, **kw):
        datos = [{"name": "tests", "bucket": "pass"}] if args[2] == "checks" else {"state": "OPEN"}
        return 0, json.dumps(datos), ""

    def ocupada():
        if fusion_auto:
            raise d.ErrorVersionOcupada("ocupada")
        return False

    relojes = iter(range(0, 10 ** 7, 1000))
    with pytest.raises(d.ErrorVersionOcupada if fusion_auto else d.ErrorFusion):
        d.esperar_fusion(URL, Path("."), ejecutar=ejecutar, dormir=lambda s: None,
                         reloj=lambda: next(relojes), al_pasar_checks=llamadas.append,
                         antes_de_fusionar=ocupada)
    assert llamadas == []


def test_tag_en_un_commit_posterior_que_lo_contiene_vale(dos_prs):
    uno, _ = dos_prs
    sha = git(uno, "rev-parse", "HEAD")
    (uno / "otro.txt").write_text("sin subir VERSION\n")
    git(uno, "add", "-A")
    git(uno, "commit", "-m", "posterior")
    git(uno, "push", "origin", "HEAD:main")
    git(uno, "tag", "v1.1.0")
    git(uno, "push", "origin", "v1.1.0")
    d.exigir_version_propia(uno, "1.1.0", sha)


@pytest.mark.parametrize("estado, error", [
    ({"state": "MERGED"}, None),
    ({"state": "OPEN", "autoMergeRequest": {}}, d.ErrorRevisionHumana),
    ({"state": "OPEN", "autoMergeRequest": None}, d.ErrorRevisionHumana),  # agota los recálculos
    ("rechazo", d.ErrorValidacionRechaza),
])
def test_salidas_del_recalculo(monkeypatch, estado, error):
    recalculos = []

    def revalidar(sha):
        if estado == "rechazo":
            raise d.ErrorValidacionRechaza("preview rota")

    def fusionar(sha, extra):
        raise d.ErrorVersionOcupada("ocupada")

    confirmado = {"state": "OPEN", "autoMergeRequest": None} if estado == "rechazo" else estado
    monkeypatch.setattr(d, "desactivar_automerge", lambda *a: confirmado)
    monkeypatch.setattr(d, "sh_resultado", lambda *a, **k: (0, '{"mergeCommit": {"oid": "abc"}}', ""))
    monkeypatch.setattr(d, "recalcular_version", lambda *a: recalculos.append(1) or "nuevo")
    llamada = lambda: d.fusionar_con_version_propia({"version": "1.1.0"}, Path("."), "r", URL, "sha",
                                                    fusionar, revalidar)
    if error is None:
        assert llamada() == "abc"
        assert recalculos == []
    else:
        with pytest.raises(error):
            llamada()
        assert len(recalculos) <= d.VUELTAS_VERSION


# --- ARQ-233: PR abiertos que esperan a una persona ------------------------------------------
def _gh(monkeypatch, prs, versiones, lista=0):
    """gh simulado: `prs` es la salida de `pr list` y `versiones` el fichero VERSION por SHA."""
    avisos = []

    def falso(*args, **kw):
        if args[:3] == ("gh", "pr", "list"):
            return lista, json.dumps(prs), "sin red" if lista else ""
        sha = args[2].split("ref=")[1]
        return (0, versiones[sha], "") if sha in versiones else (1, "", "Not Found")

    monkeypatch.setattr(d, "sh_resultado", falso)
    monkeypatch.setattr(d, "log", avisos.append)
    return avisos


def _pr(sha, rama=None, fork=False):
    return {"url": sha, "headRefName": rama or sha, "headRefOid": sha, "isCrossRepository": fork}


def test_parte_de_la_version_mas_alta_de_los_pr_abiertos(monkeypatch, tmp_path):
    _gh(monkeypatch, [_pr("a"), _pr("b")], {"a": "0.112.0", "b": "0.9.0"})
    assert d.version_de_partida(tmp_path, "0.111.0", "mia") == "0.112.0"


def test_pr_de_bot_propio_o_de_fork_no_afectan(monkeypatch, tmp_path):
    _gh(monkeypatch, [_pr("bot"), _pr("yo", rama="mia"), _pr("ajeno", fork=True)],
        {"bot": "0.110.0", "yo": "0.200.0", "ajeno": "99.0.0"})
    assert d.version_de_partida(tmp_path, "0.111.0", "mia") == "0.111.0"


def test_fallo_al_listar_usa_main_y_avisa(monkeypatch, tmp_path):
    avisos = _gh(monkeypatch, [], {}, lista=1)
    assert d.version_de_partida(tmp_path, "0.111.0", "mia") == "0.111.0"
    assert "Aviso" in avisos[0] and "sin red" in avisos[0]


def test_un_pr_ilegible_no_tapa_a_los_demas(monkeypatch, tmp_path):
    avisos = _gh(monkeypatch, [_pr("roto"), _pr("a")], {"a": "0.112.0"})
    assert d.version_de_partida(tmp_path, "0.111.0", "mia") == "0.112.0"
    assert "roto" in avisos[0]


def test_espera_motor_antes_de_cambiar_version_y_sha(monkeypatch):
    monkeypatch.setattr(d, "desactivar_automerge", lambda *a: {"state": "OPEN", "autoMergeRequest": None})
    monkeypatch.setattr(d, "recalcular_version", lambda *a: pytest.fail("no debe cambiar la rama"))
    def fusionar(sha, extra):
        raise d.ErrorVersionOcupada("ocupada")
    def espera():
        raise RuntimeError("revalidación en espera por cuota")
    t = {"version": "1.1.0"}
    with pytest.raises(RuntimeError, match="revalidación en espera por cuota") as e:
        d.fusionar_con_version_propia(t, Path("."), "r", URL, "sha", fusionar,
                                     lambda sha: pytest.fail("no debe revalidar"), antes_recalcular=espera)
    assert type(e.value) is RuntimeError
    assert t["version"] == "1.1.0" and t["pr_abierto"] == (URL, "r")
