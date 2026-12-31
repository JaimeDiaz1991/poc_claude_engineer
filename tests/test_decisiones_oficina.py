"""ARQ-342: aprobar especificaciones y responder decisiones, con Jira y osascript simulados."""
import http.client
import json
import re
import shutil
import subprocess
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

import acciones_oficina as ao
import oficina

SPEC = f"{ao.motor.MARCA_SPEC}\n\nCriterios <img src=x onerror=alert(1)>"
DESCRIPCION = "Contexto\n\n## DECISIÓN\n¿Qué base de datos?\n- SQLite (recomendada)\n- Postgres\n"


def _comentario(id, texto, cuenta="yo"):
    return {"id": id, "body": texto, "author": {"accountId": cuenta}}


class Jira:
    """API de Jira de mentira: un ticket; las escrituras cambian sus etiquetas."""

    def __init__(self, etiquetas, descripcion=DESCRIPCION, comentarios=()):
        self.etiquetas, self.descripcion = list(etiquetas), descripcion
        self.comentarios, self.escrituras, self.categoria = list(comentarios), [], "new"

    def __call__(self, metodo, ruta, cuerpo=None, params=None):
        if ruta.endswith("/myself"):
            return {"accountId": "yo"}
        if metodo == "GET":
            return {"fields": {"labels": list(self.etiquetas), "description": self.descripcion,
                               "status": {"statusCategory": {"key": self.categoria}},
                               "comment": {"comments": self.comentarios}}}
        self.escrituras.append((metodo, ruta, cuerpo))
        for op in (cuerpo.get("update") or {}).get("labels", []):
            if "add" in op:
                self.etiquetas.append(op["add"])
            else:
                self.etiquetas.remove(op["remove"])


def mac(boton, antes=lambda: None):
    def ejecutar(*orden, cwd=None, timeout=None):
        assert orden[0] == "osascript"
        antes()
        return 0, boton + "\n", ""
    return ejecutar


def _lineas(registro):
    return [json.loads(linea) for linea in registro.read_text().splitlines()]


def test_leer_decision_en_texto_y_en_adf():
    d = ao.leer_decision(DESCRIPCION)
    assert (d["pregunta"], d["opciones"], d["recomendada"]) == ("¿Qué base de datos?", ["SQLite", "Postgres"], 0)

    def parrafo(t):
        return {"type": "paragraph", "content": [{"type": "text", "text": t}]}
    adf = {"type": "doc", "content": [
        {"type": "heading", "content": [{"type": "text", "text": "DECISIÓN"}]}, parrafo("¿Qué base de datos?"),
        {"type": "bulletList", "content": [{"type": "listItem", "content": [parrafo(t)]}
                                           for t in ("SQLite (recomendada)", "Postgres")]},
        {"type": "heading", "content": [{"type": "text", "text": "Otra"}]}, parrafo("texto")]}
    assert ao.leer_decision(adf) == d


@pytest.mark.parametrize("texto", [
    "sin sección", "DECISIÓN\n¿P?\n- a (recomendada)", "DECISIÓN\n- a (recomendada)\n- b",
    "DECISIÓN\n¿P?\n- a\n- b", "DECISIÓN\n¿P?\n- a (recomendada)\n- b (recomendada)",
    "DECISIÓN\n¿P?\n" + "".join(f"- {i}\n" for i in range(4)) + "- e (recomendada)",
    "DECISIÓN\n¿P?\n- a (recomendada)\n- a", DESCRIPCION + "\n" + DESCRIPCION])
def test_decision_mal_formada(texto):
    assert ao.leer_decision(texto) is None


def _adf(*opciones):
    def parrafo(*nodos):
        return {"type": "paragraph", "content": list(nodos)}

    def texto(t):
        return {"type": "text", "text": t}
    return {"type": "doc", "content": [
        parrafo(texto("DECISIÓN")), parrafo(texto("¿Cuál?")),
        {"type": "bulletList", "content": [
            {"type": "listItem", "content": [parrafo(texto(o)) if isinstance(o, str) else parrafo(o)]}
            for o in opciones]}]}


def test_enlaces_y_menciones_no_se_pierden():
    enlace = {"type": "inlineCard", "attrs": {"url": "https://ejemplo.example/x"}}
    mencion = {"type": "mention", "attrs": {"text": "@persona"}}
    d = ao.leer_decision(_adf("a (recomendada)", "b", enlace, mencion))
    assert d["opciones"] == ["a", "b", "https://ejemplo.example/x", "@persona"]


