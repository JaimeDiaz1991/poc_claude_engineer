"""ARQ-253: enrutado por coste por PR con guardarraíl de calidad."""
import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))
import config_despachador  # noqa: E402
import despachador as d  # noqa: E402
import enrutado_coste as ec  # noqa: E402
import gasto  # noqa: E402
import metricas_factoria  # noqa: E402

AHORA = dt.datetime(2026, 12, 20, 12, 0)
comprobar_real = d.comprobar_produccion  # antes de que conftest lo neutralice


def libro(motor, n, eur, talla="S", resultado="fusionado", prefijo="ARQ"):
    eventos = []
    for i in range(n):
        ticket = f"{prefijo}-{motor}-{resultado}-{i}"
        eventos.append({"ticket": ticket, "ts": "2026-12-01T10:00:00", "motor_ticket": motor, "talla": talla,
                        "origen": "despachador", "eur_micro": None if eur is None else int(eur * 1e6)})
        eventos.append({"ticket": ticket, "ts": "2026-12-01T11:00:00", "origen": "cierre",
                        "resultado": resultado, "id": f"pr-{ticket}", "talla": talla})
    return eventos


def registros(motor, n, exitos, talla="S", dias=1, rollback=None):
    salida = []
    for i in range(n):
        r = {"clave": f"ARQ-{motor}-{dias}-{i}", "motor": motor, "talla": talla, "resultado": "ok",
             "verde_primera": i < exitos, "inicio": (AHORA - dt.timedelta(days=dias)).isoformat()}
        if rollback is not None:
            r["rollback"] = i < rollback
        salida.append(r)
    return salida


def st(prs, eur, exito, n=None):
    return {"prs": prs, "eur_por_pr": eur, "exito_primera": exito, "n_exito": prs if n is None else n}


class TestConfig(unittest.TestCase):
    def cargar(self, datos):
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "c.json"
            ruta.write_text(json.dumps(datos))
            return config_despachador.cargar(ruta, {})

    def test_apagado_por_defecto(self):
        self.assertEqual(self.cargar({}).enrutado_coste, {"activo": False, "min_muestras": 5})
        real = json.loads((RAIZ / "config/despachador.json").read_text())
        self.assertEqual(real["enrutado_coste"], {"activo": False, "min_muestras": 5})

    def test_invalida(self):
        for malo in ({"activo": "si"}, {"min_muestras": 0}, {"otra": 1}, 3):
            with self.assertRaises(config_despachador.ErrorConfig):
                self.cargar({"enrutado_coste": malo})


class TestEstadisticas(unittest.TestCase):
    def test_incluye_perdido_y_excluye_pendiente(self):
        eventos = libro("codex", 2, 1.0) + libro("codex", 1, 4.0, resultado="fallo")
        eventos.append({"ticket": "ARQ-9", "ts": "2026-12-02T00:00:00", "motor_ticket": "codex",
                        "talla": "S", "eur_micro": 99_000_000})
        s = ec.estadisticas(eventos, registros("codex", 4, 3), "S")["codex"]
        self.assertEqual((s["prs"], s["eur_por_pr"], s["exito_primera"], s["n_exito"]), (2, 3.0, 75.0, 4))

    def test_pr_de_codex_revisado_en_ci(self):
        eventos = libro("codex", 1, 1.0)
        ticket = eventos[0]["ticket"]
        # La revisión de CI la paga Claude y gasto.py le rellena motor_ticket con claude
        revision = {"ticket": ticket, "ts": "2026-12-01T10:30:00", "origen": "revision_pr",
                    "motor_pagador": "claude", "motor_ticket": "claude", "eur_micro": 2_000_000}
        s = ec.estadisticas(eventos + [revision], [], "S")
        self.assertEqual(list(s), ["codex"])
        self.assertEqual((s["codex"]["prs"], s["codex"]["eur_por_pr"]), (1, 3.0))
        solo_revision = [revision, eventos[1]]
        self.assertEqual(ec.estadisticas(solo_revision, [], "S"), {})

    def test_sin_dato(self):
        s = ec.estadisticas(libro("codex", 1, None) + libro("claude", 1, 1, resultado="fallo"), [], "S")
        self.assertIsNone(s["codex"]["eur_por_pr"])
        self.assertIsNone(s["claude"]["eur_por_pr"])
        self.assertEqual(ec.estadisticas(libro("codex", 1, 1, talla="M"), [], "S"), {})


