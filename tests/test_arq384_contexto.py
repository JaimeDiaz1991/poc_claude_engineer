"""Matriz offline saneada de ARQ-384; no contacta Jira ni llama modelos."""
import json
from pathlib import Path


FIXTURE = Path(__file__).parent / "fixtures" / "arq384_contexto.json"
REQUERIDOS = {"sin dependencias", "épica larga", "varios bloqueantes finalizados",
              "varios bloqueantes pendientes", "descripción truncada", "fallo o timeout de lectura",
              "dependencias duplicadas", "límites de prompt y control", "texto malicioso como dato"}


def test_matriz_saneada_cubre_escenarios_y_dos_proyectos():
    casos = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert len(casos) == 10
    assert REQUERIDOS <= {caso["caso"] for caso in casos}
    assert {caso["proyecto"] for caso in casos} >= {"ALFA", "BETA"}
    assert all(caso["criticos"] and caso["id"] for caso in casos)
    assert all("@" not in json.dumps(caso) for caso in casos)


def test_proxy_de_bytes_reproducible_y_lecturas_separadas():
    casos = json.loads(FIXTURE.read_text(encoding="utf-8"))
    prompt_control = json.dumps(casos, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    assert len(prompt_control) > 0
    assert sum(caso["lecturas_contexto"] for caso in casos) == 36
    assert sum(caso["fallo"] for caso in casos) == 1
