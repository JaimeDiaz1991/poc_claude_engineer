"""Pruebas offline del módulo RRSS opcional de la factoría."""
import csv
import json
from datetime import date
from pathlib import Path
import subprocess
import sys

import pytest

from scripts.rrss import ErrorRRSS, calendario, clave_idempotencia, entregar, escribir_paquete, preparar


def profile(project, style, pillars):
    return {"project": project, "enabled": True, "style": style, "weekdays": [0, 2],
            "pillars": pillars, "sources": [f"https://{project}.example/fuentes"],
            "approval_required": True}


def item(project, *, seconds=4):
    return {"project": project, "id": "pieza-1", "title": "Brote", "caption": "Una idea",
            "sources": [f"https://{project}.example/fuentes"],
            "shots": [{"seconds": seconds, "prompt": "Acción", "overlay": "Día uno", "sound": "Lluvia"}]}


def test_dos_marcas_usan_el_mismo_contrato_sin_codigo_de_producto():
    primera = preparar(profile("huerto", "Acuarela", ["Cultivo", "Recetas"]),
                       item("huerto"), date(2026, 12, 16))
    segunda = preparar(profile("libreria", "Collage", ["Lecturas", "Autores"]),
                       item("libreria"), date(2026, 12, 16))

    paquete_a, paquete_b = json.loads(primera["buffer.json"]), json.loads(segunda["buffer.json"])
    meta_a, meta_b = json.loads(primera["metadata.json"]), json.loads(segunda["metadata.json"])
    assert paquete_a["project"] == "huerto" and paquete_b["project"] == "libreria"
    assert "Acuarela" in primera["prompts.md"] and "Collage" in segunda["prompts.md"]
    assert paquete_a["status"] == paquete_b["status"] == "draft"
    assert meta_a["idempotency_key"] != meta_b["idempotency_key"]
    assert set(paquete_a) == {"project", "id", "title", "caption", "status", "channel", "format"}


def test_calendario_es_determinista_y_seguro_para_csv():
    conf = profile("marca-a", "Tinta", ["Agenda", "Guía"])
    contenido = calendario(conf, date(2026, 12, 16), dias=14)
    assert contenido == calendario(conf, date(2026, 12, 16), dias=14)
    assert list(csv.reader(contenido.splitlines()))[0] == ["fecha", "project", "pilar", "status"]
    with pytest.raises(ErrorRRSS, match="CSV"):
        calendario({**conf, "pillars": ["=IMPORTXML()"]}, date(2026, 12, 16))


def test_validaciones_desactivacion_fuentes_y_secreto():
    conf = profile("marca-a", "Tinta", ["Agenda"])
    with pytest.raises(ErrorRRSS, match="desactivado"):
        preparar({**conf, "enabled": False}, item("marca-a"), date(2026, 12, 16))
    with pytest.raises(ErrorRRSS, match="fuente"):
        preparar(conf, {**item("marca-a"), "sources": ["https://otra.example/fuente"]},
                 date(2026, 12, 16))
    with pytest.raises(ErrorRRSS, match="credenciales"):
        preparar({**conf, "cloudflare_api_token": "no-debe-guardarse"}, item("marca-a"), date(2026, 12, 16))


def test_idempotencia_aprobacion_presupuesto_y_dry_run_sin_publicar():
    conf = profile("marca-a", "Tinta", ["Agenda"])
    files = preparar(conf, item("marca-a"), date(2026, 12, 16))
    paquete, metadata = json.loads(files["buffer.json"]), json.loads(files["metadata.json"])

    class Publisher:
        llamadas = []

        def publicar(self, borrador, *, idempotency_key):
            self.llamadas.append((borrador["id"], idempotency_key))
            return {"remote_id": "draft-1", "access_token": "no-debe-filtrarse"}

    publicador = Publisher()
    key = metadata["idempotency_key"]
    previo = entregar(paquete, metadata, publicador, dry_run=True,
                      coste_estimado_usd=0.1, presupuesto_usd=0.2)
    assert previo["published"] is False and not publicador.llamadas
    with pytest.raises(ErrorRRSS, match="aprobación"):
        entregar(paquete, metadata, publicador, dry_run=False, presupuesto_usd=0.2)
    with pytest.raises(ErrorRRSS, match="presupuesto"):
        entregar(paquete, metadata, publicador, dry_run=False, aprobacion=True,
                 coste_estimado_usd=0.3, presupuesto_usd=0.2)

    salida = entregar(paquete, metadata, publicador, dry_run=False, aprobacion=True,
                      coste_estimado_usd=0.1, presupuesto_usd=0.2)
    assert salida["published"] and publicador.llamadas == [("pieza-1", key)]
    assert salida["result"] == {"remote_id": "draft-1"}
    with pytest.raises(ErrorRRSS, match="no corresponde"):
        entregar(paquete, {**metadata, "idempotency_key": "arbitraria"}, publicador,
                 dry_run=False, aprobacion=True, presupuesto_usd=0.2)
    assert clave_idempotencia("marca-a", "pieza-1", date(2026, 12, 16)) == key


def test_paquete_preserva_archivos_anteriores_y_admite_reintento_idempotente(tmp_path):
    files = preparar(profile("marca-a", "Tinta", ["Agenda"]), item("marca-a"), date(2026, 12, 16))
    destination = tmp_path / "draft"
    escribir_paquete(files, destination)
    original = {path.name: path.read_bytes() for path in destination.iterdir()}
    assert escribir_paquete(files, destination) == destination
    with pytest.raises(ErrorRRSS, match="conserva el contenido"):
        escribir_paquete({**files, "buffer.json": "otra versión"}, destination)
    assert original == {path.name: path.read_bytes() for path in destination.iterdir()}


def test_subtitulos_formatean_duraciones_de_mas_de_un_minuto():
    files = preparar(profile("marca-a", "Tinta", ["Agenda"]), item("marca-a", seconds=65),
                     date(2026, 12, 16))
    assert "00:00:00,000 --> 00:01:05,000" in files["subtitulos.srt"]


def test_despachador_no_importa_el_modulo_opcional_en_tickets_normales():
    root = Path(__file__).resolve().parents[1]
    subprocess.run([sys.executable, "-c",
                    "import sys; import scripts.despachador; assert 'scripts.rrss' not in sys.modules"],
                   cwd=root, check=True, capture_output=True, text=True)
