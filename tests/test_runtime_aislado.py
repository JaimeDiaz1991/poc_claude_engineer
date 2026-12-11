"""ARQ-164: runtime aislado del despachador (logs fuera del repo, actualización por tag)."""
import os
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
SCRIPTS = RAIZ / "scripts"


def test_rutas_cuelgan_de_despachador_logs(tmp_path):
    codigo = (
        "import sys; sys.path.insert(0, %r); import despachador as d; "
        "print(d.LOGS, d.CUOTA_REAL, d.HOY_DESDE, d.SIN_TOPE_DIA, d.LIMITE_USO, sep='|')" % str(SCRIPTS)
    )
    env = {**os.environ, "DESPACHADOR_LOGS": str(tmp_path / "x")}
    salida = subprocess.run([sys.executable, "-c", codigo], env=env, capture_output=True, text=True, check=True).stdout
    rutas = salida.strip().split("|")
    assert len(rutas) == 5
    assert all(r.startswith(str(tmp_path / "x")) for r in rutas)


def test_suite_no_usa_logs_del_repo():
    import despachador
    assert despachador.LOGS.resolve() != (RAIZ / "logs").resolve()


def test_plantilla_plist_sin_rutas_personales():
    for nombre in ("despachador.plist", "despachador-control.sh", "actualizar-runtime.sh"):
        texto = (SCRIPTS / nombre).read_text()
        assert "/Users/" not in texto, nombre
        assert "/usr/bin/python3" not in texto, nombre
    plist = (SCRIPTS / "despachador.plist").read_text()
    assert "__HOME__" in plist and "__PYTHON__" in plist
    assert "/opt/homebrew/bin" in plist


def _git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


def _escenario(tmp_path):
    """Repo 'copia' con script y dos tags, y un runtime ya en v1.0.0."""
    copia = tmp_path / "copia"
    (copia / "scripts").mkdir(parents=True)
    (copia / "scripts" / "actualizar-runtime.sh").write_text((SCRIPTS / "actualizar-runtime.sh").read_text())
    _git(copia, "init", "-q", "-b", "main")
    _git(copia, "config", "user.email", "t@t")
    _git(copia, "config", "user.name", "t")
    (copia / "f.txt").write_text("1")
    _git(copia, "add", ".")
    _git(copia, "commit", "-qm", "uno")
    _git(copia, "tag", "v1.0.0")
    runtime = tmp_path / "runtime"
    _git(copia, "worktree", "add", "-q", "--detach", str(runtime), "v1.0.0")
    (copia / "f.txt").write_text("2")
    _git(copia, "commit", "-qam", "dos")
    _git(copia, "tag", "v1.1.0")
    return copia, runtime


def _lanzar(tmp_path, copia, runtime, verificar):
    logs = tmp_path / "logs"
    logs.mkdir(exist_ok=True)
    env = {**os.environ, "DESPACHADOR_LOGS": str(logs), "RUNTIME": str(runtime),
           "ACTUALIZAR_VERIFICAR": verificar, "DESPACHADOR_PYTHON": sys.executable}
    subprocess.run(["zsh", str(copia / "scripts" / "actualizar-runtime.sh")], cwd=copia, env=env,
                   capture_output=True, text=True)
    return logs


def _tag(runtime):
    return _git(runtime, "describe", "--tags", "--exact-match")


def test_actualiza_si_el_tag_nuevo_pasa(tmp_path):
    copia, runtime = _escenario(tmp_path)
    _lanzar(tmp_path, copia, runtime, "true")
    assert _tag(runtime) == "v1.1.0"


def test_no_hace_nada_con_el_mismo_tag(tmp_path):
    copia, runtime = _escenario(tmp_path)
    _git(runtime, "checkout", "-q", "--detach", "v1.1.0")
    _lanzar(tmp_path, copia, runtime, "false")
    assert _tag(runtime) == "v1.1.0"


def test_tag_que_falla_deja_runtime_intacto_y_loguea(tmp_path):
    copia, runtime = _escenario(tmp_path)
    logs = _lanzar(tmp_path, copia, runtime, "false")
    assert _tag(runtime) == "v1.0.0"
    assert "v1.1.0" in (logs / "despachador.log").read_text()


def test_tag_fallido_no_se_repite_y_se_borra_al_exito(tmp_path):
    copia, runtime = _escenario(tmp_path)
    logs = _lanzar(tmp_path, copia, runtime, "false")
    assert (logs / "runtime-fallido").read_text().strip() == "v1.1.0"
    # segunda pasada con un verificador que dejaría rastro: no debe ejecutarse
    _lanzar(tmp_path, copia, runtime, f"touch {tmp_path}/ejecutado")
    assert not (tmp_path / "ejecutado").exists()
    assert (logs / "despachador.log").read_text().count("no pasa la verificación") == 1
    # un tag distinto se prueba y, si pasa, borra el marcador
    _git(copia, "commit", "-q", "--allow-empty", "-m", "tres")
    _git(copia, "tag", "v1.2.0")
    _lanzar(tmp_path, copia, runtime, "true")
    assert _tag(runtime) == "v1.2.0"
    assert not (logs / "runtime-fallido").exists()


def test_sin_tags_no_hace_nada(tmp_path):
    copia, runtime = _escenario(tmp_path)
    for t in ("v1.0.0", "v1.1.0"):
        _git(copia, "tag", "-d", t)
    _lanzar(tmp_path, copia, runtime, "true")
    assert _git(runtime, "rev-parse", "HEAD")


def test_runtime_inexistente_se_crea(tmp_path):
    copia, runtime = _escenario(tmp_path)
    _git(copia, "worktree", "remove", "--force", str(runtime))
    _lanzar(tmp_path, copia, runtime, "true")
    assert _tag(runtime) == "v1.1.0"


def test_control_estado_y_log_sin_python_311(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "despachador.log").write_text("linea-de-prueba\n")
    env = {**os.environ, "DESPACHADOR_LOGS": str(logs), "DESPACHADOR_PYTHON": sys.executable}
    r = subprocess.run(["zsh", str(SCRIPTS / "despachador-control.sh"), "log"], env=env, capture_output=True, text=True)
    assert r.returncode == 0 and "linea-de-prueba" in r.stdout