def test_lo_que_no_se_sabe_representar_no_ofrece_botones():
    fecha = {"type": "date", "attrs": {"timestamp": "0"}}
    assert ao.leer_decision(_adf("a (recomendada)", "b", fecha)) is None
    con_sublista = _adf("a (recomendada)", "b")
    con_sublista["content"][-1]["content"][1]["content"].append(_adf("c", "d")["content"][-1])
    assert ao.leer_decision(con_sublista) is None
    assert ao.leer_decision("DECISIÓN\n¿P?\n- a (recomendada)\n- b\n  - sub") is None


def test_si_fallan_las_etiquetas_se_avisa(tmp_path):
    j = Jira(["decision"])

    def api(metodo, ruta, cuerpo=None, params=None):
        if metodo == "PUT":
            raise OSError("caído")
        return j(metodo, ruta, cuerpo, params)
    huella = ao.leer_decision(j.descripcion)["huella"]
    estado, res = ao.decidir("ARQ-1", 0, huella, "", tmp_path / "a.jsonl", api, mac("Decidir"))
    assert estado == 502 and "decidido" in res["error"] and len(j.escrituras) == 1


def test_la_spec_es_el_ultimo_comentario_propio():
    j = Jira([], comentarios=[_comentario("1", SPEC + " vieja"), _comentario("2", SPEC),
                              _comentario("3", SPEC + " ajena", "otro")])
    assert ao.leer_spec("ARQ-1", j)["id"] == "2"
    with pytest.raises(ao.Rechazo):
        ao.leer_spec("ARQ-1", Jira([], comentarios=[_comentario("3", SPEC, "otro")]))


def test_aprobar_spec_una_sola_vez_y_con_registro(tmp_path):
    j, registro = Jira(["spec-propuesta"], comentarios=[_comentario("2", SPEC)]), tmp_path / "a.jsonl"
    s = ao.leer_spec("ARQ-1", j)
    assert ao.aprobar_spec("ARQ-1", "2", s["huella"], registro, j, mac("Aprobar"))[0] == 200
    assert "spec-ok" in j.etiquetas
    assert ao.aprobar_spec("ARQ-1", "2", s["huella"], registro, j, mac("Aprobar"))[0] == 409  # doble clic
    assert len(j.escrituras) == 1
    assert [x["resultado"] for x in _lineas(registro)][:2] == ["iniciado", "aprobada"]


@pytest.mark.parametrize("cuando", ["antes", "con el diálogo abierto"])
def test_spec_cambiada_no_se_aprueba(tmp_path, cuando):
    j = Jira(["spec-propuesta"], comentarios=[_comentario("2", SPEC)])
    huella = ao.leer_spec("ARQ-1", j)["huella"]

    def cambiar():
        j.comentarios[0] = _comentario("2", SPEC + " editada")
    if cuando == "antes":
        cambiar()
    estado, _ = ao.aprobar_spec("ARQ-1", "2", huella, tmp_path / "a.jsonl", j,
                                mac("Aprobar", cambiar if cuando != "antes" else lambda: None))
    assert estado == 409 and not j.escrituras


def test_sin_confirmar_no_escribe(tmp_path):
    j = Jira(["decision"])
    huella = ao.leer_decision(j.descripcion)["huella"]
    assert ao.decidir("ARQ-1", 0, huella, "", tmp_path / "a.jsonl", j, mac("Cancelar"))[0] == 409
    assert not j.escrituras


def test_decidir_comenta_cambia_etiquetas_y_no_cierra(tmp_path):
    j, registro = Jira(["decision", "manual"]), tmp_path / "a.jsonl"
    huella = ao.leer_decision(j.descripcion)["huella"]
    assert ao.decidir("ARQ-1", 1, huella, "por el volumen", registro, j, mac("Decidir"))[0] == 200
    comentario = json.dumps(j.escrituras[0][2], ensure_ascii=False)
    assert "Decisión: Postgres" in comentario and "por el volumen" in comentario
    assert sorted(j.etiquetas) == ["decidido", "manual"]
    assert not any("transitions" in ruta for _, ruta, _ in j.escrituras)
    assert _lineas(registro)[-1]["elegida"] == "Postgres"
    assert ao.decidir("ARQ-1", 1, huella, "", registro, j, mac("Decidir"))[0] == 409
    assert len(j.escrituras) == 2


def _ticket(clave, etiquetas, **extra):
    return {"clave": clave, "resumen": clave, "estado": "por_hacer", "etiquetas": etiquetas,
            "bloqueado": "bloqueado" in etiquetas, "epica": False, "talla": "S", "talla_propuesta": False,
            "bloqueantes": [], "citadas": [], "criterios": False, **extra}


