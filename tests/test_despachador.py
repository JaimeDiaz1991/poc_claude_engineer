"""Tests del despachador (ARQ-5 y ARQ-6): login de Jira por entorno, merge con puerta de CI
y espera a la publicación en GitHub Actions.

Sin red: los comandos (`sh`, `sh_resultado`), el reloj y el sueño se inyectan o se parchean.
`scripts/` no es un paquete, así que el módulo se carga desde su ruta.
"""

import importlib.util
import json
import hashlib
from tests.agente_simulado import completar_fases
import os
import re
import sys
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

RAIZ = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("despachador", RAIZ / "scripts" / "despachador.py")
d = importlib.util.module_from_spec(_spec)
sys.modules["despachador"] = d
_spec.loader.exec_module(d)

URL_PR = "https://github.com/dueno/repo/pull/7"
SHA_HEAD = "a" * 40
SHA_MERGE = "b" * 40


# --- Utilidades de los tests ---------------------------------------------------------------
def check(bucket, nombre="tests", inicio="2026-12-01T10:00:00Z", link="https://ci/run/1"):
    return {"name": nombre, "bucket": bucket, "state": bucket.upper(), "link": link,
            "workflow": "Tests", "startedAt": inicio}


class Reloj:
    """Reloj falso: avanza solo cuando se «duerme»."""

    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def dormir(self, segundos):
        self.t += segundos


class EjecutorFalso:
    """Simula `gh`: devuelve, en orden, los estados del PR y de los checks indicados.

    Cuando se acaban las respuestas, repite la última. Registra todas las llamadas.
    """

    def __init__(self, estados_pr, respuestas_checks, merge_auto=(0, "", ""), reglas=None,
                 auto_merge_activo=True, respuestas=None):
        self.estados_pr = list(estados_pr)
        self.reglas = REGLAS_CON_TESTS if reglas is None else reglas
        self.auto_merge_activo = auto_merge_activo
        # {prefijo de comando (tupla): (código, stdout, stderr)} para el resto de comandos
        self.respuestas = respuestas or {}
        self.respuestas_checks = list(respuestas_checks)
        self.merge_auto = merge_auto
        self.llamadas = []

    @staticmethod
    def _siguiente(lista):
        return lista.pop(0) if len(lista) > 1 else lista[0]

    def __call__(self, *args, cwd=None, timeout=None):
        self.llamadas.append(args)
        if args[:3] == ("gh", "pr", "view") and args[-1] == "headRefOid":  # ARQ-170: sondeo de cabeza
            return 0, json.dumps({"headRefOid": SHA_HEAD}), ""
        if args[:3] == ("gh", "pr", "view"):
            estado = self._siguiente(self.estados_pr)
            datos = {"state": estado, "mergedAt": None, "mergeCommit": None,
                     "autoMergeRequest": {"mergeMethod": "SQUASH"} if self.auto_merge_activo else None}
            if estado == "MERGED":
                datos.update(mergedAt="2026-12-01T10:05:00Z", mergeCommit={"oid": SHA_MERGE})
            return 0, json.dumps(datos), ""
        if args[:3] == ("gh", "pr", "checks"):
            return self._siguiente(self.respuestas_checks)
        if args[:2] == ("gh", "api") and "/rules/branches/" in args[-1]:
            return self.reglas
        if args[:3] == ("gh", "pr", "merge") and "--auto" in args:
            return self.merge_auto
        for prefijo, respuesta in self.respuestas.items():
            if args[:len(prefijo)] == prefijo:
                return respuesta
        return 0, "", ""

    def comandos(self, *prefijo):
        return [a for a in self.llamadas if a[:len(prefijo)] == prefijo]


def checks_json(*checks, codigo=0):
    return codigo, json.dumps(list(checks)), ""


REGLAS_CON_TESTS = (0, json.dumps([
    {"type": "deletion"},
    {"type": "required_status_checks", "parameters": {
        "strict_required_status_checks_policy": False,
        "required_status_checks": [{"context": "tests", "integration_id": 15368}]}},
]), "")
SIN_REGLAS = (0, "[]", "")

SIN_CHECKS = (1, "", "no checks reported on the 'ARQ-9-x' branch")


# --- resolver_login ------------------------------------------------------------------------
class TestResolverLogin(unittest.TestCase):
    CONFIG = "installation: Cloud\nlogin: {valor}\nproject:\n  key: ARQ\n"

    def test_entorno_tiene_prioridad(self):
        texto = self.CONFIG.format(valor="del-config@ejemplo.test")
        self.assertEqual(d.resolver_login({"JIRA_LOGIN": "del-entorno@ejemplo.test"}, texto),
                         "del-entorno@ejemplo.test")

    def test_lee_config_sin_comillas(self):
        texto = self.CONFIG.format(valor="persona@ejemplo.test")
        self.assertEqual(d.resolver_login({}, texto), "persona@ejemplo.test")

    def test_lee_config_con_comillas_dobles_y_simples(self):
        for valor in ('"persona@ejemplo.test"', "'persona@ejemplo.test'"):
            with self.subTest(valor=valor):
                texto = self.CONFIG.format(valor=valor)
                self.assertEqual(d.resolver_login({}, texto), "persona@ejemplo.test")

    def test_ignora_comentario_final(self):
        texto = self.CONFIG.format(valor="persona@ejemplo.test  # cuenta principal")
        self.assertEqual(d.resolver_login({}, texto), "persona@ejemplo.test")

    def test_entorno_vacio_cae_al_config(self):
        texto = self.CONFIG.format(valor="persona@ejemplo.test")
        self.assertEqual(d.resolver_login({"JIRA_LOGIN": "  "}, texto), "persona@ejemplo.test")

    def test_sin_ninguno_lanza_error(self):
        for texto in (None, "", "installation: Cloud\n", "login:\n"):
            with self.subTest(texto=texto):
                with self.assertRaisesRegex(RuntimeError, "Falta JIRA_LOGIN"):
                    d.resolver_login({}, texto)

    def test_no_queda_constante_login(self):
        self.assertFalse(hasattr(d, "LOGIN"))

    def test_codigo_publicado_no_contiene_correos(self):
        """Seguridad: el repo es público; ni el código ni la documentación llevan correos.

        Se excluyen notas/ (registros de los agentes) y los binarios (iconos).
        """
        patron = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
        binarios = {".png", ".ico", ".jpg", ".jpeg", ".webp", ".gif", ".woff", ".woff2"}
        rutas = [RAIZ / "README.md", RAIZ / "CLAUDE.md", RAIZ / "USER_GUIDE.md"]
        for carpeta in ("scripts", "docs", "examples", ".github"):
            rutas += sorted((RAIZ / carpeta).rglob("*"))
        revisados = 0
        for ruta in rutas:
            if not ruta.is_file() or ruta.suffix.lower() in binarios or "__pycache__" in ruta.parts:
                continue
            # la dirección genérica de GitHub no identifica a nadie
            texto = ruta.read_text(errors="ignore").replace("noreply@github.com", "")
            revisados += 1
            with self.subTest(archivo=str(ruta.relative_to(RAIZ))):
                self.assertNotIn("@gmail.com", texto.lower())
                self.assertIsNone(patron.search(texto), f"correo en {ruta}")
        self.assertGreater(revisados, 5)


# --- clasificar_checks ---------------------------------------------------------------------
class TestClasificarChecks(unittest.TestCase):
    REQ = ("tests",)

    def test_lista_vacia_es_pendiente(self):
        estado, problemas = d.clasificar_checks([], self.REQ)
        self.assertEqual(estado, "pendiente")
        self.assertEqual([p["name"] for p in problemas], ["tests"])

    def test_solo_no_requeridos_fallando_no_bloquea(self):
        checks = [check("fail", "Analyze (python)"), check("fail", "claude-review")]
        self.assertEqual(d.clasificar_checks(checks, self.REQ)[0], "pendiente")
        checks.append(check("pass"))
        self.assertEqual(d.clasificar_checks(checks, self.REQ), ("ok", []))

    def test_buckets(self):
        esperado = {"pending": "pendiente", "pass": "ok", "skipping": "ok",
                    "fail": "fallo", "cancel": "fallo"}
        for bucket, resultado in esperado.items():
            with self.subTest(bucket=bucket):
                self.assertEqual(d.clasificar_checks([check(bucket)], self.REQ)[0], resultado)

    def test_fallo_devuelve_el_check_problematico(self):
        estado, problemas = d.clasificar_checks([check("fail", link="https://ci/x")], self.REQ)
        self.assertEqual(estado, "fallo")
        self.assertEqual(problemas[0]["link"], "https://ci/x")

    def test_requerido_duplicado_por_rerun_manda_el_mas_reciente(self):
        viejo_fallo = check("fail", inicio="2026-12-01T10:00:00Z")
        nuevo_ok = check("pass", inicio="2026-12-01T10:10:00Z")
        nuevo_pendiente = check("pending", inicio=None)
        self.assertEqual(d.clasificar_checks([viejo_fallo, nuevo_ok], self.REQ)[0], "ok")
        self.assertEqual(d.clasificar_checks([nuevo_ok, viejo_fallo], self.REQ)[0], "ok")
        self.assertEqual(d.clasificar_checks([viejo_fallo, nuevo_pendiente], self.REQ)[0], "pendiente")

    def test_fecha_cero_o_vacia_cuenta_como_la_mas_nueva(self):
        viejo_fallo = check("fail", inicio="2026-12-01T10:00:00Z")
        for inicio in ("0001-01-01T00:00:00Z", "", None):
            with self.subTest(inicio=inicio):
                en_cola = check("pending", inicio=inicio)
                self.assertEqual(d.clasificar_checks([en_cola, viejo_fallo], self.REQ)[0], "pendiente")
                self.assertEqual(d.clasificar_checks([viejo_fallo, en_cola], self.REQ)[0], "pendiente")

    def test_solo_cuenta_el_check_del_workflow_de_ci(self):
        impostor_ok = dict(check("pass"), workflow="Otro")
        impostor_fallo = dict(check("fail"), workflow="Otro")
        self.assertEqual(d.clasificar_checks([impostor_ok], self.REQ)[0], "pendiente")
        self.assertEqual(d.clasificar_checks([impostor_fallo, check("pass")], self.REQ), ("ok", []))
        sin_workflow = dict(check("pass"), workflow="")
        self.assertEqual(d.clasificar_checks([sin_workflow], self.REQ)[0], "pendiente")

    def test_varios_requeridos(self):
        req = ("tests", "lint")
        self.assertEqual(d.clasificar_checks([check("pass")], req)[0], "pendiente")
        self.assertEqual(d.clasificar_checks([check("pass"), check("pass", "lint")], req)[0], "ok")
        self.assertEqual(d.clasificar_checks([check("pending"), check("fail", "lint")], req)[0], "fallo")


# --- estado_pr y es_error_sin_automerge ----------------------------------------------------
class TestEstadoPr(unittest.TestCase):
    def test_ramas(self):
        self.assertEqual(d.estado_pr({"state": "MERGED"}), "fusionado")
        self.assertEqual(d.estado_pr({"state": "CLOSED", "mergedAt": "2026-12-01T10:00:00Z"}), "fusionado")
        self.assertEqual(d.estado_pr({"state": "CLOSED", "mergedAt": None}), "cerrado")
        self.assertEqual(d.estado_pr({"state": "OPEN"}), "abierto")
        self.assertEqual(d.estado_pr({}), "abierto")


class TestErrorSinAutomerge(unittest.TestCase):
    def test_mensajes_que_activan_el_fallback(self):
        for msg in (
            "GraphQL: Pull request Protected branch rules not configured for this branch "
            "(enablePullRequestAutoMerge)",
            "GraphQL: Auto merge is not allowed for this repository (enablePullRequestAutoMerge)",
            "auto-merge is not allowed",
        ):
            with self.subTest(msg=msg):
                self.assertTrue(d.es_error_sin_automerge(msg))

    def test_otros_errores_no(self):
        for msg in ("", "HTTP 401: Bad credentials", "Head branch was modified. Review and try the merge again."):
            with self.subTest(msg=msg):
                self.assertFalse(d.es_error_sin_automerge(msg))


class TestRuleset(unittest.TestCase):
    def test_repo_de_url_pr(self):
        self.assertEqual(d.repo_de_url_pr(URL_PR), "dueno/repo")
        with self.assertRaises(ValueError):
            d.repo_de_url_pr("https://ejemplo.test/x")

    def test_checks_requeridos_en_reglas(self):
        self.assertEqual(d.checks_requeridos_en_reglas(json.loads(REGLAS_CON_TESTS[1])), {"tests"})
        self.assertEqual(d.checks_requeridos_en_reglas([]), set())
        self.assertEqual(d.checks_requeridos_en_reglas([{"type": "deletion"}]), set())


