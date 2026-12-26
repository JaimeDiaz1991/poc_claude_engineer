"""ARQ-352: un proyecto añadido desde la Oficina abre PR, pero ninguna vía los fusiona sin una persona."""
from unittest import mock

import pytest

import atender_pr
from tests.test_arq_347 import d, servidor  # noqa: F401 - la misma copia del motor que parchea «servidor»: otros tests lo recargan
from tests.test_version_tras_fusion import repo, ticket  # noqa: F401

FUSIONAR_REAL = d.fusionar_con_puerta
URL = "https://github.com/o/r/pull/1"


def _local(ruta, **extra):
    return d.Proyecto("THERMO", ruta, "", local=True, **extra)


@pytest.fixture
def gh(monkeypatch, tmp_path):
    """THERMO local y toda orden externa anotada, sin ejecutarla."""
    ordenes = []

    def resultado(*args, **kw):
        ordenes.append(args)
        return 0, "[]", ""

    def sh(*args, **kw):
        ordenes.append(args)
        return "1\t0\ta.py\0" if "--numstat" in args else "a" * 40
    monkeypatch.setattr(d, "sh_resultado", resultado)
    monkeypatch.setattr(d, "sh", sh)
    monkeypatch.setattr(d, "jira", lambda *a: ordenes.append(("jira", *a)))
    monkeypatch.setattr(d, "anotar_estado", lambda *a, **k: None)
    monkeypatch.setattr(d, "log", lambda *a: None)
    monkeypatch.setattr(d, "LOGS", tmp_path / "logs")
    monkeypatch.setattr(d, "TODOS_LOS_PROYECTOS", {"THERMO": _local(tmp_path)})
    monkeypatch.setattr(d, "PROYECTOS", d.TODOS_LOS_PROYECTOS)
    (tmp_path / "VERSION").write_text("1.0.0\n")
    return ordenes


def _fusiones(ordenes):
    return [o for o in ordenes if o[:3] == ("gh", "pr", "merge") and "--disable-auto" not in o]


def _ticket():
    talla = mock.Mock()
    talla.nombre = "XS"
    return {"clave": "THERMO-1", "tipo": "Tarea", "resumen": "algo", "talla": talla, "veredicto": "APROBADO",
            "revision_local": ("APROBADO", ""), "url_pr": URL}


@pytest.mark.parametrize("rama", ["THERMO-1-algo", "THERMO-1-", "version/THERMO-1-aaaaaaaaaaaa"])
@pytest.mark.parametrize("opciones", [{}, {"con_permiso": True}, {"conservar_pr": True}])
def test_la_puerta_comun_nunca_fusiona_ni_activa_auto_merge(gh, tmp_path, rama, opciones):
    with pytest.raises(d.ErrorRevisionHumana, match="persona"):
        d.fusionar_con_puerta(URL, tmp_path, "a" * 40, rama, **opciones)
    assert not gh


def test_la_puerta_comun_no_cambia_para_un_versionado(gh, tmp_path, monkeypatch):
    d.TODOS_LOS_PROYECTOS["ARQ"] = d.Proyecto("ARQ", tmp_path, "")
    monkeypatch.setattr(d, "esperar_fusion", lambda *a, **k: "m" * 40)
    assert d.fusionar_con_puerta(URL, tmp_path, "a" * 40, "ARQ-1-algo") == "m" * 40


def test_via_normal(gh, tmp_path, monkeypatch):
    monkeypatch.setattr(d, "esperar_antes_de_entregar", lambda *a: "checks en verde")
    with pytest.raises(d.ErrorRevisionHumana):
        d.fusionar_y_publicar(_ticket(), tmp_path, "THERMO-1-algo", URL, "1.0.0")
    assert not _fusiones(gh)


def test_via_normal_aunque_la_puerta_de_riesgo_diga_que_si(gh, tmp_path, monkeypatch):
    monkeypatch.setattr(d.riesgo, "decidir", lambda *a: (True, "riesgo bajo"))
    with pytest.raises(d.ErrorRevisionHumana, match="persona"):
        d.fusionar_y_publicar(_ticket(), tmp_path, "THERMO-1-algo", URL, "1.0.0")
    assert not _fusiones(gh)
    assert any("--add-label" in o and d.riesgo.ETIQUETA_HUMANO in o for o in gh)


