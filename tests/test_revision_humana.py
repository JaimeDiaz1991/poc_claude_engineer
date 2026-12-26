"""ARQ-231: un PR que necesita a una persona se entrega con los checks y la revisión atendidos."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import despachador as d  # noqa: E402

URL = "https://github.com/o/r/pull/7"


def pr(head, pide=False):
    reviews = [{"state": "CHANGES_REQUESTED", "author": {"login": "bot"}, "commit": {"oid": head},
                "body": "arregla", "url": "u"}] if pide else []
    return {"state": "OPEN", "headRefOid": head, "reviews": reviews,
            "reviewDecision": "CHANGES_REQUESTED" if pide else ""}


@pytest.fixture
def gh(monkeypatch, tmp_path):
    """gh simulado: `pide` son los SHA con cambios pedidos y `tests` el bucket del check."""
    estado = {"head": "s0", "pide": set(), "tests": "pass", "ordenes": [], "vueltas": 0}
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    (tmp_path / ".github" / "workflows" / "revision-claude.yml").write_text("x")

    def sh_resultado(*args, **kwargs):
        estado["ordenes"].append(args)
        if args[1] == "api":
            return 0, "[]", ""
        if args[1:3] == ("pr", "view"):
            datos = pr(estado["head"], estado["head"] in estado["pide"])
            if estado.get("vieja"):
                datos["reviewDecision"] = "CHANGES_REQUESTED"
            return 0, json.dumps(datos), ""
        if args[1:3] == ("pr", "checks"):
            estado["pide"] |= estado.pop("tardia", set())
            return 0, json.dumps([
                {"name": "tests", "bucket": estado["tests"], "workflow": d._workflow_de("tests")},
                {"name": d.CHECK_REVISION, "bucket": estado["revision"].pop(0) if estado.get("revision") else "pass",
                 "workflow": d._workflow_de(d.CHECK_REVISION)}]), ""
        return 0, "", ""

    def sh(*args, **kwargs):
        estado["ordenes"].append(args)
        return estado["head"]

    def corregir(t, ruta, hallazgos, vuelta, origen):
        estado["vueltas"], estado["head"] = vuelta, f"s{vuelta}"
        return estado["head"]

    def puerta(*args):
        raise d.ErrorRevisionHumana(f"👤 Revisión humana necesaria: {URL}")

    monkeypatch.setattr(d, "sh_resultado", sh_resultado)
    monkeypatch.setattr(d, "sh", sh)
    monkeypatch.setattr(d, "corregir_con_programador", corregir)
    monkeypatch.setattr(d, "puerta_de_riesgo", puerta)
    monkeypatch.setattr(d, "hallazgos_de_pr", lambda *a: "h")
    monkeypatch.setattr(d, "registrar_discrepancia", lambda *a: None)
    monkeypatch.setattr(d, "desactivar_automerge", lambda *a: {"state": "OPEN", "autoMergeRequest": None})
    monkeypatch.setattr(d, "anotar_estado", lambda *a, **k: None)
    monkeypatch.setattr(d.time, "sleep", lambda s: None)
    estado["ruta"] = tmp_path
    return estado


def entregar(gh, error):
    t = {}
    with pytest.raises(error) as e:
        d.fusionar_y_publicar(t, gh["ruta"], "rama", URL, "1.0.0")
    assert t["pr_abierto"] == (URL, "rama")
    assert not [o for o in gh["ordenes"] if o[1:3] in (("pr", "merge"), ("pr", "close"))]
    return str(e.value)


def test_revision_aprobada(gh):
    aviso = entregar(gh, d.ErrorRevisionHumana)
    assert "en verde" in aviso and "revisión en verde" in aviso and gh["vueltas"] == 0


def test_cambios_pedidos_y_corregidos(gh):
    gh["pide"] = {"s0"}
    aviso = entregar(gh, d.ErrorRevisionHumana)
    assert "revisión en verde" in aviso and gh["vueltas"] == 1
    assert ("git", "push", "origin", "rama") in gh["ordenes"]


def test_vueltas_agotadas(gh):
    gh["pide"] = {"s0", "s1", "s2"}
    aviso = entregar(gh, d.ErrorRevisionRechaza)
    assert gh["vueltas"] == d.VUELTAS_REVISOR and "Falta" in aviso and URL in aviso


def test_checks_en_rojo(gh):
    gh["tests"] = "fail"
    aviso = entregar(gh, d.ErrorRevisionHumana)
    assert "Falta: Falló el CI" in aviso


@pytest.mark.parametrize("bucket, esperado", [("pass", "en verde"), ("fail", "en rojo: tests"),
                                              ("pending", "sin terminar: tests")])
@pytest.mark.parametrize("error, entrega", [(d.ErrorTopeSinLanzar, d.ErrorRevisionHumana),
                                            (d.ErrorSinCambios, d.ErrorSinCambios)])
def test_sin_corregir_espera_los_checks_y_dice_que_falta(gh, monkeypatch, bucket, esperado, error, entrega):
    def nada(*a):
        raise error("motivo del programador")

    gh["pide"], gh["tests"] = {"s0"}, bucket
    monkeypatch.setattr(d, "corregir_con_programador", nada)
    reloj = iter(range(0, 10**7, 600))
    monkeypatch.setattr(d.time, "monotonic", lambda: next(reloj))
    aviso = entregar(gh, entrega)
    assert [o for o in gh["ordenes"] if o[1:3] == ("pr", "checks")]
    assert esperado in aviso and "cambios pedidos, sin atender" in aviso and "motivo del programador" in aviso
    assert ("y dejar los checks en verde" in aviso) == (bucket != "pass")


def test_peticion_vieja_vigente_no_se_anuncia_en_verde(gh):
    gh["vieja"] = True
    aviso = entregar(gh, d.ErrorRevisionHumana)
    assert "Falta: GitHub mantiene" in aviso and "revisión en verde" not in aviso


def test_review_que_llega_mientras_se_leen_los_checks(gh):
    gh["tardia"] = {"s0"}
    entregar(gh, d.ErrorRevisionHumana)
    assert gh["vueltas"] == 1


def test_programador_rechaza_los_hallazgos(gh, monkeypatch):
    def nada(*a):
        raise d.ErrorSinCambios("no procede")

    gh["pide"] = {"s0"}
    monkeypatch.setattr(d, "corregir_con_programador", nada)
    aviso = entregar(gh, d.ErrorSinCambios)
    assert "no procede" in aviso and "necesita a una persona" in aviso


def test_correccion_sin_subir_bloquea(gh, monkeypatch):
    def falla(*a):
        raise RuntimeError("tests rotos")

    gh["pide"] = {"s0"}
    monkeypatch.setattr(d, "corregir_con_programador", falla)
    assert entregar(gh, RuntimeError) == "tests rotos"


def test_correccion_que_sube_el_riesgo_no_se_fusiona(gh, monkeypatch):
    fusiones = []

    def puerta(*a):
        if gh["vueltas"]:
            raise d.ErrorRevisionHumana(f"Revisión humana necesaria: {URL}")

    def fusion(*a, **k):
        fusiones.append(a)
        raise d.ErrorCambiosPedidos("cambios", "u", "arregla", "bot", "s0")

    monkeypatch.setattr(d, "puerta_de_riesgo", puerta)
    monkeypatch.setattr(d, "fusionar_con_puerta", fusion)
    monkeypatch.setattr(d, "avisador_preview", lambda *a: None)
    assert "en verde" in entregar(gh, d.ErrorRevisionHumana)
    assert len(fusiones) == 1 and gh["vueltas"] == 1


@pytest.mark.parametrize("bucket,esperado", [("pass", "en verde (tests)"), ("fail", "en rojo: tests")])
def test_vueltas_agotadas_espera_los_checks_y_dice_su_estado(gh, bucket, esperado):
    gh["pide"], gh["tests"] = {"s0", "s1", "s2"}, bucket
    aviso = entregar(gh, d.ErrorRevisionRechaza)
    assert [o for o in gh["ordenes"] if o[1:3] == ("pr", "checks")]
    assert f"Checks requeridos: {esperado}" in aviso[:600] and "Revisión: cambios pedidos" in aviso[:600]


def test_vueltas_agotadas_con_checks_pendientes_espera_a_que_terminen(gh, monkeypatch):
    def dormir(_):
        gh["tests"] = "fail"

    monkeypatch.setattr(d.time, "sleep", dormir)
    gh["pide"], gh["tests"] = {"s0", "s1", "s2"}, "pending"
    assert "en rojo: tests" in entregar(gh, d.ErrorRevisionRechaza)


def test_tope_agotado_a_media_correccion_no_se_entrega(gh, monkeypatch):
    def a_medias(*a):
        raise d.ErrorTope("agotado a medias")

    gh["pide"] = {"s0"}
    monkeypatch.setattr(d, "corregir_con_programador", a_medias)
    assert "agotado a medias" in entregar(gh, d.ErrorTope)


def test_tests_en_rojo_espera_la_revision_y_atiende_los_cambios(gh, monkeypatch):
    def checks_con_review_tardia(*args, **kwargs):
        if args[1:3] == ("pr", "checks") and gh.get("revision") == ["pass"]:
            gh["pide"] = {"s0"}  # la review llega al terminar su check, con tests ya en rojo
        return original(*args, **kwargs)

    def corregir(t, ruta, hallazgos, vuelta, origen):
        gh.update(head="s1", tests="pass", vueltas=vuelta)
        return "s1"

    original = d.sh_resultado
    monkeypatch.setattr(d, "sh_resultado", checks_con_review_tardia)
    monkeypatch.setattr(d, "corregir_con_programador", corregir)
    gh.update(tests="fail", revision=["pending", "pending", "pass"])
    aviso = entregar(gh, d.ErrorRevisionHumana)
    assert gh["vueltas"] == 1 and "revisión en verde" in aviso


@pytest.mark.parametrize("modo", ["sin_fusionar", "sin_saltos"])
def test_ci_en_rojo_no_se_abandona_con_la_revision_pendiente(gh, modo):
    gh.update(tests="fail", revision=["pending", "pending", "pass"])
    with pytest.raises(d.ErrorCI, match="revisión sin cambios pedidos"):
        d.esperar_fusion(URL, gh["ruta"], requeridos=("tests", d.CHECK_REVISION), **{modo: True})
    assert gh["revision"] == []


def test_revision_omitida_no_se_anuncia_en_verde(gh):
    gh["revision"] = ["skipping"] * 3
    assert "la revisión se omitió" in entregar(gh, d.ErrorRevisionHumana)
