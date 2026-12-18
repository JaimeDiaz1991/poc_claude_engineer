"""ARQ-221: DESPACHADOR_PROYECTOS > logs/proyectos > todos."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import despachador as d  # noqa: E402

TODOS = d.TODOS_LOS_PROYECTOS
K = list(TODOS)


def test_sin_fichero_son_todos(tmp_path):
    p, origen, aviso = d.resolver_proyectos(TODOS, {}, tmp_path / "no")
    assert list(p) == K and origen == "todos" and aviso == ""


def test_fichero_limita(tmp_path):
    f = tmp_path / "proyectos"
    f.write_text(K[0].lower() + "\n")
    p, origen, aviso = d.resolver_proyectos(TODOS, {}, f)
    assert list(p) == [K[0]] and origen == "logs/proyectos" and aviso == ""


def test_entorno_manda_sobre_fichero(tmp_path):
    f = tmp_path / "proyectos"
    f.write_text("ZZZ")
    p, origen, _ = d.resolver_proyectos(TODOS, {"DESPACHADOR_PROYECTOS": K[-1]}, f)
    assert list(p) == [K[-1]] and origen == "entorno"


@pytest.mark.parametrize("texto", ["ZZZ", f"{K[0]},ZZZ"])
def test_fichero_invalido_avisa_y_atiende_todos(tmp_path, texto):
    f = tmp_path / "proyectos"
    f.write_text(texto)
    p, origen, aviso = d.resolver_proyectos(TODOS, {}, f)
    assert list(p) == K and origen == "todos" and "ZZZ" in aviso


def test_fichero_vacio_o_ilegible_son_todos(tmp_path):
    f = tmp_path / "proyectos"
    f.write_text("  \n")
    assert list(d.resolver_proyectos(TODOS, {}, f)[0]) == K
    f.write_bytes(b"\xff\xfe\x00")
    p, _, aviso = d.resolver_proyectos(TODOS, {}, f)
    assert list(p) == K and aviso
