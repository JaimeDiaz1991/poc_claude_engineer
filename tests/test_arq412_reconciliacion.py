from dataclasses import replace
import datetime as dt
import json
from pathlib import Path

import pytest

import despachador as d
from poc import arq412_reconciliacion as poc


@pytest.mark.parametrize("espera,cola_base,ocio_base", [
    ("ci", 7, 7), ("humano", 0, 0), ("publicacion", 7, 7),
])
def test_comparacion(espera, cola_base, ocio_base):
    base, candidato = poc.comparar(espera)
    assert (base["cola_b"], base["ocio_con_cola"]) == (cola_base, ocio_base)
    assert (candidato["cola_b"], candidato["ocio_con_cola"]) == (0, 0)
    for datos in (base, candidato):
        assert datos["llamadas_agente_simuladas"] == 2
        assert datos["checkpoints_repetidos"] == 0
        assert datos["efectos_duplicados"] == 0
        assert datos["pruebas_omitidas"] == 0
        assert datos["falsos_verdes"] == 0
        assert datos["fusiones_reservadas"] == 0
        assert datos["terminados"] == 2


@pytest.mark.parametrize("espera,fase", [
    ("ci", "WaitingCI"), ("humano", "WaitingHuman"), ("publicacion", "WaitingPublish"),
])
def test_b_termina_mientras_a_sigue_esperando(espera, fase):
    motor, remoto = poc.fixture(espera)
    remoto.cambiar("B", terminado=True)
    for minuto in range(1, 4):
        motor.paso(minuto, remoto)
    assert motor.estados["A"].fase == fase
    assert motor.estados["B"].fase == "Done"
    assert remoto.llamadas == ["A", "B"]


@pytest.mark.parametrize("fixture,causa", [
    ("lleno", "capacidad"), ("archivos", "archivos"), ("version", "version"),
    ("dependencia", "dependencia"), ("cuota", "cuota"), ("pausa", "pausa"),
    ("seguridad", "seguridad"), ("lock", "capacidad"),
])
def test_admision(fixture, causa):
    motor, remoto = poc.fixture(fixture)
    assert motor.paso(1, remoto)["B"] == causa
    assert motor.estados["B"].fase == "Ready"


@pytest.mark.parametrize("clase", ["merge", "publicar"])
def test_reinicio_tras_efecto(tmp_path, clase):
    ruta = tmp_path / "checkpoint.json"
    motor, remoto = poc.fixture("publicacion", ruta=ruta)
    remoto.interrumpir = clase
    with pytest.raises(poc.Caida):
        motor.paso(1, remoto)
    recuperado, _ = poc.fixture("publicacion", ruta=ruta)
    recuperado.paso(2, remoto)
    assert recuperado.estados["A"].fase == "WaitingPublish"
    assert recuperado.estados["A"].efecto == "A:merge-r1:publicar"
    assert remoto.duplicados == 0
    assert remoto.efectos == {"A:r1:merge", "A:merge-r1:publicar"}


def test_nuevo_head_invalida_checks_y_aprobacion():
    motor, remoto = poc.fixture("humano")
    remoto.cambiar("A", head="r2", fusion_humana="r1", aprobacion="r1")
    assert motor.paso(1, remoto)["A"] == "ci"
    assert motor.estados["A"].revision == "r2"
    assert not remoto.efectos


@pytest.mark.parametrize("estado", ["fail", "skipping", "pending"])
def test_no_fusiona_con_evidencia_insuficiente(estado):
    motor, remoto = poc.fixture("ci")
    remoto.cambiar("A", head_checks="r1", checks=(poc.check_ci(bucket=estado),))
    motor.paso(1, remoto)
    assert motor.estados["A"].fase in {"WaitingCI", "Blocked"}
    assert not remoto.efectos


def test_aprobacion_reservada_y_rechazo():
    motor, remoto = poc.fixture("humano")
    remoto.cambiar("A", aprobacion="r1")
    assert motor.paso(1, remoto)["A"] == "aprobacion"
    assert not remoto.efectos
    remoto.cambiar("A", rechazo="r1")
    motor.paso(2, remoto)
    assert motor.estados["A"].fase == "Blocked"


def test_publicacion_fallida_conserva_merge_y_reserva():
    motor, remoto = poc.fixture("version")
    motor.paso(1, remoto)
    remoto.cambiar("A", runs_publicacion=(
        poc.run_publicacion("r1"),
        poc.run_publicacion("merge-r1", event="workflow_dispatch"),
        poc.run_publicacion("merge-r1", conclusion="failure"),
    ))
    assert motor.paso(2, remoto)["B"] == "version"
    assert motor.estados["A"].fase == "Blocked"
    assert motor.estados["A"].fusionado
    assert remoto.efectos == {"A:r1:merge", "A:merge-r1:publicar"}


