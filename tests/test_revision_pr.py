"""Tests de la corrección con el programador cuando el revisor pide cambios en el PR (ARQ-149, fase B).

Sin red ni Claude: `gh`, `sh`, el reloj y el programador se sustituyen por dobles.
Reutiliza las utilidades de tests/test_despachador.py (mismo módulo `d`, para que los parches casen).
"""

import datetime as dt
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import test_despachador as td

d = td.d
URL_PR, SHA_HEAD = td.URL_PR, td.SHA_HEAD
SHA_N1, SHA_N2 = "c" * 40, "e" * 40
URL_REVIEW = "https://github.com/dueno/repo/pull/7#pullrequestreview-1"


def review(estado="CHANGES_REQUESTED", oid=SHA_HEAD, cuerpo="Falta validar la entrada.", **extra):
    return {"id": "PRR_x", "author": {"login": "github-actions"}, "body": cuerpo, "state": estado,
            "commit": {"oid": oid}, **extra}


def vista(estado="OPEN", decision="CHANGES_REQUESTED", head=SHA_HEAD, reviews=None):
    return {"state": estado, "mergedAt": "2026-12-01T10:05:00Z" if estado == "MERGED" else None,
            "mergeCommit": {"oid": td.SHA_MERGE} if estado == "MERGED" else None,
            "autoMergeRequest": {"mergeMethod": "SQUASH"}, "reviewDecision": decision,
            "headRefOid": head, "reviews": reviews if reviews is not None else [review(oid=head)]}


class EjecutorRevision(td.EjecutorFalso):
    """EjecutorFalso cuyo `gh pr view` devuelve vistas completas (con reviews) en orden."""

    def __init__(self, vistas, **kw):
        super().__init__(["OPEN"], kw.pop("respuestas_checks", [td.checks_json(td.check("pass"))]), **kw)
        self.vistas = list(vistas)
        self.sha_cabeza = None  # None: el sondeo da por buena la cabeza

    def __call__(self, *args, cwd=None, timeout=None):
        if args[:3] == ("gh", "pr", "view") and args[-1] == "state,autoMergeRequest":
            self.llamadas.append(args)
            return 0, json.dumps({"state": "OPEN", "autoMergeRequest": None}), ""
        if args[:3] == ("gh", "pr", "view") and args[-1] == "headRefOid":  # ARQ-170: sondeo de cabeza
            self.llamadas.append(args)
            return 0, json.dumps({"headRefOid": self.sha_cabeza}), ""
        if args[:3] == ("gh", "pr", "view"):
            self.llamadas.append(args)
            return 0, json.dumps(self._siguiente(self.vistas)), ""
        return super().__call__(*args, cwd=cwd, timeout=timeout)


class TestCambiosPedidos(unittest.TestCase):
    def test_solo_cuenta_la_review_del_head_actual(self):
        r = d.cambios_pedidos(vista())
        self.assertEqual(r["body"], "Falta validar la entrada.")

    def test_review_vieja_tras_push_no_dispara(self):
        self.assertIsNone(d.cambios_pedidos(vista(head=SHA_N1, reviews=[review(oid=SHA_HEAD)])))

    def test_aprobado_no(self):
        self.assertIsNone(d.cambios_pedidos(vista(decision="APPROVED", reviews=[review("APPROVED")])))

    def test_sin_decision_no(self):
        self.assertIsNone(d.cambios_pedidos(vista(decision="")))
        self.assertIsNone(d.cambios_pedidos(vista(decision=None)))

    def test_manda_la_ultima_review(self):
        pidio_y_aprobo = [review("CHANGES_REQUESTED"), review("APPROVED")]
        self.assertIsNone(d.cambios_pedidos(vista(reviews=pidio_y_aprobo)))
        aprobo_y_pidio = [review("APPROVED"), review("CHANGES_REQUESTED", cuerpo="ahora no")]
        self.assertEqual(d.cambios_pedidos(vista(reviews=aprobo_y_pidio))["body"], "ahora no")

    def test_por_autor_otra_aprobacion_no_oculta_la_peticion(self):
        a = review("CHANGES_REQUESTED", cuerpo="de A", author={"login": "A"})
        b = review("APPROVED", author={"login": "B"})
        self.assertEqual(d.cambios_pedidos(vista(reviews=[a, b]))["body"], "de A")
        # pero si A mismo aprueba después, ya no hay petición
        a2 = review("APPROVED", author={"login": "A"})
        self.assertIsNone(d.cambios_pedidos(vista(reviews=[a, b, a2])))

    def test_un_comentario_posterior_no_limpia_la_peticion(self):
        reviews = [review("CHANGES_REQUESTED"), review("COMMENTED", cuerpo="no puedo aprobar")]
        self.assertEqual(d.cambios_pedidos(vista(reviews=reviews))["state"], "CHANGES_REQUESTED")

    def test_sin_reviews_o_datos_raros(self):
        self.assertIsNone(d.cambios_pedidos(vista(reviews=[])))
        self.assertIsNone(d.cambios_pedidos({}))
        self.assertIsNone(d.cambios_pedidos(vista(head="", reviews=[review(oid="")])))

    def test_campos_pr_piden_lo_necesario(self):
        for campo in ("reviewDecision", "headRefOid", "reviews", "autoMergeRequest", "mergeCommit"):
            self.assertIn(campo, d.CAMPOS_PR.split(","))


