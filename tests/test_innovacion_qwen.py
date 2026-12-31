"""Pruebas del contrato del runner Qwen sin inferencia ni red."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import innovacion_qwen as qwen


def test_extrae_artefactos_y_uso_de_eventos_headless():
    eventos = [
        {"type": "system", "model": "qwen3:8b"},
        {"type": "result", "subtype": "success", "is_error": False,
         "result": "```html\n<p>Ejemplo</p>\n```\n```javascript\nrequire('node:test')\n```",
         "usage": {"input_tokens": 30, "output_tokens": 40}},
    ]
    artefactos, resultado = qwen.extraer("\n".join(json.dumps(evento) for evento in eventos))
    assert artefactos == {"index.html": "<p>Ejemplo</p>\n", "pruebas.cjs": "require('node:test')\n"}
    assert qwen.uso(resultado) == (30, 40)


def test_resultado_incumple_contrato_si_faltan_pruebas():
    salida = json.dumps({"type": "result", "result": "```html\n<p>Ejemplo</p>\n```"})
    with pytest.raises(ValueError, match="artefactos esperados"):
        qwen.extraer(salida)
    assert qwen.uso({}) == (None, None)


def test_sin_binario_bloquea_sin_consultar_ollama(tmp_path, monkeypatch):
    monkeypatch.setattr(qwen.shutil, "which", lambda _: None)

    def no_consultar():
        pytest.fail("No se debe abrir Ollama si falta Qwen Code")

    monkeypatch.setattr(qwen, "inventario_ollama", no_consultar)
    resultado = qwen.ejecutar(tmp_path)
    assert resultado["estado"] == "bloqueado"
    assert resultado["metricas"]["coste_eur"] == 0
