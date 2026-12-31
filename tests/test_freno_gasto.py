import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import config_despachador as cfg  # noqa: E402
import despachador as d  # noqa: E402
import freno_gasto  # noqa: E402

AHORA = dt.datetime(2026, 12, 20, 12)
ACTIVO = {**cfg.FRENO_POR_DEFECTO, "activo": True}


def hace(dias):
    return (AHORA - dt.timedelta(days=dias)).isoformat()


def libro(tickets=5, perdidos=2, motor="claude", dias=1, eur=100):
    salida = []
    for n in range(tickets):
        salida.append({"ticket": f"ARQ-{n}", "motor_pagador": motor, "ts": hace(dias), "eur_micro": eur,
                       "resultado": "error" if n < perdidos else "ok", "fase": "desarrollo"})
        salida.append({"ticket": f"ARQ-{n}", "origen": "cierre", "ts": hace(dias - 0.1), "resultado": "fusionado"})
    return salida


def tickets(dias, verdes, rollbacks=0, total=5):
    return [{"inicio": hace(dias), "verde_primera": n < verdes, "rollback": n < rollbacks} for n in range(total)]


class Perdido(unittest.TestCase):
    def test_porcentaje(self):
        self.assertEqual(freno_gasto.perdido_por_motor(libro(), AHORA, 7, 5), {"claude": 40})

    def test_sin_muestra_antiguo_o_sin_coste_no_cuenta(self):
        for caso in (libro(tickets=4), libro(dias=8), libro(eur=None)):
            self.assertEqual(freno_gasto.perdido_por_motor(caso, AHORA, 7, 5), {})