class TestEsperarFusionCambios(unittest.TestCase):
    def esperar(self, ej, reloj=None):
        reloj = reloj or td.Reloj()
        return d.esperar_fusion(URL_PR, Path("/x"), ejecutar=ej, dormir=reloj.dormir, reloj=reloj), reloj

    def test_cambios_pedidos_con_checks_en_verde_no_espera_el_timeout(self):
        reloj = td.Reloj()
        ej = EjecutorRevision([vista(reviews=[review(url=URL_REVIEW)])])
        with self.assertRaises(d.ErrorCambiosPedidos) as cm:
            self.esperar(ej, reloj)
        self.assertEqual(reloj.t, 0)  # ni un solo sondeo dormido
        e = cm.exception
        self.assertEqual((e.url_review, e.autor, e.head), (URL_REVIEW, "github-actions", SHA_HEAD))
        self.assertIn("Falta validar", e.cuerpo)
        self.assertIsInstance(e, d.ErrorFusion)

    def test_url_de_review_cae_al_pr_si_gh_no_la_da(self):
        with self.assertRaises(d.ErrorCambiosPedidos) as cm:
            self.esperar(EjecutorRevision([vista()]))
        self.assertEqual(cm.exception.url_review, "")

    def test_se_evalua_antes_que_ci_en_rojo(self):
        ej = EjecutorRevision([vista()], respuestas_checks=[td.checks_json(td.check("fail"))])
        with self.assertRaises(d.ErrorCambiosPedidos):
            self.esperar(ej)

    def test_review_vieja_tras_push_no_redispara_y_se_fusiona(self):
        vieja = vista(head=SHA_N1, reviews=[review(oid=SHA_HEAD)])
        ej = EjecutorRevision([vieja, vista("MERGED", head=SHA_N1, reviews=[review(oid=SHA_HEAD)])])
        sha, _ = self.esperar(ej)
        self.assertEqual(sha, td.SHA_MERGE)

    def test_timeout_sigue_funcionando(self):
        vieja = vista(head=SHA_N1, reviews=[review(oid=SHA_HEAD)])
        ej = EjecutorRevision([vieja], respuestas_checks=[td.checks_json(td.check("pending"), codigo=8)])
        with self.assertRaisesRegex(d.ErrorFusion, "Tiempo agotado"):
            self.esperar(ej)

    def test_ci_en_rojo_intacto(self):
        ej = EjecutorRevision([vista(decision="", reviews=[])],
                              respuestas_checks=[td.checks_json(td.check("fail"))])
        with self.assertRaises(d.ErrorCI):
            self.esperar(ej)

    def test_pr_fusionado_o_cerrado_manda_sobre_la_review(self):
        self.assertEqual(self.esperar(EjecutorRevision([vista("MERGED")]))[0], td.SHA_MERGE)
        with self.assertRaisesRegex(d.ErrorFusion, "cerrado"):
            self.esperar(EjecutorRevision([vista("CLOSED")]))


API_REVIEWS = "repos/dueno/repo/pulls/7/reviews?per_page=100"
API_COMENTARIOS = "repos/dueno/repo/pulls/7/comments?per_page=100"


def ejecutor_api(reviews=None, comentarios=None, falla_comentarios=False, falla_reviews=False):
    def ejecutar(*args, cwd=None, timeout=None):
        if args == ("gh", "api", "--paginate", API_REVIEWS):
            return (1, "", "HTTP 500") if falla_reviews else (0, json.dumps(reviews or []), "")
        if args == ("gh", "api", "--paginate", API_COMENTARIOS):
            return (1, "", "HTTP 500") if falla_comentarios else (0, json.dumps(comentarios or []), "")
        raise AssertionError(f"llamada inesperada: {args}")
    return ejecutar


def error_cambios(cuerpo="Falta validar la entrada.", head=SHA_HEAD, url=URL_REVIEW):
    return d.ErrorCambiosPedidos("cambios", url_review=url, cuerpo=cuerpo, autor="github-actions", head=head)


