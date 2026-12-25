"""ARQ-156: estado por ticket (LOGS/<CLAVE>.estado.json)."""

import datetime as dt
import json
import threading
from pathlib import Path

import pytest

import despachador as d
import estado_ticket


def leer(logs: Path, clave: str = "ARQ-1") -> dict:
    return json.loads((logs / f"{clave}.estado.json").read_text())


@pytest.fixture
def logs(tmp_path, monkeypatch):
    monkeypatch.setattr(d, "LOGS", tmp_path)
    return tmp_path


def test_campos_y_hora_limite(tmp_path):
    estado_ticket.anotar(tmp_path, {"clave": "ARQ-1"}, "agente", "lanzado", timeout_s=60)
    e = leer(tmp_path)
    assert set(e) == {"fase", "desde", "detalle", "pr", "vuelta", "timeout", "motivo"}
    assert (e["fase"], e["vuelta"], e["pr"], e["motivo"]) == ("agente", 0, None, None)
    desde, limite = (dt.datetime.fromisoformat(e[k]) for k in ("desde", "timeout"))
    assert desde.tzinfo and limite - desde == dt.timedelta(seconds=60)


def test_desde_se_conserva_solo_si_no_cambia_la_fase(tmp_path, monkeypatch):
    horas = iter(dt.datetime(2026, 1, 1, h, tzinfo=dt.timezone.utc) for h in range(5))
    monkeypatch.setattr(estado_ticket, "_ahora", lambda: next(horas))
    t = {"clave": "ARQ-1"}
    vistos = []
    for fase in ("ci", "ci", "revision"):
        estado_ticket.anotar(tmp_path, t, fase, "x", timeout_s=60)
        vistos.append((leer(tmp_path)["desde"], leer(tmp_path)["timeout"]))
    assert vistos[0] == vistos[1] != vistos[2]


def test_fallo_de_escritura_se_registra_y_no_deja_temporales(tmp_path, monkeypatch):
    def falla(*a):
        raise OSError("disco lleno")

    monkeypatch.setattr(estado_ticket.os, "replace", falla)
    avisos = []
    estado_ticket.anotar(tmp_path, {"clave": "ARQ-1"}, "pr", "x", log=avisos.append)
    assert "disco lleno" in avisos[0]
    assert list(tmp_path.iterdir()) == []


def test_sin_clave_no_hace_nada(tmp_path):
    estado_ticket.anotar(tmp_path, {}, "pr", "x")
    assert list(tmp_path.iterdir()) == []


def test_lector_concurrente_siempre_ve_json_completo(tmp_path):
    t = {"clave": "ARQ-1"}
    estado_ticket.anotar(tmp_path, t, "ci", "0")
    fin, errores = threading.Event(), []

    def lector():
        while not fin.is_set():
            try:
                leer(tmp_path)["fase"]
            except Exception as e:  # pragma: no cover
                errores.append(e)

    hilo = threading.Thread(target=lector)
    hilo.start()
    for i in range(200):
        estado_ticket.anotar(tmp_path, t, "ci", str(i) * 50)
    fin.set()
    hilo.join()
    assert errores == []


def test_motivo_saneado_en_una_linea_y_acotado(tmp_path):
    motivo = f"token=abc123 en {Path.home()}/x\nde alguien@example.com " + "palabra " * 100
    estado_ticket.anotar(tmp_path, {"clave": "ARQ-1"}, "bloqueado", "x", motivo=motivo)
    m = leer(tmp_path)["motivo"]
    assert "abc123" not in m and "@" not in m and str(Path.home()) not in m
    assert "~/x" in m and "\n" not in m and len(m) <= 300


def test_correccion_de_tests_y_de_revision_con_vuelta_y_motivo(logs, tmp_path, monkeypatch):
    vistos = []
    shas = iter(["a", "b", "b", "c"])
    resultado = tmp_path / "r.json"
    monkeypatch.setattr(d, "ruta_resultado", lambda *a: resultado)
    monkeypatch.setattr(d, "tope_restante", lambda *a: 5.0)
    monkeypatch.setattr(d, "leer_consumo", lambda *a: [])
    monkeypatch.setattr(d, "comentar_info", lambda *a: None)
    monkeypatch.setattr(d, "guia_factoria", lambda *a: "")
    monkeypatch.setattr(d, "normas_de_consumo", lambda *a: "")
    monkeypatch.setattr(d, "prompt_hallazgos", lambda *a: "")
    t = {"clave": "ARQ-1", "motor": "claude", "url_pr": "https://github.com/a/b/pull/1"}

    def lanzar(*a, **k):
        vistos.append(leer(logs))
        resultado.write_text("{}")

    def verificar_fn(_ruta):
        vistos.append(leer(logs))

    for vuelta, origen in ((1, "tests"), (2, "revisión")):
        d.corregir_con_programador(t, tmp_path, "falla x", vuelta, origen, lanzar=lanzar,
                                   verificar_fn=verificar_fn, correr=lambda *a, **k: next(shas))
    assert [(e["fase"], e["vuelta"], e["motivo"]) for e in vistos] == [
        ("agente", 1, "tests: falla x"), ("verificacion", 1, "tests: falla x"),
        ("agente", 2, "revisión: falla x"), ("verificacion", 2, "revisión: falla x")]
    assert all(e["pr"] == t["url_pr"] for e in vistos)


def test_fases_segun_los_checks(logs):
    t, fases, originales = {"clave": "ARQ-1"}, [], []
    aviso = d._aviso_de_fase(t, ("tests", d.CHECK_REVISION), originales.append)

    def check(nombre, bucket):
        return {"name": nombre, "bucket": bucket, "workflow": d._workflow_de(nombre)}

    for tests, revision in (("pending", "pending"), ("pass", "pending"), ("pass", "pass")):
        aviso([check("tests", tests), check(d.CHECK_REVISION, revision)])
        fases.append(leer(logs)["fase"])
    aviso()  # salida sin checks leídos: no cambia la fase y llama al aviso original
    assert fases == ["ci", "revision", "fusion"]
    assert leer(logs)["fase"] == "fusion" and len(originales) == 4 and originales[-1] is None


