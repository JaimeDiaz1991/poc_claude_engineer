import importlib.util
import json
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
