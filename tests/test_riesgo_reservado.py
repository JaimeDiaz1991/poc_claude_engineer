"""ARQ-321: rutas reservadas y permiso de fusión automática."""
import unittest
from unittest import mock

import pytest

from tests import test_despachador as td
import config_proyecto as cp
import despachador as d
import riesgo

PERMISO = {"fusion_automatica": True}


@pytest.mark.parametrize("ruta", [
    ".github/workflows/ci.yml", ".claude/agents/revisor.md", ".codex/config.toml", ".opencode/agent/a.md",
    "opencode.json", "FACTORY_RULES.md", "MISSION.md", "docs/misiones/BOLO.md", "config/proyecto.json",
    "CLAUDE.md", "AGENTS.md", "web/CLAUDE.md", "web/AGENTS.md", ".env", "api/secretos.py", "a/credentials.json",
    "a/x.pem", "a/x.key", "scripts/permisos.py", "a/permissions.json", "scripts/riesgo.py", "tests/test_riesgo.py",
    "tests/test_riesgo_reservado.py", "tests/test_puerta_checks.py", "scripts/validador.py",
    "tests/test_validador.py", "scripts/config_proyecto.py", "tests/conftest.py", "pytest.ini", "tox.ini",
    "setup.cfg", "x/wrangler.jsonc", "scripts/publicar.sh", "scripts/publish.sh", "scripts/gasto.py",
    "a/tarifas.py", "a/topes.py", "scripts/costes.py", "a/presupuesto.py", "scripts/sacos.py",
    "scripts/config_despachador.py", "scripts/rrss.py", "redaccion/w.js", "a/instagram.js", "package.json",
    "package-lock.json", "requirements-dev.txt", "pyproject.toml", "uv.lock", "yarn.lock", "pnpm-lock.yaml",
    "poetry.lock", "Pipfile", "db/migrations/1.py", "db/x.sql", "web/storage.js", "web/almacen.js",
    "scripts/despachador.py", "scripts/revision_opencode.py", "scripts/revisar_claude.py", "scripts/acciones_oficina.py", "scripts/alta_proyecto.py", "a/borrar_datos.py", "a/purga.py", "a/delete_users.py"])
def test_ruta_reservada(ruta):
    nivel, motivos = riesgo.clasificar([(ruta, 1)], "S", "ok", "APROBADO", PERMISO)
    assert nivel == "reservado" and motivos[0].startswith("reservado (")
    assert riesgo.decidir(nivel, 3, True, [])[0] is False


def test_rutas_del_proyecto_tambien_reservan():
    assert riesgo.clasificar([("app.py", 1)], "S", "ok", "APROBADO",
                             {**PERMISO, "rutas_altas": ("app.*",)})[0] == "reservado"


def test_sin_permiso_no_hay_clase_reservada():
    assert riesgo.clasificar([("config/x.json", 1)])[0] == "alto"


@pytest.mark.parametrize("args,motivo", [
    (([], "APROBADO", True), "leer el diff"), (([("a.py", 601)], "APROBADO", True), "muy grande"),
    (([("a.py", 1)], "", True), "revisor interno"), (([("a.py", 1)], "CAMBIOS NECESARIOS", True), "revisor interno"),
    (([("a.py", 1)], "APROBADO", False), "validación")])
def test_cada_comprobacion_que_falta_espera_a_una_persona(args, motivo):
    faltan = riesgo.impedimentos(*args)
    auto, por_que = riesgo.decidir("alto", 2, args[2], faltan)
    assert not auto and motivo in por_que


@pytest.mark.parametrize("nivel", ["medio", "alto"])
def test_con_todo_se_fusiona(nivel):
    assert riesgo.decidir(nivel, 2, True, [])[0]
    assert not riesgo.decidir(nivel, 1, True, [])[0]


def test_config_apagado_por_defecto_y_solo_en_arq():
    proyectos = {p.clave: p for p in cp.cargar(d.RAIZ_DESPACHADOR / "config" / "proyecto.json").proyectos}
    assert proyectos["ARQ"].fusion_automatica and not proyectos["BOLO"].fusion_automatica
    assert cp.DatosProyecto("X", ".").fusion_automatica is False


