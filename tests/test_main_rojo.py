"""ARQ-167: no coger tickets de un proyecto con main en rojo (salvo arregla-main)."""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import despachador as d  # noqa: E402


def cand(clave, etiquetas=()):
    return {"clave": clave, "etiquetas": list(etiquetas), "descripcion": "", "prioridad": None}


def gh(conclusion=None, codigo=0):
    def ejecutar(*a, **k):
        if codigo:
            return codigo, "", "boom"
        return 0, json.dumps([{"conclusion": conclusion, "url": "http://run/1"}]), ""
    return ejecutar


class TestMainRojo(unittest.TestCase):
    def filtrar(self, ejecutar, candidatos):
        with mock.patch.object(d, "log") as lg:
            return d.filtrar_main_en_rojo(candidatos, ejecutar), lg

    def test_rojo_filtra(self):
        r, lg = self.filtrar(gh("failure"), [cand("ARQ-1"), cand("BOLO-2")])
        self.assertEqual(r, [])
        self.assertTrue(any("en pausa: main en rojo (http://run/1)" in c.args[0] for c in lg.call_args_list))

    def test_arregla_main_pasa(self):
        r, _ = self.filtrar(gh("failure"), [cand("BOLO-2"), cand("BOLO-3", ["arregla-main"])])
        self.assertEqual([c["clave"] for c in r], ["BOLO-3"])

    def test_verde_no_filtra(self):
        r, _ = self.filtrar(gh("success"), [cand("BOLO-2")])
        self.assertEqual(len(r), 1)

    def test_fallo_gh_no_filtra(self):
        r, lg = self.filtrar(gh(codigo=1), [cand("BOLO-2")])
        self.assertEqual(len(r), 1)
        self.assertTrue(lg.called)


if __name__ == "__main__":
    unittest.main()
