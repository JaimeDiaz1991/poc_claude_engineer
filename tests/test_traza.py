"""ARQ-100: máquina de estados por ticket (scripts/traza.py) e integración mínima."""
import json
import sys
from pathlib import Path
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import traza  # noqa: E402

T = "ARQ-100"


def test_avance_en_orden_e_idempotencia(tmp_path):
    traza.avanzar(tmp_path, T, "refinado")
    traza.avanzar(tmp_path, T, "refinado")  # repetir no duplica
    r = traza.avanzar(tmp_path, T, "planificado", plan="p")
    assert r["etapa"] == "planificado" and len(r["historial"]) == 2
    assert traza.cargar(tmp_path, T)["plan"] == "p"


def test_transiciones_invalidas(tmp_path):
    with pytest.raises(traza.ErrorTraza):
        traza.avanzar(tmp_path, T, "validando")  # nueva no empieza ahí
    traza.avanzar(tmp_path, T, "refinado")
    with pytest.raises(traza.ErrorTraza):
        traza.avanzar(tmp_path, T, "construyendo")  # salto
    traza.avanzar(tmp_path, T, "planificado")
    with pytest.raises(traza.ErrorTraza):
        traza.avanzar(tmp_path, T, "refinado")  # retroceso
    with pytest.raises(traza.ErrorTraza):
        traza.avanzar(tmp_path, T, "inventada")
    assert traza.avanzar(tmp_path, T, "refinado", reiniciar=True)["etapa"] == "refinado"


def test_clave_invalida(tmp_path):
    with pytest.raises(traza.ErrorTraza):
        traza.avanzar(tmp_path, "../x", "refinado")
    assert not list(tmp_path.rglob("*.json"))


def test_una_traza_que_apunta_fuera_de_la_carpeta_no_se_lee(tmp_path):
    fuera = tmp_path / "secreto.json"
    fuera.write_text('{"etapa": "refinado"}')
    (tmp_path / "trazas").mkdir()
    (tmp_path / "trazas" / f"{T}.json").symlink_to(fuera)
    with pytest.raises(traza.ErrorTraza):
        traza.cargar(tmp_path, T)


def test_fusion_de_datos_sin_pisar_con_none_ni_campos_ajenos(tmp_path):
    traza.avanzar(tmp_path, T, "refinado", spec="s", pr_url=None, token="x")
    r = traza.avanzar(tmp_path, T, "refinado", coste=1.5, spec=None)
    assert r["spec"] == "s" and r["coste"] == 1.5 and "pr_url" not in r and "token" not in r
    assert len(traza.avanzar(tmp_path, T, "refinado", spec="a" * 5000)["spec"]) == traza.MAX_TEXTO


def test_debe_saltar_y_reanudacion(tmp_path):
    assert not traza.debe_saltar(None, "refinado")
    traza.avanzar(tmp_path, T, "refinado")
    traza.avanzar(tmp_path, T, "planificado")
    previa = traza.cargar(tmp_path, T)  # «reinicio» del despachador: se relee del disco
    assert traza.debe_saltar(previa, "refinado") and not traza.debe_saltar(previa, "planificado")
    assert traza.etapa_actual(previa) == "planificado"
    assert T in traza.resumen(previa)


def test_json_corrupto_no_se_pisa(tmp_path):
    (tmp_path / "trazas").mkdir()
    f = tmp_path / "trazas" / f"{T}.json"
    f.write_text("{no es json")
    with pytest.raises(traza.ErrorTraza):
        traza.avanzar(tmp_path, T, "refinado")
    assert f.read_text() == "{no es json"
    assert traza.main(["ver", T], logs=tmp_path) == 2


def test_cli_ver_y_listar(tmp_path, capsys):
    assert traza.main(["ver", T], logs=tmp_path) == 1
    assert traza.main(["listar"], logs=tmp_path) == 1
    traza.avanzar(tmp_path, T, "refinado")
    assert traza.main(["ver", T, "--json"], logs=tmp_path) == 0
    assert json.loads(capsys.readouterr().out)["ticket"] == T
    assert traza.main(["listar"], logs=tmp_path) == 0
    assert f"{T}\trefinado" in capsys.readouterr().out


def test_helper_del_despachador_tolera_fallos(tmp_path):
    import despachador as d
    with mock.patch.object(d, "LOGS", tmp_path), mock.patch.object(d, "log") as lg:
        d._traza({"clave": T}, "validando")  # transición inválida: se registra, no se lanza
        assert lg.called
        traza.avanzar(tmp_path, T, "refinado")
        d._traza({"clave": T}, "planificado")
    assert traza.etapa_actual(traza.cargar(tmp_path, T)) == "planificado"