# --- esperar_fusion ------------------------------------------------------------------------
class TestEsperarFusion(unittest.TestCase):
    def esperar(self, ejecutor, **kw):
        reloj = Reloj()
        return d.esperar_fusion(URL_PR, Path("."), ejecutar=ejecutor, dormir=reloj.dormir,
                                reloj=reloj, **kw), reloj

    def test_sin_checks_luego_pending_luego_merged(self):
        ej = EjecutorFalso(["OPEN", "OPEN", "MERGED"],
                           [SIN_CHECKS, checks_json(check("pending"), codigo=8)])
        sha, _ = self.esperar(ej)
        self.assertEqual(sha, SHA_MERGE)

    def test_fail_lanza_error_ci_aunque_el_pr_siga_abierto(self):
        ej = EjecutorFalso(["OPEN"], [checks_json(check("fail", link="https://ci/fallo"), codigo=1)])
        with self.assertRaises(d.ErrorCI) as ctx:
            self.esperar(ej)
        self.assertIn("https://ci/fallo", str(ctx.exception))
        self.assertIn(URL_PR, str(ctx.exception))

    def test_fallo_de_check_no_requerido_no_aborta(self):
        ej = EjecutorFalso(["OPEN", "MERGED"],
                           [checks_json(check("fail", "Analyze (python)"), check("pass"), codigo=1)])
        self.assertEqual(self.esperar(ej)[0], SHA_MERGE)

    def test_sin_checks_mas_de_tres_minutos_no_arranco(self):
        ej = EjecutorFalso(["OPEN"], [SIN_CHECKS])
        with self.assertRaisesRegex(d.ErrorFusion, "no arrancó") as ctx:
            _, reloj = self.esperar(ej)
        self.assertNotIsInstance(ctx.exception, d.ErrorCI)

    def test_no_arranco_respeta_la_espera(self):
        ej = EjecutorFalso(["OPEN"], [SIN_CHECKS])
        reloj = Reloj()
        with self.assertRaises(d.ErrorFusion):
            d.esperar_fusion(URL_PR, Path("."), ejecutar=ej, dormir=reloj.dormir, reloj=reloj)
        self.assertGreater(reloj.t, d.ESPERA_APARICION_CHECKS)
        self.assertLess(reloj.t, d.TIEMPO_MAX_FUSION)

    def _ejecutor_ci(self, mergeable="MERGEABLE", fallos_reopen=0):  # ARQ-124
        """`gh` con estado: cerrar el PR quita el auto-merge; tras reabrirlo `tests` sale pendiente y luego verde."""
        base = EjecutorFalso(["OPEN"], [SIN_CHECKS])
        estado = {"pr": "OPEN", "auto": False, "checks": [SIN_CHECKS], "fallos": fallos_reopen}

        def ej(*args, cwd=None, timeout=None):
            base.llamadas.append(args)
            accion = args[:3]
            if accion == ("gh", "pr", "view") and args[-1] == "mergeable":
                return 0, json.dumps({"mergeable": mergeable}), ""
            if accion == ("gh", "pr", "view"):
                return 0, json.dumps({
                    "state": estado["pr"], "headRefOid": SHA_HEAD,
                    "autoMergeRequest": {"mergeMethod": "SQUASH"} if estado["auto"] else None,
                    "mergedAt": "2026-12-01T10:05:00Z" if estado["pr"] == "MERGED" else None,
                    "mergeCommit": {"oid": SHA_MERGE} if estado["pr"] == "MERGED" else None}), ""
            if accion == ("gh", "pr", "checks"):
                cola = estado["checks"]
                return cola.pop(0) if len(cola) > 1 else cola[0]
            if accion == ("gh", "pr", "close"):
                estado.update(pr="CLOSED", auto=False)
            elif accion == ("gh", "pr", "reopen"):
                if estado["fallos"]:
                    estado["fallos"] -= 1
                    return 1, "", "HTTP 502"
                estado.update(pr="OPEN", checks=[checks_json(check("pending"), codigo=8), checks_json(check("pass"))])
            elif accion == ("gh", "pr", "merge") and "--auto" in args:
                estado["auto"] = True
            elif accion == ("gh", "pr", "merge") and "--disable-auto" not in args:
                estado["pr"] = "MERGED"
            elif args[:2] == ("gh", "api") and "/rules/branches/" in args[-1]:
                return REGLAS_CON_TESTS
            return 0, "", ""
        ej.llamadas = base.llamadas
        return ej

    def _fusionar(self, ej):
        reloj = Reloj()
        with mock.patch.object(d, "sh_resultado", ej), mock.patch.object(d, "log"), \
                mock.patch.object(d.time, "sleep", reloj.dormir), mock.patch.object(d.time, "monotonic", reloj):
            return d.fusionar_con_puerta(URL_PR, Path("/x"), SHA_HEAD, "ARQ-9-algo", checks_requeridos=("tests",))

    def test_recuperado_fusiona_solo_tras_el_verde_aunque_pierda_el_auto_merge(self):  # ARQ-124
        for fallos in (0, 1):  # un fallo puntual al reabrir se reintenta
            with self.subTest(fallos_reopen=fallos):
                ej = self._ejecutor_ci(fallos_reopen=fallos)
                self.assertEqual(self._fusionar(ej), SHA_MERGE)
                acciones = [a[:3] for a in ej.llamadas]
                self.assertEqual(acciones.count(("gh", "pr", "close")), 1)
                self.assertEqual(acciones.count(("gh", "pr", "reopen")), 1 + fallos)
                merges = [i for i, a in enumerate(ej.llamadas) if a[:3] == ("gh", "pr", "merge") and "--auto" not in a]
                self.assertEqual(len(merges), 1)
                self.assertIn("--match-head-commit", ej.llamadas[merges[0]])
                reabierto = max(i for i, a in enumerate(acciones) if a == ("gh", "pr", "reopen"))
                # tras reabrir: un sondeo pendiente (no fusiona) y otro en verde (fusiona)
                self.assertEqual(acciones[reabierto:merges[0]].count(("gh", "pr", "checks")), 2)

    def test_si_no_se_puede_reabrir_bloquea_sin_fusionar(self):  # ARQ-124
        ej = self._ejecutor_ci(fallos_reopen=2)
        with self.assertRaisesRegex(d.ErrorFusion, "no arrancó.*no pude reabrirlo"):
            self._fusionar(ej)
        self.assertFalse([a for a in ej.llamadas if a[:3] == ("gh", "pr", "merge")
                          and "--auto" not in a and "--disable-auto" not in a])

    def test_sin_check_tras_recuperar_bloquea_sin_fusionar(self):  # ARQ-124
        ej = EjecutorFalso(["OPEN"], [SIN_CHECKS])
        with self.assertRaisesRegex(d.ErrorFusion, "no arrancó.*recuperación"):
            self.esperar(ej)
        self.assertEqual(sum(1 for a in ej.llamadas if a[:3] == ("gh", "pr", "reopen")), 1)
        self.assertFalse([a for a in ej.llamadas if a[:3] == ("gh", "pr", "merge")])

    def test_sin_check_con_conflicto_no_reabre(self):  # ARQ-124
        ej = self._ejecutor_ci(mergeable="CONFLICTING")
        with self.assertRaisesRegex(d.ErrorFusion, "no arrancó.*conflictos con main"):
            self.esperar(ej)
        self.assertFalse([a for a in ej.llamadas if a[:3] in (("gh", "pr", "close"), ("gh", "pr", "reopen"))])

    def test_pending_eterno_timeout(self):
        ej = EjecutorFalso(["OPEN"], [checks_json(check("pending"), codigo=8)])
        reloj = Reloj()
        with self.assertRaisesRegex(d.ErrorFusion, "[Tt]iempo"):
            d.esperar_fusion(URL_PR, Path("."), ejecutar=ej, dormir=reloj.dormir, reloj=reloj)
        self.assertGreater(reloj.t, d.TIEMPO_MAX_FUSION)

    def test_closed_lanza_error(self):
        ej = EjecutorFalso(["CLOSED"], [checks_json(check("pending"), codigo=8)])
        with self.assertRaisesRegex(d.ErrorFusion, "cerrado"):
            self.esperar(ej)

    def test_error_transitorio_de_gh_no_aborta(self):
        ej = EjecutorFalso(["OPEN", "MERGED"], [(1, "", "HTTP 502"), checks_json(check("pass"))])
        self.assertEqual(self.esperar(ej)[0], SHA_MERGE)

    def test_al_pasar_checks_se_llama_hasta_que_actua(self):
        ej = EjecutorFalso(["OPEN", "OPEN", "OPEN", "OPEN", "MERGED"], [checks_json(check("pass"))])
        llamadas = []

        def al_pasar(datos):
            llamadas.append(datos["state"])
            return len(llamadas) == 2  # la segunda vez «fusiona»

        sha, _ = self.esperar(ej, al_pasar_checks=al_pasar)
        self.assertEqual(sha, SHA_MERGE)
        self.assertEqual(llamadas, ["OPEN", "OPEN"])

    def test_pide_auto_merge_request_en_el_estado(self):
        ej = EjecutorFalso(["MERGED"], [checks_json(check("pass"))])
        self.esperar(ej)
        llamada = ej.comandos("gh", "pr", "view")[0]
        self.assertIn("autoMergeRequest", llamada[llamada.index("--json") + 1].split(","))

    def test_consulta_checks_con_los_campos_esperados(self):
        ej = EjecutorFalso(["OPEN", "MERGED"], [checks_json(check("pass"))])
        self.esperar(ej)
        llamada = ej.comandos("gh", "pr", "checks")[0]
        campos = llamada[llamada.index("--json") + 1].split(",")
        for campo in ("name", "bucket", "state", "link", "workflow"):
            self.assertIn(campo, campos)


