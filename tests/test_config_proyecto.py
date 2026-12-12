"""ARQ-55: config/proyecto.json."""

import copy
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))
import config_proyecto as cp  # noqa: E402
import despachador as d  # noqa: E402

BASE = {"jira": {"sitio": "https://x.atlassian.net/", "board": "B"},
        "proyectos": [{"clave": "ABC", "repo": ".", "en_actions": True}, {"clave": "XYZ", "repo": "../otro"}]}


def test_config_real_conserva_el_comportamiento():
    todos = d.construir_proyectos(cp.cargar(), {})
    assert list(todos) == ["ARQ", "BOLO"]
    assert todos["ARQ"].repo == d.RAIZ_DESPACHADOR
    assert todos["BOLO"].repo == d.RAIZ_DESPACHADOR.parent / "bolometro"
    assert list(d.filtrar_proyectos(todos, {"DESPACHADOR_EN_ACTIONS": "1"})) == ["ARQ"]


def test_ejemplo_valido_y_repo_por_entorno():
    cfg = cp.cargar(RAIZ / "config" / "proyecto.ejemplo.json")
    assert d.construir_proyectos(cfg, {"DESPACHADOR_REPO_ABC": "/tmp/r"})["ABC"].repo == Path("/tmp/r")


@pytest.mark.parametrize("campo,valor,mensaje", [
    ("clave", "abc", "clave de Jira"), ("tests", [], "lista no vacía"), ("tests", ['a "b'], "comillas"),
    ("publicacion", "ftp", "debe ser una de"), ("web", "http://x", "https"), ("otra", 1, "desconocida"),
    ("clave", "XYZ", "repetidas"),
])
def test_errores_claros(campo, valor, mensaje):
    datos = copy.deepcopy(BASE)
    datos["proyectos"][0][campo] = valor
    with pytest.raises(cp.ErrorProyecto, match=mensaje):
        cp.validar(datos)


def test_fichero_ausente(tmp_path):
    with pytest.raises(cp.ErrorProyecto, match="proyecto.ejemplo.json"):
        cp.cargar(tmp_path / "no.json")


# ARQ-56: bloques del prompt y comandos de verificación por proyecto

def test_bloques_del_prompt_segun_proyecto():
    import despachador as d
    texto = "a\n<!-- BLOQUE:web -->\nsw\n<!-- /BLOQUE:web -->\nb\n"
    assert d.aplicar_bloques(texto, ("web",)) == "a\nsw\nb\n"
    assert d.aplicar_bloques(texto, ()) == "a\nb\n"
    with pytest.raises(RuntimeError):
        d.aplicar_bloques("<!-- BLOQUE:web -->\nsin cierre\n", ("web",))


def test_verificacion_usa_los_comandos_del_proyecto(monkeypatch):
    import dataclasses
    import despachador as d
    arq = dataclasses.replace(d.TODOS_LOS_PROYECTOS["ARQ"], tests=("make check",))
    monkeypatch.setitem(d.TODOS_LOS_PROYECTOS, "ARQ", arq)
    assert d.texto_verificacion("ARQ-1") == "`make check`"
    normas = d.normas_de_consumo(d.TALLAS["talla-xs"], clave="ARQ-1")
    assert "`make check`" in normas and "pytest" not in normas


def test_bloques_mal_declarados():
    import config_proyecto
    datos = {"jira": {"sitio": "https://x.example", "board": "B"},
             "proyectos": [{"clave": "AB", "repo": ".", "bloques": "web"}]}
    with pytest.raises(config_proyecto.ErrorProyecto):
        config_proyecto.validar(datos)