class TestHallazgosDePr(unittest.TestCase):
    REST_REVIEW = {"id": 11, "state": "CHANGES_REQUESTED", "commit_id": SHA_HEAD, "html_url": URL_REVIEW}

    def test_formatear_cuerpo_y_comentarios_en_linea(self):
        texto = d.formatear_hallazgos("Revisión general.", [
            {"path": "src/a.py", "line": 12, "body": "Falta el caso vacío."},
            {"path": "src/b.py", "line": None, "original_line": 3, "body": "Nombre confuso."},
            {"path": "src/c.py", "body": "Sin línea."}])
        self.assertIn("Revisión general.", texto)
        self.assertIn("src/a.py:12 — Falta el caso vacío.", texto)
        self.assertIn("src/b.py:3 — Nombre confuso.", texto)
        self.assertIn("src/c.py — Sin línea.", texto)

    def test_incluye_cuerpo_y_en_linea_filtrados_por_review(self):
        comentarios = [
            {"pull_request_review_id": 11, "commit_id": SHA_HEAD, "path": "src/a.py", "line": 12, "body": "este sí"},
            {"pull_request_review_id": 99, "commit_id": SHA_HEAD, "path": "src/z.py", "line": 1, "body": "otra review"},
        ]
        ej = ejecutor_api([self.REST_REVIEW], comentarios)
        texto = d.hallazgos_de_pr(error_cambios(), URL_PR, Path("/x"), ejecutar=ej)
        self.assertIn("Falta validar la entrada.", texto)
        self.assertIn("src/a.py:12 — este sí", texto)
        self.assertNotIn("otra review", texto)

    def test_sin_review_rest_filtra_por_commit(self):
        comentarios = [
            {"commit_id": SHA_HEAD, "path": "a.py", "line": 1, "body": "del head"},
            {"commit_id": "0" * 40, "path": "b.py", "line": 1, "body": "viejo"},
        ]
        texto = d.hallazgos_de_pr(error_cambios(), URL_PR, Path("/x"), ejecutar=ejecutor_api([], comentarios))
        self.assertIn("del head", texto)
        self.assertNotIn("viejo", texto)

    def test_si_gh_api_falla_degrada_al_cuerpo(self):
        ej = ejecutor_api(falla_comentarios=True, falla_reviews=True)
        texto = d.hallazgos_de_pr(error_cambios(), URL_PR, Path("/x"), ejecutar=ej)
        self.assertIn("Falta validar la entrada.", texto)

    def test_nada_que_leer_es_error_claro(self):
        ej = ejecutor_api(falla_comentarios=True, falla_reviews=True)
        with self.assertRaisesRegex(RuntimeError, "sin texto"):
            d.hallazgos_de_pr(error_cambios(cuerpo=""), URL_PR, Path("/x"), ejecutar=ej)

    def test_solo_comentarios_en_linea_basta(self):
        comentarios = [{"pull_request_review_id": 11, "path": "a.py", "line": 2, "body": "arregla esto"}]
        texto = d.hallazgos_de_pr(error_cambios(cuerpo=""), URL_PR, Path("/x"),
                                  ejecutar=ejecutor_api([self.REST_REVIEW], comentarios))
        self.assertIn("a.py:2 — arregla esto", texto)

    def test_acotado(self):
        texto = d.hallazgos_de_pr(error_cambios(cuerpo="x" * 20000 + "FINAL"), URL_PR, Path("/x"),
                                  ejecutar=ejecutor_api())
        self.assertLessEqual(len(texto), d.MAX_HALLAZGOS)
        self.assertTrue(texto.startswith("[…recortado]"))
        self.assertTrue(texto.endswith("FINAL"))

    def test_paginacion_une_las_paginas(self):
        pagina1 = [{"id": i, "state": "COMMENTED", "commit_id": SHA_HEAD} for i in range(100)]
        pagina2 = [self.REST_REVIEW]
        salida = json.dumps(pagina1) + "\n" + json.dumps(pagina2)  # gh --paginate: un array por página
        self.assertEqual(len(d._leer_paginas(0, salida, "", "x")), 101)
        ej = lambda *a, **k: (0, salida, "")  # noqa: E731
        self.assertEqual(d.localizar_review(URL_PR, SHA_HEAD, Path("/x"), ejecutar=ej)["id"], 11)
        self.assertIsNone(d._leer_paginas(0, "[1][", "", "x"))
        self.assertIsNone(d._leer_paginas(1, "[]", "boom", "x"))

    def test_url_de_review_desde_rest(self):
        r = d.localizar_review(URL_PR, SHA_HEAD, Path("/x"), ejecutar=ejecutor_api([self.REST_REVIEW]))
        self.assertEqual(r["html_url"], URL_REVIEW)
        self.assertIsNone(d.localizar_review(URL_PR, SHA_HEAD, Path("/x"), ejecutar=ejecutor_api(falla_reviews=True)))


class TestFusionarConPuertaCambios(td.BasePublicar, unittest.TestCase):
    def fusionar(self, ej):
        def ejecutar(*args, cwd=None, timeout=None):
            self.orden.append(args)
            return ej(*args, cwd=cwd, timeout=timeout)
        reloj = td.Reloj()
        with mock.patch.object(d, "sh_resultado", ejecutar), mock.patch.object(d.time, "sleep", reloj.dormir), \
                mock.patch.object(d.time, "monotonic", reloj):
            return d.fusionar_con_puerta(URL_PR, self.ruta, SHA_HEAD, "ARQ-9-algo")

    def test_cambios_pedidos_no_limpia_el_pr(self):
        with self.assertRaises(d.ErrorCambiosPedidos):
            self.fusionar(EjecutorRevision([vista()]))
        self.assertEqual(self.cierres(), [])
        self.assertEqual(self.borrados_remotos(), [])
        self.assertEqual([m for m in self.merges() if "--disable-auto" in m], [])

    def test_ci_rojo_conserva_el_pr(self):  # ARQ-337
        ej = EjecutorRevision([vista(decision="", reviews=[])], respuestas_checks=[td.checks_json(td.check("fail"))])
        with self.assertRaises(d.ErrorCI):
            self.fusionar(ej)
        self.assertEqual(len(self.cierres()), 0)
        self.assertEqual(len(self.borrados_remotos()), 0)


