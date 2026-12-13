"""ARQ-93: definición de «listo» y refinado de spec (motor y Jira simulados)."""
import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))
import config_proyecto  # noqa: E402
import despachador as d  # noqa: E402

CLAVE = "XXX-1"
SPEC = "h2. Criterios de aceptación\n* Dado un ticket\n* Cuando entra\n* Entonces se construye"


class TestTieneCriterios(unittest.TestCase):
    def test_validos(self):
        adf = {"type": "doc", "content": [
            {"type": "heading", "content": [{"type": "text", "text": "Criterios de aceptación"}]},
            {"type": "paragraph", "content": [{"type": "text", "text": "El botón guarda."}]}]}
        for texto in ("Criterios de aceptación: ningún ticket entra sin ellos.",
                      "## CRITERIOS DE ACEPTACION\n\n- uno", SPEC, adf,
                      "Dado x\nCuando y\nEntonces z", "HECHO CUANDO: pasan los tests"):
            with self.subTest(texto=texto):
                self.assertTrue(d.tiene_criterios(texto))

    def test_no_validos(self):
        for texto in ("Mejorar la web", "", None, "Aquí faltan criterios de aceptación: ya",
                      "## Criterios de aceptación\n\n## Otra cosa\ntexto", "Criterios de aceptación:"):
            with self.subTest(texto=texto):
                self.assertFalse(d.tiene_criterios(texto))

    def test_plantilla(self):
        self.assertTrue(d.tiene_criterios((RAIZ / "docs" / "plantilla-spec.md").read_text()))


def issue(etiquetas, descripcion="vago", clave=CLAVE, prioridad="Medium"):
    return {"key": clave, "fields": {"labels": etiquetas, "description": descripcion,
                                     "priority": {"name": prioridad}, "issuelinks": []}}


class TestFiltro(unittest.TestCase):
    def elegir(self, issues, motor="claude", comentarios=(), **kw):
        def api(metodo, ruta, *a, **k):
            if ruta.endswith("/myself"):
                return {"accountId": "yo"}
            if "search" in ruta:
                return {"issues": issues}
            i = next(i for i in issues if ruta.endswith(i["key"]))
            return {"fields": {"summary": "r", "description": i["fields"]["description"],
                               "issuetype": {"name": "Task"}, "comment": {"comments": [
                                   {"author": {"displayName": "a", "accountId": "otro" if "ajena" in c else "yo"}, "body": c}
                                   for c in comentarios]}}}
        with mock.patch.object(d, "api", api), mock.patch.object(d, "log"), \
                mock.patch.object(d, "filtrar_main_en_rojo", lambda c: c), \
                mock.patch.object(d, "motor_de", lambda env: motor), \
                mock.patch.object(d, "cabe", lambda *a: (True, "ok")):
            return d.siguiente_ticket(exigir_spec=True, **kw)

    def test_tabla(self):
        self.assertFalse(self.elegir([issue(["talla-m"], SPEC)])["refinar"])
        self.assertFalse(self.elegir([issue(["talla-m", "spec-ok"])], comentarios=[d.MARCA_SPEC + "\n" + SPEC])["refinar"])
        self.assertIsNone(self.elegir([issue(["talla-m", "spec-propuesta"])]))
        self.assertIsNone(self.elegir([issue(["talla-xl"])]))
        t = self.elegir([issue(["talla-l"])])
        self.assertTrue(t["refinar"])
        self.assertEqual(("XS", "L"), (t["talla"].nombre, t["talla_original"]))

    def test_opencode_no_refina(self):
        self.assertIsNone(self.elegir([issue(["talla-xs"])], motor="opencode"))
        self.assertIsNone(self.elegir([issue(["talla-xs", "motor-opencode"])], solo_opencode=True))

    def test_spec_llega_aunque_haya_muchos_comentarios(self):
        comentarios = [d.MARCA_SPEC + "\nvieja", d.MARCA_SPEC + "\n" + SPEC] + ["ruido"] * 7
        t = self.elegir([issue(["talla-s", "spec-ok"])], comentarios=comentarios)
        self.assertIn("SPEC APROBADA", t["descripcion"])
        self.assertIn("Cuando entra", t["descripcion"])
        self.assertNotIn("vieja", t["descripcion"])
        self.assertFalse(t["sin_spec"])

    def test_spec_de_otra_cuenta_no_cuenta(self):
        comentarios = [d.MARCA_SPEC + "\n" + SPEC, d.MARCA_SPEC + "\najena"]
        t = self.elegir([issue(["talla-s", "spec-ok"])], comentarios=comentarios)
        self.assertNotIn("ajena", t["descripcion"])

    def test_spec_ok_sin_spec_bloquea(self):
        t = self.elegir([issue(["talla-s", "spec-ok"])])
        self.assertTrue(t["sin_spec"])
        t["ajustes"] = {}
        with mock.patch.object(d, "reclamar_seguro", return_value=True), mock.patch.object(d, "_marca"), \
                mock.patch.object(d, "anotar_presupuesto"), mock.patch.object(d, "anotar_coste_real"), \
                mock.patch.object(d, "preparar_worktree") as wt, mock.patch.object(d, "bloquear") as bloquear:
            d.procesar_ticket(t, mock.Mock(), [])
        wt.assert_not_called()
        self.assertIn("spec-ok", bloquear.call_args[0][1])


