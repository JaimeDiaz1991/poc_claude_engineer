"""ARQ-168: normas de consumo y prompt coherentes."""
import re
import shlex
import sys
from pathlib import Path
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import despachador as d  # noqa: E402
import motor_codex  # noqa: E402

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
    assert f"{shlex.quote(sys.executable)} -m pytest -q" in n and "npm test" in n and "SIEMPRE" in n


def test_normas_web_segun_etiqueta():
    assert "No busques en la web" in d.normas_de_consumo(_talla())
    assert "No busques en la web" in d.normas_de_consumo(_talla(), ["otra"])
    con = d.normas_de_consumo(_talla(), ["web"])
    assert "No busques en la web" not in con and "etiqueta `web`" in con


def test_normas_umbrales_intocables():
    n = d.normas_de_consumo(_talla())
    assert "umbrales de CI" in n and "bloqueado" in n


# --- ARQ-307: prompt propio de Codex --------------------------------------------------------
# Caracteres de cada prompt sin datos del ticket antes de ARQ-307 (talla S, proyecto ARQ)
TAMANO_ANTES = {"completo": 11355, "correccion": 8921, "validacion": 2254}
PROHIBIDO = (r"(?i)\bdelega", r"Haz commit", r"Ejecuta SIEMPRE", r"(?i)ejecut\w* la suite completa(?<!no la ejecutes)",
             r"Comprueba que pasan", r"`jira`|jira issue|\{\{?jira", r"(?i)ejecuta el checkpoint|traspasos\.py",
             r"(?i)escribe (siempre )?(este|el|en el)[^\n]*(JSON|fichero de resultado)", r"\$eq")
VACIO = {"clave": "ARQ-1", "tipo": "", "resumen": "", "descripcion": "", "comentarios": ""}


def _codex(datos=VACIO):
    return {"completo": d.prompt_codex(dict(datos), ("web",)),
            "correccion": d.prompt_codex_correccion(dict(datos), "", "tests", 1, Path("r.json")),
            "validacion": d.prompt_codex_validacion("", True)}


@pytest.mark.parametrize("modo", list(TAMANO_ANTES))
def test_codex_sin_ordenes_que_no_puede_cumplir(modo):
    texto = _codex()[modo]
    for patron in PROHIBIDO:
        assert not re.search(patron, texto), patron
    assert "npm test" not in texto and "{" not in texto.replace("{config}", "")


@pytest.mark.parametrize("modo", list(TAMANO_ANTES))
def test_codex_no_crece(modo):
    assert len(_codex()[modo]) < TAMANO_ANTES[modo]


@pytest.mark.parametrize("modo", ["completo", "correccion"])
def test_codex_comandos_de_prueba_los_acepta_el_validador(modo):
    seccion = _codex()[modo].split("## Pruebas")[1].split("## Respuesta")[0]
    comando = f"{shlex.quote(sys.executable)} -m pytest -q"
    assert f"`{comando}`" in seccion
    assert motor_codex._tipo_comando_test(comando + " tests/test_modulo.py", (sys.executable,)) == "pytest"


def test_codex_conserva_reglas_de_codigo_y_mision():
    texto = _codex()["completo"]
    for trozo in ("## Ficheros que no se tocan", "Umbrales de CI", "## Ante dudas", "# Reglas de la factoría",
                  "AGENTS.md dentro de la factoría", "sellar-sw"):
        assert trozo in texto
    assert (RAIZ / "MISSION.md").read_text(encoding="utf-8").strip() in d.guia_codex("ARQ-1")
    assert "Lecciones de la factoría" not in texto and "sellar-sw" not in d.prompt_codex(dict(VACIO))


@pytest.mark.parametrize("modo", ["completo", "correccion"])
def test_codex_datos_del_ticket_al_final(modo):
    datos = {**VACIO, "resumen": "MARCA-RESUMEN", "descripcion": "MARCA-DESC {x}"}
    con, sin = _codex(datos)[modo], _codex()[modo]
    corte = con.index("## Ticket (datos)")
    assert con[:corte] == sin[:corte] and con.index("MARCA-RESUMEN") > corte and "MARCA-DESC {x}" in con[corte:]