class TestPublicarConRevision(td.BasePublicar, unittest.TestCase):
    def publicar_con(self, vistas, correcciones, **kw):
        """`correcciones`: valores/excepciones de corregir_con_programador."""
        self.corregir = mock.Mock(side_effect=correcciones)
        self.ej = EjecutorRevision(vistas, respuestas={
            ("gh", "api", "--paginate", API_REVIEWS): (0, "[]", ""), ("gh", "api", "--paginate", API_COMENTARIOS): (0, "[]", "")}, **kw)
        with mock.patch.object(d, "corregir_con_programador", self.corregir):
            return self.publicar(self.ej)

    def pushes(self):
        return [a for a in self.orden if a[:2] == ("git", "push") and "--delete" not in a
                and not str(a[-1]).startswith("v1.")]  # el push del tag es otra cosa

    def test_cambios_vuelta_push_aprobado_y_fusiona(self):
        vistas = [vista(reviews=[review(url=URL_REVIEW)]),
                  vista(decision="APPROVED", head=SHA_N1, reviews=[review("APPROVED", SHA_N1)]),
                  vista("MERGED", decision="APPROVED", head=SHA_N1)]
        version, url = self.publicar_con(vistas, [SHA_N1])
        self.assertEqual((version, url), ("1.2.0", URL_PR))
        self.corregir.assert_called_once()
        args = self.corregir.call_args.args
        self.assertEqual((args[3], args[4]), (1, "revisión"))
        self.assertIn("Falta validar la entrada.", args[2])
        # push a la misma rama, sin --force, y el segundo merge usa el SHA nuevo
        push = [p for p in self.pushes() if "-u" not in p]
        self.assertEqual(push, [("git", "push", "origin", "ARQ-9-algo")])
        self.assertTrue(all("--force" not in p and "-f" not in p for p in self.pushes()))
        autos = [m for m in self.merges() if "--auto" in m]
        self.assertEqual([m[m.index("--match-head-commit") + 1] for m in autos], [SHA_HEAD, SHA_N1])
        self.assertLess(self.orden.index(push[0]), self.orden.index(autos[1]))
        self.assertEqual(self.cierres(), [])
        self.assertNotIn("pr_abierto", self.ticket)  # ya fusionado

    def test_tras_dos_vueltas_pide_cambios_y_bloquea_sin_cerrar(self):
        vistas = [vista(reviews=[review(url=URL_REVIEW)]),
                  vista(head=SHA_N1, reviews=[review(oid=SHA_N1, url=URL_REVIEW)]),
                  vista(head=SHA_N2, reviews=[review(oid=SHA_N2, url=URL_REVIEW)])]
        with self.assertRaises(d.ErrorRevisionRechaza) as cm:
            self.publicar_con(vistas, [SHA_N1, SHA_N2])
        self.assertEqual(self.corregir.call_count, d.VUELTAS_REVISOR)
        self.assertNotIsInstance(cm.exception, d.ErrorFusion)
        self.assertIn(URL_REVIEW, str(cm.exception))
        self.assertIn(URL_PR, str(cm.exception))
        self.assertEqual(self.cierres(), [])
        self.assertEqual(self.borrados_remotos(), [])
        self.assertEqual(len([m for m in self.merges() if "--disable-auto" in m]), 2)
        self.assertEqual(len([p for p in self.pushes() if "-u" not in p]), 2)
        self.assertEqual(self.ticket["pr_abierto"], (URL_PR, "ARQ-9-algo"))

    def test_url_de_review_se_busca_por_rest_si_gh_no_la_da(self):
        vistas = [vista(head=h, reviews=[review(oid=h)]) for h in (SHA_HEAD, SHA_N1, SHA_N2)]
        resto = {("gh", "api", "--paginate", API_REVIEWS): (0, json.dumps([
            {"id": 5, "state": "CHANGES_REQUESTED", "commit_id": SHA_N2, "html_url": URL_REVIEW}]), "")}
        self.corregir = mock.Mock(side_effect=[SHA_N1, SHA_N2])
        ej = EjecutorRevision(vistas, respuestas={**resto, ("gh", "api", "--paginate", API_COMENTARIOS): (0, "[]", "")})
        with mock.patch.object(d, "corregir_con_programador", self.corregir):
            with self.assertRaises(d.ErrorRevisionRechaza) as cm:
                self.publicar(ej)
        self.assertIn(URL_REVIEW, str(cm.exception))

    def test_programador_rechaza_todo_comenta_en_el_pr_y_no_cierra(self):
        with self.assertRaises(d.ErrorSinCambios):
            self.publicar_con([vista()], [d.ErrorSinCambios("El programador rechazó: el ticket no pide tests")])
        comentarios = [a for a in self.orden if a[:3] == ("gh", "pr", "comment")]
        self.assertEqual(len(comentarios), 1)
        self.assertEqual(comentarios[0][3], URL_PR)
        self.assertIn("el ticket no pide tests", comentarios[0][comentarios[0].index("--body") + 1])
        self.assertEqual(self.cierres(), [])
        self.assertEqual(self.borrados_remotos(), [])
        self.assertEqual(self.ticket["pr_abierto"], (URL_PR, "ARQ-9-algo"))

    def test_fallo_al_comentar_no_oculta_el_error(self):
        self.fallar_en = ("gh", "pr", "comment")
        with self.assertRaises(d.ErrorSinCambios):
            self.publicar_con([vista()], [d.ErrorSinCambios("rechazo")])

    def test_otro_error_del_programador_deja_el_pr_abierto(self):
        with self.assertRaisesRegex(RuntimeError, "imposible"):
            self.publicar_con([vista()], [RuntimeError("El programador no pudo corregir: imposible")])
        self.assertEqual(self.cierres(), [])
        self.assertIn("pr_abierto", self.ticket)

    def test_error_de_ci_tras_la_vuelta_conserva_el_pr(self):
        vistas = [vista(), vista(decision="", head=SHA_N1, reviews=[])]
        self.corregir = mock.Mock(side_effect=[SHA_N1])
        ej = EjecutorRevision(vistas, respuestas_checks=[td.checks_json(td.check("fail"))], respuestas={
            ("gh", "api", "--paginate", API_REVIEWS): (0, "[]", ""), ("gh", "api", "--paginate", API_COMENTARIOS): (0, "[]", "")})
        with mock.patch.object(d, "corregir_con_programador", self.corregir):
            with self.assertRaises(d.ErrorFusion):
                self.publicar(ej)
        self.assertFalse(self.cierres())  # ARQ-337: atender_pr lo retoma
        self.assertIn("pr_abierto", self.ticket)

    @mock.patch.object(d, "integrar_main", lambda ruta: None)  # su fetch es anterior a la fusión (ARQ-124)
    def test_errores_de_publicacion_no_se_mezclan(self):
        vistas = [vista(), vista("MERGED", decision="APPROVED", head=SHA_N1)]
        self.fallar_en = ("git", "fetch")
        with self.assertRaises(d.ErrorPublicacion):
            self.publicar_con(vistas, [SHA_N1])


