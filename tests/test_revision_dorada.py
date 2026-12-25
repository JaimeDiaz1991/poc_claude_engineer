"""ARQ-257: caso dorado ARQ-247 y registro de discrepancias entre revisores."""
import json
import subprocess
import sys
from pathlib import Path
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import despachador as d  # noqa: E402
import revision_dorada as dorada  # noqa: E402

MARCADO = ("[GRAVE] despachador.py:4 — opencode queda en eq_usd y, sin coste, recibe el tope de Claude.\n\n"
           "Skills usadas: ninguna\nVeredicto: CAMBIOS NECESARIOS")


def test_el_revisor_recibe_la_checklist_y_el_caso():
    prompt = dorada.prompt_de(dorada.CASO)
    assert "nunca `0` ni el tope" in prompt
    assert 'unidad = "usd" if motor == "codex" else "eq_usd"' in prompt
    assert "docs/checklist-revision.md" in prompt


def test_interno_y_externo_apuntan_a_la_misma_checklist():
    for ruta in ("CLAUDE.md", ".claude/agents/revisor.md", ".opencode/agent/revisor.md"):
        assert "docs/checklist-revision.md" in (dorada.RAIZ / ruta).read_text(encoding="utf-8"), ruta


def test_solo_da_por_detectado_un_grave_con_cambios():
    assert dorada.fallos(MARCADO, dorada.CASO) == []
    assert dorada.fallos("[OK] todo bien\n\nVeredicto: APROBADO", dorada.CASO)
    assert dorada.fallos(MARCADO.replace("[GRAVE]", "[MEJORA]"), dorada.CASO)
    ajeno = "[GRAVE] faltan tests\n[MEJORA] opencode, eq_usd y tope\nVeredicto: CAMBIOS NECESARIOS"
    assert len(dorada.fallos(ajeno, dorada.CASO)) == 3


def test_main_distingue_detectado_no_detectado_y_error():
    def con(codigo, texto):
        return dorada.main([], ejecutar=lambda *a, **k: subprocess.CompletedProcess(a, codigo, texto, ""))
    assert (con(0, MARCADO), con(0, "Veredicto: APROBADO"), con(1, "límite")) == (0, 1, 2)


def test_registra_la_discrepancia_solo_si_el_interno_aprobo(tmp_path):
    error = d.ErrorCambiosPedidos("cambios", "https://ejemplo/review", "cuerpo", "bot", "a" * 40)
    with mock.patch.object(d, "LOGS", tmp_path), mock.patch.object(d, "log"):
        d.registrar_discrepancia({"clave": "ARQ-9", "veredicto": "CAMBIOS NECESARIOS"}, "url", error, "x")
        assert list(tmp_path.iterdir()) == []
        d.registrar_discrepancia({"clave": "ARQ-9", "veredicto": "APROBADO"}, "url", error, "opencode en eq_usd")
    registro = json.loads((tmp_path / "discrepancias-revision.jsonl").read_text(encoding="utf-8"))
    assert (registro["clave"], registro["hallazgos"], registro["head"]) == ("ARQ-9", "opencode en eq_usd", "a" * 40)


def test_fusionar_con_revision_registra_la_primera_peticion(tmp_path):
    error = d.ErrorCambiosPedidos("cambios", "url-review", "cuerpo", "bot", "a" * 40)
    with mock.patch.object(d, "sh", return_value="a" * 40), mock.patch.object(d, "log"), \
            mock.patch.object(d, "fusionar_con_puerta", side_effect=error), \
            mock.patch.object(d, "hallazgos_de_pr", return_value="fallo"), \
            mock.patch.object(d, "corregir_con_programador", side_effect=RuntimeError("fin")), \
            mock.patch.object(d, "registrar_discrepancia") as registrar:
        try:
            d.fusionar_con_revision({"veredicto": "APROBADO"}, tmp_path, "rama", "url")
        except RuntimeError:
            pass
    registrar.assert_called_once_with(mock.ANY, "url", error, "fallo")


def test_anota_una_vez_los_pr_que_esperan_a_una_persona(tmp_path):
    review = {"state": "CHANGES_REQUESTED", "body": "opencode en eq_usd", "author": {"login": "bot"}}
    prs = [{"url": "https://ejemplo/pull/1", "title": "ARQ-9: x", "reviews": [review],
            "body": "Veredicto del revisor: APROBADO\r\n"},
           {"url": "https://ejemplo/pull/2", "title": "ARQ-8: y", "reviews": [review],
            "body": "Veredicto del revisor: CAMBIOS NECESARIOS"}]
    with mock.patch.object(d, "LOGS", tmp_path), mock.patch.object(d, "log"), \
            mock.patch.object(d, "TODOS_LOS_PROYECTOS", {"ARQ": mock.Mock(repo=tmp_path)}), \
            mock.patch.object(d, "sh_resultado", return_value=(0, json.dumps(prs), "")), \
            mock.patch.object(d, "hallazgos_de_pr", return_value="opencode en eq_usd"):
        d.revisar_discrepancias()
        d.revisar_discrepancias()
    lineas = (tmp_path / "discrepancias-revision.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(linea)["clave"] for linea in lineas] == ["ARQ-9"]


def test_registra_la_discrepancia_en_el_camino_opencode(tmp_path):
    error = d.ErrorCambiosPedidos("cambios", "rev", "opencode en eq_usd", "bot", "a" * 40)
    with mock.patch.object(d, "LOGS", tmp_path), mock.patch.object(d, "log"), \
            mock.patch.object(d, "fusionar_con_puerta", side_effect=error), \
            mock.patch.object(d, "hallazgos_de_pr", side_effect=RuntimeError("sin gh")), \
            mock.patch.object(d, "puerta_de_riesgo"), pytest.raises(d.ErrorCambiosPedidos):
        d.publicar_pr_opencode({"clave": "ARQ-9", "revision_local": ("APROBADO", "")}, tmp_path, "rama", "1.0.0", "url", "a" * 40)
    registro = json.loads((tmp_path / "discrepancias-revision.jsonl").read_text(encoding="utf-8"))
    assert registro["clave"] == "ARQ-9" and "eq_usd" in registro["hallazgos"]