def test_etapa_en_oficina_y_ruta(tmp_path):
    import oficina
    with mock.patch.object(oficina.motor_cola, "LOGS", tmp_path):
        assert oficina._etapa_traza(None) is None
        assert oficina._etapa_traza(T) is None
        traza.avanzar(tmp_path, T, "refinado")
        assert oficina._etapa_traza(T) == "refinado"


def _procesar(tmp_path, previa_hasta, reanudar=None, efectos=None, **datos):
    """Ejecuta procesar_ticket con todo simulado y una traza previa en la etapa dada."""
    import despachador as d
    from config_despachador import Config  # noqa: F401
    etapas = traza.ETAPAS[:traza.ETAPAS.index(previa_hasta) + 1] if previa_hasta else ()  # None: la que haya
    for e in etapas:
        traza.avanzar(tmp_path, T, e, **(datos if e == previa_hasta else {}))
    t = {"clave": T, "resumen": "r", "talla": d.TALLAS["talla-s"]}
    nombres = ("reclamar_seguro", "anotar_presupuesto", "_marca", "preparar_worktree", "exigir_sin_rama_previa",
               "lanzar_agente", "verificar_con_correccion", "validar_con_correccion", "publicar",
               "cerrar_en_jira", "anotar_resultado", "anotar_coste_real", "limpiar", "log",
               "preflight_ticket_motor", "retrospectiva_de_fallo", "esperar_humano", "bloquear")
    with mock.patch.multiple(d, **{n: mock.DEFAULT for n in nombres}) as m, mock.patch.object(d, "LOGS", tmp_path):
        m["reclamar_seguro"].return_value = True
        m["preparar_worktree"].return_value = (tmp_path, "rama")
        m["publicar"].return_value = ("1.2.3", "https://pr/1")
        m["lanzar_agente"].return_value = {"plan": "p", "veredicto": "APROBADO"}
        for nombre, efecto in (efectos or {}).items():
            m[nombre].side_effect = efecto
        with mock.patch.object(d, "_reanudar_trabajo", return_value=reanudar), \
                mock.patch.object(d, "_traza_commits", return_value=["abc1234 ARQ-100: x"]):
            d.procesar_ticket(t, mock.Mock(modelo="m", tallas={}), [])
    return m


def test_reanuda_en_validando_no_reinicia(tmp_path):
    m = _procesar(tmp_path, "validando")
    m["lanzar_agente"].assert_called_once()  # sin PR registrado se repite el trabajo
    assert traza.cargar(tmp_path, T)["historial"][0]["etapa"] == "refinado"
    assert [h["etapa"] for h in traza.cargar(tmp_path, T)["historial"]].count("refinado") == 1
    assert traza.etapa_actual(traza.cargar(tmp_path, T)) == "desplegado"


def test_reanuda_en_pr_salta_a_cierre(tmp_path):
    m = _procesar(tmp_path, "en_pr", pr_url="https://pr/9", despliegue="v2.0.0")
    for n in ("preparar_worktree", "lanzar_agente", "verificar_con_correccion", "publicar"):
        m[n].assert_not_called()
    m["cerrar_en_jira"].assert_called_once()
    assert m["cerrar_en_jira"].call_args[0][1:] == ("2.0.0", "https://pr/9")
    assert traza.etapa_actual(traza.cargar(tmp_path, T)) == "desplegado"


def test_traza_desplegada_se_reinicia(tmp_path):
    _procesar(tmp_path, "desplegado")
    assert [h["etapa"] for h in traza.cargar(tmp_path, T)["historial"]][0] == "refinado"
    assert len(traza.cargar(tmp_path, T)["historial"]) == 6


def test_reanuda_en_construyendo_con_trabajo_hecho_no_relanza_agente(tmp_path):
    hecho = (tmp_path, "ARQ-100-rama", {"plan": "plan previo", "veredicto": "APROBADO"})
    m = _procesar(tmp_path, "construyendo", reanudar=hecho)
    for n in ("preparar_worktree", "lanzar_agente"):
        m[n].assert_not_called()
    m["verificar_con_correccion"].assert_called_once()  # construyendo: aún no se había verificado
    m["publicar"].assert_called_once()
    assert traza.cargar(tmp_path, T)["plan"] == "plan previo"
    assert traza.etapa_actual(traza.cargar(tmp_path, T)) == "desplegado"