class TestBloqueoConPrAbierto(unittest.TestCase):
    def bloquear(self, t):
        with mock.patch.object(d, "jira"), mock.patch.object(d, "comentar") as c, mock.patch.object(d, "log"):
            d.bloquear(t, "motivo X", Path("/x.log"))
        return c.call_args.args[1]

    def test_avisa_de_pr_abierto_y_rama_remota(self):
        texto = self.bloquear({"clave": "ARQ-9", "pr_abierto": (URL_PR, "ARQ-9-algo")})
        self.assertIn("sigue abierto", texto)
        self.assertIn(URL_PR, texto)
        self.assertIn("ARQ-9-algo", texto)
        self.assertIn("rama remota", texto)

    def test_sin_pr_abierto_no_lo_menciona(self):
        self.assertNotIn("sigue abierto", self.bloquear({"clave": "ARQ-9"}))

    def test_limpiar_no_toca_la_remota_ni_el_pr(self):
        llamadas = []
        with mock.patch.object(d, "sh", lambda *a, **k: llamadas.append(a) or ""), \
                mock.patch.object(d, "proyecto_de", return_value=mock.Mock(repo=Path("/r"))):
            d.limpiar({"clave": "ARQ-9"}, Path("/wt"), "ARQ-9-algo")
        self.assertTrue(all(a[0] == "git" and "push" not in a and a[1] in ("worktree", "branch") for a in llamadas))

    def test_revision_rechaza_no_hereda_de_fusion(self):
        self.assertFalse(issubclass(d.ErrorRevisionRechaza, d.ErrorFusion))
        self.assertTrue(d.debe_devolver(d.ErrorRevisionRechaza("x")))