# --- publicar ------------------------------------------------------------------------------
class BasePublicar:
    """Utilidades comunes a los tests de publicar() (mixin; no tiene tests propios)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ruta = Path(self.tmp.name)
        (self.ruta / "VERSION").write_text("1.1.0\n")
        self.ticket = {"clave": "ARQ-9", "resumen": "Algo", "tipo": "Task"}
        self.orden = []  # orden global de comandos de sh y sh_resultado

    def tearDown(self):
        self.tmp.cleanup()

    fallar_en = None  # prefijo de comando (o nombre de script) con el que sh_falso lanza RuntimeError

    def sh_falso(self, *args, cwd=None, timeout=600, check=True):
        self.orden.append(args)
        f = self.fallar_en
        if f and (args[:len(f)] == f or (len(f) == 1 and str(args[0]).endswith(f[0]))):
            raise RuntimeError(f"Falló `{' '.join(map(str, args[:4]))}…` (código 1):\nboom original")
        if args[:3] == ("gh", "pr", "create"):
            return URL_PR
        if args[:2] == ("git", "rev-parse"):
            return SHA_HEAD
        if args[:2] == ("git", "diff"):
            return self.diff
        return ""

    diff = "1\t0\tapp.py\0"  # cambio de riesgo bajo

    def publicar(self, ejecutor):
        def ejecutar(*args, cwd=None, timeout=None):
            self.orden.append(args)
            return ejecutor(*args, cwd=cwd, timeout=timeout)

        reloj = Reloj()
        with mock.patch.object(d, "sh", self.sh_falso), \
                mock.patch.object(d, "sh_resultado", ejecutar), \
                mock.patch.object(d.time, "sleep", reloj.dormir), \
                mock.patch.object(d.time, "monotonic", reloj), \
                mock.patch.object(d, "jira"):
            self.ticket.setdefault("talla", d.TALLAS["talla-s"])
            return d.publicar(self.ticket, self.ruta, "ARQ-9-algo", {"resumen": "r", "veredicto": "APROBADO"})

    def indice(self, predicado):
        return next(i for i, a in enumerate(self.orden) if predicado(a))

    def merges(self):
        return [a for a in self.orden if a[:3] == ("gh", "pr", "merge")]

    def cierres(self):
        return [a for a in self.orden if a[:3] == ("gh", "pr", "close")]

    def borrados_remotos(self):
        return [a for a in self.orden if a[:4] == ("git", "push", "origin", "--delete")]


class TestPublicar(BasePublicar, unittest.TestCase):
    def test_orden_create_merge_auto_esperar(self):
        ej = EjecutorFalso(["OPEN", "MERGED"], [checks_json(check("pass"))])
        version, url = self.publicar(ej)
        self.assertEqual((version, url), ("1.2.0", URL_PR))
        i_create = self.indice(lambda a: a[:3] == ("gh", "pr", "create"))
        i_merge = self.indice(lambda a: a[:3] == ("gh", "pr", "merge"))
        i_view = self.indice(lambda a: a[:3] == ("gh", "pr", "view") and a[-1] != "headRefOid")
        self.assertLess(i_create, i_merge)
        self.assertLess(i_merge, i_view)
        merge = self.orden[i_merge]
        self.assertIn("--auto", merge)
        self.assertIn("--squash", merge)
        self.assertEqual(merge[merge.index("--match-head-commit") + 1], SHA_HEAD)
        self.assertEqual(len(self.merges()), 1)
        # El tag se crea después de que el PR esté fusionado
        i_tag = self.indice(lambda a: a[:2] == ("git", "tag"))
        self.assertGreater(i_tag, i_view)

    def test_sin_automerge_toma_el_fallback(self):
        error = (1, "", "GraphQL: Pull request Protected branch rules not configured for this branch "
                        "(enablePullRequestAutoMerge)")
        ej = EjecutorFalso(["OPEN", "OPEN", "MERGED"],
                           [checks_json(check("pending"), codigo=8), checks_json(check("pass"))],
                           merge_auto=error)
        self.publicar(ej)
        merges = self.merges()
        self.assertEqual(len(merges), 2)
        self.assertIn("--auto", merges[0])
        self.assertNotIn("--auto", merges[1])
        self.assertIn("--squash", merges[1])
        self.assertEqual(merges[1][merges[1].index("--match-head-commit") + 1], SHA_HEAD)
        # El merge manual llega solo después de ver el check en verde
        i_merge_manual = self.orden.index(merges[1])
        checks = [i for i, a in enumerate(self.orden) if a[:3] == ("gh", "pr", "checks")]
        self.assertGreaterEqual(len([i for i in checks if i < i_merge_manual]), 2)

    def test_sin_ruleset_no_usa_auto_y_espera_a_los_checks(self):
        ej = EjecutorFalso(["OPEN", "OPEN", "MERGED"],
                           [checks_json(check("pending"), codigo=8), checks_json(check("pass"))],
                           reglas=SIN_REGLAS)
        self.publicar(ej)
        merges = self.merges()
        self.assertEqual(len(merges), 1)
        self.assertNotIn("--auto", merges[0])
        i_merge = self.orden.index(merges[0])
        checks = [i for i, a in enumerate(self.orden) if a[:3] == ("gh", "pr", "checks")]
        self.assertGreaterEqual(len([i for i in checks if i < i_merge]), 2)

    def test_reglas_ilegibles_toman_el_camino_seguro(self):
        ej = EjecutorFalso(["OPEN", "MERGED"], [checks_json(check("pass"))], reglas=(1, "", "HTTP 404"))
        self.publicar(ej)
        self.assertTrue(all("--auto" not in m for m in self.merges()))

    def test_con_ruleset_y_auto_merge_desactivado_fusiona_al_pasar(self):
        ej = EjecutorFalso(["OPEN", "OPEN", "MERGED"], [checks_json(check("pass"))], auto_merge_activo=False)
        self.publicar(ej)
        merges = self.merges()
        self.assertEqual(len(merges), 2)
        self.assertIn("--auto", merges[0])
        self.assertNotIn("--auto", merges[1])
        self.assertEqual(merges[1][merges[1].index("--match-head-commit") + 1], SHA_HEAD)

    def test_con_auto_merge_activo_no_fusiona_por_su_cuenta(self):
        ej = EjecutorFalso(["OPEN", "OPEN", "OPEN", "MERGED"], [checks_json(check("pass"))])
        self.publicar(ej)
        self.assertEqual(len(self.merges()), 1)

    def test_fallo_de_merge_propio_tras_checks_verdes(self):
        ej = EjecutorFalso(["OPEN"], [checks_json(check("pass"))], reglas=SIN_REGLAS,
                           respuestas={("gh", "pr", "merge"): (1, "", "Head branch was modified")})
        with self.assertRaisesRegex(RuntimeError, "Head branch was modified"):
            self.publicar(ej)
        self.assertTrue(self.cierres())
        self.assertTrue(self.borrados_remotos())

    def test_pr_cerrado_por_otro_lanza_error_y_limpia(self):
        ej = EjecutorFalso(["CLOSED"], [checks_json(check("pending"), codigo=8)])
        with self.assertRaisesRegex(d.ErrorFusion, "cerrado"):
            self.publicar(ej)
        self.assertTrue(self.borrados_remotos())

    def test_timeout_en_publicar_limpia(self):
        ej = EjecutorFalso(["OPEN"], [checks_json(check("pending"), codigo=8)])
        with self.assertRaisesRegex(d.ErrorFusion, "[Tt]iempo"):
            self.publicar(ej)
        self.assertTrue(self.cierres())
        self.assertTrue(self.borrados_remotos())

    def test_ci_que_no_arranca_en_publicar_limpia(self):
        ej = EjecutorFalso(["OPEN"], [SIN_CHECKS])
        with self.assertRaisesRegex(d.ErrorFusion, "no arrancó"):
            self.publicar(ej)
        self.assertTrue(self.cierres())

    def test_limpieza_borra_rama_remota_aunque_falle_gh(self):
        error_worktree = (1, "", "fatal: 'main' is already used by worktree at '/x/agentes-lab'")
        ej = EjecutorFalso(["OPEN"], [checks_json(check("fail"), codigo=1)], respuestas={
            ("gh", "pr", "close"): error_worktree,
            ("gh", "pr", "merge", URL_PR, "--disable-auto"): (1, "", "no auto-merge"),
        })
        with self.assertRaises(d.ErrorCI):  # se conserva la excepción original
            self.publicar(ej)
        cierre = self.cierres()[0]
        self.assertNotIn("--delete-branch", cierre)
        self.assertIn("--comment", cierre)
        self.assertEqual(self.borrados_remotos(), [("git", "push", "origin", "--delete", "ARQ-9-algo")])
        self.assertLess(self.orden.index(cierre), self.orden.index(self.borrados_remotos()[0]))

    def test_no_cierra_un_pr_que_ya_se_fusiono(self):
        # El check falla, pero al ir a limpiar resulta que el PR ya está fusionado
        ej = EjecutorFalso(["OPEN", "MERGED"], [checks_json(check("fail"), codigo=1)])
        version, url = self.publicar(ej)
        self.assertEqual((version, url), ("1.2.0", URL_PR))
        self.assertFalse(self.cierres())
        self.assertFalse(any("--disable-auto" in m for m in self.merges()))

    def test_otro_error_de_merge_auto_no_fusiona_a_ciegas(self):
        ej = EjecutorFalso(["OPEN"], [checks_json(check("pass"))], merge_auto=(1, "", "HTTP 401"))
        with self.assertRaises(RuntimeError):
            self.publicar(ej)
        self.assertTrue(all("--auto" in m or "--disable-auto" in m for m in self.merges()))
        self.assertTrue(any(a[:3] == ("gh", "pr", "close") for a in self.orden))

    def test_error_ci_cierra_el_pr_y_no_fusiona_sin_auto(self):
        ej = EjecutorFalso(["OPEN"], [checks_json(check("fail"), codigo=1)])
        with self.assertRaises(d.ErrorCI):
            self.publicar(ej)
        self.assertEqual(len(self.cierres()), 1)
        self.assertNotIn("--delete-branch", self.cierres()[0])
        self.assertEqual(len(self.borrados_remotos()), 1)
        self.assertTrue(any("--disable-auto" in m for m in self.merges()))
        self.assertTrue(all("--auto" in m or "--disable-auto" in m for m in self.merges()))
        # Ni tag ni release ni despliegue
        self.assertFalse(any(a[:2] == ("git", "tag") for a in self.orden))
        self.assertFalse(any(str(a[0]).endswith("publicar.sh") for a in self.orden))

    @mock.patch.object(d, "integrar_main", lambda ruta: None)  # su fetch es anterior a la fusión (ARQ-124)
    def test_fallo_tras_fusionar_es_error_publicacion(self):
        """Camino antiguo: si algo falla con el PR ya fusionado, el código está en main:
        ErrorPublicacion con el mensaje original, sin cerrar el PR ni devolver el ticket."""
        for prefijo in (("publicar.sh",), ("git", "fetch"), ("git", "checkout", "--detach"), ("git", "tag")):
            with self.subTest(prefijo=prefijo):
                self.orden.clear()
                self.fallar_en = prefijo
                ej = EjecutorFalso(["OPEN", "MERGED"], [checks_json(check("pass"))])
                with self.assertRaises(d.ErrorPublicacion) as ctx:
                    self.publicar(ej)
                self.assertIn("boom original", str(ctx.exception))
                self.assertIsInstance(ctx.exception.__cause__, RuntimeError)
                self.assertFalse(self.cierres())
                self.assertFalse(d.debe_devolver(ctx.exception))

    def test_integra_main_antes_de_version_y_pr(self):  # ARQ-124
        """En los dos caminos: primero main, luego VERSION (sobre la de main) y al final push y PR."""
        datos = {"resumen": "r", "veredicto": "APROBADO"}
        for camino in ("claude", "opencode"):
            for choca in (False, True):
                with self.subTest(camino=camino, choca=choca):
                    self.orden.clear()
                    (self.ruta / "VERSION").write_text("1.1.0\n")

                    def integrar(ruta):
                        self.assertFalse(self.orden)  # nada antes de integrar
                        if choca:
                            raise RuntimeError("la rama no integra con main")
                        (ruta / "VERSION").write_text("1.5.0\n")  # la que trae main

                    def ejecutar():
                        if camino == "claude":
                            return self.publicar(EjecutorFalso(["OPEN", "MERGED"], [checks_json(check("pass"))]))
                        with mock.patch.object(d, "sh", self.sh_falso):
                            return d.publicar_pr_abierto(self.ticket, self.ruta, "ARQ-9-algo", datos)

                    with mock.patch.object(d, "integrar_main", integrar):
                        if choca:
                            with self.assertRaisesRegex(RuntimeError, "no integra"):
                                ejecutar()
                            self.assertEqual(self.orden, [])  # ni push ni PR
                        else:
                            self.assertEqual(ejecutar()[0], "1.6.0")
                            self.assertTrue(any(a[:3] == ("gh", "pr", "create") for a in self.orden))

    def test_fallo_antes_de_fusionar_no_es_error_publicacion(self):
        self.fallar_en = ("git", "push", "-u")
        ej = EjecutorFalso(["OPEN", "MERGED"], [checks_json(check("pass"))])
        with self.assertRaises(RuntimeError) as ctx:
            self.publicar(ej)
        self.assertNotIsInstance(ctx.exception, d.ErrorPublicacion)
        self.assertTrue(d.debe_devolver(ctx.exception))



class TestPublicarConActions(BasePublicar, unittest.TestCase):
    """ARQ-6: si el main fusionado tiene .github/workflows/publicar.yml, el despachador no
    etiqueta ni despliega: espera al run de Actions."""

    def setUp(self):
        super().setUp()
        flujos = self.ruta / ".github" / "workflows"
        flujos.mkdir(parents=True)
        (flujos / "publicar.yml").write_text("name: Publicar\n")

    def ejecutor(self, conclusion="success", release=(0, "{}", ""), sha=SHA_MERGE):
        return EjecutorFalso(["OPEN", "MERGED"], [checks_json(check("pass"))], respuestas={
            ("gh", "run", "list"): runs_json(run_publicar(conclusion=conclusion, sha=sha)),
            ("gh", "release", "view"): release,
        })

    def test_no_etiqueta_ni_despliega(self):
        version, url = self.publicar(self.ejecutor())
        self.assertEqual((version, url), ("1.2.0", URL_PR))
        self.assertFalse(any(a[:2] == ("git", "tag") for a in self.orden))
        self.assertFalse(any(a[:3] == ("gh", "release", "create") for a in self.orden))
        self.assertFalse(any(str(a[0]).endswith("publicar.sh") for a in self.orden))

    def test_espera_al_run_del_merge_despues_de_fusionar(self):
        self.publicar(self.ejecutor())
        i_run = self.indice(lambda a: a[:3] == ("gh", "run", "list"))
        run_list = self.orden[i_run]
        self.assertEqual(run_list[run_list.index("--commit") + 1], SHA_MERGE)
        self.assertEqual(run_list[run_list.index("--workflow") + 1], "publicar.yml")
        vistas = [i for i, a in enumerate(self.orden) if a[:3] == ("gh", "pr", "view")]
        self.assertGreater(i_run, max(vistas))
        i_checkout = self.indice(lambda a: a[:3] == ("git", "checkout", "--detach"))
        self.assertLess(i_checkout, i_run)
        # Comprueba la release de la versión nueva
        self.assertIn(("gh", "release", "view", "v1.2.0"),
                      [a[:4] for a in self.orden if a[:3] == ("gh", "release", "view")])

    def test_run_fallido_lanza_error_publicacion_sin_cerrar_el_pr(self):
        for conclusion in ("failure", "cancelled"):
            with self.subTest(conclusion=conclusion):
                self.orden.clear()
                with self.assertRaises(d.ErrorPublicacion) as ctx:
                    self.publicar(self.ejecutor(conclusion=conclusion))
                self.assertIn(URL_RUN, str(ctx.exception))
                self.assertEqual(ctx.exception.url_run, URL_RUN)
                self.assertFalse(self.cierres())
                self.assertFalse(any("--disable-auto" in m for m in self.merges()))

    @mock.patch.object(d, "integrar_main", lambda ruta: None)  # su fetch es anterior a la fusión (ARQ-124)
    def test_fallo_de_git_tras_fusionar_es_error_publicacion(self):
        for prefijo in (("git", "fetch"), ("git", "checkout", "--detach")):
            with self.subTest(prefijo=prefijo):
                self.orden.clear()
                self.fallar_en = prefijo
                with self.assertRaises(d.ErrorPublicacion) as ctx:
                    self.publicar(self.ejecutor())
                self.assertIn("boom original", str(ctx.exception))
                self.assertFalse(self.cierres())
                self.assertFalse(any(a[:3] == ("gh", "run", "list") for a in self.orden))

    def test_sha_vacio_usa_origin_main(self):
        ej = self.ejecutor(sha=SHA_HEAD)  # SHA_HEAD es lo que devuelve el `git rev-parse` falso

        def sin_sha(*args, cwd=None, timeout=None):
            codigo, salida, error = ej(*args, cwd=cwd, timeout=timeout)
            if args[:3] == ("gh", "pr", "view") and "MERGED" in salida:
                salida = json.dumps(dict(json.loads(salida), mergeCommit=None))
            return codigo, salida, error

        self.publicar(sin_sha)
        self.assertIn(("git", "rev-parse", "origin/main"), self.orden)
        run_list = next(a for a in self.orden if a[:3] == ("gh", "run", "list"))
        self.assertEqual(run_list[run_list.index("--commit") + 1], SHA_HEAD)  # lo que da rev-parse


# --- ARQ-6: espera a publicar.yml ---------------------------------------------------------
URL_RUN = "https://github.com/dueno/repo/actions/runs/123"


def run_publicar(status="completed", conclusion="success", sha=SHA_MERGE, event="push",
                 creado="2026-12-01T10:10:00Z", url=URL_RUN):
    return {"databaseId": 123, "headSha": sha, "event": event, "status": status,
            "conclusion": conclusion if status == "completed" else "", "createdAt": creado, "url": url}


def runs_json(*runs, codigo=0):
    return codigo, json.dumps(list(runs)), ""


class EjecutorRuns:
    """Simula `gh run list` (respuestas en orden; repite la última) y `gh release view`."""

    def __init__(self, respuestas_runs, release=(0, "{}", "")):
        self.respuestas_runs = list(respuestas_runs)
        self.release = release
        self.llamadas = []

    def __call__(self, *args, cwd=None, timeout=None):
        self.llamadas.append(args)
        if args[:3] == ("gh", "run", "list"):
            lista = self.respuestas_runs
            return lista.pop(0) if len(lista) > 1 else lista[0]
        if args[:3] == ("gh", "release", "view"):
            return self.release
        return 0, "", ""


class TestPublicaEnActions(unittest.TestCase):
    def test_segun_exista_publicar_yml(self):
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp)
            self.assertFalse(d.publica_en_actions(ruta))
            flujos = ruta / ".github" / "workflows"
            flujos.mkdir(parents=True)
            (flujos / "ci.yml").write_text("name: Tests\n")
            self.assertFalse(d.publica_en_actions(ruta))
            (flujos / "publicar.yml").write_text("name: Publicar\n")
            self.assertTrue(d.publica_en_actions(ruta))

    def test_este_repo_publica_en_actions(self):
        self.assertTrue(d.publica_en_actions(RAIZ))


class TestElegirRun(unittest.TestCase):
    def test_sin_runs(self):
        self.assertIsNone(d.elegir_run([], SHA_MERGE))

    def test_ignora_otro_sha_y_workflow_dispatch(self):
        self.assertIsNone(d.elegir_run([run_publicar(sha=SHA_HEAD)], SHA_MERGE))
        self.assertIsNone(d.elegir_run([run_publicar(event="workflow_dispatch")], SHA_MERGE))

    def test_gana_el_mas_reciente(self):
        viejo = run_publicar(conclusion="failure", creado="2026-12-01T10:00:00Z")
        nuevo = run_publicar(conclusion="success", creado="2026-12-01T10:20:00Z")
        manual = run_publicar(event="workflow_dispatch", creado="2026-12-01T10:30:00Z")
        self.assertIs(d.elegir_run([viejo, nuevo, manual], SHA_MERGE), nuevo)
        self.assertIs(d.elegir_run([nuevo, viejo], SHA_MERGE), nuevo)


class TestEstadoRun(unittest.TestCase):
    def test_estados(self):
        for status in ("queued", "in_progress", "waiting", "requested"):
            with self.subTest(status=status):
                self.assertEqual(d.estado_run(run_publicar(status=status)), "pendiente")
        self.assertEqual(d.estado_run(run_publicar(conclusion="success")), "ok")
        for conclusion in ("failure", "cancelled", "timed_out", "skipped", "startup_failure", "", None):
            with self.subTest(conclusion=conclusion):
                self.assertEqual(d.estado_run(run_publicar(conclusion=conclusion)), "fallo")


class TestEsperarPublicacion(unittest.TestCase):
    def esperar(self, ejecutor):
        reloj = Reloj()
        try:
            return d.esperar_publicacion(SHA_MERGE, "1.2.0", Path("."), ejecutar=ejecutor,
                                         dormir=reloj.dormir, reloj=reloj)
        finally:
            self.reloj = reloj

    def test_aparece_tarde_y_termina_bien(self):
        ej = EjecutorRuns([runs_json(), runs_json(), runs_json(run_publicar(status="in_progress")),
                           runs_json(run_publicar())])
        self.assertEqual(self.esperar(ej), URL_RUN)
        self.assertIn(("gh", "release", "view", "v1.2.0"),
                      [a[:4] for a in ej.llamadas if a[:3] == ("gh", "release", "view")])
        llamada = next(a for a in ej.llamadas if a[:3] == ("gh", "run", "list"))
        campos = llamada[llamada.index("--json") + 1].split(",")
        for campo in ("headSha", "event", "status", "conclusion", "createdAt", "url"):
            self.assertIn(campo, campos)

    def test_no_aparece_nunca(self):
        with self.assertRaisesRegex(d.ErrorPublicacion, "no apareci"):
            self.esperar(EjecutorRuns([runs_json()]))
        self.assertGreater(self.reloj.t, d.ESPERA_APARICION_PUBLICACION)
        self.assertLess(self.reloj.t, d.TIEMPO_MAX_PUBLICACION)

    def test_run_fallido_o_cancelado(self):
        for conclusion in ("failure", "cancelled"):
            with self.subTest(conclusion=conclusion):
                ej = EjecutorRuns([runs_json(run_publicar(status="in_progress")),
                                   runs_json(run_publicar(conclusion=conclusion))])
                with self.assertRaises(d.ErrorPublicacion) as ctx:
                    self.esperar(ej)
                self.assertIn(URL_RUN, str(ctx.exception))
                self.assertIn(conclusion, str(ctx.exception))
                self.assertEqual(ctx.exception.url_run, URL_RUN)

    def test_transitorio_se_relanza_una_vez_y_acaba_bien(self):
        for conclusion in ("cancelled", "startup_failure", "timed_out"):
            with self.subTest(conclusion=conclusion):
                ej = EjecutorRuns([runs_json(run_publicar(conclusion=conclusion)),
                                   runs_json(run_publicar(conclusion=conclusion)),
                                   runs_json(run_publicar(status="in_progress")),
                                   runs_json(run_publicar())])
                self.assertEqual(self.esperar(ej), URL_RUN)
                relanzados = [a for a in ej.llamadas if a[:3] == ("gh", "run", "rerun")]
                self.assertEqual(len(relanzados), 1)

    def test_transitorio_que_vuelve_a_fallar_bloquea_sin_segundo_rerun(self):
        ej = EjecutorRuns([runs_json(run_publicar(conclusion="cancelled")),
                           runs_json(run_publicar(conclusion="cancelled")),
                           runs_json(run_publicar(status="in_progress")),
                           runs_json(run_publicar(conclusion="cancelled"))])
        with self.assertRaises(d.ErrorPublicacion):
            self.esperar(ej)
        self.assertEqual(len([a for a in ej.llamadas if a[:3] == ("gh", "run", "rerun")]), 1)

    def test_failure_real_no_se_relanza(self):
        ej = EjecutorRuns([runs_json(run_publicar(conclusion="failure"))])
        with self.assertRaises(d.ErrorPublicacion):
            self.esperar(ej)
        self.assertFalse([a for a in ej.llamadas if a[:3] == ("gh", "run", "rerun")])

    def test_gh_falla_siempre_lo_dice(self):
        with self.assertRaises(d.ErrorPublicacion) as ctx:
            self.esperar(EjecutorRuns([(1, "", "HTTP 502: Bad Gateway")]))
        mensaje = str(ctx.exception)
        self.assertIn("gh run list", mensaje)
        self.assertIn("HTTP 502", mensaje)
        self.assertNotIn("no apareci", mensaje)
        self.assertGreater(self.reloj.t, d.ESPERA_APARICION_PUBLICACION)

    def test_gh_falla_y_luego_lista_vacia_es_que_no_aparecio(self):
        with self.assertRaisesRegex(d.ErrorPublicacion, "no apareci"):
            self.esperar(EjecutorRuns([(1, "", "HTTP 502"), runs_json()]))

    def test_timeout_de_45_minutos(self):
        self.assertEqual(d.TIEMPO_MAX_PUBLICACION, 45 * 60)

    def test_en_curso_eterno_timeout(self):
        with self.assertRaisesRegex(d.ErrorPublicacion, "[Tt]iempo"):
            self.esperar(EjecutorRuns([runs_json(run_publicar(status="in_progress"))]))
        self.assertGreater(self.reloj.t, d.TIEMPO_MAX_PUBLICACION)

    def test_ok_pero_sin_release(self):
        ej = EjecutorRuns([runs_json(run_publicar())], release=(1, "", "release not found"))
        with self.assertRaisesRegex(d.ErrorPublicacion, "v1.2.0") as ctx:
            self.esperar(ej)
        self.assertEqual(ctx.exception.url_run, URL_RUN)

    def test_error_puntual_de_gh_no_aborta(self):
        ej = EjecutorRuns([(1, "", "HTTP 502"), runs_json(run_publicar())])
        self.assertEqual(self.esperar(ej), URL_RUN)

    def test_error_puntual_al_ver_la_release_no_aborta(self):
        respuestas = [(1, "", "HTTP 502"), (0, "{}", "")]
        ej = EjecutorRuns([runs_json(run_publicar())])
        ej.release = None

        def llamar(*args, cwd=None, timeout=None):
            if args[:3] == ("gh", "release", "view"):
                return respuestas.pop(0)
            return ej(*args, cwd=cwd, timeout=timeout)

        self.assertEqual(self.esperar(llamar), URL_RUN)


# --- ARQ-10: un solo camino de despliegue (job deploy de ci.yml / publish.sh) ---------------
CI_CON_DEPLOY = """name: Tests
on: [push]
jobs:
  tests:
    runs-on: ubuntu-latest
  deploy:  # despliega
    needs: tests
