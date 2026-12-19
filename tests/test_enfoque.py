"""Enfoque por departamento: Claude solo coge tickets con ciertas etiquetas (config, logs/enfoque u oficina)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import config_despachador as c  # noqa: E402
import despachador as d  # noqa: E402
import oficina  # noqa: E402


def cand(clave, etiquetas, prioridad=None):
    return {"clave": clave, "etiquetas": etiquetas, "descripcion": "", "prioridad": prioridad}


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)


class TestConfigEnfoque(Base):
    def cargar(self, datos, env={}):
        ruta = self.dir / "despachador.json"
        ruta.write_text(json.dumps(datos))
        return c.cargar(ruta, env)

    def test_sin_clave_no_hay_enfoque(self):
        self.assertEqual(self.cargar({}).enfoque, ())

    def test_lista_y_errores(self):
        self.assertEqual(self.cargar({"enfoque": ["innovacion", "investigacion"]}).enfoque,
                         ("innovacion", "investigacion"))
        for malo in ("innovacion", [1], ["Innovación"]):
            with self.assertRaises(c.ErrorConfig):
                self.cargar({"enfoque": malo})

    def test_entorno_pisa_el_fichero(self):
        datos = {"enfoque": ["innovacion"]}
        self.assertEqual(self.cargar(datos, {"DESPACHADOR_ENFOQUE": "seguridad, factoria"}).enfoque,
                         ("seguridad", "factoria"))
        self.assertEqual(self.cargar(datos, {"DESPACHADOR_ENFOQUE": ""}).enfoque, ())


class TestAplicarEnfoque(unittest.TestCase):
    def test_sin_enfoque_pasan_todos(self):
        todos = [cand("ARQ-1", ["talla-s"]), cand("BOLO-2", ["talla-m"])]
        self.assertEqual(d.aplicar_enfoque(todos, ()), todos)

    def test_filtra_y_deja_highest_y_main_rojo(self):
        todos = [cand("ARQ-1", ["innovacion"]), cand("ARQ-2", ["factoria"]), cand("BOLO-3", ["investigacion"]),
                 cand("BOLO-4", ["talla-s"], "Highest"), cand("ARQ-5", [d.ETIQUETA_ARREGLA_MAIN]),
                 cand("ARQ-6", None)]
        claves = [x["clave"] for x in d.aplicar_enfoque(todos, ("innovacion", "investigacion"))]
        self.assertEqual(claves, ["ARQ-1", "BOLO-3", "BOLO-4", "ARQ-5"])


class TestFicheroYOficina(Base):
    def test_fichero_del_despachador(self):
        f = self.dir / "enfoque"
        self.assertIsNone(d.enfoque_de_fichero(f))
        f.write_text("innovacion\ninvestigacion\n")
        self.assertEqual(d.enfoque_de_fichero(f), ("innovacion", "investigacion"))
        f.write_text("todos\n")
        self.assertEqual(d.enfoque_de_fichero(f), ())
        f.write_text("Mal Escrito\n")
        self.assertIsNone(d.enfoque_de_fichero(f))

    def test_oficina_escribe_lo_que_lee_el_despachador(self):
        f = self.dir / "logs" / "enfoque"
        self.assertEqual(oficina.cambiar_enfoque(["innovacion", "investigacion"], f), ["innovacion", "investigacion"])
        self.assertEqual(d.enfoque_de_fichero(f), ("innovacion", "investigacion"))
        self.assertEqual(oficina.leer_enfoque(f)["origen"], "logs/enfoque")
        self.assertEqual(oficina.cambiar_enfoque([], f), [])  # «todos» pisa lo que diga la config
        self.assertEqual(d.enfoque_de_fichero(f), ())
        self.assertEqual(oficina.leer_enfoque(f)["activos"], [])

    def test_oficina_rechaza_invalidos(self):
        for malo in ("innovacion", [1], ["inventado"]):
            with self.assertRaises(ValueError):
                oficina.cambiar_enfoque(malo, self.dir / "enfoque")


if __name__ == "__main__":
    unittest.main()
