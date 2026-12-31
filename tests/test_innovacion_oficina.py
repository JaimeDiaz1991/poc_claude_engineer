"""Contrato HTTP del catálogo de Innovación y aislamiento de las demos."""

import importlib
import json
import sys
import threading
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
oficina = importlib.import_module("oficina")


@pytest.fixture
def url_oficina():
    servidor = oficina.Servidor(("127.0.0.1", 0), oficina.Manejador)
    with servidor:
        hilo = threading.Thread(target=servidor.serve_forever, daemon=True)
        hilo.start()
        try:
            yield f"http://127.0.0.1:{servidor.server_port}"
        finally:
            servidor.shutdown()
            hilo.join()


def test_catalogo_y_demo_aislada(url_oficina):
    with urlopen(f"{url_oficina}/innovacion/catalogo.json", timeout=5) as respuesta:
        catalogo = json.load(respuesta)
    assert catalogo["schema_version"] == 1
    assert len({ficha["id"] for ficha in catalogo["experimentos"]}) == len(catalogo["experimentos"])
    ficha = next(ficha for ficha in catalogo["experimentos"] if ficha["id"] == "arq-404-canal")
    assert set(ficha) >= {"negocio", "tecnica", "demo", "decision", "comparativa"}

    for nombre in ficha["archivos"]:
        with urlopen(f"{url_oficina}/innovacion/{ficha['id']}/{nombre}", timeout=5) as respuesta:
            assert respuesta.status == 200
            assert respuesta.headers["X-Content-Type-Options"] == "nosniff"
            directivas = respuesta.headers["Content-Security-Policy"]
            assert "allow-same-origin" not in directivas
            assert "default-src 'none'" in directivas
            assert "frame-ancestors 'self'" in directivas


def test_evidencia_de_codigo_en_texto_plano(url_oficina):
    with urlopen(f"{url_oficina}/innovacion/arq-404-canal/codigo.txt", timeout=5) as codigo:
        assert codigo.headers.get_content_type() == "text/plain"
        original = codigo.read()
    with urlopen(f"{url_oficina}/innovacion/arq-404-canal/index.html", timeout=5) as demo:
        assert demo.headers.get_content_type() == "text/html"
        assert demo.read() == original


@pytest.mark.parametrize("ruta", [
    "arq-404-canal/.env",
    "arq-404-canal/fichero-privado.txt",
    "arq-404-canal/%2e%2e/catalogo.json",
    "otro-experimento/index.html",
])
def test_solo_artefactos_existentes_y_autorizados(url_oficina, ruta):
    with pytest.raises(HTTPError) as error:
        urlopen(f"{url_oficina}/innovacion/{ruta}", timeout=5)
    assert error.value.code == 404


def test_catalogo_canal_conserva_experimentos_locales(tmp_path, monkeypatch):
    monkeypatch.setattr(oficina, "PAGINA", tmp_path / "index.html")
    carpeta = tmp_path / "innovacion"
    carpeta.mkdir()
    datos_locales = {"schema_version": 1, "experimentos": [{"id": "arq-404", "estado": "local"}]}
    datos_canal = {"schema_version": 1, "experimentos": [{"id": "arq-404-canal", "estado": "canal"}]}
    (carpeta / "catalogo.json").write_text(json.dumps(datos_locales), encoding="utf-8")
    (carpeta / "catalogo-canal.json").write_text(json.dumps(datos_canal), encoding="utf-8")
    assert oficina.catalogo_innovacion()["experimentos"] == datos_locales["experimentos"] + datos_canal["experimentos"]


def test_video_local_respeta_catalogo_y_rangos(url_oficina, tmp_path, monkeypatch):
    monkeypatch.setattr(oficina, "PAGINA", tmp_path / "index.html")
    carpeta = tmp_path / "innovacion"
    experimento = carpeta / "arq-404-canal"
    experimento.mkdir(parents=True)
    (carpeta / "catalogo.json").write_text(json.dumps({
        "schema_version": 1, "experimentos": [{"id": "arq-404-canal", "archivos": ["video.webm"]}],
    }), encoding="utf-8")
    (experimento / "video.webm").write_bytes(b"0123456789")
    (experimento / "README.md").write_text("no anunciado en catálogo", encoding="utf-8")
    url = f"{url_oficina}/innovacion/arq-404-canal/"
    with urlopen(Request(url + "video.webm", headers={"Range": "bytes=1-3"}), timeout=5) as respuesta:
        assert respuesta.status == 206
        assert respuesta.headers["Content-Range"] == "bytes 1-3/10"
        assert respuesta.read() == b"123"
    with urlopen(Request(url + "video.webm", headers={"Range": "bytes=-2"}), timeout=5) as respuesta:
        assert respuesta.read() == b"89"
    with pytest.raises(HTTPError) as fuera:
        urlopen(Request(url + "video.webm", headers={"Range": "bytes=20-"}), timeout=5)
    assert fuera.value.code == 416
    with pytest.raises(HTTPError) as no_anunciado:
        urlopen(url + "README.md", timeout=5)
    assert no_anunciado.value.code == 404
