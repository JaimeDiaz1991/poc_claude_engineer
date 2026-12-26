"""Tests ARQ-161: la puerta de fusión espera a los mismos checks que exige la ruleset (tests, a11y, revision-claude).

Sin red: `gh` se sustituye por un ejecutor simulado.
"""

import json
import re
import unittest
from pathlib import Path
from unittest import mock

from scripts import atender_pr
from tests import test_despachador as td
from tests.test_revision_pr import EjecutorRevision, review, vista, URL_PR, SHA_HEAD

d = td.d
TRES = ("tests", "a11y", "revision-claude")
WF_REVISION = "Revisión Claude"
LINK_RUN = "https://github.com/dueno/repo/actions/runs/123/job/456"


def chk(nombre, bucket, workflow=None, inicio="2026-12-01T10:00:00Z", link=LINK_RUN):
    workflow = workflow or (WF_REVISION if nombre == "revision-claude" else "Tests")
    return {"name": nombre, "bucket": bucket, "state": bucket.upper(), "link": link,
            "workflow": workflow, "startedAt": inicio}


def tanda(rev="pass", a11y="pass", tests="pass", inicio="2026-12-01T10:00:00Z"):
    return td.checks_json(chk("tests", tests), chk("a11y", a11y), chk("revision-claude", rev, inicio=inicio))


class TestPuertaDelReutilizable(unittest.TestCase):
    """ARQ-255: proyectos que llaman al workflow de revisión."""

    def clasificar(self, anidado, puerta=None):
        checks = [chk("revision / revision-claude", anidado, workflow=WF_REVISION)]
        if puerta:
            checks.append(chk("revision-claude", puerta))
        return d.clasificar_checks(checks, ("revision-claude",))

    def test_sin_puerta_todavia_es_pendiente_y_no_ausente(self):
        for anidado in ("pending", "pass", "fail"):
            estado, problemas = self.clasificar(anidado)
            self.assertEqual((estado, problemas[0]["bucket"]), ("pendiente", "pending"))

    def test_puerta_roja_segun_la_revision(self):
        self.assertEqual(self.clasificar("cancel", "fail")[0], "pendiente")
        self.assertEqual(self.clasificar("pending", "fail")[0], "pendiente")
        self.assertEqual(self.clasificar("fail", "fail")[0], "fallo")
        self.assertEqual(self.clasificar("pass", "pass")[0], "ok")


class TestClasificarPorWorkflow(unittest.TestCase):
    def test_revision_claude_cancelado_es_pendiente(self):
        self.assertEqual(d.clasificar_checks([chk("revision-claude", "cancel")], ("revision-claude",))[0],
                         "pendiente")

    def test_revision_claude_fail_es_fallo(self):
        self.assertEqual(d.clasificar_checks([chk("revision-claude", "fail")], ("revision-claude",))[0], "fallo")

    def test_homonimo_de_otro_workflow_se_ignora(self):
        falso = chk("revision-claude", "pass", workflow="Otro")
        self.assertEqual(d.clasificar_checks([falso], ("revision-claude",))[0], "pendiente")

    def test_tests_sigue_filtrado_por_su_workflow(self):
        self.assertEqual(d.clasificar_checks([chk("tests", "pass", workflow="Otro")], ("tests",))[0], "pendiente")

    def test_a11y_en_rojo_o_cancelado_es_fallo(self):
        for bucket in ("fail", "cancel"):
            self.assertEqual(d.clasificar_checks([chk("a11y", bucket)], ("a11y",))[0], "fallo")

    def test_check_desconocido_sin_filtro(self):
        self.assertEqual(d.clasificar_checks([chk("lint", "pass", workflow="Cualquiera")], ("lint",)), ("ok", []))

    def test_los_tres_en_verde(self):
        checks = json.loads(tanda()[1])
        self.assertEqual(d.clasificar_checks(checks, TRES), ("ok", []))


