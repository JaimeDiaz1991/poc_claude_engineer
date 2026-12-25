"""ARQ-311: un fallo de validación deja el detalle y vuelve al programador como máximo 2 veces."""
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import despachador as d  # noqa: E402
import validador  # noqa: E402

PR = "https://github.com/o/r/pull/7"
FALLIDOS = [{"nombre": "vacío", "pasa": False, "detalle": "devuelve 500"}]
CLAVE = f"{next(iter(d.PROYECTOS))}-9"


@pytest.fixture
def entorno(tmp_path, monkeypatch):
    llamadas = SimpleNamespace(sh=[], jira=[])
    monkeypatch.setattr(d, "LOGS", tmp_path)
    monkeypatch.setattr(d, "sh", lambda *a, **k: llamadas.sh.append(a) or "")
    monkeypatch.setattr(d, "jira", lambda *a, **k: llamadas.jira.append(a) or "")
    monkeypatch.setattr(d, "comentar_info", lambda *a: None)
    monkeypatch.setattr(d.validador, "publicar_status", lambda *a: None)
    return llamadas


def _fallar(tmp_path):
    t = {"clave": CLAVE, "validacion": "fallo", "validacion_nota": "1 escenario(s) fallan",
         "escenarios_fallidos": FALLIDOS}
    with pytest.raises(d.ErrorValidacionRechaza) as e:
        d.publicar_validacion(t, tmp_path, "rama", PR, "abc")
    return str(e.value)


def _abierto(*a, **k):
    return 0, '{"state": "OPEN"}', ""


def _issue(*etiquetas):
    return lambda _k: {"labels": list(etiquetas), "status": {"statusCategory": {"key": "new"}}}


def test_el_motivo_y_el_pr_dicen_que_falla_y_lo_observado(entorno, tmp_path):
    motivo = _fallar(tmp_path)

    assert "vacío: observado: devuelve 500" in motivo
    assert any(a[:3] == ("gh", "pr", "comment") and "devuelve 500" in a[-1] for a in entorno.sh)


def test_libera_una_vez_por_fallo(entorno, tmp_path):
    _fallar(tmp_path)

    assert d.liberar_fallos_validacion(leer_issue=_issue(d.ETIQUETA_BLOQUEO), ejecutar=_abierto) == [CLAVE]
    assert d.liberar_fallos_validacion(leer_issue=_issue(d.ETIQUETA_BLOQUEO), ejecutar=_abierto) == []
    assert validador.leer_reintento(tmp_path, CLAVE)["turno"]


@pytest.mark.parametrize("etiqueta", d.ETIQUETAS_EN_ESPERA)
def test_no_libera_con_etiqueta_de_persona(entorno, tmp_path, etiqueta):
    _fallar(tmp_path)

    assert d.liberar_fallos_validacion(leer_issue=_issue(d.ETIQUETA_BLOQUEO, etiqueta), ejecutar=_abierto) == []
    assert entorno.jira == []


def test_no_libera_con_el_pr_cerrado(entorno, tmp_path):
    _fallar(tmp_path)

    cerrado = lambda *a, **k: (0, '{"state": "CLOSED"}', "")
    assert d.liberar_fallos_validacion(leer_issue=_issue(d.ETIQUETA_BLOQUEO), ejecutar=cerrado) == []


def test_agotados_los_reintentos_se_queda_bloqueado_con_detalle(entorno, tmp_path):
    _fallar(tmp_path)
    datos = validador.leer_reintento(tmp_path, CLAVE)
    validador.guardar_reintento(tmp_path, CLAVE, {**datos, "reintentos": d.MAX_REINTENTOS_VALIDACION})

    motivo = _fallar(tmp_path)

    assert "devuelve 500" in motivo
    assert d.liberar_fallos_validacion(leer_issue=_issue(d.ETIQUETA_BLOQUEO), ejecutar=_abierto) == []


@pytest.mark.parametrize("sumado,quedan", [(True, 0), (False, 1)])
def test_el_limite_de_uso_no_gasta_reintento(entorno, tmp_path, sumado, quedan):
    _fallar(tmp_path)
    datos = validador.leer_reintento(tmp_path, CLAVE)
    validador.guardar_reintento(tmp_path, CLAVE, {**datos, "reintentos": 1, "turno": True, "sumado": sumado})

    d.cerrar_turno_reintento(CLAVE, sin_contar=True)

    assert validador.leer_reintento(tmp_path, CLAVE)["reintentos"] == quedan


def test_otro_fallo_cierra_el_turno(entorno, tmp_path):
    _fallar(tmp_path)
    datos = validador.leer_reintento(tmp_path, CLAVE)
    validador.guardar_reintento(tmp_path, CLAVE, {**datos, "turno": True, "pendiente": False})

    d.cerrar_turno_reintento(CLAVE, sin_contar=False)

    assert not d.reintento_vivo(validador.leer_reintento(tmp_path, CLAVE))