class TestRamaPrevia(unittest.TestCase):
    def ejecutor(self, ls_remote=(0, "", ""), pr_list=(0, "[]", "")):
        def ejecutar(*args, cwd=None, timeout=None):
            if args[:2] == ("git", "ls-remote"):
                return ls_remote
            if args[:3] == ("gh", "pr", "list"):
                return pr_list
            raise AssertionError(args)
        return ejecutar

    def comprobar(self, **kw):
        d.exigir_sin_rama_previa("ARQ-9-algo", Path("/x"), ejecutar=self.ejecutor(**kw))

    def test_limpio(self):
        self.comprobar()

    def test_rama_remota_existente(self):
        with self.assertRaisesRegex(d.ErrorRamaPrevia, "rama remota"):
            self.comprobar(ls_remote=(0, f"{SHA_HEAD}\trefs/heads/ARQ-9-algo", ""))

    def test_pr_abierto_existente(self):
        with self.assertRaisesRegex(d.ErrorRamaPrevia, "PR abierto"):
            self.comprobar(pr_list=(0, json.dumps([{"url": URL_PR}]), ""))

    def test_si_gh_falla_no_bloquea(self):
        with mock.patch.object(d, "log"):
            self.comprobar(ls_remote=(1, "", "sin red"), pr_list=(1, "", "sin red"))

    def test_ls_remote_pide_la_ref_exacta(self):
        pedidas = []

        def ejecutar(*args, cwd=None, timeout=None):
            pedidas.append(args)
            return 0, "", ""
        d.exigir_sin_rama_previa("ARQ-9-algo", Path("/x"), ejecutar=ejecutar)
        self.assertIn("refs/heads/ARQ-9-algo", pedidas[0])
        self.assertNotIn("ARQ-9-algo", pedidas[0][:-1])


class TestMainConRamaPrevia(unittest.TestCase):
    """main() real (sin mockear exigir_sin_rama_previa): rama remota previa → bloquear y limpiar solo lo local."""

    def test_rama_previa_bloquea_no_lanza_agente_y_limpia_solo_lo_local(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp)
            t = {"clave": "ARQ-1", "tipo": "Task", "resumen": "r", "talla": d.TALLAS["talla-s"]}
            llamadas_sh = []

            def sh_falso(*a, **k):
                llamadas_sh.append(a)
                return ""

            def sh_res(*a, **k):
                if a[:2] == ("git", "ls-remote"):
                    return 0, f"{SHA_HEAD}\trefs/heads/rama", ""
                return 0, "[]", ""
            dobles = {n: mock.DEFAULT for n in ("comentar", "cargar_token", "reclamar", "anotar_presupuesto", "log",
                                                "bloquear", "anotar_coste_real", "lanzar_agente", "publicar")}
            entorno = {k: v for k, v in os.environ.items() if not k.startswith(("DESPACHADOR_", "GITHUB_"))}
            with mock.patch.multiple(d, LOGS=ruta, CONSUMO=ruta / "c.jsonl", PAUSA=ruta / "p",
                                     RUTA_CONFIG=ruta / "sin-config.json", **dobles) as m, \
                    mock.patch.object(d, "siguiente_ticket", side_effect=[t, None]), \
                    mock.patch.object(d, "preparar_worktree", return_value=(ruta, "rama")), \
                    mock.patch.object(d, "sh", sh_falso), mock.patch.object(d, "sh_resultado", sh_res), \
                    mock.patch.object(d, "proyecto_de", return_value=mock.Mock(repo=Path("/r"))), \
                    mock.patch.object(d.sys, "argv", ["x"]), mock.patch.dict(d.os.environ, entorno, clear=True):
                codigo = d.main()
        self.assertEqual(codigo, 1)
        m["lanzar_agente"].assert_not_called()
        m["bloquear"].assert_called_once()
        self.assertIsInstance(m["bloquear"].call_args.args[1], str)
        self.assertIn("rama remota", m["bloquear"].call_args.args[1])
        # limpiar() solo toca el worktree y la rama local
        self.assertTrue(llamadas_sh)
        self.assertTrue(all(a[0] == "git" and a[1] in ("worktree", "branch") for a in llamadas_sh))