"""


def escribir_ci(ruta, texto):
    flujos = Path(ruta) / ".github" / "workflows"
    flujos.mkdir(parents=True, exist_ok=True)
    (flujos / "ci.yml").write_text(texto)


class TestScriptPublicacion(unittest.TestCase):
    def test_prefiere_publish_y_cae_en_publicar(self):
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp)
            (ruta / "scripts").mkdir()
            self.assertEqual(d.script_publicacion(ruta), ruta / "scripts" / "publicar.sh")  # ninguno
            (ruta / "scripts" / "publicar.sh").write_text("")
            self.assertEqual(d.script_publicacion(ruta), ruta / "scripts" / "publicar.sh")
            (ruta / "scripts" / "publish.sh").write_text("")
            self.assertEqual(d.script_publicacion(ruta), ruta / "scripts" / "publish.sh")


class TestTieneJobDeploy(unittest.TestCase):
    def detecta(self, texto):
        with tempfile.TemporaryDirectory() as tmp:
            if texto is not None:
                escribir_ci(tmp, texto)
            return d.tiene_job_deploy(Path(tmp))

    def test_con_job(self):
        self.assertTrue(self.detecta(CI_CON_DEPLOY))

    def test_sin_job(self):
        self.assertFalse(self.detecta("name: Tests\njobs:\n  tests:\n    runs-on: x\n"))

    def test_sin_ci_yml(self):
        self.assertFalse(self.detecta(None))

    def test_deploy_en_comentario_o_otro_nivel(self):
        self.assertFalse(self.detecta("jobs:\n  tests:\n    # deploy:\n    steps:\n      deploy:\n"))
        self.assertFalse(self.detecta("# jobs:\n#   deploy:\njobs:\n  tests:\n    runs-on: x\n"))
        self.assertFalse(self.detecta("jobs:\n  tests:\n    runs-on: x\nenv:\n  deploy: 1\n"))
        self.assertFalse(self.detecta("jobs:\n  deployer:\n    runs-on: x\n"))


def jobs_json(**conclusiones):
    jobs = [{"name": n, "status": "completed", "conclusion": c} for n, c in conclusiones.items()]
    return 0, json.dumps({"jobs": jobs}), ""


class EjecutorJobs(EjecutorRuns):
    """Como EjecutorRuns, más `gh run view <id> --json jobs`."""

    def __init__(self, respuestas_runs, jobs=None, **kw):
        super().__init__(respuestas_runs, **kw)
        self.jobs = jobs or jobs_json(tests="success", deploy="success")

    def __call__(self, *args, cwd=None, timeout=None):
        if args[:3] == ("gh", "run", "view"):
            self.llamadas.append(args)
            return self.jobs
        return super().__call__(*args, cwd=cwd, timeout=timeout)


class TestEsperarPublicacionConJob(unittest.TestCase):
    def esperar(self, ejecutor):
        reloj = Reloj()
        try:
            return d.esperar_publicacion(SHA_MERGE, "1.2.0", Path("."), ejecutar=ejecutor,
                                         dormir=reloj.dormir, reloj=reloj, workflow="ci.yml", job="deploy")
        finally:
            self.reloj = reloj

    def test_ok_sin_exigir_release(self):
        ej = EjecutorJobs([runs_json(run_publicar())], release=(1, "", "release not found"))
        self.assertEqual(self.esperar(ej), URL_RUN)
        run_list = next(a for a in ej.llamadas if a[:3] == ("gh", "run", "list"))
        self.assertEqual(run_list[run_list.index("--workflow") + 1], "ci.yml")
        self.assertNotIn("jobs", run_list[run_list.index("--json") + 1].split(","))  # gh run list no lo admite
        vista = next(a for a in ej.llamadas if a[:3] == ("gh", "run", "view"))
        self.assertEqual(vista[:4], ("gh", "run", "view", "123"))
        self.assertIn("jobs", vista)
        self.assertFalse(any(a[:3] == ("gh", "release", "view") for a in ej.llamadas))

    def test_job_deploy_en_fallo_o_saltado(self):
        for conclusion in ("failure", "skipped", "cancelled"):
            with self.subTest(conclusion=conclusion):
                ej = EjecutorJobs([runs_json(run_publicar())], jobs=jobs_json(tests="failure", deploy=conclusion))
                with self.assertRaises(d.ErrorPublicacion) as ctx:
                    self.esperar(ej)
                self.assertIn("deploy", str(ctx.exception))
                self.assertEqual(ctx.exception.url_run, URL_RUN)

    def test_run_sin_job_deploy(self):
        ej = EjecutorJobs([runs_json(run_publicar())], jobs=jobs_json(tests="success"))
        with self.assertRaisesRegex(d.ErrorPublicacion, "deploy"):
            self.esperar(ej)

    def test_run_pendiente_y_luego_ok(self):
        ej = EjecutorJobs([runs_json(), runs_json(run_publicar(status="in_progress")), runs_json(run_publicar())])
        self.assertEqual(self.esperar(ej), URL_RUN)

    def test_run_fallido_lanza_error(self):
        ej = EjecutorJobs([runs_json(run_publicar(conclusion="failure"))])
        with self.assertRaises(d.ErrorPublicacion):
            self.esperar(ej)

    def test_run_ausente_timeout(self):
        with self.assertRaisesRegex(d.ErrorPublicacion, "ci.yml.*no apareci"):
            self.esperar(EjecutorJobs([runs_json()]))

    def test_gh_run_list_falla(self):
        with self.assertRaisesRegex(d.ErrorPublicacion, "gh run list"):
            self.esperar(EjecutorJobs([(1, "", "HTTP 502")]))

    def test_error_puntual_al_leer_jobs_se_reintenta(self):
        ej = EjecutorJobs([runs_json(run_publicar())])
        respuestas = [(1, "", "HTTP 502"), jobs_json(deploy="success")]
        ej.jobs = None

        def llamar(*args, cwd=None, timeout=None):
            if args[:3] == ("gh", "run", "view"):
                return respuestas.pop(0)
            return ej(*args, cwd=cwd, timeout=timeout)

        self.assertEqual(self.esperar(llamar), URL_RUN)

    def test_gh_falla_siempre_al_leer_jobs_da_timeout(self):
        ej = EjecutorJobs([runs_json(run_publicar())], jobs=(1, "", "HTTP 502"))
        with self.assertRaisesRegex(d.ErrorPublicacion, "[Tt]iempo"):
            self.esperar(ej)


class TestPublicarConJobDeploy(BasePublicar, unittest.TestCase):
    """ARQ-10: con un job deploy en ci.yml el despachador crea tag y release, espera al run
    de ci.yml y no ejecuta ningún script."""

    def setUp(self):
        super().setUp()
        escribir_ci(self.ruta, CI_CON_DEPLOY)

    def ejecutor(self, jobs=None):
        return EjecutorFalso(["OPEN", "MERGED"], [checks_json(check("pass"))], respuestas={
            ("gh", "run", "list"): runs_json(run_publicar()),
            ("gh", "run", "view"): jobs or jobs_json(tests="success", deploy="success"),
        })

    def test_tag_release_espera_y_no_ejecuta_scripts(self):
        version, url = self.publicar(self.ejecutor())
        self.assertEqual((version, url), ("1.2.0", URL_PR))
        self.assertTrue(any(a[:2] == ("git", "tag") for a in self.orden))
        self.assertTrue(any(a[:3] == ("gh", "release", "create") for a in self.orden))
        self.assertFalse(any(str(a[0]).endswith((".sh")) for a in self.orden))
        i_tag = self.indice(lambda a: a[:2] == ("git", "tag"))
        i_release = self.indice(lambda a: a[:3] == ("gh", "release", "create"))
        i_run = self.indice(lambda a: a[:3] == ("gh", "run", "list"))
        self.assertLess(i_tag, i_release)
        self.assertLess(i_release, i_run)
        run_list = self.orden[i_run]
        self.assertEqual(run_list[run_list.index("--workflow") + 1], "ci.yml")
        self.assertEqual(run_list[run_list.index("--commit") + 1], SHA_MERGE)

    def test_deploy_en_fallo_es_error_publicacion(self):
        with self.assertRaises(d.ErrorPublicacion) as ctx:
            self.publicar(self.ejecutor(jobs=jobs_json(tests="failure", deploy="skipped")))
        self.assertFalse(d.debe_devolver(ctx.exception))
        self.assertFalse(self.cierres())
        self.assertFalse(any(str(a[0]).endswith(".sh") for a in self.orden))

    def test_publicar_yml_tiene_prioridad(self):
        (self.ruta / ".github" / "workflows" / "publicar.yml").write_text("name: Publicar\n")
        ej = EjecutorFalso(["OPEN", "MERGED"], [checks_json(check("pass"))], respuestas={
            ("gh", "run", "list"): runs_json(run_publicar()), ("gh", "release", "view"): (0, "{}", "")})
        self.publicar(ej)
        run_list = next(a for a in self.orden if a[:3] == ("gh", "run", "list"))
        self.assertEqual(run_list[run_list.index("--workflow") + 1], "publicar.yml")
        self.assertFalse(any(a[:2] == ("git", "tag") for a in self.orden))


class TestPublicarCaminoAntiguo(BasePublicar, unittest.TestCase):
    def scripts_ejecutados(self):
        return [str(a[0]) for a in self.orden if str(a[0]).endswith(".sh")]

    def ejecutor(self):
        return EjecutorFalso(["OPEN", "MERGED"], [checks_json(check("pass"))])

    def test_usa_publicar_sh_si_no_hay_publish_sh(self):
        (self.ruta / "scripts").mkdir()
        (self.ruta / "scripts" / "publicar.sh").write_text("")
        self.publicar(self.ejecutor())
        self.assertEqual(self.scripts_ejecutados(), [str(self.ruta / "scripts" / "publicar.sh")])

    def test_prefiere_publish_sh(self):
        (self.ruta / "scripts").mkdir()
        for nombre in ("publicar.sh", "publish.sh"):
            (self.ruta / "scripts" / nombre).write_text("")
        self.publicar(self.ejecutor())
        self.assertEqual(self.scripts_ejecutados(), [str(self.ruta / "scripts" / "publish.sh")])
        self.assertTrue(any(a[:2] == ("git", "tag") for a in self.orden))


class TestBloquear(unittest.TestCase):
    def bloquear(self, **kw):
        llamadas, comentarios = [], []
        with mock.patch.object(d, "jira", lambda *a: llamadas.append(a) or ""), \
                mock.patch.object(d, "comentar", lambda clave, texto: comentarios.append(texto)):
            d.bloquear({"clave": "ARQ-9"}, f"Falló la publicación: {URL_RUN}", Path("/tmp/x.log"), **kw)
        return llamadas, comentarios

    def test_devolver_por_defecto_vuelve_a_por_hacer(self):
        llamadas, comentarios = self.bloquear()
        self.assertIn(("issue", "move", "ARQ-9", d.T_POR_HACER), llamadas)
        self.assertTrue(any("--label" in a and d.ETIQUETA_BLOQUEO in a for a in llamadas))
        self.assertEqual(len(comentarios), 1)

    def test_sin_devolver_no_mueve_pero_etiqueta_y_comenta(self):
        llamadas, comentarios = self.bloquear(devolver=False)
        self.assertFalse(any(a[:2] == ("issue", "move") for a in llamadas))
        self.assertTrue(any("--label" in a and d.ETIQUETA_BLOQUEO in a for a in llamadas))
        self.assertEqual(len(comentarios), 1)
        texto = comentarios[0]
        self.assertIn(URL_RUN, texto)
        self.assertIn("main", texto)
        self.assertIn("gh run rerun 123", texto)
        self.assertIn("forzar", texto)
        self.assertIn("Listo", texto)

    def test_debe_devolver_segun_la_excepcion(self):
        self.assertTrue(d.debe_devolver(RuntimeError("x")))
        self.assertTrue(d.debe_devolver(d.ErrorCI("x")))
        self.assertFalse(d.debe_devolver(d.ErrorPublicacion("x", url_run=URL_RUN)))

    def test_id_de_run(self):
        self.assertEqual(d.id_de_run(f"bla {URL_RUN} bla"), "123")
        self.assertIsNone(d.id_de_run("sin enlace"))


# --- Regresión -----------------------------------------------------------------------------
class TestRegresion(unittest.TestCase):
    def test_subir_version(self):
        self.assertEqual(d.subir_version("1.1.0", "Bug"), "1.1.1")
        self.assertEqual(d.subir_version("1.1.3", "error"), "1.1.4")
        self.assertEqual(d.subir_version("1.1.3", "Task"), "1.2.0")
        self.assertEqual(d.subir_version("1.9.0", "Historia"), "1.10.0")

    def test_slug(self):
        self.assertEqual(d.slug("Añadir la escala Rankine"), "anadir-la-escala-rankine")
        self.assertEqual(d.slug("¡¡!!"), "tarea")
        self.assertLessEqual(len(d.slug("x" * 100)), 40)
        self.assertFalse(d.slug("a" * 39 + " b").endswith("-"))


# --- Multiproyecto -------------------------------------------------------------------------
class TestProyectos(unittest.TestCase):
    def test_cada_clave_va_a_su_repo(self):
        repo_arq = Path(os.environ.get("DESPACHADOR_REPO_ARQ") or RAIZ)  # ARQ-164
        self.assertEqual(d.proyecto_de("ARQ-12").repo, repo_arq)
        huella_bolo = hashlib.sha256(os.fsencode(str((RAIZ.parent / "bolometro").resolve()))).hexdigest()[:12]
        huella_arq = hashlib.sha256(os.fsencode(str(repo_arq.resolve()))).hexdigest()[:12]
        with mock.patch.object(d, "id_arranque", return_value="boot-id"), \
                mock.patch.dict(d.os.environ, {"GITHUB_ACTIONS": "", "RUNNER_TEMP": ""}):
            bolo = d.proyecto_de("BOLO-3")
            self.assertEqual(bolo.repo, RAIZ.parent / "bolometro")
            self.assertEqual(bolo.worktrees, Path(f"/tmp/agentes-lab-worktrees/bolometro-{huella_bolo}/boot-id").resolve())
            self.assertEqual(d.proyecto_de("ARQ-1").worktrees,
                             (Path("/tmp/agentes-lab-worktrees") / f"{repo_arq.name.lower()}-{huella_arq}" / "boot-id").resolve())
        self.assertIn("bolometro", bolo.web)

    def test_proyecto_desconocido_lanza_error(self):
        with self.assertRaises(ValueError):
            d.proyecto_de("OTRO-1")

    def test_jql_incluye_todos_los_proyectos(self):
        self.assertIn("project IN (ARQ, BOLO)", d.JQL_PENDIENTES)
        self.assertIn("bloqueado", d.JQL_PENDIENTES)

    def test_worktree_en_el_repo_del_proyecto(self):
        with tempfile.TemporaryDirectory() as tmp:
            falso = d.Proyecto("BOLO", Path(tmp) / "bolometro", "https://x")
            llamadas = []
            env = {"GITHUB_ACTIONS": "true", "RUNNER_TEMP": tmp,
                   "DESPACHADOR_WORKTREES": str(Path(tmp) / "worktrees")}
            with mock.patch.dict(d.PROYECTOS, {"BOLO": falso}), mock.patch.dict(d.os.environ, env), \
                    mock.patch.object(d, "id_arranque", side_effect=AssertionError("Actions no usa boot id")), \
                    mock.patch.object(d, "sh", lambda *a, **kw: llamadas.append((a, kw.get("cwd"))) or ""):
                ruta, rama = d.preparar_worktree({"clave": "BOLO-3", "resumen": "Más conciertos"})
            huella = hashlib.sha256(os.fsencode(str(falso.repo.resolve()))).hexdigest()[:12]
            self.assertEqual(ruta, Path(tmp).resolve() / "worktrees" / f"bolometro-{huella}" / "runner" / "BOLO-3")
            self.assertEqual(rama, "BOLO-3-mas-conciertos")
            self.assertTrue(all(Path(cwd).resolve() == falso.repo.resolve() for _, cwd in llamadas))


# --- Modo nube (ARQ-8) --------------------------------------------------------------------
class TestChecksPorProyecto(unittest.TestCase):
    def test_fusionar_con_revision_pasa_los_checks_configurados(self):
        from dataclasses import replace
        original = d.TODOS_LOS_PROYECTOS["BOLO"]
        personalizado = replace(original, checks=("tests", "a11y"))
        with mock.patch.dict(d.TODOS_LOS_PROYECTOS, {"BOLO": personalizado}), \
             mock.patch.object(d, "sh", return_value=SHA_HEAD), \
             mock.patch.object(d, "fusionar_con_puerta", return_value=SHA_MERGE) as fusionar:
            resultado = d.fusionar_con_revision({"clave": "BOLO-226"}, Path("/tmp/bolo"), "rama", URL_PR)
        self.assertEqual(resultado, SHA_MERGE)
        self.assertEqual(fusionar.call_args.kwargs["checks_requeridos"], ("tests", "a11y"))


class TestFiltroProyectos(unittest.TestCase):
    def test_sin_variable_todos(self):
        self.assertEqual(list(d.filtrar_proyectos(d.TODOS_LOS_PROYECTOS, {})), ["ARQ", "BOLO"])

    def test_solo_arq(self):
        r = d.filtrar_proyectos(d.TODOS_LOS_PROYECTOS, {"DESPACHADOR_PROYECTOS": "ARQ"})
        self.assertEqual(list(r), ["ARQ"])

    def test_espacios_y_minusculas(self):
        r = d.filtrar_proyectos(d.TODOS_LOS_PROYECTOS, {"DESPACHADOR_PROYECTOS": " arq , bolo "})
        self.assertEqual(list(r), ["ARQ", "BOLO"])

    def test_vacia_equivale_a_todos(self):
        r = d.filtrar_proyectos(d.TODOS_LOS_PROYECTOS, {"DESPACHADOR_PROYECTOS": "  "})
        self.assertEqual(list(r), ["ARQ", "BOLO"])

    def test_clave_desconocida(self):
        with self.assertRaises(ValueError) as cm:
            d.filtrar_proyectos(d.TODOS_LOS_PROYECTOS, {"DESPACHADOR_PROYECTOS": "ARQ,XXX"})
        self.assertIn("XXX", str(cm.exception))

    def test_construir_jql(self):
        jql = d.construir_jql(["ARQ"])
        self.assertIn("project IN (ARQ)", jql)
        self.assertIn("bloqueado", jql)
        self.assertIn("issuetype != Epic", jql)
        self.assertNotIn("BOLO", jql)
        # ARQ-223: lo manual o aplazado nunca se despacha, sin tener que marcarlo «bloqueado».
        self.assertIn("labels NOT IN (bloqueado, manual, aplazado)", jql)

    def test_siguiente_ticket_descarta_epica_con_etiqueta_de_talla(self):
        epic = {"key": "ARQ-42", "fields": {
            "issuetype": {"name": "Epic"}, "labels": ["talla-s"],
            "issuelinks": [], "description": "", "priority": {"name": "High"}}}
        elegir = lambda candidatos, *args, **kwargs: (candidatos[0] if candidatos else None, "test")
        with mock.patch.object(d, "api", return_value={"issues": [epic]}) as api_mock, \
                mock.patch.object(d, "filtrar_main_en_rojo", side_effect=lambda candidatos: candidatos), \
                mock.patch.object(d, "elegibles_para_motor", side_effect=lambda candidatos, *_: candidatos), \
                mock.patch.object(d, "elegir_ticket", side_effect=elegir), \
                mock.patch.object(d, "_detalle_ticket", side_effect=lambda candidato, _: candidato):
            self.assertIsNone(d.siguiente_ticket())
        self.assertIn("issuetype", api_mock.call_args.kwargs["params"]["fields"])


class TestRutasPorEntorno(unittest.TestCase):
    def test_id_arranque_de_macos_es_el_uuid_estable_del_kernel(self):
        uuid = "d8acd69d-4865-4eef-aaf9-eb8503ea08f5"
        d.id_arranque.cache_clear()
        resultado = subprocess.CompletedProcess(["sysctl"], 0, stdout=uuid.upper())
        with mock.patch.object(d.subprocess, "run", return_value=resultado) as run:
            self.assertEqual(d.id_arranque("darwin"), uuid)
            self.assertEqual(d.id_arranque("darwin"), uuid)
        run.assert_called_once_with(["sysctl", "-n", "kern.bootsessionuuid"], capture_output=True,
                                    text=True, timeout=5)
        d.id_arranque.cache_clear()

    def test_id_arranque_falla_cerrado_si_sysctl_falla(self):
        d.id_arranque.cache_clear()
        resultado = subprocess.CompletedProcess(["sysctl"], 1, stdout="", stderr="denegado")
        with mock.patch.object(d.subprocess, "run", return_value=resultado), \
                self.assertRaisesRegex(RuntimeError, "kern.bootsessionuuid"):
            d.id_arranque("darwin")
        d.id_arranque.cache_clear()

    def test_logs_por_defecto_y_por_entorno(self):
        self.assertEqual(d.ruta_logs({}), d.RAIZ_DESPACHADOR / "logs")
        self.assertEqual(d.ruta_logs({"DESPACHADOR_LOGS": "/tmp/l"}), Path("/tmp/l"))

    def test_worktrees_por_defecto_y_por_entorno(self):
        p = d.TODOS_LOS_PROYECTOS["ARQ"]
        huella = hashlib.sha256(os.fsencode(str(p.repo.resolve()))).hexdigest()[:12]
        repo_ruta = f"{p.repo.name.lower()}-{huella}"
        with mock.patch.object(d, "id_arranque", return_value="boot-id"):
            self.assertEqual(d.ruta_worktrees(p, {}),
                             (Path("/tmp/agentes-lab-worktrees") / repo_ruta / "boot-id").resolve())
            self.assertEqual(d.ruta_worktrees(p, {"DESPACHADOR_WORKTREES": "/tmp/w"}),
                             (Path("/tmp/w") / repo_ruta / "boot-id").resolve())
        self.assertEqual(d.ruta_worktrees(p, {"GITHUB_ACTIONS": "true", "RUNNER_TEMP": "/tmp/runner"}),
                         (Path("/tmp/runner/worktrees") / repo_ruta / "runner").resolve())

    def test_repos_con_mismo_nombre_no_comparten_worktrees(self):
        primero = d.Proyecto("ARQ", Path("/tmp/checkout-a/repo"), "https://x")
        segundo = d.Proyecto("ARQ", Path("/tmp/checkout-b/repo"), "https://x")
        env = {"GITHUB_ACTIONS": "true", "RUNNER_TEMP": "/tmp/runner"}
        self.assertNotEqual(d.ruta_worktrees(primero, env), d.ruta_worktrees(segundo, env))

    def test_rechaza_worktrees_persistentes_o_raices_compartidas(self):
        p = d.TODOS_LOS_PROYECTOS["ARQ"]
        for ruta in ("/Users/jdt/worktrees", "/tmp"):
            with self.subTest(ruta=ruta), self.assertRaises(ValueError):
                d.ruta_worktrees(p, {"DESPACHADOR_WORKTREES": ruta})
        for env in ({"RUNNER_TEMP": "relativo", "GITHUB_ACTIONS": "true"},
                    {"RUNNER_TEMP": "/tmp", "GITHUB_ACTIONS": "true"},
                    {"RUNNER_TEMP": "/tmp/runner"}):
            with self.subTest(env=env), self.assertRaises(ValueError):
                d.ruta_worktrees(p, env)

    def test_proyecto_worktrees_respeta_el_entorno(self):
        p = d.Proyecto("ARQ", Path("/x/repo"), "https://x")
        huella = hashlib.sha256(os.fsencode(str(p.repo.resolve()))).hexdigest()[:12]
        with mock.patch.dict(d.os.environ, {"GITHUB_ACTIONS": "true", "RUNNER_TEMP": "/tmp/run",
                                            "DESPACHADOR_WORKTREES": "/tmp/run/w"}):
            self.assertEqual(p.worktrees, Path(f"/tmp/run/w/repo-{huella}/runner").resolve())

    def test_limpia_solo_raices_registradas_de_arranques_anteriores(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            proyecto = d.Proyecto("ARQ", repo, "https://x")
            huella = hashlib.sha256(os.fsencode(str(repo.resolve()))).hexdigest()[:12]
            base = Path(tmp) / "agentes-lab-worktrees" / f"repo-{huella}"
            raiz_actual = base / "boot-actual"
            anterior = base / "boot-anterior"
            no_gestionado = base / "datos-ajenos"
            base.parent.mkdir(mode=0o700, parents=True)
            base.mkdir(mode=0o700)
            anterior.mkdir(parents=True)
            (anterior / d.MARCA_RAIZ_WORKTREES).write_text(json.dumps({
                "owner": "agentes-lab", "repo": str(repo.resolve()), "boot_id": "boot-anterior"}))
            (anterior / "cambios-sin-commit").write_text("efímero")
            no_gestionado.mkdir()
            (no_gestionado / "conservar").write_text("dato ajeno")
            with mock.patch.object(d, "ruta_worktrees", return_value=raiz_actual), \
                    mock.patch.object(d, "sh") as sh:
                d._RAICES_WORKTREES_INICIADAS.clear()
                self.assertEqual(d.preparar_raiz_worktrees(proyecto), raiz_actual)
            self.assertFalse(anterior.exists())
            self.assertTrue((no_gestionado / "conservar").exists())
            self.assertEqual(d._marca_raiz_worktrees(raiz_actual, repo), {
                "owner": "agentes-lab", "repo": str(repo.resolve()), "boot_id": "boot-actual"})
            sh.assert_called_once_with("git", "worktree", "prune", cwd=repo, timeout=60)
            d._RAICES_WORKTREES_INICIADAS.clear()

    def test_repara_permisos_de_raiz_worktrees_del_usuario(self):
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp) / "worktrees"
            raiz.mkdir(mode=0o755)
            raiz.chmod(0o755)

            d._asegurar_directorio_worktrees(raiz)

            self.assertEqual(raiz.stat().st_mode & 0o777, 0o700)

    def test_rechaza_raiz_worktrees_ajena_sin_cambiar_permisos(self):
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp) / "worktrees"
            raiz.mkdir(mode=0o755)
            raiz.chmod(0o755)
            uid_actual = os.getuid()

            with mock.patch.object(d.os, "getuid", return_value=uid_actual + 1):
                with self.assertRaisesRegex(RuntimeError, "pertenecer al usuario"):
                    d._asegurar_directorio_worktrees(raiz)

            self.assertEqual(raiz.stat().st_mode & 0o777, 0o755)

    def test_rechaza_raiz_worktrees_que_es_enlace_simbolico(self):
        with tempfile.TemporaryDirectory() as tmp:
            destino = Path(tmp) / "datos"
            destino.mkdir()
            destino.chmod(0o755)
            raiz = Path(tmp) / "worktrees"
            raiz.symlink_to(destino, target_is_directory=True)

            with self.assertRaisesRegex(RuntimeError, "enlace simbólico"):
                d._asegurar_directorio_worktrees(raiz)

            self.assertEqual(destino.stat().st_mode & 0o777, 0o755)

    def test_poda_referencias_huerfanas_y_conserva_ramas_y_commits(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            def git(*args):
                return subprocess.run(["git", "-C", str(repo), *args], check=True,
                                      capture_output=True, text=True).stdout.strip()

            git("init", "-q")
            git("config", "user.name", "test")
            git("config", "user.email", "test@example.com")
            (repo / "base.txt").write_text("base\n")
            git("add", "base.txt")
            git("commit", "-qm", "base")
            base = Path(tmp) / "worktrees" / "repo"
            anterior = base / "boot-anterior"
            base.parent.mkdir(mode=0o700, parents=True)
            base.mkdir(mode=0o700)
            git("worktree", "add", "-qb", "ticket-arq-217", str(anterior), "HEAD")
            (anterior / "avance.txt").write_text("commit conservado\n")
            subprocess.run(["git", "-C", str(anterior), "add", "avance.txt"], check=True)
            subprocess.run(["git", "-C", str(anterior), "-c", "user.name=test", "-c",
                            "user.email=test@example.com", "commit", "-qm", "avance"], check=True)
            sha = git("rev-parse", "ticket-arq-217")
            (anterior / d.MARCA_RAIZ_WORKTREES).write_text(json.dumps({
                "owner": "agentes-lab", "repo": str(repo.resolve()), "boot_id": "boot-anterior"}))
            actual = base / "boot-actual"
            proyecto = d.Proyecto("ARQ", repo, "https://x")
            with mock.patch.object(d, "ruta_worktrees", return_value=actual):
                d._RAICES_WORKTREES_INICIADAS.clear()
                d.preparar_raiz_worktrees(proyecto)
            lista = git("worktree", "list", "--porcelain")
            self.assertFalse(anterior.exists())
            self.assertNotIn(str(anterior), lista)
            self.assertEqual(git("rev-parse", "ticket-arq-217"), sha)
            git("cat-file", "-e", f"{sha}^{{commit}}")
            d._RAICES_WORKTREES_INICIADAS.clear()

    def test_no_reutiliza_raiz_actual_con_datos_ajenos(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            raiz = Path(tmp) / "worktrees" / "repo" / "runner"
            raiz.parent.parent.mkdir(mode=0o700)
            raiz.parent.mkdir(mode=0o700)
            raiz.mkdir(mode=0o700)
            ajeno = raiz / "conservar"
            ajeno.write_text("dato ajeno")
            proyecto = d.Proyecto("ARQ", repo, "https://x")
            with mock.patch.object(d, "ruta_worktrees", return_value=raiz), \
                    mock.patch.object(d, "sh"):
                d._RAICES_WORKTREES_INICIADAS.clear()
                with self.assertRaisesRegex(RuntimeError, "no está vacía"):
                    d.preparar_raiz_worktrees(proyecto)
            self.assertEqual(ajeno.read_text(), "dato ajeno")
            d._RAICES_WORKTREES_INICIADAS.clear()

    def test_sin_filtro_en_el_entorno_del_test_todo_igual(self):
        # En el Mac (sin variables) los valores de import son los de siempre
        if not any(k.startswith("DESPACHADOR_") for k in d.os.environ):
            self.assertEqual(list(d.PROYECTOS), ["ARQ", "BOLO"])
            self.assertEqual(d.LOGS, RAIZ / "logs")


class TestCargarToken(unittest.TestCase):
    def test_con_variable_no_llama_a_security(self):
        env = {"JIRA_API_TOKEN": "abc"}
        with mock.patch.object(d, "sh") as sh:
            d.cargar_token(env, "darwin")
        sh.assert_not_called()
        self.assertEqual(env["JIRA_API_TOKEN"], "abc")

    def test_sin_variable_en_macos_usa_el_llavero(self):
        env = {}
        with mock.patch.object(d, "sh", return_value="del-llavero") as sh:
            d.cargar_token(env, "darwin")
        self.assertEqual(sh.call_args.args[0], "security")
        self.assertEqual(env["JIRA_API_TOKEN"], "del-llavero")

    def test_sin_variable_en_linux_error_claro(self):
        with mock.patch.object(d, "sh") as sh:
            with self.assertRaises(RuntimeError) as cm:
                d.cargar_token({}, "linux")
        sh.assert_not_called()
        self.assertIn("JIRA_API_TOKEN", str(cm.exception))


class TestEntornoAgente(unittest.TestCase):
    ENV = {"GH_TOKEN": "g", "GITHUB_TOKEN": "h", "DESPACHADOR_GH_TOKEN": "i",
           "JIRA_API_TOKEN": "j", "CLAUDE_CODE_OAUTH_TOKEN": "c", "PATH": "/bin"}

    def test_quita_tokens_de_github_y_conserva_el_resto(self):
        r = d.entorno_agente(self.ENV)
        for k in ("GH_TOKEN", "GITHUB_TOKEN", "DESPACHADOR_GH_TOKEN"):
            self.assertNotIn(k, r)
        for k in ("PATH",):
            self.assertEqual(r[k], self.ENV[k])
        self.assertIn("GH_TOKEN", self.ENV)  # no muta el original

    def test_lanzar_agente_pasa_ese_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp)
            (ruta / "scripts").mkdir()
            (ruta / "scripts" / "prompt-agente.md").write_text("{clave} {resultado}")
            subprocess.run(["git", "init", str(ruta)], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(ruta), "add", "scripts/prompt-agente.md"], check=True)
            subprocess.run(["git", "-C", str(ruta), "-c", "user.name=Test", "-c",
                            "user.email=test@example.invalid", "commit", "-m", "base"],
                           check=True, capture_output=True)
            resultado = ruta / "res.json"
            t = {"clave": "ARQ-1", "rama": "test-branch"}

            def falso(*a, **kw):
                resultado.write_text('{"resultado": "ok", "plan": "plan de prueba"}')
                almacen = d.traspasos.AlmacenEjecuciones(ruta / "logs")
                puntero = almacen.raiz / "ARQ-1" / "incompleta.json"
                estado = json.loads(puntero.read_text())
                estado_path = puntero.parent / estado["execution_id"] / "estado.json"
                plan = estado_path.parent / "plan.md"
                plan.write_text("plan de prueba")
                evidencia = estado_path.parent / "evidencia.json"
                evidencia.write_text(json.dumps({"tests": [{"name": "suite", "status": "not_run"}],
                                                 "pending": ["implementación", "revisión"]}))
                d.traspasos.checkpoint(estado_path, "planificada", plan, evidence_path=evidencia)
                evidencia.write_text(json.dumps({"tests": [{"name": "suite", "status": "not_run"}],
                                                 "pending": ["revisión"]}))
                d.traspasos.checkpoint(estado_path, "implementada", evidence_path=evidencia)
                hallazgos = estado_path.parent / "hallazgos.md"
                hallazgos.write_text("APROBADO")
                evidencia.write_text(json.dumps({"tests": [{"name": "suite", "status": "not_run"}],
                                                 "pending": ["CI/PR"]}))
                d.traspasos.checkpoint(estado_path, "revisada", findings_path=hallazgos,
                                       evidence_path=evidencia)
                d.traspasos.checkpoint(estado_path, "completada", evidence_path=evidencia)
                return mock.Mock(returncode=0)

            with mock.patch.dict(d.os.environ, self.ENV, clear=True), \
                    mock.patch.object(d, "CONSUMO", ruta / "consumo.jsonl"), \
                    mock.patch.object(d, "LOGS", ruta / "logs"), \
                    mock.patch.object(d, "exigir_guardarrailes"), \
                    mock.patch.object(d, "comentar"), \
                    mock.patch.object(d.subprocess, "run", side_effect=falso) as run:
                d.lanzar_agente(t, ruta, resultado, ruta / "a.log",
                                plantilla_path=ruta / "scripts" / "prompt-agente.md")
            kw = run.call_args.kwargs
            self.assertNotIn("GH_TOKEN", kw["env"])
            self.assertNotIn("JIRA_API_TOKEN", kw["env"])
            self.assertIn("auto", run.call_args.args[0])  # permisos por defecto

    def test_permisos_configurables(self):
        self.assertEqual(d.modo_permisos({}), "auto")
        self.assertEqual(d.modo_permisos({"DESPACHADOR_PERMISOS": "bypassPermissions"}), "bypassPermissions")


class TestSimularGithubOutput(unittest.TestCase):
    def test_escribe_hay_ticket(self):
        with tempfile.TemporaryDirectory() as tmp:
            salida = Path(tmp) / "out"
            env = {"GITHUB_OUTPUT": str(salida)}
            d.escribir_salida({"clave": "ARQ-3"}, env)
            self.assertEqual(salida.read_text().splitlines(), ["hay_ticket=true", "clave=ARQ-3"])
            salida.write_text("")
            d.escribir_salida(None, env)
            self.assertEqual(salida.read_text().splitlines(), ["hay_ticket=false"])

    def test_sin_variable_no_escribe(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch("builtins.open") as abrir:
            d.escribir_salida({"clave": "ARQ-3"}, {})
            abrir.assert_not_called()


class TestDescripcionLog(unittest.TestCase):
    def test_local(self):
        self.assertEqual(d.descripcion_log(Path("/tmp/x.log"), {}), "Log: /tmp/x.log")

    def test_en_actions(self):
        env = {"GITHUB_SERVER_URL": "https://github.com", "GITHUB_REPOSITORY": "o/r",
               "GITHUB_RUN_ID": "99"}
        self.assertEqual(d.descripcion_log(Path("/tmp/x.log"), env),
                         "Log (artefacto del run): https://github.com/o/r/actions/runs/99")


class TestPlistPorDefecto(unittest.TestCase):
    def test_plist_no_define_filtro(self):
        texto = (RAIZ / "scripts" / "despachador.plist").read_text()
        # ARQ-164: solo se permiten DESPACHADOR_LOGS y DESPACHADOR_PYTHON (nunca filtros)
        for filtro in ("DESPACHADOR_PROYECTOS", "DESPACHADOR_MOTOR", "DESPACHADOR_CLAVE"):
            self.assertNotIn(filtro, texto)
        resto = texto.replace("DESPACHADOR_LOGS", "").replace("DESPACHADOR_PYTHON", "").replace("DESPACHADOR_REPO_ARQ", "")
        self.assertNotIn("DESPACHADOR_", resto)


def reg(clave, coste, dia=1, talla="S", **extra):
    return {"clave": clave, "talla": talla, "coste": coste, "inicio": f"2026-12-{dia:02d}T10:00:00", **extra}


class TestCalibracion(unittest.TestCase):
    S = d.TALLAS["talla-s"]

    def test_media_con_minimo_de_muestras(self):
        r = [reg("A-1", 0.2, 1), reg("A-2", 0.3, 2)]
        self.assertEqual(d.coste_estimado(self.S, []), 0.55)
        self.assertEqual(d.coste_estimado(self.S, r), 0.55)
        self.assertAlmostEqual(d.coste_estimado(self.S, r + [reg("A-3", 0.4, 3)]), 0.3)

    def test_solo_las_ultimas_n(self):
        r = [reg("V-1", 1.0, 1)] + [reg(f"A-{i}", 0.2, i + 1) for i in range(1, 11)]
        self.assertAlmostEqual(d.coste_estimado(self.S, r), 0.2)

    def test_filtra_y_cuenta_una_vez_por_clave(self):
        r = [reg("A-1", 0.9, 1), reg("A-1", 0.3, 2), reg("A-1", 0, 3), reg("A-2", 0.5, 4, limite=True),
             reg("A-3", 0.5, 5, talla="M"), {"inicio": "2026-12-01T00:00:00"}]
        self.assertEqual([m["coste"] for m in d.muestras(r, self.S)], [0.3])

    def test_acotada_al_tope_y_cambia_cabe(self):
        caras = [reg(f"A-{i}", 5.0, i) for i in (1, 2, 3)]
        self.assertEqual(d.coste_estimado(self.S, caras), self.S.tope)
        baratas = [reg(f"A-{i}", 0.1, i) for i in (1, 2, 3)]
        p = d.Presupuesto(dia=0.3, ventana_5h=None, semana=100, descanso=0)
        ahora = d.dt.datetime(2026, 12, 20, 12)
        self.assertFalse(d.cabe(self.S, [], ahora, p)[0])
        self.assertTrue(d.cabe(self.S, baratas, ahora, p)[0])
        self.assertEqual(self.S.coste_medio, 0.55)

    def test_aviso_con_dos_de_tres_en_el_tope(self):
        r = [reg("A-1", 1.8, 1), reg("A-2", 0.2, 2), reg("A-3", 0.2, 3)]
        with mock.patch.object(d, "log") as log:
            d.aviso_talla(r, self.S)
            log.assert_not_called()
            d.aviso_talla(r + [reg("A-4", 1.9, 4)], self.S)
            d.aviso_talla(r[:1] + [reg("A-4", 1.9, 4)], self.S)
        self.assertIn("posible talla mal asignada", log.call_args.args[0])
        self.assertIn("A-4", log.call_args.args[0])

    def test_aviso_mismo_ticket_varias_veces_en_el_tope(self):
        r = [reg("A-1", 1.8, i) for i in (1, 2, 3)]
        with mock.patch.object(d, "log") as log:
            d.aviso_talla(r[:1], self.S)
            log.assert_not_called()
            d.aviso_talla(r, self.S)
        log.assert_called_once()
        self.assertIn("A-1 llegó al tope 3 veces", log.call_args.args[0])

    def test_tabla(self):
        vacia = d.tabla_consumo([])
        self.assertIn("por defecto", vacia)
        self.assertNotIn("medida", vacia)
        llena = d.tabla_consumo([reg(f"A-{i}", c, i) for i, c in ((1, 0.2), (2, 0.3), (3, 0.4))])
        fila = next(x for x in llena.splitlines() if x.startswith("S "))
        for esperado in ("0.30", "0.10", "medida", "1.80", "17%"):
            self.assertIn(esperado, fila)

    def test_opcion_consumo_sin_api(self):
        with mock.patch.object(d.sys, "argv", ["x", "--consumo"]), \
                mock.patch.object(d, "CONSUMO", Path("/no/existe")), \
                mock.patch.object(d, "api") as api, mock.patch.object(d, "cargar_token") as token, \
                mock.patch("builtins.print") as imprimir:
            self.assertEqual(d.main(), 0)
        api.assert_not_called()
        token.assert_not_called()
        imprimir.assert_called_once()


class TestRegistroDeEjecucion(unittest.TestCase):
    def test_actualizar_solo_su_linea(self):
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "c.jsonl"
            otra = '{"clave":"A-1",  "inicio":"x"}'
            ruta.write_text(otra + '\nrota\n{"clave": "A-2", "inicio": "y"}\n')
            d.actualizar_consumo(ruta, "A-2", "y", {"resultado": "ok"})
            lineas = ruta.read_text().splitlines()
            self.assertEqual(lineas[:2], [otra, "rota"])
            self.assertEqual(json.loads(lineas[2])["resultado"], "ok")

    def ejecutar_main(self, verificar=None):
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp)
            (ruta / "scripts").mkdir()
            (ruta / "scripts" / "prompt-agente.md").write_text("{clave}")
            t = {"clave": "ARQ-1", "tipo": "Task", "resumen": "r", "talla": d.TALLAS["talla-s"]}

            def falso(*a, **kw):
                completar_fases(d, "ARQ-1")
                d.ruta_resultado("ARQ-1").write_text('{"resultado": "ok", "plan": "Plan de prueba"}')
                kw["stdout"].write(json.dumps({"total_cost_usd": 0.4,
                                               "subagent_stats": {"by_type": {"revisor": 1}}}))
                return mock.Mock(returncode=0)

            dobles = {n: mock.DEFAULT for n in (
                "comentar", "cargar_token", "reclamar", "anotar_presupuesto", "cerrar_en_jira", "log",
                "bloquear", "anotar_coste_real", "limpiar", "exigir_sin_rama_previa", "exigir_guardarrailes")}
            with mock.patch.multiple(d, LOGS=ruta, CONSUMO=ruta / "c.jsonl", PAUSA=ruta / "p", **dobles), \
                    mock.patch.object(d, "RUTA_PROMPT_AGENTE", ruta / "scripts" / "prompt-agente.md"), \
                    mock.patch.object(d, "siguiente_ticket", side_effect=[t, None]), \
                    mock.patch.object(d, "preparar_worktree", return_value=(ruta, "rama")), \
                    mock.patch.object(d, "verificar", side_effect=verificar), \
                    mock.patch.object(d, "publicar", return_value=("1.0.0", "url")), \
                    mock.patch.object(d.sys, "argv", ["x"]), \
                    mock.patch.object(d.subprocess, "run", side_effect=falso):
                d.main()
            return d.leer_consumo(ruta / "c.jsonl")[0]

    def test_main_guarda_los_campos_nuevos(self):
        r = self.ejecutar_main()
        self.assertEqual((r["resultado"], r["verde_primera"], r["rondas_revisor"], r["tope"]), ("ok", True, 1, 1.80))
        self.assertIn("tokens", r)

    def test_main_con_tests_en_rojo(self):
        r = self.ejecutar_main(verificar=RuntimeError("rojo"))
        self.assertEqual((r["resultado"], r["verde_primera"]), ("fallo", False))


class VerificarNpm(unittest.TestCase):
    """verificar() instala con `npm ci` (si hay lock) antes de `npm test`."""

    def ejecutar(self, archivos, fallar_en=None):
        llamadas = []

        def sh_falso(*args, cwd=None, timeout=600, check=True):
            llamadas.append((args, cwd))
            if args[:2] == ("git", "status"):
                return ""
            if args[:2] == ("git", "rev-list"):
                return "1"
            if fallar_en and args[:len(fallar_en)] == fallar_en:
                raise RuntimeError("falla " + " ".join(args))
            return ""

        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp)
            for nombre in archivos:
                (ruta / nombre).write_text("{}")
            error = None
            with mock.patch.object(d, "sh", sh_falso):
                try:
                    d.verificar(ruta)
                except RuntimeError as e:
                    error = e
        return llamadas, error, ruta

    def npm(self, llamadas):
        return [a for a, _ in llamadas if a[0] == "npm"]

    def test_con_lock_ci_antes_de_test(self):
        llamadas, error, ruta = self.ejecutar(["package.json", "package-lock.json"])
        self.assertIsNone(error)
        self.assertEqual(self.npm(llamadas), [("npm", "ci"), ("npm", "test")])
        for args, cwd in llamadas:
            if args[0] == "npm":
                self.assertEqual(cwd, ruta)

    def test_sin_lock_solo_test(self):
        llamadas, _, _ = self.ejecutar(["package.json"])
        self.assertEqual(self.npm(llamadas), [("npm", "test")])

    def test_sin_package_json_no_hay_npm(self):
        llamadas, _, _ = self.ejecutar(["package-lock.json"])
        self.assertEqual(self.npm(llamadas), [])

    def test_ci_falla_no_ejecuta_test(self):
        llamadas, error, _ = self.ejecutar(["package.json", "package-lock.json"],
                                           fallar_en=("npm", "ci"))
        self.assertIsInstance(error, RuntimeError)
        self.assertEqual(self.npm(llamadas), [("npm", "ci")])


if __name__ == "__main__":
    unittest.main()


class TestLatido(unittest.TestCase):
    """ARQ-163: latido por pasada."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.ruta = self.tmp / "latido.json"
        p = mock.patch.object(d, "LATIDO", self.ruta)
        p.start()
        self.addCleanup(p.stop)
        self.notif = mock.Mock()
        import informe_consumo
        p2 = mock.patch.object(informe_consumo, "notificar", self.notif)
        p2.start()
        self.addCleanup(p2.stop)
        p3 = mock.patch.object(d, "RUTA_CONFIG", self.tmp / "no-existe.json")
        p3.start()
        self.addCleanup(p3.stop)
        p4 = mock.patch.object(sys, "argv", ["despachador.py"])
        p4.start()
        self.addCleanup(p4.stop)

    def leer(self):
        return json.loads(self.ruta.read_text())

    def test_exito(self):
        def fake(reloj=None):
            d._marca("hecho", "v1.0.0 url", "ARQ-1")
            return 0
        with mock.patch.object(d, "main", fake):
            self.assertEqual(d.main_con_latido(), 0)
        l = self.leer()
        self.assertEqual((l["resultado"], l["ticket"]), ("hecho", "ARQ-1"))
        self.assertEqual(l["version"], (RAIZ / "VERSION").read_text().strip())
        self.assertFalse(self.ruta.with_name("latido.json.tmp").exists())
        for k in ("inicio", "fin", "motivo", "traza"):
            self.assertIn(k, l)

    def test_espera(self):
        def fake(reloj=None):
            d._marca("espera", "presupuesto agotado")
            return 0
        with mock.patch.object(d, "main", fake):
            d.main_con_latido()
        self.assertEqual(self.leer()["resultado"], "espera")

    def test_excepcion_relanza_y_notifica_una_vez(self):
        def fake(reloj=None):
            raise AttributeError("'dict' object has no attribute 'splitlines'")
        with mock.patch.object(d, "main", fake):
            with self.assertRaises(AttributeError):
                d.main_con_latido()
            l = self.leer()
            self.assertEqual(l["resultado"], "error")
            self.assertIn("splitlines", l["traza"])
            self.assertLessEqual(len(l["traza"]), 1500)
            with self.assertRaises(AttributeError):  # la segunda caída seguida no vuelve a avisar
                d.main_con_latido()

    def test_error_notifica_con_titulo(self):
        import config_despachador
        cfg = mock.Mock(notificar=True)
        with mock.patch.object(config_despachador, "cargar", return_value=cfg), \
                mock.patch.object(d, "main", side_effect=RuntimeError("x")):
            with self.assertRaises(RuntimeError):
                d.main_con_latido()
        self.assertEqual(self.notif.call_count, 1)
        self.assertEqual(self.notif.call_args[0][0], "Despachador caído: ")

    def test_salto_agrupado_en_una_linea(self):
        issues = [{"key": f"X-{n}", "fields": {"labels": [], "issuelinks": [], "description": ""}} for n in range(3)]
        with mock.patch.object(d, "api", return_value={"issues": issues}), \
                mock.patch.object(d, "bloqueantes_pendientes", return_value=["X-9"]), \
                mock.patch.object(d, "log") as lg:
            d.siguiente_ticket()
        saltos = [c.args[0] for c in lg.call_args_list if c.args[0].startswith("Salto")]
        self.assertEqual(len(saltos), 1)
        self.assertIn("Salto 3 tickets con dependencias pendientes: X-0←X-9", saltos[0])
        self.assertLessEqual(len(saltos[0]), 300)


