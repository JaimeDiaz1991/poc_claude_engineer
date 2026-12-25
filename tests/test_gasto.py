import ast
import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))
import gasto  # noqa: E402

BASE = {"origen": "ejecucion", "motor_pagador": "claude", "motor_ticket": "codex", "modelo": "m",
        "proyecto": "ARQ", "ticket": "ARQ-1", "departamentos": ["arq"], "talla": "M", "fase": "completa",
        "vuelta": 0, "intento": 1, "coste_nativo_micro": 1_500_000, "unidad": "eq_usd",
        "fuente": "total_cost_usd", "minutos": 2.0, "resultado": "ok", "causa": None,
        "ts": "2026-12-16T10:00:00"}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.raiz = Path(self.tmp.name) / "gasto"

    def tearDown(self):
        self.tmp.cleanup()


class TestSemanaYMicro(unittest.TestCase):
    def test_semana_cambia_en_el_reinicio(self):
        # viernes 2026-12-18: antes y después de las 16h
        antes = gasto.semana_cuota(dt.datetime(2026, 12, 18, 15, 59))
        despues = gasto.semana_cuota(dt.datetime(2026, 12, 18, 16, 0))
        self.assertNotEqual(antes, despues)
        self.assertRegex(antes, r"^\d{4}-W\d{2}$")
        self.assertEqual(despues, gasto.semana_cuota(dt.datetime(2026, 12, 24, 9, 0)))

    def test_micro_enteros_y_null(self):
        self.assertEqual(gasto.a_micro(1.234567), 1_234_567)
        self.assertIsInstance(gasto.a_micro("0.1"), int)
        self.assertEqual(gasto.a_micro(0), 0)
        self.assertIsNone(gasto.a_micro(None))
        self.assertIsNone(gasto.a_micro("x"))

    def test_codex_tokens_por_precio(self):
        t = gasto.cargar_tarifas()
        tokens = {"entrada": 1_000_000, "cache_lectura": 200_000, "cache_creacion": 100_000,
                  "salida": 100_000}
        # 700k*0.10 + 200k*0.01 + 100k*0.125 + 100k*0.50 = 0.07+0.002+0.0125+0.05
        self.assertEqual(gasto.coste_codex_micro(tokens, t, "gpt-6-luna"), 134_500)
        self.assertIsNone(gasto.coste_codex_micro({}, t, "gpt-6-luna"))
        for modelo in (None, "codex", "gpt-99"):  # nunca el precio de otro modelo
            self.assertIsNone(gasto.coste_codex_micro(tokens, t, modelo))

    def test_tarifas_versionadas(self):
        t = gasto.cargar_tarifas()
        self.assertTrue(t["version"])
        self.assertEqual(t["motores"]["claude"]["capacidad_eq_semana"], 120)
        self.assertEqual(t["motores"]["opencode"]["eur_hora_maquina"], 0)
        self.assertEqual(gasto.eur_micro("opencode", None, 30, t), 0)
        self.assertIsNone(gasto.eur_micro("claude", None, 1, t))


