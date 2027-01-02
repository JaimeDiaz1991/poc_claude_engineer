import json
import sys
import unicodedata
from pathlib import Path

import pytest

import documentacion
from poc import arq377_conflictos as poc

SALIDA = "docs/generado/inventario.md"
MUESTRA = Path(__file__).parent / "datos/arq377-conflictos.json"


def normalizar(clase):
    return unicodedata.normalize("NFD", clase).replace("\u0301", "")


def test_etiquetas_de_la_muestra_real():
    datos = json.loads(MUESTRA.read_text())
    rutas = [ruta for caso in datos["casos"] for ruta in caso["esperado"]]
    etiquetas = [normalizar(clase) for caso in datos["casos"] for clase in caso["esperado"].values()]
    assert rutas
    assert [poc.clasificar(ruta) for ruta in rutas] == etiquetas
    assert len(datos["casos"]) == 13
    assert not any(caso["esperado"] and all(r in poc.PERMITIDOS for r in caso["esperado"])
                   for caso in datos["casos"])


def test_lista_exacta_de_archivos_regenerados():
    assert poc.GENERADOS == {ruta.as_posix() for ruta in documentacion.esperado()}
    assert poc.clasificar("docs/assets/manual.svg") == "desconocido"


def crear_repositorio(origen, esperados, alteracion):
    origen.mkdir()
    poc.git(origen, "init", "-b", "main")
    (origen / "scripts").mkdir()
    (origen / "scripts/documentacion.py").write_text(
        "from pathlib import Path\n"
        "def esperado():\n"
        f"    return {{'{SALIDA}': Path('producto-main').read_text().strip() + '/'"
        " + Path('producto-rama').read_text() }\n"
    )
    valores = {"VERSION": ("1.2.0", "1.3.0", "1.2.1"),
               SALIDA: ("a/b", "main/b", "a/rama"),
               "tests/test_producto.py": ("# base", "# main", "# rama"),
               "desconocido.dat": ("base", "main", "rama")}
    for ruta in esperados:
        destino = origen / ruta
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text(valores[ruta][0] + "\n")
    (origen / "producto-main").write_text("a\n")
    (origen / "producto-rama").write_text("b\n")
    poc.git(origen, "add", ".")
    poc.git(origen, "commit", "-m", "base")
    poc.git(origen, "branch", "trabajo")
    for lado, numero in (("main", 1), ("rama", 2)):
        if lado == "rama":
            poc.git(origen, "switch", "trabajo")
        for ruta in esperados:
            (origen / ruta).write_text(valores[ruta][numero] + "\n")
        (origen / f"producto-{lado}").write_text(lado + "\n")
        if lado == "rama" and alteracion:
            ruta, contenido = alteracion
            (origen / ruta).write_text(contenido)
        poc.git(origen, "add", ".")
        poc.git(origen, "commit", "-m", lado)


@pytest.mark.parametrize("esperados,alteracion,prueba,estado", [
    ({}, None, "raise AssertionError", "sin_conflictos"),
    ({"VERSION": "mecanico"}, None, r"assert v == '1.3.1\n'", "publicado_local"),
    ({SALIDA: "mecanico"}, None, r"assert salida.read_text() == 'main/rama\n'", "publicado_local"),
    ({"VERSION": "mecanico", SALIDA: "mecanico"}, None,
     r"assert v == '1.3.1\n' and salida.read_text() == 'main/rama\n'", "publicado_local"),
    ({"VERSION": "mecanico", "tests/test_producto.py": "semantico"}, None,
     "raise AssertionError", "revision"),
    ({"desconocido.dat": "desconocido"}, None, "raise AssertionError", "revision"),
    ({"tests/test_producto.py": "semantico"}, None, "raise AssertionError", "revision"),
    ({"VERSION": "mecanico"}, None, "raise SystemExit(7)", "tests_rojos"),
    ({"VERSION": "mecanico"}, ("VERSION", "ambiguo\n"), "raise AssertionError", "revision"),
    ({SALIDA: "mecanico"}, (SALIDA, "edición manual\n"), "raise AssertionError", "revision"),
    ({"VERSION": "mecanico"}, None, "Path('producto-main').write_text('cambio')", "revision"),
])
def test_flujo_aislado(tmp_path, monkeypatch, esperados, alteracion, prueba, estado):
    monkeypatch.chdir(tmp_path)
    origen = tmp_path / "origen"
    crear_repositorio(origen, esperados, alteracion)
    refs = poc.git(origen, "show-ref").stdout
    sha = poc.git(origen, "rev-parse", "trabajo").stdout.decode().strip()
    ejecutar_git = poc.git
    operaciones = []

    def espiar(cwd, *args, **kwargs):
        resultado = ejecutar_git(cwd, *args, **kwargs)
        if args[0] in {"commit", "push"}:
            operaciones.append(args[0])
        if args[0] == "push":
            assert args[-1].endswith(":refs/heads/trabajo")
            assert not any(a.startswith(("--force", "+")) for a in args)
            publicado = ejecutar_git(Path(args[-2]), "rev-parse", "trabajo").stdout.decode().strip()
            ejecutar_git(Path(args[-2]), "merge-base", "--is-ancestor", sha, publicado)
        return resultado

    monkeypatch.setattr(poc, "git", espiar)
    codigo = (
        "from pathlib import Path\n"
        "assert Path('producto-main').read_text() == 'main\\n'\n"
        "assert Path('producto-rama').read_text() == 'rama\\n'\n"
        "v = Path('VERSION').read_text() if Path('VERSION').exists() else None\n"
        f"salida = Path('{SALIDA}')\n" + prueba
    )
    resultado = poc.analizar(origen, "trabajo", "main", "trabajo", [sys.executable, "-c", codigo])
    assert resultado["estado"] == estado
    assert {d["ruta"]: d["clase"] for d in resultado["conflictos"]} == esperados
    assert operaciones == (["commit", "push"] if estado == "publicado_local" else [])
    assert poc.git(origen, "show-ref").stdout == refs
    assert not poc.git(origen, "status", "--porcelain").stdout
    assert not list(tmp_path.glob(".arq377-*"))


