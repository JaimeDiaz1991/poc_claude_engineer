"""ARQ-125: causa_fallo estructurada y aviso de e2e sin ejecutar."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))
import despachador as d  # noqa: E402
import informe_consumo as ic  # noqa: E402


class CausaDeFallo(unittest.TestCase):
    def test_causas(self):
        casos = [(d.ErrorLimiteUso("x", d.dt.datetime.now()), "limite_uso"), (d.ErrorCI("check tests falló"), "ci"),
                 (d.ErrorCI("fallo en e2e"), "e2e"), (d.ErrorFusion("Tiempo agotado (30 min)"), "tiempo"),
                 (subprocess.TimeoutExpired("c", 1), "tiempo"), (d.ErrorPublicacion("x"), "publicacion"),
                 (RuntimeError("Los tests fallan"), "verificacion"), (RuntimeError("raro"), "otro")]
        for e, esperado in casos:
            self.assertEqual(d.causa_de_fallo(e), esperado, repr(e))

    def test_causas_con_mensajes_reales(self):
        """Textos de logs/despachador.log: lo que va detrás del comienzo no decide la causa."""
        for texto, esperado in (
                ("El agente no pudo completar el ticket: el job `a11y` (e2e) falla en main y los tests no arrancan", "agente"),
                ("El programador no pudo corregir: no puedo afirmar que ejecuté las pruebas", "agente"),
                ("Falló `npm test…` (código 1): happy-dom timeout en html-script-element.js", "verificacion"),
                ("Falló `npm run test:e2e…` (código 1): 2 failed", "e2e"),
                ("Falló `python3 -m pytest -q…` (código 1): FAILURES", "verificacion"),
                ("Falló `gh pr create --base…` (código 1): read tcp: i/o timeout", "herramienta"),
                ("la rama no integra con main (conflicto en tests/test_x.py): Falló `git merge…`", "conflicto"),
                ("El CI no arrancó: no aparece el check tests en https://x/pull/9 tras 3 min.", "ci"),
                ("la sesión no confirmó todas las fases (última: revisada)", "registro"),
                ("El agente terminó con código 1. Ver x.log", "motor"),
                ("opencode (planificador) terminó con código 1. Ver x.log", "motor"),
                ("El revisor sigue pidiendo cambios tras 2 vueltas.", "revision")):
            with self.subTest(texto=texto):
                self.assertEqual(d.causa_de_fallo(RuntimeError(texto)), esperado)
        self.assertEqual(d.causa_de_fallo(d.ErrorValidacionRechaza("La validación de aceptación no se superó")), "validacion")

    def test_e2e_sin_ejecutar_con_resumenes_reales(self):
        for resumen, esperado in (
                ("sale-view.test.js independiente del reloj. e2e/back-nav.spec.js escrito sin ejecutar; foco y scroll", True),
                ("npm test y pytest en verde; e2e móvil escrito pero sin ejecutar; alarmas sin verificar", True),
                ("pytest 764 passed. El e2e de Playwright del botón no se ha ejecutado (no corre en npm test).", True),
                ("build y lint correctos; e2e no ejecutados (sin cambios en web/ ni worker/).", False),
                ("pytest (716) y e2e (222 pasan, 30 omitidos) correctos; no se ejecutó Lighthouse", False),
                ("Si el agente declara tests e2e sin ejecutar, el comentario lleva un aviso.", False),
                ("e2e completo (234 pasados, 30 saltados) en verde", False)):
            with self.subTest(resumen=resumen):
                self.assertEqual(d.e2e_sin_ejecutar({"resumen": resumen}), esperado)

    def test_con_e2e_sin_ejecutar_no_se_anota_exito(self):
        with tempfile.TemporaryDirectory() as tmp:
            consumo = Path(tmp) / "c.jsonl"
            d.anotar_consumo(consumo, {"clave": "ARQ-1", "inicio": "i", "coste": 0.1, "rondas_revisor": 0})
            with mock.patch.object(d, "CONSUMO", consumo):
                d.anotar_resultado({"clave": "ARQ-1", "inicio": "i", "e2e_sin_ejecutar": True}, "ok", True, [])
                r = d.leer_consumo(consumo)[0]
                self.assertEqual((r["resultado"], r["revision_humana"]), ("aviso_e2e", False))
                d.anotar_resultado({"clave": "ARQ-1", "inicio": "i"}, "fallo", False, [], "conflicto")
                self.assertEqual(d.leer_consumo(consumo)[0]["causa_fallo"], "conflicto")

    def test_campo_e2e(self):
        texto = {"resumen": "Escribí tests e2e sin ejecutar."}
        for declarado, esperado in (("sin_ejecutar", True), ("ejecutados", False), ("no_aplica", False)):
            with self.subTest(declarado=declarado):
                self.assertEqual(d.e2e_sin_ejecutar({**texto, "e2e": declarado}), esperado)
        self.assertTrue(d.e2e_sin_ejecutar({"e2e": "sin_ejecutar", "resumen": "Todo correcto."}))
        # Sin el campo (o con un valor desconocido) se lee el texto como hasta ahora
        for extra in ({}, {"e2e": "otro"}, {"e2e": None}):
            with self.subTest(extra=extra):
                self.assertTrue(d.e2e_sin_ejecutar({**texto, **extra}))
                self.assertFalse(d.e2e_sin_ejecutar({"resumen": "Todo en verde.", **extra}))

    def test_e2e_sin_ejecutar(self):
        self.assertTrue(d.e2e_sin_ejecutar({"tests": [{"name": "e2e login", "status": "not_run"}]}))
        self.assertTrue(d.e2e_sin_ejecutar({"resumen": "Escribí tests e2e sin ejecutar."}))
        self.assertFalse(d.e2e_sin_ejecutar({"resumen": "Todo ejecutado, e2e en verde."}))


class Informe(unittest.TestCase):
    def test_cuenta_causas_y_avisos(self):
        regs = [{"resultado": "fallo", "causa_fallo": "ci"}, {"resultado": "fallo", "causa_fallo": "ci"},
                {"resultado": "fallo"}, {"resultado": "aviso_e2e", "clave": "ARQ-9", "e2e_sin_ejecutar": True}]
        self.assertEqual(ic.causas_de_fallo(regs), {"ci": 2, "sin_dato": 1})
        self.assertEqual(ic.avisos_e2e(regs), ["ARQ-9"])


if __name__ == "__main__":
    unittest.main()
