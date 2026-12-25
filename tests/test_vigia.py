"""Tests del vigía (ARQ-130): grafo puro, sin red."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import despachador  # noqa: E402
import estimar_talla  # noqa: E402
import vigia  # noqa: E402


def g(**kw):
    return {k: {"estado": v[0], "bloqueado_por": list(v[1])} for k, v in kw.items()}


class TestVigia(unittest.TestCase):
    def test_ciclo_simple(self):
        r = vigia.analizar(g(A=("To Do", ["B"]), B=("To Do", ["A"])))
        self.assertEqual(r["ciclos"], [["A", "B"]])

    def test_ciclo_largo(self):
        n = 50
        gr = {f"T{i}": {"estado": "To Do", "bloqueado_por": [f"T{(i + 1) % n}"]} for i in range(n)}
        gr["X"] = {"estado": "To Do", "bloqueado_por": ["T0"]}
        r = vigia.analizar(gr)
        self.assertEqual(len(r["ciclos"]), 1)
        self.assertEqual(len(r["ciclos"][0]), n)
        self.assertNotIn("X", r["ciclos"][0])

    def test_autoenlace(self):
        r = vigia.analizar(g(A=("To Do", ["A"])))
        self.assertEqual(r["autoenlaces"], ["A"])
        self.assertEqual(r["ciclos"], [])

    def test_bloqueo_por_finalizada(self):
        r = vigia.analizar(g(A=("To Do", ["B"]), B=("Finalizada", [])))
        self.assertEqual(r["bloqueos_finalizada"], [("A", "B")])

    def test_enlace_a_inexistente(self):
        r = vigia.analizar(g(A=("To Do", ["Z"])))
        self.assertEqual(r["enlaces_rotos"], [("A", "Z")])

    def test_grafo_sano(self):
        gr = g(A=("To Do", ["B", "C"]), B=("En curso", ["C"]), C=("To Do", []), D=("Finalizada", ["C"]))
        r = vigia.analizar(gr)
        self.assertFalse(vigia.hay_problemas(r))

    def test_grafo_vacio(self):
        self.assertFalse(vigia.hay_problemas(vigia.analizar({})))


def n(estado="To Do", bloqueado_por=(), etiquetas=("talla-s",), tipo="Tarea"):
    return {"estado": estado, "bloqueado_por": list(bloqueado_por),
            "etiquetas": list(etiquetas), "tipo": tipo}


class TestMotivoInalcanzable(unittest.TestCase):
    def test_motivos(self):
        casos = [
            (n(), None),
            (n(etiquetas=()), "sin_talla"),
            (n(etiquetas=("talla-xl",)), "talla_xl"),
            (n(etiquetas=("talla-propuesta-m",)), "talla_propuesta"),
            (n(etiquetas=("talla-s", "bloqueado")), "bloqueado"),
            (n(etiquetas=("manual",)), "manual"),
            (n(etiquetas=("aplazado",)), "aplazado"),
            (n(tipo="Epic"), "epica"),
            (n(tipo="Épica", etiquetas=("bloqueado",)), "epica"),
            (n(etiquetas=("manual", "bloqueado", "aplazado")), "bloqueado"),
            (n(etiquetas=("aplazado", "manual")), "manual"),
        ]
        for ticket, esperado in casos:
            with self.subTest(ticket=ticket):
                self.assertEqual(vigia.motivo_inalcanzable("ARQ-1", ticket), esperado)

    def test_estados_por_hacer(self):
        for estado in ("To Do", "Tareas por hacer", "Por hacer"):
            with self.subTest(estado=estado):
                self.assertEqual(vigia.motivo_inalcanzable("ARQ-1", n(estado, etiquetas=())), "sin_talla")

    def test_proyecto_sin_despacho_va_primero(self):
        t = n(etiquetas=("bloqueado",), tipo="Epic")
        self.assertEqual(vigia.motivo_inalcanzable("BOLO-1", t, {"ARQ"}), "proyecto_sin_despacho")
        self.assertIsNone(vigia.motivo_inalcanzable("ARQ-1", n(), {"ARQ"}))

    def test_otros_estados_solo_etiquetas_de_parada(self):
        self.assertIsNone(vigia.motivo_inalcanzable("ARQ-1", n("En curso", etiquetas=(), tipo="Epic"), {"X"}))
        self.assertEqual(vigia.motivo_inalcanzable("ARQ-1", n("En curso", etiquetas=("bloqueado",))), "bloqueado")
        self.assertIsNone(vigia.motivo_inalcanzable("ARQ-1", n("Finalizada", etiquetas=("manual",))))

    def test_constantes_iguales_al_despachador(self):
        self.assertEqual(set(vigia.TALLAS_DESPACHABLES), set(despachador.TALLAS))
        self.assertEqual(vigia.ETIQUETA_XL, despachador.ETIQUETA_XL)
        self.assertEqual(vigia.ETIQUETA_BLOQUEO, despachador.ETIQUETA_BLOQUEO)
        self.assertEqual(vigia.ETIQUETAS_EN_ESPERA, despachador.ETIQUETAS_EN_ESPERA)
        self.assertEqual(vigia.PREFIJO_PROPUESTA, estimar_talla.PREFIJO_PROPUESTA)


class TestCabezas(unittest.TestCase):
    def test_cadena_y_rombo_cuentan_una_vez(self):
        gr = {"A-1": n(etiquetas=()), "A-2": n(bloqueado_por=["A-1"]),
              "A-3": n(bloqueado_por=["A-1"]), "A-4": n(bloqueado_por=["A-2", "A-3"]),
              "A-5": n("Finalizada", ["A-1"])}
        self.assertEqual(vigia.detectar_cabezas(gr), [
            {"clave": "A-1", "motivo": "sin_talla", "retiene": 3, "retenidos": ["A-2", "A-3", "A-4"]}])

    def test_orden_por_retenidos_y_clave(self):
        gr = {"A-3": n(etiquetas=()), "A-2": n(etiquetas=()), "A-1": n(etiquetas=()),
              "A-4": n(bloqueado_por=["A-3"])}
        self.assertEqual([c["clave"] for c in vigia.detectar_cabezas(gr)], ["A-3", "A-1", "A-2"])

    def test_cogible_no_es_cabeza_y_bloqueo_resuelto_no_retiene(self):
        gr = {"A-1": n(), "A-2": n("Finalizada"), "A-3": n(bloqueado_por=["A-2", "Z-9"], etiquetas=())}
        self.assertEqual([c["clave"] for c in vigia.detectar_cabezas(gr)], ["A-3"])

    def test_ciclos_y_autoenlaces_terminan(self):
        gr = {"A-1": n(etiquetas=()), "A-2": n(bloqueado_por=["A-1", "A-3"]),
              "A-3": n(bloqueado_por=["A-2"]), "A-4": n(bloqueado_por=["A-4"], etiquetas=())}
        cabezas = {c["clave"]: c["retenidos"] for c in vigia.detectar_cabezas(gr)}
        self.assertEqual(cabezas, {"A-1": ["A-2", "A-3"], "A-4": []})


class TestMotivoAtasco(unittest.TestCase):
    def codigo(self, gr, proyectos=None):
        r = vigia.motivo_atasco(gr, proyectos)
        return r and r["codigo"]

    def test_hay_cogible(self):
        self.assertIsNone(vigia.motivo_atasco({"A-1": n(), "A-2": n(etiquetas=())}))

    def test_vacio(self):
        self.assertEqual(vigia.motivo_atasco({"A-1": n("En curso")}), {"codigo": "vacio", "desglose": {}})

    def test_dependencias(self):
        gr = {"A-1": n("En curso"), "A-2": n(bloqueado_por=["A-1"], etiquetas=())}
        self.assertEqual(vigia.motivo_atasco(gr), {"codigo": "dependencias", "desglose": {"dependencias": 1}})

    def test_esperan_talla(self):
        gr = {"A-1": n(etiquetas=()), "A-2": n(etiquetas=("talla-propuesta-s",)),
              "A-3": n(bloqueado_por=["A-1"])}
        self.assertEqual(vigia.motivo_atasco(gr), {
            "codigo": "esperan_talla",
            "desglose": {"sin_talla": 1, "talla_propuesta": 1, "dependencias": 1}})

    def test_solo_manuales(self):
        gr = {"A-1": n(etiquetas=("manual",)), "A-2": n(etiquetas=("aplazado",))}
        self.assertEqual(self.codigo(gr), "solo_manuales")

    def test_varios(self):
        gr = {"A-1": n(etiquetas=("manual",)), "A-2": n(etiquetas=())}
        self.assertEqual(self.codigo(gr), "varios")

    def test_ciclo_es_dependencias(self):
        gr = {"A-1": n(bloqueado_por=["A-2"]), "A-2": n(bloqueado_por=["A-1"])}
        self.assertEqual(self.codigo(gr), "dependencias")


class TestCasoArq119(unittest.TestCase):
    """Contrastado con el log del despachador del 2026-12-11 (consulta de entonces, commit 8ef17b4:
    solo To Do, con talla XS-L y sin `bloqueado`).

    DEMOSTRADO: los enlaces (líneas «Salto» de las 11:48:21); a las 11:38:19, «No hay tickets
    pendientes» con SALTADOS_1138 en To Do y con talla; las cabezas no eran elegibles.
    SUPUESTO: por qué no lo eran (el log no lo dice). Por eso se prueban varios motivos."""

    ENLACES = {
        "ARQ-16": "ARQ-15", "ARQ-17": "ARQ-16", "ARQ-19": "ARQ-17", "ARQ-27": "ARQ-17",
        "ARQ-28": "ARQ-27",
        "BOLO-124": "BOLO-121", "BOLO-125": "BOLO-124", "BOLO-126": "BOLO-124",
        "BOLO-127": "BOLO-126", "BOLO-128": "BOLO-124",
        "BOLO-130": "BOLO-125 BOLO-127 BOLO-128", "BOLO-132": "BOLO-130",
        "BOLO-133": "BOLO-123 BOLO-132", "BOLO-134": "BOLO-133 BOLO-123",
        "BOLO-137": "BOLO-130 BOLO-134", "BOLO-138": "BOLO-137", "BOLO-139": "BOLO-130",
        "BOLO-140": "BOLO-134", "BOLO-141": "BOLO-134 BOLO-140", "BOLO-142": "BOLO-130 BOLO-134",
    }

    def test_simulacion(self):
        gr = {k: n(bloqueado_por=v.split()) for k, v in self.ENLACES.items()}
        gr.update({k: n(etiquetas=()) for k in ("ARQ-15", "BOLO-121", "BOLO-123")})
        informe = vigia.diagnosticar(gr, {"ARQ", "BOLO"})
        self.assertEqual([(c["clave"], c["motivo"], c["retiene"]) for c in informe["cabezas"]], [
            ("BOLO-121", "sin_talla", 15), ("BOLO-123", "sin_talla", 7), ("ARQ-15", "sin_talla", 5)])
        self.assertEqual(informe["cabezas"][2]["retenidos"],
                         ["ARQ-16", "ARQ-17", "ARQ-19", "ARQ-27", "ARQ-28"])
        self.assertEqual(informe["atasco"], {
            "codigo": "esperan_talla", "desglose": {"sin_talla": 3, "dependencias": 20}})
        self.assertFalse(vigia.hay_problemas(vigia.analizar(gr)))

    SALTADOS_1138 = {"ARQ-27", "ARQ-28"} | {k for k in ENLACES if k.startswith("BOLO-")}

    def test_pasada_vacia_de_las_1138(self):
        # ARQ-16/17/19 no salían a las 11:38: aún no eran elegibles.
        motivos = {"sin_talla": (), "talla_propuesta": ("talla-propuesta-s",),
                   "bloqueado": ("talla-s", "bloqueado")}
        for motivo, etiquetas in motivos.items():
            with self.subTest(motivo=motivo):
                gr = {k: n(bloqueado_por=v.split()) if k in self.SALTADOS_1138
                      else n(etiquetas=(), bloqueado_por=v.split()) for k, v in self.ENLACES.items()}
                gr.update({k: n(etiquetas=etiquetas) for k in ("ARQ-15", "BOLO-121", "BOLO-123")})
                informe = vigia.diagnosticar(gr, {"ARQ", "BOLO"})
                self.assertEqual([(c["clave"], c["motivo"], c["retiene"]) for c in informe["cabezas"]],
                                 [("BOLO-121", motivo, 15), ("BOLO-123", motivo, 7), ("ARQ-15", motivo, 5)])
                self.assertEqual(informe["atasco"], {
                    "codigo": "varios" if motivo == "bloqueado" else "esperan_talla",
                    "desglose": {motivo: 3, "dependencias": 20}})


class TestAtascoAutoenlace(unittest.TestCase):
    def test_autoenlace_con_talla_no_es_cogible(self):
        gr = {"ARQ-1": {"estado": "To Do", "bloqueado_por": ["ARQ-1"], "etiquetas": ["talla-s"]}}
        self.assertEqual(vigia.motivo_atasco(gr)["codigo"], "dependencias")


if __name__ == "__main__":
    unittest.main()


def test_grafo_y_plan_desde_issues():
    def enlace(ident, clave, categoria="new", tipo="Blocks"):
        return {"id": ident, "type": {"name": tipo}, "inwardIssue": {
            "key": clave, "fields": {"status": {"name": "X", "statusCategory": {"key": categoria}}}}}

    issues = [{"key": "ARQ-1", "fields": {"status": {"name": "Tareas por hacer"}, "issuelinks": [
        enlace("1", "ARQ-1"), enlace("2", "OTRO-2", "done"), enlace("3", "OTRO-3"),
        enlace("4", "ARQ-7", tipo="Relates")]}}]
    grafo, ids = vigia.grafo_desde_issues(issues)
    assert grafo["ARQ-1"]["bloqueado_por"] == ["ARQ-1", "OTRO-2", "OTRO-3"]
    assert grafo["OTRO-2"]["estado"] == "done"
    assert "ARQ-7" not in grafo
    plan = vigia.plan_acciones(grafo, ids, {"ARQ"})
    assert plan["borrar"] == [("ARQ-1", "ARQ-1", "1"), ("ARQ-1", "OTRO-2", "2")]
    assert plan["cabezas"] == []  # OTRO-3 es de un proyecto sin despacho: no se comenta
    assert plan["atasco"]["codigo"] == "dependencias"


def test_validar_enlace_rechaza_ciclos():
    gr = g(A=("To Do", []), B=("To Do", ["A"]), C=("To Do", ["B"]))
    assert vigia.validar_enlace("A", "C", gr) == ["A", "C", "B", "A"]
    assert vigia.validar_enlace("A", "B", gr) == ["A", "B", "A"]
    assert vigia.validar_enlace("A", "A", gr) == ["A", "A"]
    assert vigia.validar_enlace("C", "A", gr) is None
    assert vigia.validar_enlace("A", "Z", gr) is None


def test_validar_enlace_con_ciclo_ajeno_termina():
    gr = g(B=("To Do", ["C"]), C=("To Do", ["B"]))
    assert vigia.validar_enlace("A", "B", gr) is None


def test_dependencias_en_texto():
    texto = ("Depende de ARQ-1, ARQ-2 y ARQ-3.\nBlocked by: BOLO-4\nParte de ARQ-9. "
             "No depende de ARQ-5; ya no está bloqueado por ARQ-6. Requiere UTF-8 y depende de ARQ-1.")
    assert vigia.dependencias_en_texto(texto) == ["ARQ-1", "ARQ-2", "ARQ-3", "BOLO-4", "UTF-8"]
    assert vigia.dependencias_en_texto(None) == []


def test_proponer_enlaces():
    gr = g(**{"X-1": ("To Do", ["X-2"]), "X-2": ("To Do", []), "X-3": ("To Do", []),
              "X-4": ("Done", []), "X-5": ("To Do", [])})
    antes = {k: list(t["bloqueado_por"]) for k, t in gr.items()}
    textos = {"X-1": "depende de X-2, X-3, X-4 y UTF-8", "X-2": "depende de X-1",
              "X-3": "depende de X-5", "X-5": "depende de X-1", "X-4": "depende de X-5"}
    assert vigia.proponer_enlaces(textos, gr) == [("X-1", "X-3"), ("X-3", "X-5")]
    assert {k: t["bloqueado_por"] for k, t in gr.items()} == antes