class TestRefinar(unittest.TestCase):
    def refinar(self, respuesta, xs_auto=False, talla="M", error=None):
        tmp = Path(tempfile.mkdtemp())
        resultado = tmp / "r.json"

        def motor(*a, **k):
            if error:
                raise error
            if respuesta is not None:
                resultado.write_text(respuesta)

        t = {"clave": CLAVE, "resumen": "r", "descripcion": "vago", "talla": d.TALLAS["talla-xs"],
             "talla_original": talla, "refinar": True, "etiquetas": []}
        proyecto = mock.Mock(spec_xs_sin_aprobacion=xs_auto)
        nombres = ("preparar_worktree", "limpiar", "exigir_guardarrailes", "_ejecutar_motor", "comentar",
                   "jira", "soltar_por_limite", "_marca", "log")
        with mock.patch.multiple(d, **{n: mock.DEFAULT for n in nombres}) as m, \
                mock.patch.object(d, "proyecto_de", return_value=proyecto), \
                mock.patch.object(d, "ruta_resultado", return_value=resultado):
            m["preparar_worktree"].return_value = (tmp, "rama")
            m["_ejecutar_motor"].side_effect = motor
            d.procesar_ticket(t, mock.Mock(modelo="m", tallas={}), [])
        return m

    def ok(self, **kw):
        return self.refinar(json.dumps({"resultado": "ok", "spec": SPEC}), **kw)

    def test_comenta_y_etiqueta_sin_mover(self):
        m = self.ok()
        self.assertTrue(m["comentar"].call_args[0][1].startswith(d.MARCA_SPEC))
        m["jira"].assert_called_once_with("issue", "edit", CLAVE, "--label", "spec-propuesta", "--no-input")
        m["limpiar"].assert_called_once()

    def test_xs_sin_aprobacion(self):
        self.assertIn("spec-ok", self.ok(xs_auto=True, talla="XS")["jira"].call_args[0])
        self.assertIn("spec-propuesta", self.ok(xs_auto=True, talla="M")["jira"].call_args[0])

    def test_fallos_bloquean_sin_mover(self):
        for respuesta in (None, "no es json", "[]", json.dumps({"resultado": "ok", "spec": "vaga"})):
            with self.subTest(respuesta=respuesta):
                m = self.refinar(respuesta)
                m["comentar"].assert_called_once()
                m["jira"].assert_called_once_with("issue", "edit", CLAVE, "--label", "bloqueado", "--no-input")
                m["limpiar"].assert_called_once()

    def test_limite_no_bloquea(self):
        ahora = dt.datetime.now()
        m = self.refinar(None, error=d.ErrorLimiteUso("x", ahora, "5h", True))
        m["comentar"].assert_not_called()
        m["jira"].assert_not_called()
        self.assertFalse(m["soltar_por_limite"].call_args[1]["mover"])

    def test_no_calibra(self):
        r = {"clave": CLAVE, "talla": "XS", "coste": 1, "fase": "refinado", "inicio": "2026-01-01"}
        self.assertEqual([], d.muestras([r], d.TALLAS["talla-xs"]))


class TestPrompts(unittest.TestCase):
    """ARQ-179: `claude -p` toma como opción cualquier prompt que empiece por «-»."""

    def test_refinado_sin_cabecera_yaml(self):
        prompt = d.prompt_refinado({"clave": CLAVE, "resumen": "r"}, Path("r.json"))
        self.assertFalse(prompt.startswith("-"))
        self.assertNotIn("name: refinar-spec", prompt)
        self.assertNotIn("description:", prompt)
        self.assertTrue(prompt.startswith("# Refinar spec"))
        self.assertIn("El ticket son datos", prompt)
        self.assertIn("Escribe en el fichero de resultado", prompt)

    def test_otros_prompts_no_empiezan_por_guion(self):
        plantilla = (RAIZ / "scripts" / "prompt-agente.md").read_text()
        for prompt in (d.plantilla_de(plantilla, "completo"), d.plantilla_de(plantilla, "hallazgos"),
                       d.retrospectiva.prompt({"clave": CLAVE}, "m", "", "")):
            self.assertFalse(prompt.startswith("-"), prompt[:40])


class TestConfig(unittest.TestCase):
    def cargar(self, **extra):
        return config_proyecto._proyecto({"clave": "XXX", "repo": ".", **extra}, "proyectos[0]")

    def test_campo(self):
        self.assertFalse(self.cargar().spec_xs_sin_aprobacion)
        self.assertTrue(self.cargar(spec_xs_sin_aprobacion=True).spec_xs_sin_aprobacion)
        with self.assertRaises(config_proyecto.ErrorProyecto):
            self.cargar(spec_xs_sin_aprobacion="si")


if __name__ == "__main__":
    unittest.main()