class TestElegir(unittest.TestCase):
    def elegir(self, stats):
        return ec.elegir(stats, "claude", ["claude", "codex"], 5)

    def test_barato_dentro_del_margen(self):
        self.assertEqual(self.elegir({"claude": st(5, 2, 90.0), "codex": st(5, 1, 80.0)}), "codex")

    def test_mas_de_diez_puntos(self):
        self.assertEqual(self.elegir({"claude": st(5, 2, 90.0), "codex": st(5, 1, 79.9)}), "claude")

    def test_pocas_muestras_o_actual_sin_dato(self):
        self.assertEqual(self.elegir({"claude": st(5, 2, 90.0), "codex": st(4, 1, 90.0)}), "claude")
        self.assertEqual(self.elegir({"claude": st(4, 2, 90.0), "codex": st(5, 1, 90.0)}), "claude")
        self.assertEqual(self.elegir({"codex": st(5, 1, 90.0)}), "claude")

    def test_empate(self):
        self.assertEqual(self.elegir({"claude": st(5, 1, 90.0), "codex": st(5, 1, 90.0)}), "claude")


class TestGuardarrail(unittest.TestCase):
    def evaluar(self, regs):
        return ec.guardarrail(regs, AHORA, AHORA - dt.timedelta(days=6), 5)[0]

    def test_dia_de_la_activacion(self):
        regs = registros("claude", 5, 5, dias=3) + registros("codex", 5, 3, dias=0)
        self.assertIn("exito_primera", ec.guardarrail(regs, AHORA, AHORA - dt.timedelta(hours=1), 5)[0])

    def test_baja_exito(self):
        self.assertIn("exito_primera", self.evaluar(registros("claude", 5, 5, dias=10) + registros("codex", 5, 3)))

    def test_sube_rollback(self):
        motivo = self.evaluar(registros("claude", 5, 5, dias=10, rollback=0) + registros("codex", 5, 5, rollback=1))
        self.assertIn("tasa_rollback", motivo)

    def test_sin_dato(self):
        self.assertIsNone(self.evaluar(registros("claude", 4, 4, dias=10) + registros("codex", 5, 0)))


