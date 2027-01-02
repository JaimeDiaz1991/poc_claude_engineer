import sys
import unittest
from pathlib import Path
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import config_despachador  # noqa: E402
import despachador as d  # noqa: E402
import estimar_talla as et  # noqa: E402

ARQ_26 = """Un ticket sin etiqueta {{talla-*}} no se despacha nunca: hay que etiquetar a mano cada uno.

* Paso previo del despachador: para tickets en «Por hacer» sin talla, estimar XS/S/M/L/XL a partir del resumen y la descripción con una heurística barata (longitud, número de puntos de la lista, palabras clave) o con un modelo pequeño con tope de gasto mínimo.
* No etiquetar solos: proponer la talla en un comentario y ponerla como etiqueta {{talla-propuesta-X}}; el usuario la confirma cambiándola a {{talla-x}}.
* Opción en la configuración para aceptar la propuesta automáticamente en XS y S.
* XL siempre se propone partir en tickets más pequeños.
* Tests con ejemplos reales de tickets de ARQ y BOLO.

*Hecho cuando:* un ticket nuevo sin talla recibe una propuesta razonada y los tests cubren los casos límite."""


class TestEstimar(unittest.TestCase):
    def test_conv_26_es_s(self):
        e = et.estimar("Estimar la talla automáticamente en los tickets que no la tienen", ARQ_26)
        self.assertEqual(e.talla, "S")
        self.assertIn("5 puntos de lista", e.razones)

    def test_resumenes_reales_de_conv_y_bolo(self):
        casos = {
            ("ignorar los scripts locales del insomnio (caffeinate)", "Añadirlos a .gitignore."): "XS",
            ("Añadir la escala Rankine", "Nueva escala en el conversor, con tests."): "XS",
            ("Listado de próximos conciertos de Itaca Band",
             "Web con:\n* fecha\n* sala\n* ciudad\n* enlace a entradas\n* tests"): "S",
        }
        for (resumen, descripcion), talla in casos.items():
            with self.subTest(resumen):
                self.assertEqual(et.estimar(resumen, descripcion).talla, talla)

    def test_trabajo_grande(self):
        e = et.estimar("Worker con API /api/conciertos y front en módulos ES con Vite",
                       "Migrar la web y refactorizar:\n" + "\n".join(f"# paso {i}" for i in range(6)))
        self.assertEqual(e.talla, "M")

    def test_limites_entre_tallas(self):
        for puntos, talla in ((1, "XS"), (2, "S"), (7, "S"), (8, "M"), (11, "M"), (12, "L"),
                              (17, "L"), (18, "XL")):
            with self.subTest(puntos):
                self.assertEqual(et.estimar("t", "\n".join("- a" for _ in range(puntos))).talla, talla)

    def test_sin_descripcion(self):
        for descripcion in (None, "", "   \n"):
            e = et.estimar("Mejorar el despachador", descripcion)
            self.assertEqual((e.talla, e.sin_descripcion), ("S", True))
        self.assertEqual(et.estimar("Corregir errata", None).talla, "XS")

    def test_necesita_estimacion(self):
        for etiquetas in ([], None, ["otra"]):
            self.assertTrue(et.necesita_estimacion(etiquetas, "bloqueado"))
        for etiquetas in (["talla-m"], ["Talla-XL"], ["talla-propuesta-s"], ["bloqueado"]):
            self.assertFalse(et.necesita_estimacion(etiquetas, "bloqueado"))

    def test_decidir(self):
        s, xl = et.Estimacion("S", ("x",)), et.Estimacion("XL", ("x",))
        self.assertEqual(et.decidir(s, False)[0], "talla-propuesta-s")
        self.assertEqual(et.decidir(s, True)[0], "talla-s")
        self.assertEqual(et.decidir(et.Estimacion("M", ()), True)[0], "talla-propuesta-m")
        self.assertEqual(et.decidir(et.Estimacion("S", (), True), True)[0], "talla-propuesta-s")
        etiqueta, comentario = et.decidir(xl, True)
        self.assertEqual(etiqueta, "talla-propuesta-xl")
        self.assertIn("partirlo", comentario)

    def test_la_propuesta_no_se_despacha(self):
        self.assertIsNone(d.talla_de(["talla-propuesta-s"]))


