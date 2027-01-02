"""ARQ-30: presupuesto y coste real por ticket. Sin red: Jira es un doble en memoria y los
logs son sintéticos."""
import contextlib
import importlib.util
import io
import json
from tests.agente_simulado import completar_fases
import os
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))

if "despachador" in sys.modules:
    d = sys.modules["despachador"]
else:
    _spec = importlib.util.spec_from_file_location("despachador", RAIZ / "scripts" / "despachador.py")
    d = importlib.util.module_from_spec(_spec)
    sys.modules["despachador"] = d
    _spec.loader.exec_module(d)

import costes as c  # noqa: E402
import recuperar_costes as rec  # noqa: E402

NOMBRES = ("Presupuesto (EUR)", "Coste real (EUR)", "Cuota real (%)", "Tokens")
PRESUPUESTO, REAL, CUOTA, TOKENS = ("customfield_1", "customfield_2", "customfield_3", "customfield_4")
IDS = dict(zip(NOMBRES, (PRESUPUESTO, REAL, CUOTA, TOKENS)))


def modelo(entrada=10, salida=20, lectura=30, creacion=40, coste=0.5):
    return {"inputTokens": entrada, "outputTokens": salida, "cacheReadInputTokens": lectura,
            "cacheCreationInputTokens": creacion, "costUSD": coste}


def salida_claude(coste=0.5, **extra):
    datos = {"type": "result", "subtype": "success", "is_error": False, "total_cost_usd": coste,
             "usage": {"input_tokens": 1, "output_tokens": 1}, "modelUsage": {"sonnet": modelo(coste=coste)},
             "session_id": "sesion-secreta", "uuid": "uuid-secreto", "result": "texto del agente"}
    datos.update(extra)
    return json.dumps(datos)


def error_http(codigo):
    return urllib.error.HTTPError("https://jira.invalid", codigo, "error", {}, None)


class JiraFalso:
    """Doble de `api`: propiedad, editmeta y campos en memoria."""

    def __init__(self, campos=NOMBRES):
        self.campos = {IDS[n]: n for n in campos}
        self.propiedades, self.valores, self.llamadas = {}, {}, []
        self.fallos = {}  # (método, fragmento de ruta) -> excepción
        self.campos_rotos = set()  # ids cuya escritura da 400

    def __call__(self, metodo, ruta, cuerpo=None, params=None):
        self.llamadas.append((metodo, ruta, cuerpo))
        for (m, fragmento), error in self.fallos.items():
            if m == metodo and fragmento in ruta:
                raise error
        clave = ruta.split("/issue/")[1].split("/")[0]
        if ruta.endswith("/properties/consumo-agentes"):
            if metodo == "GET":
                if clave not in self.propiedades:
                    raise error_http(404)
                return {"key": "consumo-agentes", "value": json.loads(self.propiedades[clave])}
            self.propiedades[clave] = json.dumps(cuerpo)
            return None
        if ruta.endswith("/editmeta"):
            return {"fields": {i: {"name": n} for i, n in self.campos.items()}}
        if metodo == "GET":
            return {"fields": dict(self.valores.get(clave, {}))}
        if self.campos_rotos & set(cuerpo["fields"]):
            raise error_http(400)
        self.valores.setdefault(clave, {}).update(cuerpo["fields"])
        return None

    def registro(self, clave):
        return json.loads(self.propiedades[clave])


def ejecucion(ident, usd=1.0, estado="ok"):
    tokens = None if usd is None else {"entrada": 1, "salida": 2, "cache_lectura": 3, "cache_creacion": 4}
    return {"id": ident, "usd": usd, "tokens": tokens, "estado": estado}


