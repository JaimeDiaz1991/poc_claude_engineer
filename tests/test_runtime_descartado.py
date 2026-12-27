"""ARQ-245: aviso de versión del motor descartada."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import runtime_descartado as rd  # noqa: E402


class RuntimeDescartado(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.logs = Path(tmp.name)
        (self.logs / "runtime").mkdir()
        self.env = {"DESPACHADOR_RUNTIME": str(self.logs / "runtime")}
        self.instalar("1.0.0")

    def instalar(self, version):
        (self.logs / "runtime" / "VERSION").write_text(version + "\n")

    def descartar(self, *tags):
        (self.logs / "runtime-fallido").write_text("".join(t + "\n" for t in tags))

    def leer(self):
        return rd.leer(self.logs, self.env)

    def test_sin_fallidos_no_hay_aviso(self):
        self.assertIsNone(self.leer())

    def test_muestra_descartada_en_uso_y_salida(self):
        self.descartar("v1.9.0", "v1.10.0")
        d = self.leer()
        self.assertEqual((d["descartada"], d["en_uso"]), ("v1.10.0", "v1.0.0"))
        self.assertEqual(d["salida"], str(self.logs / "runtime-verificacion.txt"))
        for parte in d.values():
            self.assertIn(parte, rd.texto(d))

    def test_desaparece_al_instalar_una_posterior(self):
        self.descartar("v1.0.1")
        self.instalar("1.0.2")
        self.assertIsNone(self.leer())

    def test_sin_version_del_runtime_se_avisa(self):
        self.descartar("v1.0.1")
        (self.logs / "runtime" / "VERSION").unlink()
        self.assertEqual(self.leer()["en_uso"], "desconocida")

    def test_un_solo_aviso_por_version(self):
        avisos = []
        self.descartar("v1.0.1")
        rd.avisar_una_vez(self.logs, avisos.append, self.env)
        rd.avisar_una_vez(self.logs, avisos.append, self.env)
        self.assertEqual(len(avisos), 1)
        self.descartar("v1.0.1", "v1.0.2")
        rd.avisar_una_vez(self.logs, avisos.append, self.env)
        rd.avisar_una_vez(self.logs, avisos.append, self.env)
        self.assertEqual(len(avisos), 2)

    def test_estado_lo_muestra(self):
        import despachador as d

        self.descartar("v1.0.1")
        ahora = d.dt.datetime(2026, 1, 5, 12, 0)
        with mock.patch.object(d, "LOGS", self.logs), mock.patch.dict(d.os.environ, self.env):
            salida = d.informe_estado(d.cargar_config(), ahora.astimezone(), ahora)
        self.assertIn("v1.0.1 del motor descartada (en uso: v1.0.0)", salida)


if __name__ == "__main__":
    unittest.main()
