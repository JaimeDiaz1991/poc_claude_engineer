"""ARQ-243: e2e antes del PR, con ejecutor simulado (sin navegador)."""
import sys

import pytest

import config_proyecto
import despachador


@pytest.fixture
def repo(tmp_path, monkeypatch):
    ruta = tmp_path / "ZZZ-1"
    (ruta / "e2e").mkdir(parents=True)
    (ruta / "e2e" / "a.spec.js").write_text("")
    (ruta / "package.json").write_text('{"scripts": {"test:e2e": "playwright test"}}')
    cambios = ["web/app.js"]
    monkeypatch.setattr(despachador, "sh", lambda *a, **k: "\n".join(cambios))
    return ruta, cambios


def falso(codigo, salida=""):
    llamadas = []

    def correr(args, ruta, tiempo_max):
        llamadas.append((args, tiempo_max))
        return codigo, salida
    return correr, llamadas


def test_cambio_de_interfaz_los_ejecuta(repo):
    correr, llamadas = falso(0)
    assert despachador.ejecutar_e2e(repo[0], correr=correr) == ""
    assert llamadas == [(["npm", "run", "test:e2e"], despachador.E2E_TIEMPO_MAX)]


def test_sin_interfaz_no_se_lanzan(repo):
    ruta, cambios = repo
    cambios[:] = ["scripts/x.py", "web/README.md", "e2e/a.spec.js"]
    correr, llamadas = falso(1)
    assert despachador.ejecutar_e2e(ruta, correr=correr) == ""
    assert not llamadas


def test_sin_e2e_configurados_no_se_lanzan(repo):
    (repo[0] / "package.json").write_text("{}")
    correr, llamadas = falso(1)
    assert despachador.ejecutar_e2e(repo[0], correr=correr) == ""
    assert not llamadas


@pytest.mark.parametrize("salida", ["  2 failed\n  [mobile] target-size", "SyntaxError en la config"])
def test_fallo_lanza_para_corregir(repo, salida):
    with pytest.raises(RuntimeError, match="e2e"):
        despachador.ejecutar_e2e(repo[0], correr=falso(1, salida)[0])


@pytest.mark.parametrize("codigo,salida", [
    (1, "  4 failed\nbrowserType.launch: Executable doesn't exist at /x"),
    (1, "Error: http://localhost:8787 is already used"),
    (1, "Error: Process from config.webServer was not able to start."),
    (127, "sh: playwright: command not found"),
    (None, ""),
])
def test_no_ejecutable_devuelve_aviso(repo, codigo, salida):
    assert despachador.ejecutar_e2e(repo[0], correr=falso(codigo, salida)[0])


def test_comando_ausente_devuelve_aviso(repo):
    def correr(*_):
        raise FileNotFoundError("npm")
    assert "no se pudo lanzar" in despachador.ejecutar_e2e(repo[0], correr=correr)


def test_cubren_acota_solo_si_explica_todo():
    opciones = {"cubren": (("web/sale*", ("e2e/a.spec.js",)),)}
    assert despachador.seleccionar_e2e(["web/sale.js", "e2e/b.spec.js"], opciones) == ["e2e/a.spec.js", "e2e/b.spec.js"]
    assert despachador.seleccionar_e2e(["web/sale.js", "web/otro.css"], opciones) == []


def test_configuracion_y_tiempo_maximo(repo, monkeypatch):
    def proyecto(e2e):
        datos = {"clave": "ZZZ", "repo": ".", "e2e": e2e}
        config = config_proyecto.ConfigProyecto.__new__(config_proyecto.ConfigProyecto)
        object.__setattr__(config, "proyectos", (config_proyecto._proyecto(datos, "p"),))
        return despachador.construir_proyectos(config, {})

    monkeypatch.setattr(despachador, "TODOS_LOS_PROYECTOS", proyecto({"comando": "make e2e", "tiempo_max": 5}))
    correr, llamadas = falso(0)
    despachador.ejecutar_e2e(repo[0], correr=correr)
    assert llamadas == [(["make", "e2e"], 5)]
    monkeypatch.setattr(despachador, "TODOS_LOS_PROYECTOS", proyecto(False))
    assert despachador.config_e2e(repo[0]) is None
    for mal in ({"tiempo_max": 0}, {"tiempo_max": True}, {"rutas": []}, {"cubren": []}, {"otra": 1}):
        with pytest.raises(config_proyecto.ErrorProyecto):
            proyecto(mal)


def test_tiempo_agotado_real(tmp_path):
    codigo, salida = despachador.correr_e2e(
        [sys.executable, "-c", "import time; print('hola', flush=True); time.sleep(30)"], tmp_path, 2)
    assert codigo is None and "hola" in salida


def test_aviso_marca_el_ticket_una_sola_vez(tmp_path, monkeypatch):
    comentarios = []
    monkeypatch.setattr(despachador, "comentar_info", lambda clave, texto: comentarios.append(texto))
    t = {"clave": "ZZZ-1"}
    despachador.verificar_con_correccion(t, tmp_path, verificar_fn=lambda _r: "sin navegador")
    despachador.avisar_e2e(t, "sin navegador")
    assert t["e2e_sin_ejecutar"] and len(comentarios) == 1


def test_un_fallo_e2e_es_una_vuelta_de_correccion(tmp_path):
    respuestas = [RuntimeError("Falló `npm run test:e2e` (e2e)"), ""]
    vueltas = []

    def verificar(_ruta):
        r = respuestas.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    despachador.verificar_con_correccion({"clave": "ZZZ-1"}, tmp_path, verificar_fn=verificar,
                                         corregir_fn=lambda *a: vueltas.append(a[2]))
    assert len(vueltas) == 1 and "e2e" in vueltas[0]
