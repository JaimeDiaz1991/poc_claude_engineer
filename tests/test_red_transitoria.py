"""Fallos de red con la API: transitorios, el ticket vuelve a la cola sin bloquearse."""
import sys
import unittest
from pathlib import Path
from unittest import mock

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))
import despachador as d  # noqa: E402


class RedTransitoria(unittest.TestCase):
    def test_reconoce_errores_de_red(self):
        self.assertTrue(d.es_red("connection_failed"))
        self.assertTrue(d.es_red(None, "API Error: Can't reach the API server (ENOTFOUND)"))
        self.assertFalse(d.es_red("Los tests fallan", None))

    def test_causa_red(self):
        self.assertEqual(d.causa_de_fallo(d.ErrorRed("Sin conexión")), "red")

    def test_racha_de_reintentos(self):
        registros = [{"clave": "A-1", "causa_fallo": "red"}, {"clave": "A-1", "causa_fallo": "tiempo"},
                     {"clave": "A-1", "causa_fallo": "red"}, {"clave": "A-2", "causa_fallo": "red"},
                     {"clave": "A-1", "causa_fallo": "red"}]
        with mock.patch.object(d, "leer_consumo", return_value=registros):
            self.assertEqual(d.reintentos_red("A-1"), 2)
            self.assertEqual(d.reintentos_red("A-3"), 0)

    def test_devolver_por_red_no_bloquea(self):
        t = {"clave": "A-1"}
        with mock.patch.object(d, "jira") as jira, mock.patch.object(d, "comentar") as comentar, \
                mock.patch.object(d, "bloquear") as bloquear, mock.patch.object(d, "log"):
            d.devolver_por_red(t, "connection_failed", Path("x.log"))
        jira.assert_called_once_with("issue", "move", "A-1", d.T_POR_HACER)
        bloquear.assert_not_called()
        comentar.assert_called_once()
        self.assertNotIn("bloqueado", str(jira.call_args_list))

    def test_si_jira_no_mueve_se_bloquea(self):
        t = {"clave": "A-1"}
        with mock.patch.object(d, "jira", side_effect=RuntimeError("timeout")), \
                mock.patch.object(d, "bloquear") as bloquear, mock.patch.object(d, "log"):
            d.devolver_por_red(t, "connection_failed", Path("x.log"))
        bloquear.assert_called_once()


if __name__ == "__main__":
    unittest.main()
