"""ARQ-338: /cambios, /rechazar y aviso de «se puede fusionar», con git temporal y gh simulado."""
import dataclasses
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_atender_pr import Mundo, atender_pr, d, escribir, git  # noqa: E402
import ordenes_pr  # noqa: E402
import acciones_oficina as ao  # noqa: E402
from tests.test_ordenes_oficina import GitHub, enviar  # noqa: E402


class MundoOrdenes(Mundo):
    def __init__(self, tmp_path, monkeypatch):
        super().__init__(tmp_path, monkeypatch)
        self.hilo, self.validados, self.limite = [], [], None
        self.validacion = "pass"
        self.cuentas = ("Jaime",)
        config = d.cargar_config()
        monkeypatch.setattr(d, "cargar_config",
                            lambda: dataclasses.replace(config, cuentas_revision=self.cuentas))
        monkeypatch.setattr(d, "comentar_info", lambda k, t: self.comentarios.append((k, t)))
        monkeypatch.setattr(d, "validar", lambda t, ruta, sha: (self.validados.append(sha) or "ok", []))
        monkeypatch.setattr(d, "validar_contra_preview", lambda *a: None)
        monkeypatch.setattr(d, "publicar_validacion", lambda *a: None)
        monkeypatch.setattr(d, "esperar_cabeza", lambda *a: None)
        base = d.sh

        def sh(*args, **kw):
            salida = base(*args, **kw)
            if args[:3] == ("gh", "pr", "comment"):
                self.escribir_comentario(args[5], "jaime")  # la factoría comenta con la cuenta de la persona
            return salida

        monkeypatch.setattr(d, "sh", sh)
        self.datos = self.pr(1, {"a.txt": "a\n"}, mergeable="MERGEABLE", labels=[{"name": "revision-humana"}],
                             headRefOid="abc")

    def escribir_comentario(self, cuerpo, autor="Jaime"):
        self.hilo.append({"id": len(self.hilo) + 1, "body": cuerpo, "user": autor})

    def ejecutar(self, *args, cwd=None, timeout=120):
        if args[:3] == ("gh", "api", "--paginate"):
            return 0, "\n".join(json.dumps(c) for c in self.hilo), ""
        resultado = super().ejecutar(*args, cwd=cwd, timeout=timeout)
        if args[:3] == ("gh", "pr", "checks") and resultado[0] == 0:
            checks = json.loads(resultado[1])
            checks.append({"name": atender_pr.validador.CONTEXTO, "bucket": self.validacion,
                           "workflow": "validacion-aceptacion", "startedAt": "2026-12-20T11:00:00Z"})
            return resultado[0], json.dumps(checks), resultado[2]
        return resultado

    def atender(self, motivo="", antes_de_corregir=None):
        def corregir(t, ruta, hallazgos, vuelta, origen):
            self.correcciones.append(hallazgos)
            if antes_de_corregir:
                antes_de_corregir()
            if self.limite:
                raise self.limite
            escribir(ruta, {"a.txt": f"corregido {len(self.correcciones)}\n"}, "ARQ-1: corrige")

        atender_pr.atender_prs(d, detalle=lambda k: {"clave": k, "tipo": "Tarea"},
                               puede_modelo=lambda t: motivo, corregir=corregir)

    def respuestas(self):
        return [c["body"] for c in self.hilo if ordenes_pr.MARCA in c["body"]]

    def cerrado(self):
        return any(a[:3] == ("gh", "pr", "close") for a in self.gh)

    def rama_remota(self):
        return git(self.origin, "branch", "--list", "ARQ-1-algo")


@pytest.fixture
def m(tmp_path, monkeypatch):
    return MundoOrdenes(tmp_path, monkeypatch)


def test_cambios_corrige_en_la_misma_rama_valida_contesta_y_no_repite(m):
    antes = m.punta(1)
    m.escribir_comentario("/cambios usa otro nombre\r\ny explica por qué")
    m.atender()
    m.atender()
    assert m.correcciones == ["usa otro nombre\ny explica por qué"]
    git(m.origin, "merge-base", "--is-ancestor", antes, m.punta(1))  # sin --force
    assert m.validados == [m.punta(1)]
    assert "Recibido" in m.respuestas()[0]
    assert list(m.raiz.iterdir()) == []


def test_sin_fichero_de_estado_la_marca_del_pr_evita_repetir(m):
    m.escribir_comentario("/cambios x")
    m.atender()
    (d.LOGS / atender_pr.ESTADO).unlink()
    m.atender()
    assert len(m.correcciones) == 1


def test_oficina_lee_los_acuses_que_publica_el_despachador(m):
    peticion = "aaaabbbb-cccc-dddd-eeee-ffff00001111"
    m.escribir_comentario(f"/cambios usa otro nombre\n\n<!-- oficina:{peticion} -->")
    assert ao._ordenes_oficina(m.hilo) == {peticion: (1, "pedida")}
    assert ao._bloqueo_orden(ao._ordenes_oficina(m.hilo))
    m.atender("sin cuota")
    ordenes = ao._ordenes_oficina(m.hilo)
    assert ordenes == {peticion: (1, "recogida")} and not ao._bloqueo_orden(ordenes)
    m.atender()
    ordenes = ao._ordenes_oficina(m.hilo)
    assert ordenes == {peticion: (1, "terminada")} and not ao._bloqueo_orden(ordenes)