def test_el_programador_sigue_en_la_rama_con_los_escenarios(entorno, tmp_path, monkeypatch):
    _fallar(tmp_path)
    (tmp_path / "VERSION").write_text("1.2.0\n")
    visto = {}
    monkeypatch.setattr(d, "pr_sigue_abierto", lambda *a, **k: True)
    previo = d.reintento_de(CLAVE)
    monkeypatch.setattr(d, "desactivar_automerge", lambda *a: {"state": "OPEN"})
    monkeypatch.setattr(d, "automerge_parado", lambda _e: True)
    monkeypatch.setattr(d, "corregir_con_programador",
                        lambda t, ruta, hallazgos, vuelta, origen, **k: visto.update(h=hallazgos, v=vuelta))
    for nombre in ("integrar_main", "verificar_con_correccion", "esperar_cabeza", "anotar_estado",
                   "validar_contra_preview"):
        monkeypatch.setattr(d, nombre, lambda *a, **k: None)
    monkeypatch.setattr(d, "version_en", lambda *a: "1.1.0")
    monkeypatch.setattr(d, "validar", lambda *a: ("ok", []))
    monkeypatch.setattr(d, "fusionar_y_publicar", lambda t, ruta, rama, url, v: (v, url))

    resultado = d.reintentar_validacion({"clave": CLAVE, "tipo": "Tarea"}, tmp_path, "rama", previo)

    assert resultado == ("1.2.0", PR)
    assert visto["v"] == 1 and "vacío" in visto["h"] and "devuelve 500" in visto["h"]
    assert ("git", "push", "origin", "rama") in entorno.sh
    assert validador.leer_reintento(tmp_path, CLAVE) is None


def test_con_publicar_yml_el_reintento_no_toca_version(entorno, tmp_path, monkeypatch):
    _fallar(tmp_path)
    (tmp_path / "VERSION").write_text("1.1.0\n")
    flujos = tmp_path / ".github" / "workflows"
    flujos.mkdir(parents=True)
    (flujos / "publicar.yml").write_text("name: Publicar\n")
    monkeypatch.setattr(d, "pr_sigue_abierto", lambda *a, **k: True)
    previo = d.reintento_de(CLAVE)
    monkeypatch.setattr(d, "desactivar_automerge", lambda *a: {"state": "OPEN"})
    monkeypatch.setattr(d, "automerge_parado", lambda _e: True)
    for nombre in ("corregir_con_programador", "integrar_main", "verificar_con_correccion", "esperar_cabeza",
                   "anotar_estado", "validar_contra_preview"):
        monkeypatch.setattr(d, nombre, lambda *a, **k: None)
    monkeypatch.setattr(d, "version_en", lambda *a: "1.1.0")
    monkeypatch.setattr(d, "validar", lambda *a: ("ok", []))
    monkeypatch.setattr(d, "fusionar_y_publicar", lambda t, ruta, rama, url, v: ("version" in t, v))

    resultado = d.reintentar_validacion({"clave": CLAVE, "tipo": "Tarea"}, tmp_path, "rama", previo)

    assert resultado == (False, "1.1.0")
    assert (tmp_path / "VERSION").read_text() == "1.1.0\n"


def test_con_el_pr_cerrado_se_descarta_el_estado(entorno, tmp_path, monkeypatch):
    _fallar(tmp_path)
    monkeypatch.setattr(d, "sh_resultado", lambda *a, **k: (0, '{"state": "CLOSED"}', ""))

    assert d.reintento_de(CLAVE) is None
    assert validador.leer_reintento(tmp_path, CLAVE) is None


def test_no_poder_consultar_el_pr_no_es_cerrado(entorno, tmp_path, monkeypatch):
    _fallar(tmp_path)
    monkeypatch.setattr(d, "sh_resultado", lambda *a, **k: (1, "", "timeout"))

    with pytest.raises(d.ErrorRed):
        d.reintento_de(CLAVE)
    assert validador.leer_reintento(tmp_path, CLAVE)


def test_el_corte_por_fallos_seguidos_no_pisa_un_reintento(entorno, tmp_path, monkeypatch):
    _fallar(tmp_path)
    monkeypatch.setattr(d, "racha_del_ticket", lambda *a: pytest.fail("no debe contar"))

    assert d.cortar_reintentos({"clave": CLAVE}) is False


def test_con_muchos_escenarios_se_conserva_lo_observado_de_cada_uno():
    fallidos = [{"nombre": f"escenario {i:02d} " + "n" * 80, "detalle": f"observado-{i:02d} " + "x" * 500}
                for i in range(12)]
    detalle = d.texto_de_tercero_para_pr(validador.resumen_fallidos(fallidos), 4000)
    for i, escenario in enumerate(fallidos):
        assert f"{escenario['nombre']}: observado: observado-{i:02d}" in detalle
    assert "[…recortado]" not in detalle