def test_reanuda_en_validando_con_trabajo_hecho_salta_agente_pero_verifica(tmp_path):
    hecho = (tmp_path, "ARQ-100-rama", {"plan": "plan previo"})
    m = _procesar(tmp_path, "validando", reanudar=hecho)
    for n in ("preparar_worktree", "lanzar_agente"):
        m[n].assert_not_called()
    m["verificar_con_correccion"].assert_called_once()
    m["validar_con_correccion"].assert_called_once()
    m["publicar"].assert_called_once()


def test_la_traza_se_rellena_con_los_datos_del_flujo(tmp_path):
    _procesar(tmp_path, "refinado")
    r = traza.cargar(tmp_path, T)
    assert r["plan"] == "p" and r["commits"] == ["abc1234 ARQ-100: x"]
    assert r["checks"]["tests"] == "ok" and r["pr_url"] == "https://pr/1"
    assert r["despliegue"] == "v1.2.3"


def test_reanudar_trabajo_requiere_worktree_y_resultado(tmp_path):
    import despachador as d
    t = {"clave": T}
    previa = {"ticket": T, "etapa": "construyendo"}
    assert d._reanudar_trabajo(t, None, tmp_path / "r.json") is None
    assert d._reanudar_trabajo(t, {"ticket": T, "etapa": "refinado"}, tmp_path / "r.json") is None
    wt = tmp_path / T
    wt.mkdir()
    res = tmp_path / "r.json"
    with mock.patch.object(d, "preparar_raiz_worktrees", return_value=tmp_path), \
            mock.patch.object(d, "proyecto_de"), mock.patch.object(d, "log"), \
            mock.patch.object(d, "sh", return_value="ARQ-100-rama"):
        assert d._reanudar_trabajo(t, previa, res) is None  # sin resultado
        res.write_text(json.dumps({"resultado": "ok", "plan": "p"}))
        assert d._reanudar_trabajo(t, previa, res) == (wt, "ARQ-100-rama", {"resultado": "ok", "plan": "p"})
        res.write_text(json.dumps({"resultado": "bloqueado"}))
        assert d._reanudar_trabajo(t, previa, res) is None


def test_no_se_reutiliza_un_resultado_sin_aprobacion_del_revisor(tmp_path):
    """El agente dijo «ok» sin confirmar todas las fases: el reintento no puede saltarse ese control."""
    import despachador as d
    (tmp_path / T).mkdir()
    res = tmp_path / "r.json"
    res.write_text(json.dumps({"resultado": "ok", "plan": "p"}))
    puntero = tmp_path / "ejecuciones" / T / "incompleta.json"
    puntero.parent.mkdir(parents=True)
    puntero.write_text("{}")
    with mock.patch.object(d, "LOGS", tmp_path), mock.patch.object(d, "preparar_raiz_worktrees", return_value=tmp_path), \
            mock.patch.object(d, "proyecto_de"), mock.patch.object(d, "sh", return_value="ARQ-100-rama"):
        previa = {"ticket": T, "etapa": "construyendo"}
        assert d._reanudar_trabajo({"clave": T}, previa, res) is None
        puntero.unlink()
        assert d._reanudar_trabajo({"clave": T}, previa, res) is not None


def test_si_se_repite_el_trabajo_la_traza_no_sigue_adelantada(tmp_path):
    vistas = []

    def agente(*a, **k):
        vistas.append(traza.etapa_actual(traza.cargar(tmp_path, T)))
        return {"plan": "p"}

    _procesar(tmp_path, "validando", efectos={"lanzar_agente": agente})
    assert vistas == ["construyendo"]


def test_pr_a_la_espera_de_una_persona_queda_en_pr_sin_despliegue(tmp_path):
    import despachador as d
    e = d.ErrorRevisionHumana("👤 Revisión humana necesaria: https://github.com/o/r/pull/7\nriesgo alto.")
    _procesar(tmp_path, "refinado", efectos={"publicar": e})
    r = traza.cargar(tmp_path, T)
    assert r["etapa"] == "en_pr" and r["pr_url"] == "https://github.com/o/r/pull/7" and "despliegue" not in r
    m = _procesar(tmp_path, None)  # si una persona lo devuelve a la cola, se rehace: no se cierra sin publicar
    m["lanzar_agente"].assert_called_once()


def test_el_fallo_queda_en_la_traza(tmp_path):
    _procesar(tmp_path, "refinado", efectos={"publicar": RuntimeError("falló el push")})
    r = traza.cargar(tmp_path, T)
    assert r["retrospectiva"] == "falló el push" and r["etapa"] == "validando"