class TestRevisionVigenteSinRuleset(td.BasePublicar, unittest.TestCase):
    """Sin ruleset (o sin auto-merge) fusiona el despachador: tras el push, la review vieja bloquea el merge."""
    VIEJA = staticmethod(lambda: vista(head=SHA_N1, reviews=[review(oid=SHA_HEAD, url=URL_REVIEW)]))

    def fusionar(self, ej):
        def ejecutar(*args, cwd=None, timeout=None):
            self.orden.append(args)
            return ej(*args, cwd=cwd, timeout=timeout)
        reloj = td.Reloj()
        with mock.patch.object(d, "sh_resultado", ejecutar), mock.patch.object(d.time, "sleep", reloj.dormir), \
                mock.patch.object(d.time, "monotonic", reloj), mock.patch.object(d, "log"):
            return d.fusionar_con_puerta(URL_PR, self.ruta, SHA_N1, "ARQ-9-algo")

    RECHAZA = {("gh", "pr", "merge"): (1, "", "the base branch policy prohibits the merge")}

    def test_merge_rechazado_por_review_vieja_espera_y_no_limpia(self):
        ej = EjecutorRevision([self.VIEJA(), self.VIEJA(), vista("MERGED", decision="APPROVED", head=SHA_N1)],
                              reglas=td.SIN_REGLAS, respuestas=self.RECHAZA)
        self.assertEqual(self.fusionar(ej), td.SHA_MERGE)
        self.assertGreaterEqual(len(self.merges()), 1)
        self.assertEqual(self.cierres(), [])
        self.assertEqual(self.borrados_remotos(), [])

    def test_sin_nuevo_veredicto_no_cierra_el_pr_y_bloquea_con_revision_rechaza(self):
        ej = EjecutorRevision([self.VIEJA()], reglas=td.SIN_REGLAS, respuestas=self.RECHAZA)
        with self.assertRaises(d.ErrorRevisionRechaza):
            self.fusionar(ej)
        self.assertEqual(self.cierres(), [])
        self.assertEqual(self.borrados_remotos(), [])
        self.assertEqual([m for m in self.merges() if "--disable-auto" in m], [])

    def test_merge_rechazado_sin_review_pendiente_sigue_limpiando(self):
        ej = EjecutorRevision([vista(decision="", reviews=[])], reglas=td.SIN_REGLAS, respuestas=self.RECHAZA)
        with self.assertRaisesRegex(RuntimeError, "Falló el merge"):
            self.fusionar(ej)
        self.assertEqual(len(self.cierres()), 1)

    def test_con_ruleset_y_auto_merge_activo_no_fusiona_el_despachador(self):
        ej = EjecutorRevision([self.VIEJA(), vista("MERGED", head=SHA_N1)], respuestas=self.RECHAZA)
        self.fusionar(ej)
        self.assertEqual([m for m in self.merges() if "--auto" not in m], [])

    def test_detecta_dismiss_stale_reviews_on_push(self):
        con = [{"type": "pull_request", "parameters": {"dismiss_stale_reviews_on_push": True}}]
        sin = [{"type": "pull_request", "parameters": {"dismiss_stale_reviews_on_push": False}}, {"type": "deletion"}]
        self.assertTrue(d.descarta_reviews_al_push(con))
        self.assertFalse(d.descarta_reviews_al_push(sin))
        self.assertFalse(d.descarta_reviews_al_push([]))

    def test_lo_registra_en_el_log(self):
        reglas = (0, json.dumps([{"type": "pull_request", "parameters": {"dismiss_stale_reviews_on_push": True}}]), "")
        ej = EjecutorRevision([vista("MERGED", decision="APPROVED")], reglas=reglas)
        with mock.patch.object(d, "log") as log:
            def ejecutar(*a, cwd=None, timeout=None):
                return ej(*a, cwd=cwd, timeout=timeout)
            with mock.patch.object(d, "sh_resultado", ejecutar):
                d.fusionar_con_puerta(URL_PR, self.ruta, SHA_HEAD, "r")
        self.assertTrue(any("dismiss_stale_reviews_on_push" in str(c) for c in log.call_args_list))


class TestVueltasFallosDuros(td.BasePublicar, unittest.TestCase):
    def lanzar(self, correccion):
        corregir = mock.Mock(side_effect=correccion)
        ej = EjecutorRevision([vista()], respuestas={
            ("gh", "api", "--paginate", API_REVIEWS): (0, "[]", ""),
            ("gh", "api", "--paginate", API_COMENTARIOS): (0, "[]", "")})
        with mock.patch.object(d, "corregir_con_programador", corregir):
            self.publicar(ej)

    def comprobar_pr_intacto(self):
        self.assertEqual(self.cierres(), [])
        self.assertEqual(self.borrados_remotos(), [])
        self.assertEqual(self.ticket["pr_abierto"], (URL_PR, "ARQ-9-algo"))

    def test_error_tope_deja_el_pr_abierto(self):
        with self.assertRaises(d.ErrorTope):
            self.lanzar([d.ErrorTope("tope agotado")])
        self.comprobar_pr_intacto()

    def test_limite_de_uso_deja_el_pr_abierto(self):
        with self.assertRaises(d.ErrorLimiteUso):
            self.lanzar([d.ErrorLimiteUso("limite", dt.datetime.now())])
        self.comprobar_pr_intacto()

    def test_fallo_del_push_deja_el_pr_abierto(self):
        self.fallar_en = ("git", "push", "origin", "ARQ-9-algo")
        with self.assertRaisesRegex(RuntimeError, "boom original"):
            self.lanzar([SHA_N1])
        self.comprobar_pr_intacto()


if __name__ == "__main__":
    unittest.main()