@pytest.mark.parametrize("corte", ["limite_tras_push", "interrumpida", "respuesta_fallida"])
def test_una_orden_consumida_sin_marca_final_no_bloquea_la_oficina(m, corte, monkeypatch):
    m.escribir_comentario("/cambios x\n\n<!-- oficina:aaaabbbb-cccc-dddd-eeee-ffff00001111 -->")
    if corte == "limite_tras_push":
        def sin_cuota(*a):
            raise d.ErrorLimiteUso("límite", dt.datetime(2026, 12, 20, 12))
        monkeypatch.setattr(d, "validar", sin_cuota)
    elif corte == "interrumpida":
        def cortar():
            raise KeyboardInterrupt
        with pytest.raises(KeyboardInterrupt):
            m.atender(antes_de_corregir=cortar)
    else:
        monkeypatch.setattr(ordenes_pr, "_responder", lambda *a: None)
    if corte != "interrumpida":
        try:
            m.atender()
        except d.ErrorLimiteUso:
            pass
    assert len(m.correcciones) == 1
    ordenes = ao._ordenes_oficina(m.hilo)
    assert [e for _, e in ordenes.values()] == ["recogida"] and not ao._bloqueo_orden(ordenes)


@pytest.mark.parametrize("accion", ["cambios", "rechazar"])
def test_texto_publicado_por_la_oficina_llega_sin_el_pie(m, accion, tmp_path, monkeypatch):
    monkeypatch.setattr(ao.motor, "cargar_config", d.cargar_config)  # otros tests recargan el módulo
    gh = GitHub()
    gh.login = m.cuentas[0]
    texto = "Revisa la salida.\nExplica el cambio."
    assert enviar(gh, tmp_path / "acciones-humanas.jsonl", accion, texto)[0] == 200
    m.hilo.extend(gh.hilo)
    m.atender()

    if accion == "cambios":
        assert m.correcciones == [texto]
    else:
        assert m.cerrado()
        assert [c.partition("Motivo: ")[2] for _, c in m.comentarios if "Motivo: " in c] == [texto]


@pytest.mark.parametrize("cuentas,autor,cuerpo", [
    (("Jaime",), "intruso", "/cambios x"),
    ((), "Jaime", "/rechazar x"),
    (("Jaime",), "Jaime", f"/rechazar x\n{ordenes_pr.MARCA}"),
    (("Jaime",), "Jaime", "hola\n/rechazar x"),
    (("Jaime",), "Jaime", "/cambiosya x"),
])
def test_comentarios_que_no_son_ordenes(m, cuentas, autor, cuerpo):
    m.cuentas = cuentas
    m.escribir_comentario(cuerpo, autor)
    m.atender()
    assert m.correcciones == [] and not m.cerrado() and m.rama_remota()


def test_un_tercero_no_anula_ordenes_con_la_marca(m):
    m.escribir_comentario("/cambios x")
    m.escribir_comentario("<!-- orden:1 -->", "intruso")
    m.atender()
    assert m.correcciones == ["x"]


def test_sin_cuota_queda_pendiente_y_se_acusa_una_vez(m):
    m.escribir_comentario("/cambios x")
    m.atender(motivo="presupuesto")
    m.atender(motivo="presupuesto")
    assert m.correcciones == [] and len(m.respuestas()) == 1
    m.atender()
    assert m.correcciones == ["x"]


def test_limite_de_uso_no_consume_la_orden(m):
    m.escribir_comentario("/cambios x")
    m.limite = d.ErrorLimiteUso.__new__(d.ErrorLimiteUso)
    with pytest.raises(d.ErrorLimiteUso):
        m.atender()
    m.limite = None
    m.atender()
    assert len(m.correcciones) == 2 and len(m.validados) == 1


def test_tope_agotado_se_contesta_y_consume(m):
    m.escribir_comentario("/cambios x")
    m.limite = d.ErrorTope("tope")
    m.atender()
    m.atender()
    assert len(m.correcciones) == 1 and any("tope" in r for r in m.respuestas())


def test_rechazar_gana_cierra_borra_la_rama_y_permite_reintentar(m):
    sha = m.punta(1)
    m.escribir_comentario("/cambios x")
    m.escribir_comentario("/rechazar no aporta")
    m.atender()
    assert m.cerrado() and not m.rama_remota() and m.correcciones == []
    assert any("no aporta" in texto for _, texto in m.comentarios)
    assert git(m.repo, "rev-parse", f"rescate/ARQ-1-algo-{sha[:7]}") == sha
    d.exigir_sin_rama_previa("ARQ-1-algo", m.repo, ejecutar=lambda *a, **k:
                             (0, "[]", "") if a[0] == "gh" else m.real(*a, **k))


