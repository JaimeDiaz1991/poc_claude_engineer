import importlib.util
import dataclasses
import json
import shutil
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
import config_proyecto  # noqa: E402
import doctor  # noqa: E402

spec = importlib.util.spec_from_file_location("init_proyecto", SCRIPTS / "init-proyecto.py")
init = importlib.util.module_from_spec(spec)
spec.loader.exec_module(init)
SITIO = "https://ejemplo.atlassian.net"


def preparar(tmp_path, publicacion="cloudflare"):
    repo = tmp_path / "repo"
    repo.mkdir()
    motor = tmp_path / "motor"
    init.configurar(SITIO, "ABC", repo, publicacion=publicacion, tests=["npm test"], raiz=motor)
    init.copiar_plantillas(repo, sitio=SITIO, clave="ABC", publicacion=publicacion, tests=["npm test"])
    return repo, motor, config_proyecto.cargar(motor / "config" / "proyecto.json")


def test_init_genera_config_y_plantillas_sin_sobrescribir(tmp_path):
    repo, motor, cfg = preparar(tmp_path)
    assert cfg.proyectos[0].repo == "../repo"
    assert "npm test" in (repo / ".github/workflows/ci.yml").read_text()
    assert (repo / ".github/workflows/publicar.yml").exists()
    (repo / "CLAUDE.md").write_text("mío")
    init.copiar_plantillas(repo, sitio=SITIO, clave="ABC", publicacion="ninguna", tests=["npm test"])
    assert (repo / "CLAUDE.md").read_text() == "mío"
    init.configurar(SITIO, "XYZ", repo, publicacion="ninguna", tests=["npm test"], raiz=motor)
    assert config_proyecto.cargar(motor / "config/proyecto.json").claves == ("ABC", "XYZ")
    with pytest.raises(config_proyecto.ErrorProyecto):
        init.configurar("https://otro.atlassian.net", "DEF", repo, publicacion="ninguna",
                        tests=["npm test"], raiz=motor)


@pytest.mark.parametrize("completo", [True, False])
def test_doctor(tmp_path, completo):
    _, motor, cfg = preparar(tmp_path)

    def run(orden, cwd=None):
        if not completo:
            return 1, ""
        if orden[:2] == ["gh", "secret"]:
            return 0, json.dumps([{"name": n} for n in config_proyecto.SECRETOS_CLOUDFLARE.values()])
        if orden[:2] == ["gh", "api"]:
            return 0, json.dumps([{"type": "required_status_checks",
                                   "parameters": {"required_status_checks": [{"context": "tests"}]}}])
        return 0, "token-falso"

    def pedir(url, login, token):
        if "search" in url:
            return {"issues": [{"key": "ABC-1"}]}
        return {"transitions": [{"name": n} for n in doctor.TRANSICIONES]}

    res = doctor.comprobar(cfg, cfg.proyectos, run=run, pedir=pedir, env={"JIRA_LOGIN": "x"},
                           plataforma="darwin", raiz=motor)
    fallos = [n for n, ok, _ in res if not ok]
    if completo:
        assert fallos == []
    else:
        assert {"jira-cli", "gh autenticado", "ABC: ruleset con check «tests»",
                "ABC: publicación (cloudflare)"} <= set(fallos)
    assert "token-falso" not in str(res)


@pytest.mark.parametrize("existente", [True, False])
def test_init_no_cambia_el_comportamiento_de_un_proyecto_existente(tmp_path, existente):
    repo, motor = tmp_path / "repo", tmp_path / "motor"
    repo.mkdir()
    (repo / "package.json").write_text("{}")
    if existente:
        (repo / "scripts").mkdir()
        (repo / "scripts/prompt-agente.md").write_text("mío")
    shutil.copytree(SCRIPTS.parent / "plantillas", motor / "plantillas")
    (motor / "scripts").mkdir()
    shutil.copy(SCRIPTS / "prompt-agente.md", motor / "scripts")
    assert init.main(["--sitio", SITIO, "--clave", "ABC", "--repo", str(repo)], raiz=motor) == 0
    p = config_proyecto.cargar(motor / "config/proyecto.json").proyectos[0]
    if existente:
        datos = json.loads((motor / "config/proyecto.json").read_text())["proyectos"][0]
        assert "tests" not in datos and datos["publicacion"] == "ninguna"
        assert (repo / "scripts/prompt-agente.md").read_text() == "mío"
    else:
        assert p.publicacion == "ninguna"
        assert list(p.tests) == ["python3 -m pytest -q", "npm test"]