def test_publicar_anota_pr_y_luego_ci_con_la_url(logs, tmp_path, monkeypatch):
    url, vistos = "https://github.com/a/b/pull/7", []
    (tmp_path / "VERSION").write_text("1.0.0\n")

    def sh(*a, **k):
        if a[:3] == ("gh", "pr", "create"):
            vistos.append(leer(logs))
            return url
        return "sha"

    def fusionar(*a, **k):
        vistos.append(leer(logs))
        return "sha"

    monkeypatch.setattr(d, "sh", sh)
    monkeypatch.setattr(d, "integrar_main", lambda *a: None)
    monkeypatch.setattr(d, "puerta_de_riesgo", lambda *a: None)
    monkeypatch.setattr(d, "avisador_preview", lambda *a: None)
    monkeypatch.setattr(d, "fusionar_con_puerta", fusionar)
    monkeypatch.setattr(d, "_publicar_lo_fusionado", lambda *a: None)
    t = {"clave": "ARQ-1", "tipo": "Tarea", "resumen": "r"}
    d.publicar(t, tmp_path, "rama", {})
    assert [(e["fase"], e["pr"]) for e in vistos] == [("pr", None), ("ci", url)]


def test_ticket_completo_termina_en_hecho(logs, monkeypatch):
    previa = {"etapa": "en_pr", "pr_url": "https://github.com/a/b/pull/3", "despliegue": "v1.2.0"}
    monkeypatch.setattr(d, "preflight_ticket_motor", lambda *a, **k: None)
    monkeypatch.setattr(d, "reclamar_seguro", lambda t: True)
    monkeypatch.setattr(d, "_traza_iniciar", lambda t: previa)
    monkeypatch.setattr(d.traza_ticket, "debe_saltar", lambda *a: True)
    for nombre in ("anotar_presupuesto", "_marca", "cerrar_en_jira", "_traza", "_traza_coste",
                   "anotar_resultado", "anotar_coste_real", "_cerrar_gasto"):
        monkeypatch.setattr(d, nombre, lambda *a, **k: None)
    t = {"clave": "ARQ-1", "talla": d.TALLAS["talla-m"]}
    d.procesar_ticket(t, type("C", (), {"modelo": "m", "tallas": {}})(), [])
    e = leer(logs)
    assert (e["fase"], e["pr"], e["motivo"]) == ("hecho", previa["pr_url"], None)


@pytest.mark.parametrize("final, motivo", [
    (lambda: d.bloquear({"clave": "ARQ-1"}, "se rompió", Path("x.log")), "se rompió"),
    (lambda: d.esperar_humano({"clave": "ARQ-1"}, "mira el PR"), "mira el PR"),
    (lambda: d.devolver_por_red({"clave": "ARQ-1"}, "sin red", Path("x.log")), "sin red"),
    (lambda: d.descartar_opencode({"clave": "ARQ-1"}, "no pudo"), "no pudo"),
], ids=["bloquear", "revision", "red", "opencode"])
def test_finales_bloqueados_con_motivo(logs, monkeypatch, final, motivo):
    monkeypatch.setattr(d, "jira", lambda *a, **k: "")
    monkeypatch.setattr(d, "comentar", lambda *a, **k: None)
    monkeypatch.setattr(d, "descripcion_log", lambda *a: "")
    final()
    e = leer(logs)
    assert (e["fase"], e["motivo"], e["timeout"]) == ("bloqueado", motivo, None)


def test_el_limite_de_fusion_no_se_mueve_al_cambiar_de_fase(logs, monkeypatch):
    horas = iter(dt.datetime(2026, 1, 1, h, tzinfo=dt.timezone.utc) for h in range(5))
    monkeypatch.setattr(estado_ticket, "_ahora", lambda: next(horas))
    t = {"clave": "ARQ-1"}
    d._anotar_espera_fusion(t)
    inicial = leer(logs)
    aviso = d._aviso_de_fase(t, ("tests", d.CHECK_REVISION))
    aviso([{"name": "tests", "bucket": "pass", "workflow": d._workflow_de("tests")}])
    despues = leer(logs)
    assert despues["fase"] == "revision" and despues["desde"] != inicial["desde"]
    assert despues["timeout"] == inicial["timeout"]


def test_publicar_lo_fusionado_anota_publicacion(logs, tmp_path, monkeypatch):
    vistos = []
    monkeypatch.setattr(d, "publica_en_actions", lambda ruta: True)
    monkeypatch.setattr(d, "git_fetch", lambda *a, **k: "")
    monkeypatch.setattr(d, "sh", lambda *a, **k: "")

    def esperar(*a, **k):
        vistos.append(leer(logs))
        raise d.ErrorPublicacion("corto aquí")

    monkeypatch.setattr(d, "esperar_publicacion", esperar)
    with pytest.raises(d.ErrorPublicacion):
        d._publicar_lo_fusionado({"clave": "ARQ-1"}, tmp_path, "rama", "1.0.1", "url", "sha")
    assert vistos[0]["fase"] == "publicacion" and vistos[0]["timeout"]


def test_vuelta_previa(tmp_path):
    assert estado_ticket.vuelta_previa(tmp_path, "ARQ-1") == 0
    estado_ticket.anotar(tmp_path, {"clave": "ARQ-1", "vueltas": 2}, "ci", "x")
    assert estado_ticket.vuelta_previa(tmp_path, "ARQ-1") == 2