class TestAlternanciaProyectos(unittest.TestCase):
    """ARQ-173: dentro de la misma prioridad se alterna de proyecto."""

    @staticmethod
    def c(clave, prio="High"):
        return {"clave": clave, "etiquetas": ["talla-s"], "descripcion": "", "prioridad": prio}

    @staticmethod
    def reg(clave, inicio="2026-12-01T10:00:00"):
        return {"clave": clave, "inicio": inicio, "coste": 0.1}

    def claves(self, cands, regs):
        with mock.patch.object(d, "log"):
            return [x["clave"] for x in d.alternar_proyecto(cands, regs)]

    def test_ultimo_arq_elige_bolo(self):
        cands = [self.c("ARQ-1"), self.c("ARQ-2"), self.c("BOLO-1")]
        self.assertEqual(self.claves(cands, [self.reg("ARQ-0")])[0], "BOLO-1")

    def test_ultimo_bolo_elige_arq(self):
        cands = [self.c("BOLO-1"), self.c("ARQ-1")]
        self.assertEqual(self.claves(cands, [self.reg("BOLO-0")])[0], "ARQ-1")

    def test_usa_el_registro_mas_reciente(self):
        cands = [self.c("ARQ-1"), self.c("BOLO-1")]
        regs = [self.reg("ARQ-0", "2026-12-02T10:00:00"), self.reg("BOLO-0", "2026-12-01T10:00:00")]
        self.assertEqual(self.claves(cands, regs)[0], "BOLO-1")

    def test_prioridad_mayor_gana_a_la_alternancia(self):
        cands = [self.c("ARQ-1", "Highest"), self.c("BOLO-1", "High")]
        self.assertEqual(self.claves(cands, [self.reg("ARQ-0")]), ["ARQ-1", "BOLO-1"])

    def test_sin_registros_orden_actual(self):
        cands = [self.c("ARQ-1"), self.c("BOLO-1")]
        self.assertEqual(self.claves(cands, []), ["ARQ-1", "BOLO-1"])

    def test_un_solo_proyecto_orden_actual(self):
        cands = [self.c("ARQ-1"), self.c("ARQ-2")]
        self.assertEqual(self.claves(cands, [self.reg("ARQ-0")]), ["ARQ-1", "ARQ-2"])

    def test_elegir_ticket_respeta_hueco_de_presupuesto(self):
        cands = [self.c("ARQ-1"), self.c("BOLO-1")]
        ahora = d.dt.datetime(2026, 12, 2, 12, 0)
        with mock.patch.object(d, "log"), \
             mock.patch.object(d, "cabe", side_effect=[(False, "no cabe"), (True, "ok")]):
            elegido, _ = d.elegir_ticket(cands, [self.reg("ARQ-0")], ahora, d.Presupuesto())
        self.assertEqual(elegido["clave"], "ARQ-1")

    def test_solo_opencode_alterna(self):
        cands = [self.c("ARQ-1"), self.c("BOLO-1")]
        with mock.patch.object(d, "log"), \
             mock.patch.object(d, "api", return_value={"issues": []}), \
             mock.patch.object(d, "bloqueantes_pendientes", return_value=[]), \
             mock.patch.object(d, "filtrar_main_en_rojo", side_effect=lambda x: x), \
             mock.patch.object(d, "apto_opencode", return_value=True), \
             mock.patch.object(d, "TALLAS_OPENCODE", ("talla-s",), create=True), \
             mock.patch.object(d, "talla_de", return_value=mock.Mock(nombre="talla-s")), \
             mock.patch.object(d, "_detalle_ticket", side_effect=lambda e, r: e):
            with mock.patch.object(d, "api", return_value={"issues": [
                    {"key": x["clave"], "fields": {"labels": ["talla-s"], "description": "",
                                                   "priority": {"name": "High"}, "issuelinks": []}}
                    for x in cands]}), \
                 mock.patch.object(d, "dependencias_textuales_pendientes", return_value=[]):
                r = d.siguiente_ticket([self.reg("ARQ-0")], solo_opencode=True)
        self.assertEqual(r["clave"], "BOLO-1")