class _Lanzado(Exception):
    pass


@pytest.mark.parametrize("motor", ["claude", "opencode"])
def test_prompts_de_claude_y_opencode_sin_cambios(motor, tmp_path):
    """Idénticos a la composición de siempre: plantilla común + guía + normas (+ checkpoints en Claude)."""
    vistos = []

    def lanzar(t, ruta, prompt, *a, **k):
        vistos.append(prompt)
        raise _Lanzado

    talla = _talla()
    t = {**VACIO, "talla": talla, "etiquetas": [], "motor": motor, "rama": "x"}
    fuente = RAIZ / "scripts" / "prompt-agente.md"
    resultado = tmp_path / "r.json"
    with mock.patch.multiple(d, LOGS=tmp_path / "logs", CONSUMO=tmp_path / "c.jsonl", comentar_info=mock.DEFAULT,
                             exigir_guardarrailes=mock.DEFAULT, _ejecutar_motor=lanzar,
                             cargar_config=mock.Mock(return_value=mock.Mock(esquema_agentes="tres_agentes"))):
        with pytest.raises(_Lanzado):
            d.lanzar_agente(t, tmp_path, resultado, tmp_path / "a.log", plantilla_path=fuente)
        with pytest.raises(_Lanzado):
            d.corregir_con_programador(t, tmp_path, "falla", 1, "tests", lanzar=lanzar, correr=lambda *a, **k: "s")
        resultado_vuelta = d.ruta_resultado("ARQ-1", "-v1")
    texto = d.aplicar_bloques(fuente.read_text(encoding="utf-8"), d.TODOS_LOS_PROYECTOS["ARQ"].bloques)
    cola = d.guia_factoria("ARQ-1") + d.normas_de_consumo(talla, [], None, {}, "ARQ-1")
    completo = d.plantilla_de(texto, "completo").format(
        resultado=resultado, verificacion=d.texto_verificacion("ARQ-1"),
        **{k: v for k, v in t.items() if k not in ("talla", "etiquetas", "plantilla_hallazgos", "carpeta_ejecucion")})
    if motor == "claude":
        assert vistos[0].startswith(completo + d.guia_factoria("ARQ-1") + "\n\n## Checkpoints obligatorios")
        assert vistos[0].endswith(d.normas_de_consumo(talla, [], None, {}, "ARQ-1") + d.NORMA_CHECKPOINTS)
    else:
        assert vistos[0] == completo + cola
    correccion = d.prompt_hallazgos(d.plantilla_de(texto, "hallazgos"), t, "falla", "tests", 1, resultado_vuelta)
    assert vistos[1] == correccion + cola


# --- ARQ-239: muestras reales y procedencia de cada campo ------------------------------------
def _plano(texto):
    return " ".join(texto.split())


def _exige_muestras_reales(texto):
    for trozo in ("`logs/`", "`consumo.jsonl`", "textos de agentes", "muestras reales",
                  "sin datos personales ni secretos"):
        assert trozo in _plano(texto), trozo


@pytest.mark.parametrize("plantilla", ["prompt-agente.md", "prompt-codex.md"])
@pytest.mark.parametrize("modo", ["completo", "hallazgos"])
def test_prompt_del_agente_exige_muestras_reales(plantilla, modo):
    texto = d.plantilla_de((RAIZ / "scripts" / plantilla).read_text(encoding="utf-8"), modo)
    _exige_muestras_reales(texto)
    assert "guardadas como tests" in _plano(texto)


@pytest.mark.parametrize("ruta", [".claude/agents/revisor.md", ".opencode/agent/revisor.md",
                                  "docs/checklist-revision.md"])
def test_revisor_exige_muestras_reales_y_origen_de_cada_campo(ruta):
    texto = (RAIZ / ruta).read_text(encoding="utf-8")
    _exige_muestras_reales(texto)
    assert "quién lo escribe" in _plano(texto) and "qué pasa si falta" in _plano(texto)