class ConTmp(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def escribir(self, nombre, texto):
        ruta = self.tmp / nombre
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(texto)
        return ruta


# --- Conversión ----------------------------------------------------------------------------
class TestConversion(unittest.TestCase):
    def test_valores_base(self):
        f = c.factores_desde_env({})
        self.assertAlmostEqual(f.eur_semana, 5.009, places=3)
        self.assertAlmostEqual(c.a_eur(1, f), 0.04174, places=5)
        self.assertAlmostEqual(c.a_cuota(1, f), 0.8333, places=4)
        self.assertAlmostEqual(c.a_eur(35, f), 1.46, places=2)
        self.assertAlmostEqual(c.a_cuota(35, f), 29.2, places=1)

    def test_variables_de_entorno_con_coma(self):
        f = c.factores_desde_env({"DESPACHADOR_PRO_EUR_MES": "36", "DESPACHADOR_IVA": "0",
                                  "DESPACHADOR_CAPACIDAD_SEMANAL": "60,0"})
        self.assertAlmostEqual(f.eur_semana, 36 / (365.25 / 84))
        self.assertAlmostEqual(c.a_cuota(6, f), 10)

    def test_valores_invalidos_dan_error_claro(self):
        for clave, valor in (("DESPACHADOR_CAPACIDAD_SEMANAL", "0"), ("DESPACHADOR_CAPACIDAD_SEMANAL", "-3"),
                             ("DESPACHADOR_PRO_EUR_MES", "abc"), ("DESPACHADOR_IVA", "-1"),
                             ("DESPACHADOR_CAPACIDAD_SEMANAL", "nan")):
            with self.subTest(clave=clave, valor=valor):
                with self.assertRaisesRegex(ValueError, clave):
                    c.factores_desde_env({clave: valor})

    def test_tabla_de_tallas(self):
        f = c.factores_desde_env({})
        esperado = {"talla-xs": (0.010435, 0.041741), "talla-s": (0.022958, 0.075134),
                    "talla-m": (0.037567, 0.112701), "talla-l": (0.066786, 0.187836)}
        for etiqueta, (previsto, tope) in esperado.items():
            with self.subTest(etiqueta):
                p = c.presupuesto_de(d.TALLAS[etiqueta], f)
                self.assertEqual((p["previsto_eur"], p["tope_eur"]), (previsto, tope))
                self.assertEqual(p["talla"], d.TALLAS[etiqueta].nombre)
                self.assertEqual(p["factores"]["capacidad_semanal"], 120)

    def test_texto_para_el_comentario(self):
        texto = c.texto_coste(0.5, d.TALLAS["talla-s"], env={})
        self.assertIn("0.0209 EUR", texto)
        self.assertIn("0.42 %", texto)
        self.assertIn("0.0751 EUR", texto)  # el tope
        self.assertEqual(c.texto_coste(0.5, d.TALLAS["talla-s"], env={"DESPACHADOR_CAPACIDAD_SEMANAL": "0"}), "")


# --- Lectura de logs -----------------------------------------------------------------------
class TestLectura(ConTmp):
    def leer(self, texto):
        return c.ejecucion_desde_log(self.escribir("ARQ-1-20261201-100000.log", texto))

    def test_varios_modelos(self):
        e = self.leer(salida_claude(0.7, modelUsage={"a": modelo(1, 2, 3, 4), "b": modelo(10, 20, 30, 40)}))
        self.assertEqual(e, {"id": "ARQ-1-20261201-100000", "usd": 0.7, "estado": "ok",
                             "tokens": {"entrada": 11, "salida": 22, "cache_lectura": 33, "cache_creacion": 44}})

    def test_sin_total_suma_los_modelos(self):
        texto = json.dumps({"type": "result", "modelUsage": {"a": modelo(coste=0.2), "b": modelo(coste=0.3)}})
        self.assertAlmostEqual(self.leer(texto)["usd"], 0.5)

    def test_limite_de_uso_y_error(self):
        e = self.leer(salida_claude(0, is_error=True, api_error="usage_limit_reached", modelUsage={}))
        self.assertEqual((e["estado"], e["usd"]), ("limite", 0))
        self.assertEqual(sum(e["tokens"].values()), 0)
        e = self.leer(salida_claude(0.3, is_error=True, subtype="error_max_budget_usd"))
        self.assertEqual((e["estado"], e["usd"]), ("error", 0.3))

    def test_sin_dato(self):
        truncado = salida_claude(0.5)
        truncado = truncado[:truncado.index('"session_id"')]  # con objetos internos completos
        for texto in ("", "Background tasks still running; stopping them.\n", truncado, "{}"):
            with self.subTest(texto=texto[:30]):
                e = self.leer(texto)
                self.assertEqual((e["estado"], e["usd"], e["tokens"]), ("sin-dato", None, None))

    def test_log_inexistente(self):
        self.assertEqual(c.ejecucion_desde_log(self.tmp / "ARQ-2-20261201-100000.log")["estado"], "sin-dato")

    def test_aviso_antes_del_json(self):
        for aviso in ("Warning: algo raro\n", "aviso con {llaves} sueltas\n", 'nota: {"a": 1}\n'):
            with self.subTest(aviso):
                self.assertEqual(self.leer(aviso + salida_claude(0.4))["usd"], 0.4)

    def test_no_copia_datos_de_sesion(self):
        texto = json.dumps(self.leer(salida_claude()))
        for secreto in ("sesion-secreta", "uuid-secreto", "texto del agente"):
            self.assertNotIn(secreto, texto)


# --- Registro ------------------------------------------------------------------------------
class TestRegistro(unittest.TestCase):
    def test_sin_duplicados_y_suma_fallidas_y_cortadas(self):
        runs = [ejecucion("a", 1.0), ejecucion("b", 0.5, "error"), ejecucion("c", 0.25, "limite")]
        r = c.fusionar(c.fusionar(c.registro_vacio(), runs), runs)
        t = c.totales(r)
        self.assertEqual((t["ejecuciones"], t["usd"], t["tokens"], t["sin_dato"]), (3, 1.75, 30, 0))

    def test_union_nube_y_local_y_datos_ganan_a_sin_dato(self):
        local = c.fusionar(c.registro_vacio(), [ejecucion("local", 1.0), ejecucion("x", None, "sin-dato")])
        r = c.fusionar(local, [ejecucion("nube", 2.0), ejecucion("x", 0.5)])
        r = c.fusionar(r, [ejecucion("local", None, "sin-dato")])
        self.assertEqual(c.totales(r)["usd"], 3.5)
        self.assertEqual(c.totales(r)["sin_dato"], 0)

    def test_presupuesto_congelado(self):
        base = c.factores_desde_env({})
        r = c.fijar_presupuesto(c.registro_vacio(), c.presupuesto_de(d.TALLAS["talla-s"], base))
        otros = c.factores_desde_env({"DESPACHADOR_CAPACIDAD_SEMANAL": "60"})
        r2 = c.fijar_presupuesto(r, c.presupuesto_de(d.TALLAS["talla-l"], otros))
        self.assertEqual(r2["presupuesto"], r["presupuesto"])
        self.assertEqual(c.factores_de(r2, otros), base)
        self.assertEqual(c.factores_de(c.registro_vacio(), otros), otros)

    def test_cien_ejecuciones_caben_en_la_propiedad(self):
        grandes = [{"id": f"BOLO-100-20261201-{i:06d}", "usd": 12.345678, "estado": "sin-dato",
                    "tokens": {k: 99_999_999 for k in ("entrada", "salida", "cache_lectura", "cache_creacion")}}
                   for i in range(150)]
        self.assertLess(len(json.dumps(c.fusionar(c.registro_vacio(), grandes))), 32768)


# --- Jira simulado -------------------------------------------------------------------------
class TestJira(unittest.TestCase):
    def setUp(self):
        self.jira, self.avisos = JiraFalso(), []

    def registrar(self, **kw):
        kw.setdefault("env", {})
        return c.registrar("ARQ-1", self.jira, log=self.avisos.append, **kw)

    def test_campos_presentes(self):
        self.registrar(talla=d.TALLAS["talla-s"])
        self.registrar(ejecuciones=[ejecucion("a", 1.0), ejecucion("b", 2.0)])
        self.assertEqual(self.jira.valores["ARQ-1"],
                         {PRESUPUESTO: 0.022958, REAL: 0.125224, CUOTA: 2.5, TOKENS: 20})
        self.assertEqual(len(self.jira.registro("ARQ-1")["ejecuciones"]), 2)

    def test_solo_presupuesto_no_escribe_coste_real(self):
        self.registrar(talla=d.TALLAS["talla-xs"])
        self.assertEqual(self.jira.valores["ARQ-1"], {PRESUPUESTO: 0.010435})

    def test_solo_sin_dato_no_escribe_coste_cero(self):
        self.registrar(ejecuciones=[ejecucion("a", None, "sin-dato")])
        self.assertNotIn("ARQ-1", self.jira.valores)
        self.assertIn("a", self.jira.registro("ARQ-1")["ejecuciones"])

    def test_sin_presupuesto_no_se_inventa(self):
        self.registrar(ejecuciones=[ejecucion("a")])
        self.assertIsNone(self.jira.registro("ARQ-1")["presupuesto"])
        self.assertNotIn(PRESUPUESTO, self.jira.valores["ARQ-1"])

    def test_presupuesto_con_valor_no_se_cambia(self):
        self.jira.valores["ARQ-1"] = {PRESUPUESTO: 9.0}
        self.registrar(talla=d.TALLAS["talla-s"])
        self.assertEqual(self.jira.valores["ARQ-1"][PRESUPUESTO], 9.0)

    def test_real_usa_los_factores_congelados(self):
        self.registrar(talla=d.TALLAS["talla-s"])
        self.registrar(talla=d.TALLAS["talla-l"], ejecuciones=[ejecucion("a", 1.0)],
                       env={"DESPACHADOR_CAPACIDAD_SEMANAL": "60"})
        self.assertEqual(self.jira.valores["ARQ-1"][CUOTA], 0.8333)
        self.assertEqual(self.jira.valores["ARQ-1"][PRESUPUESTO], 0.022958)

    def test_campos_ausentes(self):
        self.jira = JiraFalso(campos=())
        self.assertIsNotNone(self.registrar(talla=d.TALLAS["talla-s"], ejecuciones=[ejecucion("a")]))
        self.assertIn("a", self.jira.registro("ARQ-1")["ejecuciones"])
        self.assertFalse(self.jira.valores)
        self.assertTrue(any("Tokens" in a for a in self.avisos))

    def test_campos_parciales(self):
        self.jira = JiraFalso(campos=("Tokens",))
        self.registrar(ejecuciones=[ejecucion("a")])
        self.assertEqual(self.jira.valores["ARQ-1"], {TOKENS: 10})

    def test_un_campo_con_400_no_impide_los_demas(self):
        self.jira.campos_rotos = {CUOTA}
        self.registrar(ejecuciones=[ejecucion("a")])
        self.assertEqual(set(self.jira.valores["ARQ-1"]), {REAL, TOKENS})
        self.assertTrue(any("Cuota real" in a for a in self.avisos))

    def test_error_al_leer_la_propiedad_no_escribe(self):
        for error in (error_http(500), error_http(403), OSError("sin red")):
            with self.subTest(error=str(error)):
                self.jira = JiraFalso()
                self.jira.fallos[("GET", "/properties/")] = error
                self.assertIsNone(self.registrar(ejecuciones=[ejecucion("a")]))
                self.assertEqual([m for m, _, _ in self.jira.llamadas], ["GET"])

    def test_propiedad_con_formato_inesperado_no_se_pisa(self):
        self.jira.propiedades["ARQ-1"] = json.dumps(["otra cosa"])
        self.assertIsNone(self.registrar(ejecuciones=[ejecucion("a")]))
        self.assertEqual(self.jira.registro("ARQ-1"), ["otra cosa"])

    def test_ninguna_excepcion_sale(self):
        for metodo, fragmento in (("PUT", "/properties/"), ("GET", "/editmeta"), ("PUT", "/issue/"),
                                  ("GET", "/issue/ARQ-1")):
            with self.subTest(metodo=metodo, fragmento=fragmento):
                self.jira = JiraFalso()
                self.jira.fallos[(metodo, fragmento)] = RuntimeError("roto")
                self.registrar(talla=d.TALLAS["talla-s"], ejecuciones=[ejecucion("a")])

    def test_entorno_invalido_conserva_los_datos(self):
        self.registrar(ejecuciones=[ejecucion("a")], env={"DESPACHADOR_CAPACIDAD_SEMANAL": "0"})
        self.assertIn("a", self.jira.registro("ARQ-1")["ejecuciones"])
        self.assertTrue(any("DESPACHADOR_CAPACIDAD_SEMANAL" in a for a in self.avisos))


# --- main() --------------------------------------------------------------------------------
class TestMain(ConTmp):
    def correr(self, agente, jira=None, publicar=None):
        """main() con todo simulado; `agente(stdout, resultado)` hace de `claude`."""
        jira = jira or JiraFalso()
        ruta = self.tmp / "worktree"
        self.escribir("worktree/scripts/prompt-agente.md", "{clave} {resultado}")
        logs = self.tmp / "logs"
        self.orden, self.comentarios = [], []
        ticket = {"clave": "ARQ-1", "resumen": "x", "tipo": "Tarea", "talla": d.TALLAS["talla-s"]}

        def falso_run(args, **kw):
            self.orden.append(("agente", dict(jira.valores.get("ARQ-1", {}))))
            codigo = agente(kw["stdout"], d.ruta_resultado("ARQ-1"))
            if codigo == 0:
                completar_fases(d, "ARQ-1")
            return mock.Mock(returncode=codigo)

        parches = {
            "LOGS": logs, "CONSUMO": logs / "consumo.jsonl", "PAUSA": logs / "pausa", "api": jira,
            "RUTA_PROMPT_AGENTE": ruta / "scripts" / "prompt-agente.md",
            "RUTA_CONFIG": logs / "sin-config.json",  # sin franjas: no depende de la hora
            "cargar_token": mock.Mock(), "proponer_tallas": mock.Mock(), "siguiente_ticket": mock.Mock(side_effect=[ticket, None]),
            "reclamar": mock.Mock(), "preparar_worktree": mock.Mock(return_value=(ruta, "rama")),
            "verificar": mock.Mock(), "limpiar": mock.Mock(), "exigir_sin_rama_previa": mock.Mock(),
            "exigir_guardarrailes": mock.Mock(), "comprobar_pytest": mock.Mock(),
            "_traza_commits": mock.Mock(return_value=[]),
            "publicar": publicar or mock.Mock(return_value=("1.0.0", "url")), "cerrar_en_jira": mock.Mock(),
            "bloquear": mock.Mock(), "jira": mock.Mock(),
            "comentar": mock.Mock(side_effect=lambda clave, texto: self.comentarios.append(texto)),
        }
        entorno = {k: v for k, v in os.environ.items() if not k.startswith(("DESPACHADOR_", "GITHUB_"))}
        with mock.patch.multiple(d, **parches), mock.patch.object(d.subprocess, "run", side_effect=falso_run), \
                mock.patch.object(sys, "argv", ["despachador.py"]), \
                mock.patch.dict(os.environ, entorno, clear=True), contextlib.redirect_stdout(io.StringIO()):
            codigo = d.main()
        self.parches = parches
        return codigo, jira

    @staticmethod
    def agente_ok(stdout, resultado):
        stdout.write(salida_claude(0.5))
        resultado.write_text('{"resultado": "ok", "plan": "Plan de prueba", "resumen": "hecho"}')
        return 0

    def estados(self, jira):
        return [e["estado"] for e in jira.registro("ARQ-1")["ejecuciones"].values()]

    def test_exito(self):
        codigo, jira = self.correr(self.agente_ok)
        self.assertEqual(codigo, 0)
        self.assertEqual(self.orden, [("agente", {PRESUPUESTO: 0.022958})])  # presupuesto antes del agente
        self.assertEqual(self.estados(jira), ["ok"])
        self.assertEqual(jira.valores["ARQ-1"][REAL], 0.020871)
        self.assertEqual(jira.valores["ARQ-1"][TOKENS], 100)
        self.assertIn("0.0209 EUR", self.comentarios[1])
        self.assertIn("0.42 %", self.comentarios[1])

    def test_error_del_agente(self):
        def agente(stdout, resultado):
            stdout.write(salida_claude(0.3, is_error=True, subtype="error_during_execution"))
            return 1
        codigo, jira = self.correr(agente)
        self.assertEqual(codigo, 1)
        self.assertEqual(self.estados(jira), ["error"])

    def test_publicacion_fallida(self):
        codigo, jira = self.correr(self.agente_ok, publicar=mock.Mock(side_effect=d.ErrorPublicacion("x")))
        self.assertEqual(codigo, 1)
        self.assertEqual(self.estados(jira), ["ok"])

    def test_limite_de_uso(self):
        def agente(stdout, resultado):
            stdout.write(salida_claude(0.1, is_error=True, api_error="usage_limit_reached", result="resets 3am"))
            return 1
        codigo, jira = self.correr(agente)
        self.assertEqual(codigo, 0)
        self.assertEqual(self.estados(jira), ["limite"])
        self.assertEqual(self.comentarios, [])

    def test_tiempo_agotado(self):
        def agente(stdout, resultado):
            raise subprocess.TimeoutExpired("claude", 3600)
        codigo, jira = self.correr(agente)
        self.assertEqual(codigo, 1)
        self.assertEqual(self.estados(jira), ["sin-dato"])
        self.assertNotIn(REAL, jira.valores["ARQ-1"])

    def test_jira_caido_no_cambia_el_resultado(self):
        jira = JiraFalso()
        jira.fallos = {(m, "/issue/"): OSError("sin red") for m in ("GET", "PUT")}
        codigo, _ = self.correr(self.agente_ok, jira=jira)
        self.assertEqual(codigo, 0)
        self.assertTrue(jira.llamadas)
        self.parches["cerrar_en_jira"].assert_called_once()
        self.parches["bloquear"].assert_not_called()

    def test_fallo_interno_de_costes_no_cambia_el_resultado(self):
        with mock.patch.object(c, "registrar", side_effect=RuntimeError("bug")):
            codigo, _ = self.correr(self.agente_ok)
        self.assertEqual(codigo, 0)
        self.parches["limpiar"].assert_called_once()


# --- Recuperación del histórico ------------------------------------------------------------
class TestRecuperacion(ConTmp):
    def setUp(self):
        super().setUp()
        self.escribir("logs/ARQ-1-20261201-100000.log", salida_claude(1.0))
        self.escribir("logs/ARQ-1-20261202-100000.log", "")
        self.escribir("logs/BOLO-2-20261201-100000.log", salida_claude(2.0))
        # artefacto de la nube descargado en una subcarpeta, con una ejecución repetida
        self.escribir("nube/run-1/ARQ-1-20261201-100000.log", salida_claude(1.0))
        self.escribir("nube/run-1/ARQ-1-20261203-100000.log", salida_claude(0.5))
        for ruido in ("logs/ARQ-1-resultado.json", "logs/despachador.log", "logs/resumen-error.log",
                      "logs/despachador-ritmo.patch", "logs/consumo.jsonl"):
            self.escribir(ruido, salida_claude(99))
        self.args = ["--logs", str(self.tmp / "logs"), "--logs", str(self.tmp / "nube")]
        parche = mock.patch.dict(os.environ, {}, clear=True)
        parche.start()
        self.addCleanup(parche.stop)

    def correr(self, jira, *extra):
        salida = io.StringIO()
        with contextlib.redirect_stdout(salida):
            codigo = rec.main(self.args + list(extra), api=jira)
        return codigo, salida.getvalue()

    def test_simulacion_sin_red_y_repetible(self):
        jira = mock.Mock(side_effect=AssertionError("la simulación no usa la red"))
        codigo, salida = self.correr(jira)
        self.assertEqual(codigo, 0)
        jira.assert_not_called()
        self.assertEqual(self.correr(jira)[1], salida)
        filas = {f.split()[0]: f.split()[1:] for f in salida.splitlines() if f.strip()}
        self.assertEqual(filas["ARQ-1"][:3], ["3", "1", "1.50"])
        self.assertEqual(filas["BOLO-2"][:3], ["1", "0", "2.00"])
        self.assertEqual(filas["TOTAL"][:3], ["4", "1", "3.50"])
        self.assertIn("2 tickets", salida)

    def test_aplicar_es_repetible_y_no_inventa_presupuesto(self):
        jira = JiraFalso()
        self.assertEqual(self.correr(jira, "--aplicar")[0], 0)
        antes = (dict(jira.propiedades), json.dumps(jira.valores, sort_keys=True))
        self.assertEqual(self.correr(jira, "--aplicar")[0], 0)
        self.assertEqual((jira.propiedades, json.dumps(jira.valores, sort_keys=True)), antes)
        self.assertIsNone(jira.registro("ARQ-1")["presupuesto"])
        self.assertNotIn(PRESUPUESTO, jira.valores["ARQ-1"])
        self.assertEqual(jira.valores["BOLO-2"][TOKENS], 100)

    def test_un_solo_ticket(self):
        jira = JiraFalso()
        self.correr(jira, "--aplicar", "--ticket", "BOLO-2")
        self.assertEqual(list(jira.propiedades), ["BOLO-2"])

    def test_aplicar_con_fallos_devuelve_1_y_sigue(self):
        jira = JiraFalso()
        jira.fallos[("GET", "/issue/BOLO-2/properties")] = error_http(500)
        self.assertEqual(self.correr(jira, "--aplicar")[0], 1)
        self.assertEqual(list(jira.propiedades), ["ARQ-1"])

    def test_resumen_lista_los_tickets_sin_ningun_campo(self):
        jira = JiraFalso(campos=())
        codigo, salida = self.correr(jira, "--aplicar")
        self.assertEqual(codigo, 0)
        self.assertIn("Sin ningún campo rellenado (2): ARQ-1, BOLO-2.", salida)

    def test_resumen_con_escritura_de_campos_fallida(self):
        jira = JiraFalso()
        jira.fallos[("GET", "/issue/BOLO-2/editmeta")] = error_http(500)
        salida = self.correr(jira, "--aplicar")[1]
        self.assertIn("Sin ningún campo rellenado (1): BOLO-2.", salida)

    def test_resumen_sin_aviso_si_se_rellenan(self):
        jira = JiraFalso()
        jira.campos_rotos = {TOKENS}  # relleno parcial: no cuenta como «ninguno»
        self.assertNotIn("Sin ningún campo", self.correr(jira, "--aplicar")[1])

    def test_ticket_inexistente_o_en_minusculas(self):
        for clave in ("ARQ-999", "conv-1"):
            jira, errores = JiraFalso(), io.StringIO()
            with contextlib.redirect_stderr(errores), self.assertRaises(SystemExit) as fin:
                self.correr(jira, "--aplicar", "--ticket", "BOLO-2", "--ticket", clave)
            self.assertNotEqual(fin.exception.code, 0)
            self.assertIn(clave, errores.getvalue())
            self.assertEqual(jira.llamadas, [])

    def test_anotar_coste_real_no_lanza_si_exists_falla(self):
        ruta = mock.Mock()
        ruta.exists.side_effect = PermissionError("sin acceso")
        with mock.patch.object(d, "log") as log:
            d.anotar_coste_real({"clave": "ARQ-1"}, ruta)
        log.assert_called_once()

    def test_carpeta_inexistente(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            rec.main(["--logs", str(self.tmp / "no-existe")])


if __name__ == "__main__":
    unittest.main()