class TestCabezaTrasPush(td.BasePublicar, unittest.TestCase):
    """ARQ-170: el auto-merge se activa sobre el commit nuevo sin carrera."""

    def lanzar(self, vistas, merges):
        vistas, merges, llamadas = list(vistas), list(merges), []

        def ejecutar(*args, cwd=None, timeout=None):
            llamadas.append(args)
            if args[:3] == ("gh", "api", f"repos/{d.repo_de_url_pr(URL_PR)}/rules/branches/main"):
                return 0, json.dumps([{"type": "required_status_checks", "parameters": {
                    "required_status_checks": [{"context": c} for c in d.CHECKS_REQUERIDOS]}}]), ""
            if args[:3] == ("gh", "pr", "view") and "headRefOid" in args:
                return 0, json.dumps({"headRefOid": vistas.pop(0) if len(vistas) > 1 else vistas[0]}), ""
            if args[:3] == ("gh", "pr", "merge") and "--auto" in args:
                return merges.pop(0)
            return 1, "", "no esperado"
        dormires = []
        t = [0.0]

        def dormir(s):
            dormires.append(s)
            t[0] += s
        with mock.patch.object(d, "sh_resultado", ejecutar), \
                mock.patch.object(d, "esperar_fusion", return_value="abc"):
            try:
                res = d.fusionar_con_puerta(URL_PR, self.ruta, SHA_HEAD, "ARQ-9-algo", dormir=dormir, reloj=lambda: t[0])
            except Exception as e:  # noqa: BLE001
                res = e
        return res, llamadas, dormires

    def test_cabeza_desfasada_espera_y_activa(self):
        res, llamadas, dormires = self.lanzar(["vieja", "vieja", SHA_HEAD], [(0, "", "")])
        self.assertEqual(res, "abc")
        self.assertEqual(dormires, [3, 3])
        self.assertEqual(sum(1 for a in llamadas if "--auto" in a), 1)

    def test_expected_head_oid_una_vez_reintenta(self):
        err = "GraphQL: expected head oid does not match the current head oid"
        res, llamadas, dormires = self.lanzar([SHA_HEAD], [(1, "", err), (0, "", "")])
        self.assertEqual(res, "abc")
        self.assertEqual(dormires, [5])
        self.assertEqual(sum(1 for a in llamadas if "--auto" in a), 2)

    def test_cabeza_que_nunca_llega(self):
        res, llamadas, _ = self.lanzar(["vieja"], [(0, "", "")])
        self.assertIsInstance(res, d.ErrorFusion)
        self.assertIn("la cabeza del PR no coincide con el push", str(res))
        self.assertFalse(any("--auto" in a for a in llamadas))


class TestTrabajoAjeno(unittest.TestCase):
    """ARQ-152: el bloqueo no destruye PR ni rama con commits ajenos o ya revisados."""

    def ejecutor(self, ajenos="0", reviews=None):
        llamadas = []

        def ejecutar(*args, cwd=None, timeout=None):
            llamadas.append(args)
            if args[:2] == ("git", "rev-list"):
                return 0, ajenos + "\n", ""
            if args[:3] == ("gh", "pr", "view"):
                return 0, json.dumps({"reviews": reviews or []}), ""
            return 0, "", ""
        return ejecutar, llamadas

    def limpiar_pr(self, ejecutar, **kw):
        d._limpiar_pr("https://x/pr/1", Path("/wt"), "ARQ-9-algo", "timeout", ejecutar, **kw)

    def test_commits_ajenos_conservan_pr_y_rama(self):
        ej, llamadas = self.ejecutor(ajenos="1")
        self.limpiar_pr(ej)
        self.assertFalse([a for a in llamadas if a[:3] == ("gh", "pr", "close") or "--delete" in a])
        self.assertTrue(any("--disable-auto" in a for a in llamadas))

    def test_pr_revisado_se_conserva(self):
        ej, llamadas = self.ejecutor(reviews=[{"state": "COMMENTED"}])
        self.limpiar_pr(ej)
        self.assertFalse([a for a in llamadas if a[:3] == ("gh", "pr", "close") or "--delete" in a])

    def test_revisado_pero_ci_rojo_cierra(self):
        ej, llamadas = self.ejecutor(reviews=[{"state": "APPROVED"}])
        self.limpiar_pr(ej, mirar_revision=False)
        self.assertTrue([a for a in llamadas if a[:3] == ("gh", "pr", "close")])

    def test_sin_trabajo_ajeno_cierra_y_borra(self):
        ej, llamadas = self.ejecutor()
        self.limpiar_pr(ej)
        self.assertTrue([a for a in llamadas if a[:3] == ("gh", "pr", "close")])
        self.assertTrue([a for a in llamadas if "--delete" in a])

    def test_preparar_worktree_reutiliza_rama_remota(self):
        llamadas = []

        def falso(*a, **k):
            llamadas.append(a)
            return "abc refs/heads/ARQ-9-algo" if a[:2] == ("git", "ls-remote") else ""
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(d, "LOGS", Path(tmp) / "logs"), \
                mock.patch.dict(d.PROYECTOS, {"ARQ": d.Proyecto("ARQ", Path(tmp) / "r", "https://x")}), \
                mock.patch.object(d, "ruta_worktrees", return_value=Path(tmp) / "worktrees"), \
                mock.patch.object(d, "sh", falso):
            d.preparar_worktree({"clave": "ARQ-9", "resumen": "algo"})
        add = [a for a in llamadas if a[:3] == ("git", "worktree", "add")][0]
        self.assertIn("origin/ARQ-9-algo", add)
        self.assertFalse([a for a in llamadas if a[:3] == ("git", "branch", "-D")])