def test_via_motor_opencode(gh, tmp_path):
    with pytest.raises(d.ErrorRevisionHumana):
        d.publicar_pr_opencode(_ticket(), tmp_path, "THERMO-1-algo", "1.0.0", URL, "a" * 40)
    assert not _fusiones(gh)
    # con la etiqueta, la persona puede fusionarlo desde la Oficina
    assert any("--add-label" in o and d.riesgo.ETIQUETA_HUMANO in o for o in gh)


def test_via_pr_listos(gh, tmp_path, monkeypatch):
    monkeypatch.setattr(atender_pr, "_abrir_worktree", lambda *a: tmp_path)
    monkeypatch.setattr(atender_pr, "_cerrar_worktree", lambda *a: None)
    pr = {"clave": "THERMO-1", "url": URL, "headRefName": "THERMO-1-algo"}
    datos = {"sha": "a" * 40, "veredicto": "APROBADO", "talla": "XS", "validacion": "ok"}
    for decide_solo in (False, True):
        if decide_solo:
            monkeypatch.setattr(d.riesgo, "decidir", lambda *a: (True, "riesgo bajo"))
        assert not atender_pr._fusionar(d, d.PROYECTOS["THERMO"], pr, _ticket(), datos)
        assert atender_pr._leer_registro(d.LOGS)[URL]["espera_persona"]
    assert not _fusiones(gh)


def test_via_pr_de_version_espera_a_una_persona_y_luego_sigue(servidor, monkeypatch):  # noqa: F811
    """Tras fusionar una persona el PR del ticket, el de VERSION tampoco se fusiona solo."""
    monkeypatch.setattr(d, "fusionar_con_puerta", FUSIONAR_REAL)
    monkeypatch.setattr(d, "TODOS_LOS_PROYECTOS", {"THERMO": _local(servidor.repo.ruta)})
    t, avisos = {**ticket(1), "clave": "THERMO-1"}, []
    for _ in range(d.TOPE_FALLOS_VERSION + 2):  # esperar a la persona no es un fallo
        with pytest.raises(d.ErrorVersionPendiente, match="fusiona") as error:
            d.asignar_version(t, servidor.repo.ruta, servidor.sha)
        assert "https://x/pull/1" in str(error.value) and "fallado" not in str(error.value)
        servidor.abierto = True
        if error.value.avisar:
            avisos.append(1)
            error.value.confirmar_aviso()
    assert len(avisos) == 1 and len(servidor.repo.prs) == 1
    assert servidor.repo.version() == "1.0.0"
    servidor.repo.squash(*servidor.repo.prs[0])  # la persona lo fusiona
    assert d.asignar_version(t, servidor.repo.ruta, servidor.sha)[0] == "1.1.0"


def test_via_pr_de_version_avisa_del_pr_nuevo_y_olvida_los_fallos_sueltos(servidor, monkeypatch):  # noqa: F811
    monkeypatch.setattr(d, "fusionar_con_puerta", FUSIONAR_REAL)
    monkeypatch.setattr(d, "TODOS_LOS_PROYECTOS", {"THERMO": _local(servidor.repo.ruta)})
    t, url = {**ticket(1), "clave": "THERMO-1"}, ["https://x/pull/1"]
    ruta = d._ruta_espera_version("THERMO-1", servidor.sha)

    def pasada():
        with pytest.raises(d.ErrorVersionPendiente) as error:
            d.asignar_version(t, servidor.repo.ruta, servidor.sha)
        if avisar := error.value.avisar:
            error.value.confirmar_aviso()
        return avisar

    assert pasada()
    servidor.abierto = True
    monkeypatch.setattr(d, "_pr_de_version", lambda *a: url[0])
    d._guardar_espera(ruta, {**d._leer_espera(ruta), "fallos": d.TOPE_FALLOS_VERSION - 1})
    assert not pasada() and d._leer_espera(ruta)["fallos"] == 0
    url[0] = "https://x/pull/2"  # cerraron el primero y se abrió otro
    assert pasada() and not pasada()