class Evaluar(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ruta = Path(tmp.name) / "freno.json"
        self.avisos = []

    def evaluar(self, registros=(), config=ACTIVO, datos=None):
        return freno_gasto.evaluar(config, libro() if datos is None else datos, list(registros),
                                   self.ruta, AHORA, self.avisos.append)

    def activado(self, dias=3):
        self.ruta.write_text(json.dumps({"activado": hace(dias), "avisados": ["claude"]}))

    def test_apagado_por_defecto(self):
        self.assertEqual(self.evaluar(config=cfg.FRENO_POR_DEFECTO), {})
        self.assertFalse(self.ruta.exists())

    def test_frena_y_avisa_una_vez(self):
        self.assertIn("claude", self.evaluar())
        self.assertIn("claude", self.evaluar())
        self.assertEqual(len(self.avisos), 1)

    def test_prevision_calcula_el_freno_sin_guardar_ni_avisar(self):
        frenados = freno_gasto.evaluar(ACTIVO, libro(), [], self.ruta, AHORA,
                                      self.avisos.append, solo_lectura=True)
        self.assertIn("claude", frenados)
        self.assertFalse(self.ruta.exists())
        self.assertEqual(self.avisos, [])

    def test_aviso_fallido_se_reintenta(self):
        def falla(texto):
            raise RuntimeError("Jira caído")
        for registros in ([], tickets(5, verdes=5) + tickets(1, verdes=0)):
            if registros:
                self.activado()
            freno_gasto.evaluar(ACTIVO, libro(), registros, self.ruta, AHORA, falla)
            self.avisos.clear()
            self.evaluar(registros)
            self.evaluar(registros)
            self.assertEqual(len(self.avisos), 1)

    def test_episodio_dura_una_semana(self):
        self.activado(dias=3)
        self.assertEqual(self.evaluar(datos=[]), {})
        self.assertTrue(self.ruta.exists())
        self.activado(dias=8)
        self.evaluar(datos=[])
        self.assertFalse(self.ruta.exists())

    def test_no_frena_en_el_umbral(self):
        self.assertEqual(self.evaluar(datos=libro(tickets=10, perdidos=3)), {})

    def test_guardarrail_se_desactiva_y_anota(self):
        for despues in (tickets(1, verdes=2), tickets(1, verdes=5, rollbacks=2)):
            self.activado()
            self.avisos.clear()
            registros = tickets(5, verdes=5) + despues
            self.assertEqual(self.evaluar(registros), {})
            self.assertTrue(json.loads(self.ruta.read_text())["motivo"])
            self.assertEqual(self.evaluar(registros), {})
            self.assertEqual(len(self.avisos), 1)

    def test_guardarrail_no_juzga_sin_muestra(self):
        self.activado()
        self.assertIn("claude", self.evaluar(tickets(5, verdes=5) + tickets(1, verdes=0, total=4)))


class TopeFase(unittest.TestCase):
    def tope(self, *costes):
        registros = [{"fase": "validacion", "coste": c, "inicio": hace(1)} for c in costes]
        return freno_gasto.tope_fase(registros, "validacion", 0.40, 0.60, 1.5)

    def test_pocas_muestras_media_y_maximo(self):
        self.assertEqual(self.tope(0.1, 0.1), 0.40)
        self.assertEqual(self.tope(0.1, 0.2, 0.3), 0.30)
        self.assertEqual(self.tope(1, 1, 1), 0.60)


class Despachador(unittest.TestCase):
    def desviar(self, frenados, motor="claude", hay_ticket=True):
        def intentar(config, registros, ahora, salida):
            if hay_ticket:
                salida["ticket"] = "ARQ-1"
            return 0
        with mock.patch.object(d, "motores_frenados", return_value=frenados), \
                mock.patch.object(d, "intentar_con_opencode", side_effect=intentar) as local, \
                mock.patch.object(d, "log"):
            return d.desviar_a_opencode(None, [], AHORA, motor), local.called

    def test_desvio(self):
        self.assertEqual(self.desviar({"claude": 40}), (0, True))
        self.assertEqual(self.desviar({"claude": 40}, hay_ticket=False), (None, True))
        for frenados, motor in (({}, "claude"), ({"claude": 40, "opencode": 50}, "claude"),
                                ({"opencode": 50}, "opencode")):
            self.assertEqual(self.desviar(frenados, motor), (None, False))

    def test_opencode_frenado_va_al_final(self):
        spec = "OBJETIVO x FICHEROS a.py HECHO CUANDO y"
        local = {"clave": "ARQ-1", "etiquetas": ["talla-s", "motor-opencode"], "descripcion": spec}
        otro = {"clave": "ARQ-2", "etiquetas": ["talla-s"], "descripcion": spec}
        with mock.patch.object(d, "cabe", return_value=(True, "ok")):
            for frenado, clave in ((False, "ARQ-1"), (True, "ARQ-2")):
                elegido, _ = d.elegir_ticket([local, otro], [], AHORA, d.Presupuesto(),
                                             opencode_frenado=frenado)
                self.assertEqual(elegido["clave"], clave)
            solo, _ = d.elegir_ticket([local], [], AHORA, d.Presupuesto(), opencode_frenado=True)
        self.assertEqual(solo["clave"], "ARQ-1")
        with mock.patch.object(d, "motores_frenados", return_value={"opencode": 50}):
            self.assertTrue(d.opencode_frenado(None, [], AHORA, "claude"))
            self.assertFalse(d.opencode_frenado(None, [], AHORA, "opencode"))

    def test_tope_calibrado_usa_config_y_consumo(self):
        registros = [{"fase": "retrospectiva", "coste": 0.1, "inicio": hace(1)}] * 3
        config = mock.Mock(topes_fases=cfg.TOPES_FASES_POR_DEFECTO)
        with mock.patch.object(d, "cargar_config", return_value=config), \
                mock.patch.object(d, "leer_consumo", return_value=registros):
            self.assertEqual(d.tope_calibrado("retrospectiva", 0.30), 0.15)

    def test_rollback_llega_al_consumo(self):
        with mock.patch.object(d, "leer_consumo", return_value=[]), \
                mock.patch.object(d, "actualizar_consumo") as actualizar:
            d.anotar_resultado({"clave": "ARQ-1", "inicio": hace(1), "rollback": True}, "fallo", True, [])
        self.assertIs(actualizar.call_args.args[3]["rollback"], True)


class Config(unittest.TestCase):
    def test_repo_apagado(self):
        ruta = Path(__file__).resolve().parent.parent / "config" / "despachador.json"
        self.assertFalse(cfg.cargar(ruta, {}).freno_gasto_perdido["activo"])

    def test_valor_no_booleano(self):
        with self.assertRaises(cfg.ErrorConfig):
            cfg._freno({"activo": "si"}, "freno")


if __name__ == "__main__":
    unittest.main()