class TestProponer(unittest.TestCase):
    def jira(self, falla_comentario=False):
        self.llamadas = []

        def api(metodo, ruta, cuerpo=None, params=None):
            self.llamadas.append((metodo, ruta, cuerpo))
            if metodo == "GET":
                return {"issues": [
                    {"key": "ARQ-1", "fields": {"summary": "Corregir errata", "description": "En README."}},
                    {"key": "ARQ-2", "fields": {"summary": "x", "labels": ["talla-propuesta-s"]}}]}
            if metodo == "POST" and falla_comentario:
                raise OSError("sin red")

        return mock.patch.multiple(d, api=api, log=mock.Mock())

    def test_etiqueta_y_comenta_solo_los_que_faltan(self):
        with self.jira():
            d.proponer_tallas(False)
        self.assertEqual([(m, r) for m, r, _ in self.llamadas[1:]],
                         [("PUT", "/rest/api/2/issue/ARQ-1"), ("POST", "/rest/api/2/issue/ARQ-1/comment")])
        self.assertEqual(self.llamadas[1][2], {"update": {"labels": [{"add": "talla-propuesta-xs"}]}})

    def test_si_falla_el_comentario_quita_la_etiqueta(self):
        with self.jira(falla_comentario=True):
            d.proponer_tallas(False)
        self.assertEqual(self.llamadas[-1][2], {"update": {"labels": [{"remove": "talla-propuesta-xs"}]}})

    def test_error_de_jira_no_detiene_el_despacho(self):
        with mock.patch.multiple(d, api=mock.Mock(side_effect=OSError), log=mock.Mock()):
            d.proponer_tallas(False)

    def test_configuracion(self):
        self.assertFalse(config_despachador.cargar(None, {}).aceptar_talla_auto)
        ruta = Path(__file__).resolve().parents[1] / "config" / "despachador.json"
        self.assertTrue(config_despachador.cargar(ruta, {}).aceptar_talla_auto)


@pytest.fixture
def jira_tallas(monkeypatch):
    campos = {"summary": "Añadir la escala Rankine", "description": "Nueva escala en el conversor.",
              "labels": ["otra"]}
    buscar = mock.Mock()
    comentar = mock.Mock()

    def api(metodo, ruta, cuerpo=None, params=None):
        if metodo == "GET":
            buscar(params["jql"])
            return {"issues": [{"key": "ARQ-1", "fields": campos}]}
        if metodo == "POST":
            comentar(cuerpo["body"])
        if metodo == "PUT":
            for operacion in cuerpo["update"]["labels"]:
                if "remove" in operacion:
                    campos["labels"].remove(operacion["remove"])
                else:
                    campos["labels"].append(operacion["add"])

    monkeypatch.setattr(d, "api", api)
    monkeypatch.setattr(d, "log", mock.Mock())
    monkeypatch.setattr(d.validador, "leer_escenarios", mock.Mock(return_value=[]))
    return campos, buscar, comentar


@pytest.mark.parametrize("puntos,talla,etiqueta", [
    (1, "XS", "talla-xs"), (2, "S", "talla-s"), (8, "M", "talla-propuesta-m"),
    (12, "L", "talla-propuesta-l"), (18, "XL", "talla-propuesta-xl"),
])
def test_etiqueta_y_explica_estimacion(jira_tallas, puntos, talla, etiqueta):
    campos, _, comentar = jira_tallas
    campos["description"] = "\n".join(["* Cambio"] * puntos)
    d.proponer_tallas(True)
    assert campos["labels"] == ["otra", etiqueta]
    comentar.assert_called_once()
    assert talla in comentar.call_args.args[0]
    assert "Motivo:" in comentar.call_args.args[0]


@pytest.mark.parametrize("talla", ["xs", "s"])
def test_confirma_propuesta_existente_una_vez(jira_tallas, talla):
    campos, buscar, comentar = jira_tallas
    propuesta = f"talla-propuesta-{talla}"
    campos["labels"].append(propuesta)
    d.proponer_tallas(True)
    d.proponer_tallas(True)
    assert "labels IN (talla-propuesta-xs, talla-propuesta-s)" in buscar.call_args.args[0]
    assert campos["labels"] == ["otra", f"talla-{talla}"]
    comentar.assert_called_once()
    assert propuesta in comentar.call_args.args[0]
    d.validador.leer_escenarios.assert_not_called()


@pytest.mark.parametrize("etiquetas,descripcion,activar,esperadas", [
    (["talla-propuesta-m"], "Cambio.", True, ["talla-propuesta-m"]),
    (["talla-propuesta-l"], "Cambio.", True, ["talla-propuesta-l"]),
    (["talla-propuesta-xl"], "Cambio.", True, ["talla-propuesta-xl"]),
    (["talla-propuesta-s"], " \n ", True, ["talla-propuesta-s"]),
    ([], None, True, ["talla-propuesta-s"]),
    (["talla-m", "talla-propuesta-s"], "Cambio.", True, ["talla-m", "talla-propuesta-s"]),
    (["talla-s"], "Cambio.", True, ["talla-s"]),
    (["talla-propuesta-xs", "talla-propuesta-s"], "Cambio.", True,
     ["talla-propuesta-xs", "talla-propuesta-s"]),
    (["talla-propuesta-xs"], "Cambio.", False, ["talla-propuesta-xs"]),
    (["talla-propuesta-s"], "Cambio.", False, ["talla-propuesta-s"]),
    ([], "Cambio.", False, ["talla-propuesta-xs"]),
])
def test_tallas_que_siguen_sujetas_a_confirmacion_humana(
        jira_tallas, etiquetas, descripcion, activar, esperadas):
    campos, buscar, comentar = jira_tallas
    campos.update(labels=etiquetas.copy(), description=descripcion)
    d.proponer_tallas(activar)
    assert campos["labels"] == esperadas
    assert comentar.call_count == int(not etiquetas)
    if not activar:
        assert " OR labels IN " not in buscar.call_args.args[0]


