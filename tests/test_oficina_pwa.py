"""Contrato HTTP de instalación de la Oficina sin abrir puertos."""
import json
import struct
import sys
from http.client import HTTPMessage
from pathlib import Path
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import oficina  # noqa: E402
from tests import pagina_oficina  # noqa: E402


def peticion_local(ruta, *hosts):
    cabeceras = HTTPMessage()
    for host in hosts:
        cabeceras["Host"] = host
    return Mock(path=ruta, headers=cabeceras, client_address=("127.0.0.1", 1234))


@pytest.mark.parametrize("hosts", [(), ("externo.example:8765",), ("localhost:abc",),
                                   ("localhost", "externo.example")])
def test_get_rechaza_host_no_local(hosts):
    peticion = peticion_local("/manifest.webmanifest", *hosts)
    oficina.Manejador.do_GET(peticion)
    peticion.send_error.assert_called_once_with(403)
    peticion.wfile.write.assert_not_called()


def obtener(ruta, tipo):
    peticion = peticion_local(ruta, "127.0.0.1:8765")
    oficina.Manejador.do_GET(peticion)
    peticion.send_response.assert_called_once_with(200)
    peticion.send_header.assert_any_call("Content-Type", tipo)
    peticion.send_header.assert_any_call("Cache-Control", "no-store")
    return peticion.wfile.write.call_args.args[0]


def test_instalacion():
    app = json.loads(obtener("/manifest.webmanifest", "application/manifest+json"))
    assert app["name"] == "Oficina de agentes"
    assert app["start_url"] == app["scope"] == "/"
    assert app["display"] == "standalone"
    assert {i["sizes"] for i in app["icons"]} == {"192x192", "512x512"}
    for icono in app["icons"]:
        imagen = obtener(icono["src"], "image/png")
        assert imagen.startswith(b"\x89PNG\r\n\x1a\n")
        assert "%dx%d" % struct.unpack(">II", imagen[16:24]) == icono["sizes"]


@pytest.mark.parametrize("ruta", ["/../scripts/oficina.py", "/icon-42.png", "/manifest.json"])
def test_rutas_desconocidas(ruta):
    peticion = peticion_local(ruta, "localhost")
    oficina.Manejador.do_GET(peticion)
    peticion.send_error.assert_called_once_with(404)


def test_pagina_instalable_y_aviso():
    html = obtener("/", "text/html; charset=utf-8").decode()
    assert 'rel="manifest" href="/manifest.webmanifest"' in html
    assert 'rel="apple-touch-icon" href="/icon-192.png"' in html
    assert 'id="desconexion" role="alert"' in html
    assert "Datos desactualizados" in html
    assert "El presupuesto de Claude no limita a opencode" in pagina_oficina.html()


def test_prohibe_marcos():
    manejador = oficina.Manejador.__new__(oficina.Manejador)
    manejador.request_version = "HTTP/1.1"
    manejador.flush_headers = Mock()
    manejador.end_headers()
    assert b"X-Frame-Options: DENY\r\n" in manejador._headers_buffer


def test_enlaces_de_prevision_con_identidad_estable():
    html = pagina_oficina.html()
    for destino in ("atencion", "cola"):
        assert f'id="prevision-{destino}" href="#{destino}"' in html


@pytest.mark.parametrize("ruta", sorted(oficina.ESTATICOS))
def test_sirve_cada_estatico_de_la_lista(ruta):
    assert obtener(ruta, oficina.ESTATICOS[ruta]) == (pagina_oficina.OFICINA / ruta[1:]).read_bytes()


def test_la_lista_cubre_todo_lo_que_carga_la_pagina():
    ficheros = {f"/{f.name}" for f in pagina_oficina.OFICINA.iterdir() if f.suffix in (".css", ".js")}
    pagina = (pagina_oficina.OFICINA / "index.html").read_text()
    assert ficheros == {r for r in oficina.ESTATICOS if r.endswith((".css", ".js"))}
    assert all(f'"{r}"' in pagina for r in ficheros)


@pytest.mark.parametrize("ruta", ["/otro.js", "/oficina.py", "/../scripts/oficina.py", "/tokens.css/..",
                                  "/..%2Fscripts%2Foficina.py", "//tokens.css", "/css/../tokens.css"])
def test_ruta_fuera_de_la_lista_responde_404(ruta):
    peticion = peticion_local(ruta, "localhost:8765")
    oficina.Manejador.do_GET(peticion)
    peticion.send_error.assert_called_once_with(404)
    peticion.wfile.write.assert_not_called()


@pytest.mark.parametrize("fichero", sorted(f for f in pagina_oficina.OFICINA.iterdir()
                                           if f.suffix in (".css", ".js")), ids=lambda f: f.name)
def test_css_y_js_de_la_oficina_no_pasan_de_300_lineas(fichero):
    assert len(fichero.read_text(encoding="utf-8").splitlines()) <= 300