class TestApuntar(Base):
    def test_campos_obligatorios_y_version(self):
        e = gasto.apuntar(BASE, raiz=self.raiz)
        for campo in ("id", "origen", "motor_pagador", "motor_ticket", "modelo", "proyecto", "ticket",
                      "departamentos", "talla", "fase", "vuelta", "intento", "tokens", "coste_nativo_micro",
                      "unidad", "fuente", "eur_micro", "version_tarifa", "minutos", "resultado", "causa"):
            self.assertIn(campo, e)
        self.assertEqual(set(e["tokens"]), set(gasto.CLAVES_TOKENS))
        self.assertEqual(e["version_tarifa"], gasto.cargar_tarifas()["version"])
        self.assertIsInstance(e["eur_micro"], int)
        ficheros = list(self.raiz.glob("*.jsonl"))
        self.assertEqual(len(ficheros), 1)
        self.assertRegex(ficheros[0].name, r"^\d{4}-W\d{2}\.jsonl$")

    def test_coste_desconocido_es_null(self):
        e = gasto.apuntar({**BASE, "coste_nativo_micro": None, "resultado": "error"}, raiz=self.raiz)
        self.assertIsNone(e["coste_nativo_micro"])
        self.assertIsNone(e["eur_micro"])

    def test_codex_calcula_con_tokens(self):
        e = gasto.apuntar({**BASE, "motor_pagador": "codex", "coste_nativo_micro": None,
                           "fuente": "tokens_x_precio", "unidad": "usd", "modelo": "gpt-6-luna",
                           "tokens": {"entrada": 1000, "salida": 1000}}, raiz=self.raiz)
        self.assertEqual(e["coste_nativo_micro"], 600)

    def test_idempotente(self):
        gasto.apuntar({**BASE, "id": "x1"}, raiz=self.raiz)
        gasto.apuntar({**BASE, "id": "x1"}, raiz=self.raiz)
        self.assertEqual(len(gasto.leer_libro(self.raiz)), 1)

    def test_solo_anadir_y_correccion(self):
        e1 = gasto.apuntar(BASE, raiz=self.raiz)
        fichero = next(self.raiz.glob("*.jsonl"))
        antes = fichero.read_text()
        e2 = gasto.apuntar({**BASE, "corrige": e1["id"], "coste_nativo_micro": 2_000_000}, raiz=self.raiz)
        despues = fichero.read_text()
        self.assertTrue(despues.startswith(antes))
        self.assertNotEqual(e1["id"], e2["id"])
        self.assertEqual(e2["corrige"], e1["id"])
        self.assertEqual(len(gasto.leer_libro(self.raiz, bruto=True)), 2)
        self.assertEqual([e["id"] for e in gasto.leer_libro(self.raiz)], [e2["id"]])

    def test_fallo_de_escritura_no_lanza(self):
        fichero = Path(self.tmp.name) / "ocupado"
        fichero.write_text("x")  # un fichero donde debería haber carpeta
        with mock.patch("sys.stderr"):
            self.assertIsNone(gasto.apuntar(BASE, raiz=fichero / "gasto"))
            self.assertIsNone(gasto.apuntar(BASE))  # sin raíz

    def test_no_importa_el_despachador(self):
        arbol = ast.parse((RAIZ / "scripts" / "gasto.py").read_text())
        nombres = set()
        for n in ast.walk(arbol):
            if isinstance(n, ast.Import):
                nombres |= {a.name for a in n.names}
            elif isinstance(n, ast.ImportFrom):
                nombres.add(n.module)
        self.assertNotIn("despachador", nombres)


def _tok(e=0, s=0, cl=0, cc=0):
    return {"entrada": e, "salida": s, "cache_lectura": cl, "cache_creacion": cc, "razonamiento": None}