class TestEsperarFusionRevisionExterna(unittest.TestCase):
    def esperar(self, ej, reloj=None):
        reloj = reloj or td.Reloj()
        return d.esperar_fusion(URL_PR, Path("/x"), ejecutar=ej, dormir=reloj.dormir, reloj=reloj,
                                requeridos=TRES), reloj

    def reruns(self, ej):
        return ej.comandos("gh", "run", "rerun")

    def test_caso1_failure_con_review_de_cambios_va_por_cambios_pedidos(self):
        ej = EjecutorRevision([vista()], respuestas_checks=[tanda(rev="fail")])
        with self.assertRaises(d.ErrorCambiosPedidos) as cm:
            self.esperar(ej)
        self.assertNotIsInstance(cm.exception, d.ErrorCI)
        self.assertEqual(self.reruns(ej), [])

    def test_caso1_via_fusionar_con_puerta_no_cierra_el_pr(self):
        ej = EjecutorRevision([vista()], respuestas_checks=[tanda(rev="fail")])
        ordenadas = []

        def ejecutar(*a, cwd=None, timeout=None):
            ordenadas.append(a)
            return ej(*a, cwd=cwd, timeout=timeout)
        reloj = td.Reloj()
        with mock.patch.object(d, "sh_resultado", ejecutar), mock.patch.object(d.time, "sleep", reloj.dormir), \
                mock.patch.object(d.time, "monotonic", reloj):
            with self.assertRaises(d.ErrorCambiosPedidos):
                d.fusionar_con_puerta(URL_PR, Path("/x"), SHA_HEAD, "ARQ-9-algo")
        self.assertEqual([a for a in ordenadas if a[:3] == ("gh", "pr", "close")], [])
        self.assertEqual([a for a in ordenadas if a[:3] == ("gh", "run", "rerun")], [])

    def test_caso2_failure_sin_review_relanza_una_vez_y_sigue(self):
        sin_review = vista(decision="", reviews=[])
        fusionado = vista(estado="MERGED", decision="", reviews=[])
        ej = EjecutorRevision([sin_review, sin_review, fusionado], respuestas_checks=[
            tanda(rev="fail"), tanda(rev="pending", inicio="2026-12-01T10:05:00Z"),
            tanda(rev="pass", inicio="2026-12-01T10:05:00Z")])
        sha, _ = self.esperar(ej)
        self.assertEqual(sha, td.SHA_MERGE)
        self.assertEqual(self.reruns(ej), [("gh", "run", "rerun", "123", "--failed")])

    def test_caso2_el_fallo_viejo_tras_el_rerun_no_cuenta_como_segundo(self):
        sin_review = vista(decision="", reviews=[])
        fusionado = vista(estado="MERGED", decision="", reviews=[])
        ej = EjecutorRevision([sin_review, sin_review, sin_review, fusionado], respuestas_checks=[
            tanda(rev="fail"), tanda(rev="fail"),  # aún se ve el intento viejo
            tanda(rev="pass", inicio="2026-12-01T10:05:00Z")])
        sha, _ = self.esperar(ej)
        self.assertEqual(sha, td.SHA_MERGE)
        self.assertEqual(len(self.reruns(ej)), 1)

    def test_caso3_segundo_failure_sin_review_es_error_de_fusion_con_enlace(self):
        sin_review = vista(decision="", reviews=[])
        ej = EjecutorRevision([sin_review], respuestas_checks=[
            tanda(rev="fail"), tanda(rev="fail", inicio="2026-12-01T10:05:00Z")])
        with self.assertRaises(d.ErrorFusion) as cm:
            self.esperar(ej)
        self.assertNotIsInstance(cm.exception, d.ErrorCI)
        self.assertIn("la revisión externa falló sin revisar", str(cm.exception))
        self.assertIn(LINK_RUN, str(cm.exception))
        self.assertNotIn("Actions", str(cm.exception))
        self.assertEqual(len(self.reruns(ej)), 1)

    def test_caso3_si_el_rerun_no_se_puede_lanzar_cuenta_como_segundo_fallo(self):
        sin_review = vista(decision="", reviews=[])
        ej = EjecutorRevision([sin_review], respuestas_checks=[tanda(rev="fail")],
                              respuestas={("gh", "run", "rerun"): (1, "", "boom")})
        with self.assertRaisesRegex(d.ErrorFusion, "falló sin revisar"):
            self.esperar(ej)

    def test_caso3_sin_id_de_run_no_hay_rerun(self):
        sin_review = vista(decision="", reviews=[])
        ej = EjecutorRevision([sin_review], respuestas_checks=[
            td.checks_json(chk("tests", "pass"), chk("a11y", "pass"), chk("revision-claude", "fail", link=""))])
        with self.assertRaisesRegex(d.ErrorFusion, "falló sin revisar"):
            self.esperar(ej)
        self.assertEqual(self.reruns(ej), [])

    def test_caso4_a11y_en_rojo_es_error_ci_inmediato_con_enlace(self):
        sin_review = vista(decision="", reviews=[])
        ej = EjecutorRevision([sin_review], respuestas_checks=[tanda(a11y="fail")])
        with self.assertRaises(d.ErrorCI) as cm:
            _, reloj = self.esperar(ej)
        self.assertIn(LINK_RUN, str(cm.exception))
        self.assertIn("a11y", str(cm.exception))
        self.assertEqual(self.reruns(ej), [])

    def test_caso4_no_duerme(self):
        reloj = td.Reloj()
        ej = EjecutorRevision([vista(decision="", reviews=[])], respuestas_checks=[tanda(a11y="fail")])
        with self.assertRaises(d.ErrorCI):
            self.esperar(ej, reloj)
        self.assertEqual(reloj.t, 0)

    def test_a11y_y_revision_fallando_a_la_vez_es_ci_sin_rerun(self):
        ej = EjecutorRevision([vista(decision="", reviews=[])], respuestas_checks=[tanda(a11y="fail", rev="fail")])
        with self.assertRaises(d.ErrorCI):
            self.esperar(ej)
        self.assertEqual(self.reruns(ej), [])

    def test_revision_cancelada_espera_sin_fallar(self):
        fusionado = vista(estado="MERGED", decision="", reviews=[])
        ej = EjecutorRevision([vista(decision="", reviews=[]), fusionado], respuestas_checks=[
            tanda(rev="cancel"), tanda(rev="pass")])
        self.assertEqual(self.esperar(ej)[0], td.SHA_MERGE)
        self.assertEqual(self.reruns(ej), [])