def test_caida_recupera_traspaso_con_verificacion(tmp_path):
    ruta = tmp_path / "checkpoint.json"
    motor, remoto = poc.fixture("ci", ruta=ruta)
    motor.paso(1, remoto)
    remoto.cambiar("B", caida=True, traspaso="r1")
    motor.paso(2, remoto)
    recuperado, _ = poc.fixture("ci", ruta=ruta)
    assert recuperado.estados["B"].fase == "RetryAt"
    remoto.limites = replace(remoto.limites, pr_efectivos_externos=1)
    assert recuperado.paso(3, remoto)["B"] == "capacidad"
    assert recuperado.estados["B"].fase == "RetryAt"
    assert recuperado.estados["B"].traspaso == "r1"
    remoto.limites = replace(remoto.limites, pr_efectivos_externos=0)
    recuperado.paso(4, remoto)
    assert recuperado.estados["B"].fase == "Running"
    assert remoto.llamadas.count("B") == 1
    assert not remoto.verificaciones.count("B")
    recuperado.paso(5, remoto)
    assert remoto.verificaciones.count("B") == 1
    assert recuperado.estados["B"].fase == "WaitingCI"
    assert remoto.pr_efectivos() == 2


def test_traspaso_de_otro_head_se_bloquea_sin_relanzar():
    motor, remoto = poc.fixture("ci")
    motor.paso(1, remoto)
    remoto.cambiar("B", caida=True, traspaso="r1")
    motor.paso(2, remoto)
    remoto.cambiar("B", head="r2")
    assert motor.paso(3, remoto)["B"] == "seguridad"
    assert motor.estados["B"].fase == "Blocked"
    assert remoto.llamadas == ["A", "B"]


def test_publicacion_de_otra_revision_no_cierra():
    motor, remoto = poc.fixture("publicacion")
    remoto.cambiar("A", sha_version="version-r1", runs_publicacion=(poc.run_publicacion("merge-r1"),))
    motor.paso(1, remoto)
    assert motor.estados["A"].fase == "WaitingPublish"
    assert motor.estados["A"].efecto == "A:version-r1:publicar"
    remoto.cambiar("A", runs_publicacion=(poc.run_publicacion("version-r1"),),
                    releases_publicacion=(("v1.0.1", "ok"),))
    motor.paso(2, remoto)
    assert motor.estados["A"].fase == "Done"


def test_run_verde_exige_release_de_la_version_esperada(tmp_path):
    ruta = tmp_path / "checkpoint.json"
    motor, remoto = poc.fixture("version", ruta=ruta)
    motor.paso(1, remoto)
    remoto.cambiar("A", runs_publicacion=(poc.run_publicacion("merge-r1"),),
                    releases_publicacion=(("v1.0.2", "ok"),))
    assert motor.paso(2, remoto) == {"A": "publicacion", "B": "version"}
    assert motor.estados["A"].fase == "WaitingPublish"
    recuperado, _ = poc.fixture("version", ruta=ruta)
    remoto.cambiar("A", version_publicacion="1.0.2",
                    releases_publicacion=(("v1.0.2", "ok"), ("v1.0.1", "fallo")))
    assert recuperado.paso(3, remoto) == {"A": "publicacion_fallida", "B": "version"}
    assert recuperado.estados["A"].fase == "Blocked"
    assert recuperado.estados["A"].fusionado


def test_ticket_nuevo_se_evalua_en_el_siguiente_sondeo_y_tras_reinicio(tmp_path):
    ruta = tmp_path / "checkpoint.json"
    motor, remoto = poc.fixture("ci", ruta=ruta)
    a, _ = remoto.items
    remoto.items = (a,)
    motor.paso(1, remoto)
    nuevo = poc.Item("ARQ-413", "repo-b", frozenset({"nuevo.py"}))
    remoto.items = (a, nuevo)
    remoto.limites = replace(remoto.limites, max_pr=1)
    assert motor.paso(2, remoto)["ARQ-413"] == "capacidad"
    assert motor.estados["ARQ-413"].fase == "Ready"
    remoto.limites = replace(remoto.limites, max_pr=2)
    motor.paso(3, remoto)
    assert motor.estados["ARQ-413"].fase == "Running"
    recuperado = poc.Reconciliador(etapas=True, ruta=ruta, inicial={a.clave: poc.Estado()})
    remoto.cambiar("ARQ-413", terminado=True)
    assert recuperado.paso(4, remoto)["ARQ-413"] == "ci"
    assert recuperado.estados["ARQ-413"].fase == "WaitingCI"
    assert remoto.llamadas.count("ARQ-413") == 1