class TestRoles(Base):
    def test_repartir_suma_exacta(self):
        partes = gasto.repartir_micro(1_000_001, {"a": 1, "b": 1, "c": 1})
        self.assertEqual(sum(partes.values()), 1_000_001)
        self.assertEqual(gasto.repartir_micro(7, {"a": 0, "b": 0}), {"a": 7, "b": 0})

    def test_claude_es_reparto_estimado_y_suma_total(self):
        roles = gasto.desglose_claude(1_234_567, {"planificador": _tok(100, 50), "programador": _tok(700, 300),
                                                   "revisor": _tok(200, 100)})
        self.assertTrue(all(r["fuente"] == "reparto_estimado" for r in roles))
        self.assertEqual(sum(r["coste_nativo_micro"] for r in roles), 1_234_567)
        self.assertIsNone(gasto.desglose_claude(None, {"x": _tok(1)}))
        self.assertIsNone(gasto.desglose_claude(5, {}))

    def test_claude_orquestador_es_el_resto(self):
        roles = gasto.desglose_claude(1000, {"revisor": _tok(100)}, _tok(300))
        self.assertEqual({r["rol"] for r in roles}, {"revisor", "orquestador"})
        self.assertEqual(sum(r["coste_nativo_micro"] for r in roles), 1000)

    def test_codex_por_turno_medido(self):
        tarifas = gasto.cargar_tarifas()
        turnos = [{"rol": "planificador", "tokens": _tok(1000, 100)}, {"rol": "programador", "tokens": _tok(5000, 900)},
                  {"rol": "programador", "tokens": _tok(2000, 50)}]
        total = gasto.coste_codex_micro(_tok(8000, 1050), tarifas, "gpt-6-luna")
        roles = gasto.desglose_codex(total, turnos, tarifas, "gpt-6-luna")
        self.assertEqual({r["rol"] for r in roles}, {"planificador", "programador"})
        self.assertTrue(all(r["fuente"] == "medido" for r in roles))
        self.assertEqual(sum(r["coste_nativo_micro"] for r in roles), total)

    def test_uso_subagentes_lee_transcripts(self):
        d = Path(self.tmp.name) / "subagents"
        d.mkdir()
        (d / "agent-1.meta.json").write_text(json.dumps({"agentType": "revisor"}))
        msg = {"message": {"id": "m1", "usage": {"input_tokens": 3, "output_tokens": 4,
                                                  "cache_read_input_tokens": 5, "cache_creation_input_tokens": 6}}}
        (d / "agent-1.jsonl").write_text(json.dumps(msg) + "\n" + json.dumps(msg) + "\nbasura\n")
        self.assertEqual(gasto.uso_subagentes(d)["revisor"], _tok(3, 4, 5, 6) | {"razonamiento": 0})
        self.assertEqual(gasto.uso_subagentes(Path(self.tmp.name) / "no"), {})

    def test_evento_con_roles_y_validacion(self):
        roles = gasto.desglose_claude(1_500_000, {"a": _tok(1), "b": _tok(3)})
        e = gasto.apuntar({**BASE, "roles": roles}, raiz=self.raiz)
        self.assertEqual(sum(r["coste_nativo_micro"] for r in e["roles"]), e["coste_nativo_micro"])
        mal = [{**roles[0], "coste_nativo_micro": roles[0]["coste_nativo_micro"] + 1}, roles[1]]
        self.assertIsNone(gasto.apuntar({**BASE, "roles": mal, "ts": "2026-12-16T11:00:00"}, raiz=self.raiz))
        falso = [{**r, "fuente": "total_cost_usd"} for r in roles]
        self.assertIsNone(gasto.apuntar({**BASE, "roles": falso, "ts": "2026-12-16T12:00:00"}, raiz=self.raiz))

    def test_roles_gasto_despachador_codex(self):
        import types
        import despachador as d
        n = lambda uso: types.SimpleNamespace(coste_usd=0.5, uso=uso)
        self.assertIsNone(d._roles_gasto("codex", n({"turnos": 7}), 500_000, ".", {}))  # num_turns entero
        self.assertIsNone(d._roles_gasto("codex", types.SimpleNamespace(coste_usd=None, uso={}), 5, ".", {}))
        turnos = [{"rol": "revisor", "tokens": _tok(1000, 100)}]
        r = d._roles_gasto("codex", n({"turnos": turnos, "modelo": "gpt-6-luna"}), 500_000, ".", {})
        self.assertEqual(r[0]["fuente"], "medido")
        self.assertEqual(r[0]["coste_nativo_micro"], 500_000)

    def test_pesos_cero_todo_a_la_primera(self):
        roles = gasto.desglose_claude(9, {"a": _tok(), "b": _tok()})
        self.assertEqual([r["coste_nativo_micro"] for r in roles], [9, 0])

    def test_dir_subagentes(self):
        self.assertEqual(gasto.dir_subagentes("/a/b.c", "s1", base=Path("/x")), Path("/x/-a-b-c/s1/subagents"))
        self.assertIsNone(gasto.dir_subagentes("/a", None))


class TestImportar(Base):
    def test_suma_igual_y_sin_duplicar(self):
        consumo = Path(self.tmp.name) / "consumo.jsonl"
        lineas = [
            {"inicio": "2026-12-14T10:00:00", "clave": "ARQ-1", "coste": 0.123457, "talla": "M", "motor": "claude"},
            {"inicio": "2026-12-14T10:00:00", "clave": "ARQ-1", "fase": "validacion", "coste": 0.0000004},
            {"inicio": "2026-12-19T10:00:00", "clave": "ARQ-2", "coste": 0.3333335, "motor": "codex"},
            {"inicio": "2026-12-19T11:00:00", "clave": "ARQ-3", "coste": 0, "motor": "opencode"},
        ]
        consumo.write_text("\n".join(json.dumps(r) for r in lineas) + "\nbasura\n")
        self.assertEqual(gasto.importar_historico(consumo, self.raiz), 4)
        self.assertEqual(gasto.suma_libro_micro(self.raiz), gasto.suma_micro(consumo))
        self.assertEqual(gasto.importar_historico(consumo, self.raiz), 0)
        self.assertEqual(len(gasto.leer_libro(self.raiz)), 4)
        self.assertEqual(len(list(self.raiz.glob("*.jsonl"))), 2)  # cruza el reinicio del viernes


