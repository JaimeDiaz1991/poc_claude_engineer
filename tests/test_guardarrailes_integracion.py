"""ARQ-214: productos consumen el contrato sin copiar el runtime de la factoría."""
import importlib.util
from pathlib import Path
import sys

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "scripts"))
import config_proyecto  # noqa: E402

spec = importlib.util.spec_from_file_location("init_proyecto", RAIZ / "scripts" / "init-proyecto.py")
init_proyecto = importlib.util.module_from_spec(spec)
spec.loader.exec_module(init_proyecto)


def test_dos_productos_comparten_runtime_sin_prompts_agentes_o_estado_versionado(tmp_path):
    motor = tmp_path / "motor"
    (motor / "plantillas").mkdir(parents=True)
    (motor / "config").mkdir()
    for plantilla in (RAIZ / "plantillas").iterdir():
        if plantilla.is_file():
            (motor / "plantillas" / plantilla.name).write_bytes(plantilla.read_bytes())

    productos = [tmp_path / "producto_a", tmp_path / "producto_b"]
    productos[0].mkdir()
    productos[1].mkdir()
    for repo in productos:
        (repo / "MISSION.md").write_text("Instrucciones de dominio propias\n", encoding="utf-8")
        ci = repo / ".github" / "workflows" / "ci.yml"
        ci.parent.mkdir(parents=True)
        ci.write_text("name: CI\njobs:\n  tests:\n    runs-on: ubuntu-latest\n", encoding="utf-8")

    for clave, repo, comando in zip(("AAA", "BBB"), productos,
                                    ("python3 -m pytest -q", "npm test")):
        assert init_proyecto.main(["--sitio", "https://ejemplo.atlassian.net", "--clave", clave,
                                   "--repo", str(repo), "--test", comando], raiz=motor) == 0

    config = config_proyecto.cargar(motor / "config" / "proyecto.json")
    assert config.claves == ("AAA", "BBB")
    assert config.proyectos[0].tests == ("python3 -m pytest -q",)
    assert config.proyectos[1].tests == ("npm test",)
    for repo in productos:
        assert (repo / "MISSION.md").read_text(encoding="utf-8") == "Instrucciones de dominio propias\n"
        assert (repo / ".github/workflows/ci.yml").is_file()
        assert not (repo / "scripts/prompt-agente.md").exists()
        assert not (repo / ".claude/agents").exists()
        assert not (repo / "logs/ejecuciones").exists()
        assert not (repo / "requirements.txt").exists()


def test_config_legada_admite_rollback_y_no_guarda_motor_en_producto():
    datos = {"jira": {"sitio": "https://ejemplo.atlassian.net", "board": "Producto"},
             "proyectos": [{"clave": "AAA", "repo": "../producto", "tests": ["make test"]}]}
    legado = config_proyecto.validar(datos)
    assert legado.schema_version == 1
    assert legado.proyectos[0].tests == ("make test",)
    assert not hasattr(legado.proyectos[0], "motor")