# --- ARQ-95: preview por PR ----------------------------------------------------------------
class TestAvisoPreview(unittest.TestCase):
    def setUp(self):
        proyecto = d.Proyecto("BOLO", Path("."), "https://w.sub.workers.dev", preview=True)
        self.comentarios = []
        for parche in (mock.patch.object(d, "proyecto_de", lambda clave: proyecto),
                       mock.patch.object(d, "comentar", lambda c, t: self.comentarios.append((c, t))),
                       mock.patch.object(d, "log", lambda m: None)):
            parche.start()
            self.addCleanup(parche.stop)

    def aviso(self):
        return d.avisador_preview("BOLO-1", URL_PR, Path("."))

    def test_check_en_verde_comenta_la_url_una_vez(self):
        avisar = self.aviso()
        avisar([check("pass", "preview")])
        avisar([check("pass", "preview")])
        self.assertEqual(self.comentarios, [("BOLO-1", f"Preview del PR {URL_PR}: https://w-pr-7.sub.workers.dev")])

    def test_ausente_en_rojo_o_pendiente_no_comenta(self):
        avisar = self.aviso()
        for checks in ([], [check("pass")], [check("fail", "preview")], [check("pending", "preview")]):
            avisar(checks)
        self.assertEqual(self.comentarios, [])

    def test_sin_checks_leidos_los_consulta(self):
        with mock.patch.object(d, "sh_resultado", lambda *a, **k: checks_json(check("pass", "preview"))):
            self.aviso()()
        self.assertEqual(len(self.comentarios), 1)

    def test_error_al_consultar_no_rompe(self):
        def falla(*a, **k):
            raise RuntimeError("sin red")
        with mock.patch.object(d, "sh_resultado", falla):
            self.aviso()()
        self.assertEqual(self.comentarios, [])

    def test_proyecto_sin_preview(self):
        with mock.patch.object(d, "proyecto_de", lambda c: d.Proyecto("ARQ", Path("."), "https://w.sub.workers.dev")):
            self.assertIsNone(self.aviso())

    def test_esperar_fusion_entrega_los_checks(self):
        vistos, reloj = [], Reloj()
        ej = EjecutorFalso(["OPEN", "MERGED"], [checks_json(check("pass", "preview"), check("pass"))])
        d.esperar_fusion(URL_PR, Path("."), ejecutar=ej, dormir=reloj.dormir, reloj=reloj,
                         al_ver_checks=vistos.append)
        self.assertEqual([c["name"] for c in vistos[0]], ["preview", "tests"])