class TestPuertaConPermiso(td.BasePublicar, unittest.TestCase):
    def lanzar(self, checks, validacion="ok", estados=("OPEN",)):
        self.diff = "1\t0\tscripts/otro.py\0"
        self.ticket["validacion"] = validacion
        ej = td.EjecutorFalso(list(estados), [td.checks_json(*checks)])
        proyecto = d.Proyecto("ARQ", self.ruta, "", autonomia=2, fusion_automatica=True)
        with mock.patch.dict(d.TODOS_LOS_PROYECTOS, {"ARQ": proyecto}), \
                mock.patch.object(d, "publicar_validacion"), mock.patch.object(d, "validar_contra_preview"), \
                mock.patch.object(d, "_publicar_lo_fusionado"):
            return self.publicar(ej)

    def revision(self, bucket):
        return {**td.check(bucket), "name": "revision-claude", "workflow": "Revisión Claude"}

    def comprobar_espera(self, checks, **kw):
        with self.assertRaises(d.ErrorRevisionHumana):
            self.lanzar(checks, **kw)
        self.assertEqual((self.merges(), self.borrados_remotos()), ([], []))
        # el único cierre admisible es el de ARQ-124, que reabre el PR al momento
        reabiertos = [a for a in self.orden if a[:3] == ("gh", "pr", "reopen")]
        self.assertEqual(len(self.cierres()), len(reabiertos))

    def test_todo_en_verde_fusiona_el_despachador_sin_auto(self):
        self.lanzar([td.check("pass"), self.revision("pass")], estados=("OPEN", "OPEN", "MERGED"))
        self.assertEqual(len(self.merges()), 1)
        self.assertNotIn("--auto", self.merges()[0])
        self.assertTrue(any(a[:3] == ("gh", "pr", "comment") and "Puerta de riesgo" in a[5] for a in self.orden))

    def test_tests_en_rojo(self):
        self.comprobar_espera([td.check("fail"), self.revision("pass")])

    def test_sin_revision_claude(self):
        self.comprobar_espera([td.check("pass")])

    def test_revision_claude_en_rojo_u_omitida(self):
        for bucket in ("fail", "skipping"):
            self.orden = []
            (self.ruta / "VERSION").write_text("1.1.0\n")
            self.comprobar_espera([td.check("pass"), self.revision(bucket)])

    def test_validacion_no_ok(self):
        self.comprobar_espera([td.check("pass"), self.revision("pass")], validacion="error")


@pytest.mark.parametrize("numstat,nivel", [
    ("0\t40\tdata/bands/supersubmarina.json\0", "reservado"),
    ("3\t1\tdata/bands/supersubmarina.json\0", "reservado"),
    ("-\t-\tdata/fotos.bin\0", "reservado"),
    ("40\t0\tdata/bands/supersubmarina.json\0", "bajo")])
def test_borrar_datos_esta_reservado(numstat, nivel):
    politica = {**PERMISO, "borrados": riesgo.parsear_borrados(numstat)}
    assert riesgo.clasificar(riesgo.parsear_numstat(numstat), "S", "ok", "APROBADO", politica)[0] == nivel


def test_sin_saber_que_se_borra_los_datos_quedan_reservados():
    assert riesgo.clasificar([("data/bands/supersubmarina.json", 40)], "S", "ok", "APROBADO",
                             PERMISO)[0] == "reservado"


@pytest.mark.parametrize("permiso,ruta,espera", [
    (True, "scripts/riesgo.py", True), (True, "scripts/otro.py", True), (True, "a.py", False),
    (False, "scripts/riesgo.py", False)])
def test_la_via_opencode_pasa_por_la_puerta(tmp_path, permiso, ruta, espera):
    t = {"clave": "ARQ-1", "talla": mock.Mock(), "revision_local": ("APROBADO", "")}
    t["talla"].nombre = "S"
    proyecto = d.Proyecto("ARQ", tmp_path, "", autonomia=2, fusion_automatica=permiso)
    with mock.patch.dict(d.TODOS_LOS_PROYECTOS, {"ARQ": proyecto}), mock.patch.object(d, "jira"), \
            mock.patch.object(d, "sh", return_value=f"1\t0\t{ruta}\0"), \
            mock.patch.object(d, "fusionar_con_version_propia", return_value="abc") as fusion, \
            mock.patch.object(d, "_publicar_lo_fusionado"), mock.patch.object(d, "cerrar_en_jira"):
        llamar = lambda: d.publicar_pr_opencode(t, tmp_path, "rama", "1.0.0", "url", "sha")
        if espera:
            with pytest.raises(d.ErrorRevisionHumana):
                llamar()
        else:
            llamar()
    assert fusion.called is not espera


@pytest.mark.parametrize("sin_revisor,espera", [(True, True), (False, False)])
def test_una_correccion_no_vista_por_el_revisor_interno_espera_a_una_persona(tmp_path, sin_revisor, espera):
    t = {"clave": "ARQ-1", "talla": mock.Mock(), "veredicto": "APROBADO", "validacion": "ok",
         "sin_revisor_interno": sin_revisor}
    t["talla"].nombre = "S"
    proyecto = d.Proyecto("ARQ", tmp_path, "", autonomia=2, fusion_automatica=True)
    with mock.patch.dict(d.TODOS_LOS_PROYECTOS, {"ARQ": proyecto}), mock.patch.object(d, "jira"), \
            mock.patch.object(d, "sh", return_value="1\t0\tscripts/otro.py\0"):
        if espera:
            with pytest.raises(d.ErrorRevisionHumana):
                d.puerta_de_riesgo(t, tmp_path, "rama", "url")
        else:
            d.puerta_de_riesgo(t, tmp_path, "rama", "url")
    assert t["fusion_con_permiso"] is not espera
