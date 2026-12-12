"""ARQ-168: normas de consumo y prompt coherentes."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import despachador as d  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent


def _talla():
    return d.TALLAS["talla-s"]


def test_prompt_sin_cli_jira():
    texto = d.plantilla_de((RAIZ / "scripts" / "prompt-agente.md").read_text(), "completo")
    assert "jira issue" not in texto
    assert "`jira`" not in texto
    assert '"plan"' in texto and '"veredicto"' in texto


def test_normas_sin_tests_no_es_no_ejecutar():
    n = d.normas_de_consumo(_talla())
    assert "NO ESCRIBIR tests nuevos" in n
    assert "python3 -m pytest -q" in n and "npm test" in n and "SIEMPRE" in n


def test_normas_web_segun_etiqueta():
    assert "No busques en la web" in d.normas_de_consumo(_talla())
    assert "No busques en la web" in d.normas_de_consumo(_talla(), ["otra"])
    con = d.normas_de_consumo(_talla(), ["web"])
    assert "No busques en la web" not in con and "etiqueta `web`" in con


def test_normas_umbrales_intocables():
    n = d.normas_de_consumo(_talla())
    assert "umbrales de CI" in n and "bloqueado" in n