class TestEsperarFusionConflicto(unittest.TestCase):
    """ARQ-145: un PR en conflicto con main no se espera hasta el tiempo máximo."""

    @staticmethod
    def pr(estado="OPEN", **extra):
        return {**vista(estado, decision="", reviews=[]), **extra}

    def esperar(self, vistas, checks=None):
        ej = EjecutorRevision(vistas, respuestas_checks=[checks or tanda(tests="pending")])
        reloj = td.Reloj()
        try:
            return d.esperar_fusion(URL_PR, Path("/x"), ejecutar=ej, dormir=reloj.dormir, reloj=reloj,
                                    requeridos=TRES), reloj, ej
        except d.ErrorFusion as e:
            return e, reloj, ej

    def assert_conflicto_al_segundo_sondeo(self, resultado, reloj, ej):
        self.assertIsInstance(resultado, d.ErrorFusion)
        self.assertIn("PR en conflicto con main", str(resultado))
        self.assertIn(URL_PR, str(resultado))
        self.assertEqual(len(ej.comandos("gh", "pr", "view")), 2)
        self.assertEqual(reloj(), d.INTERVALO_SONDEO)

    def test_conflicting_dos_sondeos_no_espera_al_timeout(self):
        self.assert_conflicto_al_segundo_sondeo(*self.esperar([self.pr(mergeable="CONFLICTING")] * 2))

    def test_dirty_dos_sondeos(self):
        self.assert_conflicto_al_segundo_sondeo(*self.esperar([self.pr(mergeStateStatus="DIRTY")] * 2))

    def test_sin_el_check_requerido_el_motivo_es_el_conflicto(self):
        self.assert_conflicto_al_segundo_sondeo(
            *self.esperar([self.pr(mergeable="CONFLICTING")] * 2, checks=td.checks_json()))

    def test_un_conflicto_aislado_reinicia_la_cuenta(self):
        vistas = [self.pr(mergeable="CONFLICTING"), self.pr(mergeable="UNKNOWN"),
                  self.pr(mergeable="CONFLICTING"), self.pr(mergeable="MERGEABLE"), self.pr("MERGED")]
        self.assertEqual(self.esperar(vistas)[0], td.SHA_MERGE)

    def test_el_sondeo_pide_los_campos_de_conflicto(self):
        campos = d.CAMPOS_PR.split(",")
        self.assertIn("mergeable", campos)
        self.assertIn("mergeStateStatus", campos)


class TestRequeridosEnFusionarConPuerta(td.BasePublicar, unittest.TestCase):
    def requeridos_usados(self, reglas):
        visto = {}

        def falso(url, cwd, **kw):
            visto["req"] = kw.get("requeridos")
            return td.SHA_MERGE
        ej = td.EjecutorFalso(["OPEN"], [td.checks_json(td.check("pass"))], reglas=reglas)
        with mock.patch.object(d, "sh_resultado", ej), mock.patch.object(d, "esperar_fusion", falso):
            d.fusionar_con_puerta(URL_PR, self.ruta, SHA_HEAD, "ARQ-9-algo")
        return tuple(visto["req"])

    @staticmethod
    def reglas(*contextos):
        return (0, json.dumps([{"type": "required_status_checks", "parameters": {
            "required_status_checks": [{"context": c} for c in contextos]}}]), "")

    def test_ruleset_con_los_tres(self):
        req = self.requeridos_usados(self.reglas("tests", "a11y", "revision-claude"))
        self.assertEqual(req[0], "tests")
        self.assertEqual(set(req), set(TRES))
        self.assertEqual(len(req), 3)

    def test_ruleset_solo_tests(self):
        self.assertEqual(self.requeridos_usados(td.REGLAS_CON_TESTS), ("tests",))

    def test_sin_ruleset(self):
        self.assertEqual(self.requeridos_usados(td.SIN_REGLAS), ("tests",))

    def test_reglas_ilegibles(self):
        self.assertEqual(self.requeridos_usados((1, "", "boom")), ("tests",))


if __name__ == "__main__":
    unittest.main()


def test_revision_anidada_en_rojo_no_cuenta_como_otro_fallo(monkeypatch, tmp_path):
    """ARQ-255: con el llamador hay dos rojos (job llamado y puerta) y es un solo fallo de revisión."""
    link = "https://github.com/o/r/actions/runs/7/job/1"
    checks = [{"name": n, "bucket": "fail", "workflow": "Revisión Claude", "link": link}
              for n in ("revision / revision-claude", "revision-claude")]
    assert [c["name"] for c in atender_pr.rojos_de(d, checks, ["revision-claude"])] == ["revision-claude"]

    def sh(*args, **kw):
        salida = json.dumps(checks) if "checks" in args else "API Error: 429 rate limit"
        return 0, salida, ""

    monkeypatch.setattr(d, "sh_resultado", sh)
    monkeypatch.setattr(d, "_LOG_SIN_CUOTA", re.compile("429"))
    assert d._fallo_por_cuota("https://x/pull/2", tmp_path) is True