def test_atencion_grupos_total_y_orden(monkeypatch):
    monkeypatch.setattr(oficina, "_url_jira", lambda k: f"https://jira.example/browse/{k}")
    a = oficina.atencion([
        _ticket("ARQ-1", ["spec-propuesta"]), _ticket("ARQ-2", ["spec-propuesta", "bloqueado"]),
        _ticket("ARQ-3", ["spec-propuesta", "spec-ok"]), _ticket("ARQ-4", ["spec-propuesta"], criterios=True),
        _ticket("ARQ-5", ["decision", "manual"]), _ticket("ARQ-6", ["decision"]),
        _ticket("ARQ-7", [], bloqueantes=["ARQ-6", "ARQ-2"])])
    assert [x["clave"] for x in a["specs"]] == ["ARQ-2", "ARQ-1"]
    assert [x["clave"] for x in a["decisiones"]] == ["ARQ-6", "ARQ-5"]
    assert a["total"] == 4  # ARQ-2 está en dos grupos y cuenta una vez


def test_parsear_tickets_solo_lee_la_decision_etiquetada():
    def issue(etiquetas):
        return {"key": "ARQ-1", "fields": {"labels": etiquetas, "description": DESCRIPCION}}
    con, sin = oficina.parsear_tickets([issue(["decision"]), issue([])])
    assert con["decision"]["opciones"] == ["SQLite", "Postgres"] and sin["decision"] is None


def test_rutas_http(monkeypatch, tmp_path):
    j = Jira(["spec-propuesta"], comentarios=[_comentario("2", SPEC)])
    monkeypatch.setattr(oficina, "_api_jira", j)
    monkeypatch.setattr(oficina, "ACCIONES", tmp_path / "a.jsonl")
    monkeypatch.setattr(ao.motor, "sh_resultado", mac("Aprobar"))
    servidor = ThreadingHTTPServer(("127.0.0.1", 0), oficina.Manejador)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()

    def pedir(metodo, ruta, cuerpo=None, cabeceras=None):
        c = http.client.HTTPConnection("127.0.0.1", servidor.server_port, timeout=10)
        c.request(metodo, ruta, cuerpo and json.dumps(cuerpo), cabeceras or {})
        r = c.getresponse()
        return r.status, r.read()
    try:
        estado, datos = pedir("GET", "/spec/ARQ-1.json")
        cuerpo = {"clave": "ARQ-1", "comentario": "2", "huella": json.loads(datos)["huella"]}
        assert estado == 200
        assert pedir("POST", "/spec", cuerpo)[0] == 403
        assert pedir("POST", "/spec", {**cuerpo, "clave": "../x"}, {"X-Oficina": "1"})[0] == 400
        assert pedir("POST", "/spec", cuerpo, {"X-Oficina": "1"})[0] == 200
        assert "spec-ok" in j.etiquetas
    finally:
        servidor.shutdown()
        servidor.server_close()


@pytest.mark.skipif(not shutil.which("node"), reason="sin node")
def test_la_pagina_escapa_el_texto_de_jira():
    raiz = Path(__file__).resolve().parent.parent / "oficina"
    guion = """
const esc=s=>String(s).replace(/[&<>"']/g,c=>"&#"+c.charCodeAt(0)+";");
const $=()=>({addEventListener(){}}),abrir=c=>c,dependencia=()=>"";
""" + (raiz / "decisiones.js").read_text() + """
const mal="<img src=x>",x={clave:"ARQ-1",resumen:mal,jira:"https://j/browse/ARQ-1"};
specs.set("ARQ-1",{id:"1",huella:"h",texto:mal});
console.log(filaSpec(x)+filaDecision({...x,decision:{pregunta:mal,opciones:[mal,"b"],recomendada:0,huella:"h"}}));
console.log("SIN"+filaDecision({...x,decision:null}));
"""
    salida = subprocess.run(["node", "-e", guion], capture_output=True, text=True, check=True).stdout
    assert "<img" not in salida
    con, sin = salida.split("SIN")
    assert "data-decidir" in con and "data-aprobar" in con
    assert not re.search("<button", sin) and "https://j/browse/ARQ-1" in sin


@pytest.mark.parametrize("extra", ["salto", "parrafo"])
def test_vineta_con_varias_lineas_no_pierde_opciones(extra):
    adf = _adf("A (recomendada)", "B", "C")
    item = adf["content"][-1]["content"][1]["content"]
    detalle = {"type": "text", "text": "detalle"}
    if extra == "salto":
        item[0]["content"] += [{"type": "hardBreak"}, detalle]
    else:
        item.append({"type": "paragraph", "content": [detalle]})
    assert ao.leer_decision(adf)["opciones"] == ["A", "B detalle", "C"]


def test_texto_suelto_entre_vinetas_no_ofrece_una_lista_cortada():
    assert ao.leer_decision("DECISIÓN\n¿P?\n- A (recomendada)\n- B\ndetalle\n- C") is None