def test_doctor_respeta_la_variable_de_repo(tmp_path):
    repo, motor, cfg = preparar(tmp_path)
    movido = repo.rename(tmp_path / "otro")
    res = doctor.comprobar(cfg, cfg.proyectos, run=lambda orden, cwd=None: (1, ""), env={
        "DESPACHADOR_REPO_ABC": str(movido)}, plataforma="linux", raiz=motor)
    nombres = {n: ok for n, ok, _ in res}
    assert "ABC: repo" not in nombres and nombres["ABC: VERSION"]
    assert "ABC: scripts/prompt-agente.md" not in nombres


@pytest.mark.parametrize("fichero, texto", [("scripts/publicar.sh", ""),
                                            (".github/workflows/ci.yml", "jobs:\n  deploy:\n")])
def test_init_deja_detectar_un_despliegue_existente(tmp_path, fichero, texto):
    repo = tmp_path / "repo"
    (repo / fichero).parent.mkdir(parents=True)
    (repo / fichero).write_text(texto)
    assert init.tiene_despliegue(repo)


@pytest.mark.parametrize("autonomia,esperado", [(1, False), (2, True)])
def test_doctor_check_de_validacion_segun_autonomia(tmp_path, autonomia, esperado):
    _, motor, cfg = preparar(tmp_path)
    proyectos = [dataclasses.replace(p, autonomia=autonomia) for p in cfg.proyectos]
    res = doctor.comprobar(cfg, proyectos, run=lambda orden, cwd=None: (1, ""), pedir=lambda *a: {},
                           env={}, plataforma="linux", raiz=motor)
    assert any("validacion-aceptacion" in n for n, _, _ in res) is esperado


@pytest.mark.parametrize("cargado", [True, False])
def test_doctor_dice_si_el_guardian_esta_cargado(tmp_path, cargado):
    _, motor, cfg = preparar(tmp_path)

    def run(orden, cwd=None):
        return (1 if not cargado and orden[-1].endswith("dev.agentes-lab.guardian") else 0), ""

    res = doctor.comprobar(cfg, cfg.proyectos, run=run, pedir=lambda *a: {}, env={},
                           plataforma="darwin", raiz=motor)
    assert {n: ok for n, ok, _ in res}["launchd (guardián)"] is cargado


@pytest.mark.parametrize("motor_propio, texto, avisa", [
    (False, "on: pull_request\n# enum CAMBIOS_NECESARIOS\n", True),
    (False, "on:\n  workflow_call:\n# CAMBIOS_NECESARIOS\n", True),
    (True, "on:\n  workflow_call:\n# CAMBIOS_NECESARIOS\n", False),
    (False, "jobs:\n  r:\n    uses: o/r/.github/workflows/revision-claude.yml@main\n", False),
])
def test_doctor_avisa_de_copia_local_de_la_revision(tmp_path, motor_propio, texto, avisa):
    repo, motor, cfg = preparar(tmp_path)
    if motor_propio:
        (repo / "scripts").mkdir(exist_ok=True)
        (repo / "scripts/despachador.py").write_text("")
    (repo / ".github/workflows/revision-claude.yml").write_text(texto)
    res = doctor.comprobar(cfg, cfg.proyectos, run=lambda orden, cwd=None: (1, ""), pedir=lambda *a: {},
                           env={}, plataforma="linux", raiz=motor)
    assert any("copia local de la revisión" in n and not ok for n, ok, _ in res) is avisa