@pytest.mark.parametrize("veto", ["manual", "aplazado", "bloqueado"])
@pytest.mark.parametrize("propuesta", [[], ["talla-propuesta-s"]])
def test_vetos_impiden_confirmacion(jira_tallas, veto, propuesta):
    campos, _, comentar = jira_tallas
    campos["labels"] = [veto, *propuesta]
    d.proponer_tallas(True)
    esperadas = propuesta or ([] if veto == "bloqueado" else ["talla-propuesta-xs"])
    assert campos["labels"] == [veto, *esperadas]
    assert comentar.call_count == int(not propuesta and veto != "bloqueado")


def test_error_al_comentar_restaura_propuesta(jira_tallas):
    campos, _, comentar = jira_tallas
    campos["labels"].append("talla-propuesta-s")
    comentar.side_effect = OSError("sin red")
    d.proponer_tallas(True)
    comentar.assert_called_once()
    assert campos["labels"] == ["otra", "talla-propuesta-s"]


@pytest.mark.parametrize("spec,dependencias,refina", [
    ([], [], True), (["spec-propuesta"], [], None), (["spec-ok"], ["ARQ-2"], None),
    (["spec-ok"], [], False),
])
def test_confirmar_talla_conserva_filtros_de_seleccion(jira_tallas, monkeypatch, spec, dependencias, refina):
    campos, _, _ = jira_tallas
    campos["labels"] = ["talla-propuesta-s", *spec]
    d.proponer_tallas(True)
    assert campos["labels"] == [*spec, "talla-s"]
    monkeypatch.setattr(d, "dependencias_textuales_pendientes", lambda *_: dependencias)
    monkeypatch.setattr(d, "filtrar_main_en_rojo", lambda candidatos: candidatos)
    monkeypatch.setattr(d, "enfoque_configurado", lambda: [])
    monkeypatch.setattr(d, "motor_de", lambda _: "claude")
    monkeypatch.setattr(d, "_detalle_ticket", lambda elegido, _: elegido)
    elegido = d.siguiente_ticket(issues=[{"key": "ARQ-1", "fields": campos}],
                                 exigir_spec=True, nitro=True, motor="claude")
    assert (elegido.get("refinar", False) if elegido else None) is refina


class TestSenalesDeCarga(unittest.TestCase):
    def test_trabajo_por_elemento_pesa_y_se_explica(self):
        e = et.estimar("Datos de conciertos", "Para cada uno de los 54 conciertos, pide sus datos.")
        self.assertEqual(e.talla, "L")
        self.assertIn("trabajo repetido sobre 54 elementos", e.razones)

    def test_sin_evidencia_no_hay_recuentos(self):
        for texto in ("Se ejecuta cada 10 minutos.", "Hay 54 conciertos.", "Haz lo mismo para cada concierto.",
                      "Para cada error devuelve HTTP 500 siempre.", "En cada caso responde 404 si falla."):
            razones = " ".join(et.estimar("x", texto).razones)
            self.assertNotIn("elementos", razones, texto)
            self.assertNotIn("escenarios", razones, texto)

    def test_cifra_ajena_a_la_repeticion_no_cuenta(self):
        for texto in ("Corregir en todas las páginas el pie que dice «54 conciertos».",
                      "Corregir en todas las páginas el pie que dice 54 conciertos.",
                      'En cada página, cambia el texto "todos los 54 conciertos".'):
            e = et.estimar("Corregir texto", texto)
            self.assertNotIn("elementos", " ".join(e.razones), texto)
            self.assertEqual(e.talla, "XS", texto)

    def test_cifra_ligada_a_la_repeticion_cuenta(self):
        for texto in ("Hay 54 conciertos. Para cada concierto, pide sus datos.",
                      "Hay 54 conciertos. Pide los datos de cada uno.",
                      "Actualiza todas las 54 fichas."):
            self.assertIn("trabajo repetido sobre 54 elementos", et.estimar("x", texto).razones, texto)

    def test_escenarios_cuentan(self):
        e = et.estimar("x", "Cambio", 10)
        self.assertEqual(e.talla, "S")
        self.assertIn("10 escenarios de aceptación", e.razones)

    def _division(self, escenarios, comentarios=""):
        t = {"clave": "ARQ-1", "resumen": "x", "descripcion": "Cambio", "comentarios": comentarios,
             "talla": d.TALLAS["talla-xs"]}
        lista = [{"nombre": "secreto"}] * escenarios
        with mock.patch.object(d.validador, "leer_escenarios", return_value=lista), \
                mock.patch.multiple(d, comentar=mock.DEFAULT, log=mock.DEFAULT) as m:
            d.proponer_division(t)
        return m["comentar"]

    def test_propone_division_sin_divulgar_escenarios(self):
        clave, texto = self._division(10).call_args.args
        self.assertEqual(clave, "ARQ-1")
        self.assertIn("10 escenarios", texto)
        self.assertNotIn("secreto", texto)

    def test_no_propone_si_cabe_o_ya_se_propuso(self):
        self._division(0).assert_not_called()
        self._division(10, et.MARCA_DIVISION).assert_not_called()


if __name__ == "__main__":
    unittest.main()