def test_sin_pruebas_o_sin_comando_ejecutable(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    origen = tmp_path / "origen"
    crear_repositorio(origen, {"VERSION": "mecanico"}, None)
    ejecutar_git = poc.git

    def impedir_publicacion(cwd, *args, **kwargs):
        assert args[0] not in {"commit", "push"}
        return ejecutar_git(cwd, *args, **kwargs)

    monkeypatch.setattr(poc, "git", impedir_publicacion)
    assert poc.analizar(origen, "trabajo", "main", "trabajo")["estado"] == "candidato"
    resultado = poc.analizar(origen, "trabajo", "main", "trabajo", [str(tmp_path / "ausente")])
    assert resultado["estado"] == "revision"
    assert resultado["mensaje"] == "arq377_tests_no_completados"


def test_push_rechazado_conserva_el_avance_remoto(tmp_path, monkeypatch, capfd):
    crear_repositorio(tmp_path / "origen", {"VERSION": "mecanico"}, None)
    monkeypatch.chdir(tmp_path / "origen")
    monkeypatch.setenv("LC_ALL", "C")
    ejecutar_git = poc.git
    refs = ejecutar_git(Path.cwd(), "show-ref").stdout

    def avanzar_remoto(cwd, *args, **kwargs):
        if args[0] != "push":
            return ejecutar_git(cwd, *args, **kwargs)
        remoto = Path(args[-2])
        ref = "refs/heads/trabajo"
        anterior = ejecutar_git(remoto, "rev-parse", ref).stdout.decode().strip()
        arbol = ejecutar_git(remoto, "rev-parse", f"{anterior}^{{tree}}").stdout.decode().strip()
        ajeno = ejecutar_git(remoto, "commit-tree", arbol, "-p", anterior, "-m", "avance ajeno")
        sha_ajeno = ajeno.stdout.decode().strip()
        ejecutar_git(remoto, "update-ref", ref, sha_ajeno, anterior)
        assert args[-1].endswith(f":{ref}")
        assert not any(arg.startswith(("--force", "+")) for arg in args)
        resultado = ejecutar_git(cwd, *args, **kwargs)
        assert ejecutar_git(remoto, "rev-parse", ref).stdout == ajeno.stdout
        return resultado

    monkeypatch.setattr(poc, "git", avanzar_remoto)
    monkeypatch.setattr(sys, "argv", [
        "poc", "trabajo", "main", "--nombre", "trabajo", "--pruebas", sys.executable, "-c", "pass",
    ])
    poc.main()
    resultado = json.loads(capfd.readouterr().out)
    assert resultado["estado"] == "revision"
    assert resultado["mensaje"] == "arq377_push_rechazado"
    assert "non-fast-forward" in resultado["detalle"] or "fetch first" in resultado["detalle"]
    assert ejecutar_git(Path.cwd(), "show-ref").stdout == refs
    assert not list(Path.cwd().glob(".arq377-*"))


def test_muestra_continua_tras_referencia_ilegible(tmp_path, monkeypatch, capsys):
    origen = tmp_path / "origen"
    crear_repositorio(origen, {"VERSION": "mecanico"}, None)
    monkeypatch.chdir(origen)
    monkeypatch.setattr(sys, "argv", [
        "poc", "diagnostic/pr999", "trabajo", "main", "--nombre", "trabajo",
    ])
    poc.main()
    ausente, valido = json.loads(capsys.readouterr().out)
    assert ausente["rama"] == ausente["referencia"] == "diagnostic/pr999"
    assert ausente["estado"] == "no_medida"
    assert ausente["mensaje"] == "arq377_referencia_ilegible"
    assert ausente["conflictos"] == []
    assert valido["rama"] == "trabajo"
    assert valido["estado"] == "candidato"
    assert [dato["ruta"] for dato in valido["conflictos"]] == ["VERSION"]
