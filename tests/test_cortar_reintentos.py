"""ARQ-259: tope de intentos fallidos seguidos por ticket. Sin red ni Jira."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))
import despachador as d  # noqa: E402
import informe_consumo as ic  # noqa: E402


def reg(n, resultado="fallo", clave="ARQ-1", **extra):
    return {"inicio": f"2026-12-0{n}T10:00:00", "clave": clave, "talla": "S", "coste": 1.0,
            "resultado": resultado, **extra}


class TestContador(unittest.TestCase):
    def contar(self, *registros):
        return len(d.racha_del_ticket(list(registros), "ARQ-1"))

    def test_cuenta_solo_fallos_seguidos_del_ticket(self):
        self.assertEqual(self.contar(reg(1), reg(2), reg(3, clave="ARQ-2")), 2)
        self.assertEqual(self.contar(reg(1), reg(2, "ok"), reg(3)), 1)

    def test_red_limite_y_fases_auxiliares_no_suman_ni_reinician(self):
        self.assertEqual(self.contar(reg(1), reg(2, causa_fallo="red"), reg(3, "limite"),
                                     reg(4, fase="refinado"), reg(5, "ok", fase="correccion")), 1)

    def test_el_corte_reinicia_la_cuenta(self):
        self.assertEqual(self.contar(reg(1), reg(2, corte_reintentos=True), reg(3)), 1)


class TestCorte(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.consumo = Path(tmp.name) / "consumo.jsonl"
        self.jira, self.comentar = mock.Mock(), mock.Mock()
        for nombre, valor in (("CONSUMO", self.consumo), ("jira", self.jira), ("comentar_info", self.comentar)):
            p = mock.patch.object(d, nombre, valor)
            p.start()
            self.addCleanup(p.stop)

    def escribir(self, *registros):
        self.consumo.write_text("".join(json.dumps(r) + "\n" for r in registros))

    def test_un_fallo_no_bloquea(self):
        self.escribir(reg(1))
        self.assertFalse(d.cortar_reintentos({"clave": "ARQ-1"}))
        self.jira.assert_not_called()

    def test_dos_fallos_bloquean_con_resumen_una_sola_vez(self):
        self.escribir(reg(1, causa_fallo="ci"), reg(2, causa_fallo="tope"))
        self.assertTrue(d.cortar_reintentos({"clave": "ARQ-1"}))
        self.assertIn(d.ETIQUETA_BLOQUEO, self.jira.call_args.args)
        texto = self.comentar.call_args.args[1]
        self.assertIn("ci", texto)
        self.assertIn("tope", texto)
        # quitada la etiqueta por una persona, el mismo historial ya no frena
        self.assertFalse(d.cortar_reintentos({"clave": "ARQ-1"}))

    def test_si_jira_falla_no_se_lanza_y_se_reintenta_bloquear(self):
        self.escribir(reg(1), reg(2))
        self.jira.side_effect = RuntimeError("502")
        self.assertTrue(d.cortar_reintentos({"clave": "ARQ-1"}))
        self.assertTrue(d.cortar_reintentos({"clave": "ARQ-1"}))
        self.comentar.assert_not_called()

    def test_no_se_reclama_ni_se_lanza_el_tercer_intento(self):
        self.escribir(reg(1), reg(2))
        talla = d.TALLAS["talla-s"]
        config = mock.Mock(modelo="m", tallas={})
        with mock.patch.object(d, "reclamar_seguro") as reclamar, \
                mock.patch.object(d, "preflight_ticket_motor"), \
                mock.patch.object(d, "ruta_resultado", return_value=self.consumo.parent / "r.json"), \
                mock.patch.object(d, "_marca"):
            self.assertEqual(d.procesar_ticket({"clave": "ARQ-1", "talla": talla}, config, []), (0, True))
        reclamar.assert_not_called()


class TestInforme(unittest.TestCase):
    def test_intentos_por_ticket(self):
        registros = [reg(1), reg(2), reg(2, fase="correccion"), reg(3, fase="retrospectiva"),
                     reg(1, clave="BOLO-1")]
        self.assertEqual(ic.intentos_por_ticket(registros), {"ARQ-1": 2, "BOLO-1": 1})


if __name__ == "__main__":
    unittest.main()