def test_latidos_y_alerta_solo_una_vez_por_incidente():
    motor, remoto = poc.fixture("ci")
    motor.paso(1, remoto)
    remoto.cambiar("B", progreso=2)
    motor.paso(2, remoto)
    en_curso = motor.latido("B", timeout=4)
    assert en_curso.minuto == 2
    avisados = set()
    espera = motor.latido("A", timeout=4)
    assert poc.supervisar(5, espera, avisados) == ("espera_saludable", False)
    assert poc.supervisar(10, espera, avisados) == ("sondeo_atrasado", False)
    assert poc.supervisar(4, en_curso, avisados) == ("sin_sondeo", False)
    assert poc.supervisar(5, en_curso, avisados, despertar=4) == ("host_no_observable", False)
    assert poc.supervisar(5, en_curso, avisados, disponible=False) == ("host_no_observable", False)
    motor.paso(5, remoto)
    assert poc.supervisar(5, motor.latido("B", 4), avisados) == ("ejecucion_activa", False)
    motor.paso(10, remoto)
    assert poc.supervisar(10, motor.latido("B", 4), avisados,
                          limites=poc.Limites(lock=True)) == ("ejecucion_colgada", True)
    assert poc.supervisar(15, motor.latido("B", 4), avisados) == ("ejecucion_colgada", False)
    assert poc.supervisar(6, en_curso, set(), intervalo=2) == ("ejecucion_colgada", True)
    remoto.cambiar("B", terminado=True)
    motor.paso(16, remoto)
    assert motor.estados["B"].fase == "WaitingCI"


@pytest.mark.parametrize("reservado", [True, False])
def test_reintento_del_check_requerido_retiene_el_pr_y_el_merge(reservado):
    motor, remoto = poc.fixture("humano" if reservado else "ci")
    previo = poc.check_ci("revision-claude", startedAt="2026-12-30T09:00:00Z")
    nuevo = poc.check_ci("revision-claude", "pending", startedAt="2026-12-30T10:00:00Z")
    a, b = remoto.items
    remoto.items = (replace(a, checks_requeridos=("tests", "revision-claude")), b)
    remoto.limites = replace(remoto.limites, max_pr=3, pr_efectivos_externos=2)
    remoto.cambiar("A", head_checks="r1", checks=(poc.check_ci(), nuevo, previo))
    assert motor.paso(1, remoto) == {"A": "ci", "B": "capacidad"}
    assert motor.estados["A"].fase == "WaitingCI"
    assert remoto.pr_efectivos() == 3
    assert not remoto.efectos
    if not reservado:
        # Verifica que el contador detectaría una fusión errónea en este mismo punto.
        remoto.aplicar("A:r1:merge")
        assert remoto.falsos_verdes == 1
        return
    verdes = (poc.check_ci(), {**nuevo, "bucket": "pass"}, previo)
    codeql = {"name": "Analyze (python)", "workflow": "CodeQL", "bucket": "fail",
              "startedAt": "2026-12-30T10:00:00Z"}
    remoto.cambiar("A", checks=(*verdes, codeql))
    assert motor.paso(2, remoto) == {"A": "ci", "B": "capacidad"}
    assert motor.estados["A"].fase == "WaitingCI"
    assert remoto.pr_efectivos() == 3
    remoto.cambiar("A", checks=(*verdes, codeql, {**codeql, "bucket": "pass",
                                                "startedAt": "2026-12-30T11:00:00Z"}))
    assert motor.paso(3, remoto) == {"A": "aprobacion"}
    assert motor.estados["B"].fase == "Running"
    assert remoto.pr_efectivos() == 2


def test_presupuesto_ventana_5h_frena_admision():
    motor, remoto = poc.fixture("ci")
    ruta = Path(__file__).parent / "fixtures" / "arq412_consumo.jsonl"
    claude, codex = map(json.loads, ruta.read_text().splitlines())
    ahora = dt.datetime(2026, 12, 30, 12)
    consumo = [
        {**claude, "inicio": "2026-12-30T11:00:00", "coste": 3.80},
        {**claude, "inicio": "2026-12-30T03:00:00"},
        {**codex, "inicio": "2026-12-30T11:30:00"},
    ]
    presupuesto = replace(d.Presupuesto(), ventana_5h=4, descanso=0)

    def evaluar(item, minuto):
        permitido, motivo = d.cabe(d.TALLAS["talla-xs"], consumo, ahora + dt.timedelta(minutes=minuto), presupuesto)
        if not permitido:
            assert "ventana de 5 h (3.80 + 0.25 > 4.00" in motivo
        return permitido

    remoto.presupuesto = evaluar
    assert motor.paso(1, remoto)["B"] == "presupuesto"
    assert motor.estados["B"].fase == "Ready"
    assert remoto.llamadas == ["A"]
    motor.paso(301, remoto)
    assert motor.estados["B"].fase == "Running"


@pytest.mark.parametrize("limites,causa", [
    (poc.Limites(pausa=True), "pausa"), (poc.Limites(veto=True), "seguridad"),
    (poc.Limites(lock=True), "capacidad"),
])
def test_puertas_suprimen_efectos_incluso_con_ci_verde(limites, causa):
    motor, remoto = poc.fixture("publicacion")
    remoto.limites = limites
    assert motor.paso(1, remoto) == {"A": causa, "B": causa}
    assert remoto.efectos == set()
    assert motor.escrituras == 0