class TestIntegracion(Base):
    def test_apuntar_gasto_del_despachador_no_lanza(self):
        import despachador
        t = {"clave": "ARQ-9", "motor": "codex", "etiquetas": ["arq"]}
        with mock.patch.object(despachador, "LOGS", Path(self.tmp.name)):
            despachador._apuntar_gasto(t, motor_pagador="claude", fase="validacion", origen="validacion",
                                       coste_nativo_micro=5, unidad="eq_usd", fuente="total_cost_usd",
                                       resultado="ok")
            ev = gasto.leer_libro(Path(self.tmp.name) / "gasto")
        self.assertEqual((ev[0]["motor_pagador"], ev[0]["motor_ticket"]), ("claude", "codex"))
        with mock.patch.object(despachador.gasto, "apuntar", side_effect=RuntimeError("x")):
            despachador._apuntar_gasto(t, motor_pagador="claude")  # no lanza
        def malo():
            raise AttributeError("uso malformado")
        despachador._apuntar_gasto(t, malo)  # el cálculo de campos también queda dentro del try

    def test_opencode_apunta_minutos_y_coste_desconocido(self):
        import despachador
        self.assertEqual(despachador._coste_gasto("opencode", None, 1.8), ("min", None, None))
        self.assertEqual(despachador._coste_gasto("opencode", 0.5, 1.8), ("min", None, None))
        self.assertEqual(despachador._coste_gasto("claude", None, 1.8), ("eq_usd", "tope_supuesto", 1_800_000))
        self.assertEqual(despachador._coste_gasto("claude", 0.5, 1.8), ("eq_usd", "total_cost_usd", 500_000))
        self.assertEqual(despachador._coste_gasto("codex", 0.5, 1.8), ("usd", "tokens_x_precio", 500_000))

    def test_opencode_en_el_libro_no_hereda_el_tope_de_claude(self):
        import despachador
        u, f, c = despachador._coste_gasto("opencode", None, 1.8)
        e = gasto.normalizar({"motor_pagador": "opencode", "ticket": "ARQ-9", "coste_nativo_micro": c,
                              "unidad": u, "fuente": f, "minutos": 30}, gasto.cargar_tarifas())
        self.assertIsNone(e["coste_nativo_micro"])
        self.assertEqual((e["unidad"], e["eur_micro"]), ("min", 0))


if __name__ == "__main__":
    unittest.main()


class OrquestadorEnDesgloseClaude(unittest.TestCase):
    """ARQ-252 (revisión): el orquestador debe aparecer con su parte, no quedarse sin coste."""

    def test_tokens_de_model_usage_suma_modelos(self):
        uso = {"m1": {"inputTokens": 10, "outputTokens": 5, "cacheReadInputTokens": 7,
                      "cacheCreationInputTokens": 2, "thinkingTokens": 1},
               "m2": {"inputTokens": 3, "outputTokens": 1}}
        t = gasto.tokens_de_model_usage(uso)
        self.assertEqual(t, {"entrada": 13, "salida": 6, "cache_lectura": 7, "cache_creacion": 2, "razonamiento": 1})
        self.assertIsNone(gasto.tokens_de_model_usage({}))

    def test_desglose_incluye_orquestador_y_cuadra(self):
        vacio = {k: 0 for k in gasto.CLAVES_TOKENS}
        plan = {**vacio, "entrada": 100}
        total_sesion = {**vacio, "entrada": 300}
        filas = gasto.desglose_claude(1000, {"planificador": plan}, total_sesion)
        por_rol = {f["rol"]: f["coste_nativo_micro"] for f in filas}
        self.assertEqual(set(por_rol), {"planificador", gasto.ROL_ORQUESTADOR})
        self.assertEqual(sum(por_rol.values()), 1000)
        self.assertGreater(por_rol[gasto.ROL_ORQUESTADOR], por_rol["planificador"])