class TestAplicar(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.logs = Path(tmp.name)
        self.log, self.comentar = mock.Mock(), mock.Mock()
        self.preflight = mock.Mock()
        parche = mock.patch.multiple(d, LOGS=self.logs, CONSUMO=self.logs / "consumo.jsonl", log=self.log,
                                     comentar=self.comentar, preflight_ticket_motor=self.preflight)
        parche.start()
        self.addCleanup(parche.stop)
        entorno = mock.patch.dict(d.os.environ, {"DESPACHADOR_MOTOR": "claude"})
        entorno.start()
        self.addCleanup(entorno.stop)
        self.config = mock.Mock(enrutado_coste={"activo": True, "min_muestras": 5}, ticket_tracker="ARQ-1")
        self.datos({"claude": 2.0, "codex": 1.0})

    def datos(self, costes, regs=None):
        (self.logs / "gasto").mkdir(exist_ok=True)
        eventos = [e for m, eur in costes.items() for e in libro(m, 5, eur)]
        (self.logs / "gasto" / "2026.jsonl").write_text("".join(json.dumps(e) + "\n" for e in eventos))
        if regs is None:
            regs = [r for m in costes for r in registros(m, 5, 5, dias=30)]
        (self.logs / "consumo.jsonl").write_text("".join(json.dumps(r) + "\n" for r in regs))

    def ticket(self, **campos):
        return {"clave": "ARQ-2", "talla": d.TALLAS["talla-s"], "etiquetas": ["talla-s"],
                "prioridad": "Medium", "descripcion": "", **campos}

    def aplicar(self, t):
        d.aplicar_enrutado_coste(t, self.config, AHORA)
        return t.get("motor")

    def estado(self):
        return json.loads((self.logs / "enrutado_coste.json").read_text())

    def test_elige_el_barato(self):
        self.assertEqual(self.aplicar(self.ticket()), "codex")
        self.assertIsNone(self.estado()["desactivado"])

    def test_apagado_no_toca_nada(self):
        self.config.enrutado_coste = {"activo": False, "min_muestras": 5}
        t = self.ticket()
        antes = dict(t)
        self.aplicar(t)
        self.assertEqual(t, antes)
        self.assertFalse((self.logs / "enrutado_coste.json").exists())

    def test_respeta_motor_fijado_y_refinar(self):
        self.assertEqual(self.aplicar(self.ticket(motor="opencode")), "opencode")
        self.assertIsNone(self.aplicar(self.ticket(refinar=True)))

    def test_contrato_opencode(self):
        self.datos({"claude": 2.0, "opencode": 0.1})
        apto = {"etiquetas": ["talla-s", d.ETIQUETA_OPENCODE],
                "descripcion": " ".join(d.SECCIONES_OPENCODE)}
        self.assertEqual(self.aplicar(self.ticket(**apto)), "opencode")
        self.assertIsNone(self.aplicar(self.ticket()))
        self.assertIsNone(self.aplicar(self.ticket(prioridad="Highest", **apto)))
        m = self.ticket(**apto)
        m.update(talla=d.TALLAS["talla-m"], etiquetas=["talla-m", d.ETIQUETA_OPENCODE])
        self.assertIsNone(self.aplicar(m))

    def test_opencode_tras_relevo_no_se_reintroduce_por_coste(self):
        costes = {"claude": 2.0, "opencode": 0.1}
        filas = [r for m in costes for r in registros(m, 5, 5, dias=30)]
        for causa in ("tiempo", "sin_commit"):
            with self.subTest(causa=causa):
                self.log.reset_mock()
                self.datos(costes, [*filas, {"clave": "ARQ-2", "motor": "opencode", "resultado": "fallo",
                                            "devuelto_motor": True, "causa_fallo": causa}])
                t = self.ticket(etiquetas=["talla-s", d.ETIQUETA_OPENCODE],
                                descripcion=" ".join(d.SECCIONES_OPENCODE))
                self.assertIsNone(self.aplicar(t))
                self.assertTrue(any("ya fue devuelto para otro motor" in c.args[0] for c in self.log.call_args_list))

    def test_preflight_fallido(self):
        self.preflight.side_effect = d.contrato_motores.ErrorPreflightMotor("sin presupuesto")
        self.assertIsNone(self.aplicar(self.ticket()))

    def test_pasada_codex_nunca_claude_y_opencode_no_cambia(self):
        self.datos({"claude": 0.5, "codex": 2.0, "opencode": 3.0})
        d.os.environ["DESPACHADOR_MOTOR"] = "codex"
        self.assertIsNone(self.aplicar(self.ticket()))
        d.os.environ["DESPACHADOR_MOTOR"] = "opencode"
        self.assertIsNone(self.aplicar(self.ticket()))

    def test_error_deja_comportamiento_actual(self):
        with mock.patch.object(ec, "estadisticas", side_effect=KeyError("x")):
            self.assertIsNone(self.aplicar(self.ticket()))

    def test_guardarrail_persiste_y_reintenta_comentario(self):
        self.aplicar(self.ticket())
        malos = registros("claude", 5, 5, dias=3) + registros("codex", 5, 0, dias=0)
        self.datos({"claude": 2.0, "codex": 1.0}, malos)
        self.comentar.side_effect = RuntimeError("sin red")
        self.assertIsNone(self.aplicar(self.ticket()))
        estado = self.estado()
        self.assertTrue(estado["desactivado"])
        self.assertFalse(estado["avisado"])
        self.comentar.side_effect = None
        self.datos({"claude": 2.0, "codex": 1.0})
        self.assertIsNone(self.aplicar(self.ticket()))
        self.assertTrue(self.estado()["avisado"])
        self.assertEqual(self.comentar.call_args[0][0], "ARQ-1")
        veces = self.comentar.call_count
        self.aplicar(self.ticket())
        self.assertEqual(self.comentar.call_count, veces)

    def test_estado_corrupto(self):
        (self.logs / "enrutado_coste.json").write_text("{roto")
        self.assertIsNone(self.aplicar(self.ticket()))
        self.assertEqual((self.logs / "enrutado_coste.json").read_text(), "{roto")
        self.log.assert_called()


class TestRollback(unittest.TestCase):
    def comprobar(self, estado):
        t = {"clave": "ARQ-2"}
        with mock.patch.dict(d.TODOS_LOS_PROYECTOS, {"ARQ": mock.Mock(web="https://x.invalid")}), \
                mock.patch.multiple(d, cloudflare_de=mock.Mock(return_value={}),
                                    es_worker=mock.Mock(return_value=True), comentar_info=mock.Mock()), \
                mock.patch.object(d.senales, "tras_despliegue", return_value=(estado, "detalle")):
            try:
                comprobar_real(t, Path("/tmp"), "1.0.0", "actions")
            except d.ErrorPublicacion:
                pass
        return t.get("rollback")

    def test_marca_en_ticket(self):
        self.assertEqual([self.comprobar(e) for e in ("fallo", "ok", "inconcluso")], [True, False, None])

    def test_anotado_y_contado(self):
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "consumo.jsonl"
            ruta.write_text(json.dumps({"clave": "ARQ-2", "inicio": "i"}) + "\n")
            with mock.patch.object(d, "CONSUMO", ruta):
                d.anotar_resultado({"clave": "ARQ-2", "inicio": "i", "rollback": True}, "fallo", False, [])
            self.assertTrue(json.loads(ruta.read_text())["rollback"])
        regs = [{"resultado": "fallo", "rollback": True}, {"resultado": "ok", "rollback": False}]
        self.assertEqual(metricas_factoria.calcular(regs)["tasa_rollback"], 50.0)


if __name__ == "__main__":
    unittest.main()
