"""ARQ-373: versión de la copia instalada de la Oficina, actualización segura y reversión."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

import oficina_copia as copia

pytestmark = pytest.mark.skipif(not shutil.which("git"), reason="hace falta git")


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com",
                           "-c", "commit.gpgsign=false", *args], check=True, capture_output=True, text=True).stdout


def publicar(repo, version, config="base"):
    for ruta, texto in (("scripts/oficina.py", version), ("scripts/oficina-control.py", version),
                        ("oficina/index.html", version), ("config/c.json", config), ("VERSION", version)):
        (repo / ruta).parent.mkdir(parents=True, exist_ok=True)
        (repo / ruta).write_text(texto)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", version)
    return git(repo, "rev-parse", "HEAD").strip()


@pytest.fixture
def entorno(tmp_path):
    repo, destino, logs = tmp_path / "repo", tmp_path / "copia", tmp_path / "logs"
    repo.mkdir()
    git(repo, "init", "-q")
    viejo = publicar(repo, "1.0.0")
    destino.mkdir()
    for carpeta in copia.CARPETAS:
        shutil.copytree(repo / carpeta, destino / carpeta)
    logs.mkdir()
    (logs / "despachador.log").write_text("registro\n")
    os.symlink(logs, destino / "logs")
    copia.actualizar(repo, destino, seguir_versiones=True)
    shutil.rmtree(destino / ".anterior")
    return repo, destino, viejo


def estado(destino):
    return copia.estado_copia(destino, copia.instalada(destino))


def test_actualiza_preservando_logs_y_config_local(entorno):
    repo, destino, viejo = entorno
    (destino / "config/local.json").write_text("mio")
    nuevo = publicar(repo, "1.1.0", config="nueva")
    r = copia.actualizar(repo, destino)
    assert r["cambiada"] and r["conservados"] == []
    assert (destino / "oficina/index.html").read_text() == "1.1.0"
    assert (destino / "config/c.json").read_text() == "nueva"  # sin cambios locales: se actualiza
    assert (destino / "config/local.json").read_text() == "mio"
    assert (destino / "logs").is_symlink()
    assert (destino / "logs/despachador.log").read_text() == "registro\n"
    e = estado(destino)
    assert (e["commit"], e["version"], e["fijada"], e["desfasada"]) == (nuevo, "1.1.0", True, False)
    assert e["instalada"]


def test_config_editada_se_conserva(entorno):
    repo, destino, _ = entorno
    (destino / "config/c.json").write_text("editada")
    publicar(repo, "1.1.0", config="nueva")
    assert copia.actualizar(repo, destino)["conservados"] == ["config/c.json"]
    assert (destino / "config/c.json").read_text() == "editada"


def test_ya_actualizada_no_toca_nada(entorno):
    repo, destino, _ = entorno
    antes = (destino / "instalada.json").read_text()
    assert not copia.actualizar(repo, destino)["cambiada"]
    assert (destino / "instalada.json").read_text() == antes
    assert not (destino / ".anterior").exists()


def test_fallo_a_mitad_deja_la_copia_como_estaba(entorno, monkeypatch):
    repo, destino, viejo = entorno
    publicar(repo, "1.1.0")
    real = os.rename

    def falla(origen, final):
        if Path(final) == destino / "oficina":  # scripts y config ya cambiados
            if Path(origen).parent.name == ".nueva":
                raise OSError("disco lleno")
        real(origen, final)

    monkeypatch.setattr(copia.os, "rename", falla)
    with pytest.raises(OSError):
        copia.actualizar(repo, destino)
    for ruta in copia.PROPIOS:
        assert (destino / ruta).read_text() == "1.0.0"
    assert copia.instalada(destino)["commit"] == viejo
    assert not any((destino / n).exists() for n in (".nueva", ".respaldo", "FIJADA"))
    assert (destino / "logs/despachador.log").is_file()


def test_revertir_vuelve_y_avisa_del_desfase(entorno):
    repo, destino, viejo = entorno
    nuevo = publicar(repo, "1.1.0")
    copia.actualizar(repo, destino)
    assert copia.revertir(destino)["commit"] == viejo
    assert (destino / "oficina/index.html").read_text() == "1.0.0"
    e = estado(destino)
    assert e["desfasada"] and e["revisado"]["commit"] == nuevo and e["fijada"]
    assert copia.revertir(destino)["commit"] == nuevo


def test_no_sobrescribe_rutas_ajenas(entorno, tmp_path):
    repo, destino, _ = entorno
    ajena = tmp_path / "ajena"
    (ajena / "scripts").mkdir(parents=True)
    (ajena / "scripts/mio.py").write_text("mio")
    enlace = tmp_path / "enlace"
    os.symlink(destino, enlace)
    for mala in (ajena, enlace, repo, tmp_path / "no-existe"):
        with pytest.raises(RuntimeError):
            copia.actualizar(repo, mala)
    assert sorted(p.name for p in ajena.rglob("*")) == ["mio.py", "scripts"]


def test_origen_debe_ser_un_checkout_de_la_oficina(entorno, tmp_path):
    _, destino, _ = entorno
    otro = tmp_path / "otro"
    otro.mkdir()
    with pytest.raises(RuntimeError):
        copia.actualizar(otro, destino)
    assert not (destino / "FIJADA").exists()


def test_sin_manifiesto_usa_version_y_no_inventa(tmp_path):
    (tmp_path / "VERSION").write_text("v1.187.0\n")
    assert copia.instalada(tmp_path) == {"commit": None, "version": "1.187.0", "instalada": None}
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs/oficina-revisado.json").write_text(json.dumps({"commit": "abc", "version": "1.188.0"}))
    assert estado(tmp_path)["desfasada"]


def test_el_control_reinicia_solo_el_servicio_de_esa_copia(entorno, tmp_path, monkeypatch):
    import importlib.util
    import plistlib
    spec = importlib.util.spec_from_file_location(
        "control_copia", Path(__file__).resolve().parents[1] / "scripts/oficina-control.py")
    control = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(control)
    repo, destino, _ = entorno
    llamadas = []
    monkeypatch.setattr(control, "PLIST", tmp_path / "oficina.plist")
    monkeypatch.setattr(control, "activo", lambda: "cargado")
    monkeypatch.setattr(control, "ejecutar", lambda *a: llamadas.append(a))
    for version, servidor in (("1.1.0", tmp_path / "otra/scripts/oficina.py"),
                              ("1.2.0", destino.resolve() / "scripts/oficina.py")):
        control.PLIST.write_bytes(plistlib.dumps({"ProgramArguments": ["python", str(servidor)]}))
        publicar(repo, version)
        control.mantener("actualizar", repo, destino)
    assert llamadas == [("kickstart", "-k", control.SERVICIO)]