def test_aviso_una_vez_por_sha_solo_en_verde_y_sin_conflicto(m):
    m.checks[m.datos["url"]] = "pending"
    m.atender()
    m.checks[m.datos["url"]] = "pass"
    m.datos["mergeable"] = "CONFLICTING"
    m.atender()
    assert m.comentarios == []
    m.datos["mergeable"] = "MERGEABLE"
    m.atender()
    m.atender()
    assert len(m.comentarios) == 1
    aviso = m.comentarios[0][1]
    assert "Squash and merge" in aviso and "/cambios" in aviso and "/rechazar" in aviso
    m.datos["headRefOid"] = "def"
    m.atender()
    assert len(m.comentarios) == 2


def test_con_la_validacion_fallida_no_avisa(m, monkeypatch):
    monkeypatch.setattr(atender_pr, "rojos_de", lambda *a: [{"name": atender_pr.validador.CONTEXTO}])
    m.atender()
    assert m.comentarios == [] and m.respuestas() == []


def test_con_la_validacion_pendiente_no_avisa(m):
    m.validacion = "pending"
    m.atender()
    assert m.comentarios == [] and m.respuestas() == []


def test_un_tercero_no_silencia_el_aviso_ni_el_acuse(m):
    m.escribir_comentario(f"<!-- aviso:abc --> {ordenes_pr.MARCA}", "intruso")
    m.atender()
    assert len(m.comentarios) == 1
    m.escribir_comentario("/cambios x")
    m.escribir_comentario(f"<!-- recibida:{len(m.hilo)} --> {ordenes_pr.MARCA}", "intruso")
    m.atender()
    assert any("Recibido" in r for r in m.respuestas() if "aviso:abc" not in r)


def test_con_cambios_pedidos_por_el_revisor_no_avisa(m):
    m.datos["reviewDecision"] = "CHANGES_REQUESTED"
    m.review = True
    m.atender()
    assert not any("fusionar" in texto for _, texto in m.comentarios)


def test_cambios_sin_validar_no_avisa(m, monkeypatch):
    def validar(*a):
        raise d.ErrorLimiteUso.__new__(d.ErrorLimiteUso)

    monkeypatch.setattr(d, "validar", validar)
    m.escribir_comentario("/cambios x")
    with pytest.raises(d.ErrorLimiteUso):
        m.atender()
    m.datos["headRefOid"] = m.punta(1)
    m.atender()
    assert not any("fusionar" in texto for _, texto in m.comentarios)


@pytest.mark.parametrize("tras_push", [False, True])
def test_cambios_por_autenticacion_sigue_pendiente_y_se_recupera(m, monkeypatch, tras_push):
    antes = m.punta(1)
    m.escribir_comentario("/cambios x")
    validar = d.validar
    log = d.LOGS / "correccion.log"
    ejecutar = subprocess.run
    aviso = []

    def cli(cmd, **kw):
        if cmd[:2] != ["claude", "-p"]:
            return ejecutar(cmd, **kw)
        kw["stdout"].write(
            '{"type": "result", "is_error": false, "result": "Salida parcial"}\n'
            'API Error: 401 {"error": {"type": "authentication_error", '
            '"message": "persona@example.test credential=valor-simulado"}}\n')
        return subprocess.CompletedProcess(cmd, 1)

    def caducada(*args):
        d.ejecutar_claude_con_log(["claude", "-p", "prueba"], log)

    monkeypatch.setattr(subprocess, "run", cli)
    monkeypatch.setattr(d, "avisar_autenticacion_claude", lambda: aviso.append(True))
    if tras_push:
        monkeypatch.setattr(d, "validar", caducada)

    m.atender(antes_de_corregir=None if tras_push else caducada)
    assert log.read_text().strip() == d._SESION_CLAUDE
    assert aviso == [True]
    url = m.datos["url"]
    estado = atender_pr._leer_estado(d)
    assert 1 not in estado[url]["ordenes"]
    assert estado[url]["cambios"] == int(tras_push)
    assert not m.comentarios
    assert all("<!-- orden:1 -->" not in respuesta for respuesta in m.respuestas())
    assert all("example.test" not in respuesta and "valor-simulado" not in respuesta
               for respuesta in m.respuestas())
    assert (m.punta(1) != antes) == tras_push
    if tras_push:
        assert estado[url]["revalidar_orden"] == 1
        assert not atender_pr.arrastrar_validacion(d, None, m.datos, estado)
    m.atender(d._SESION_CLAUDE)
    assert m.correcciones == ["x"]

    monkeypatch.setattr(d, "validar", validar)
    m.atender()
    m.atender()
    estado = atender_pr._leer_estado(d)[url]
    assert estado["ordenes"] == [1]
    assert estado["cambios"] == 1
    assert "revalidar_orden" not in estado
    assert m.validados == [m.punta(1)]
    assert m.correcciones == (["x"] if tras_push else ["x", "x"])
