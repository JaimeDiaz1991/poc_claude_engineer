"""ARQ-176: el agente constructor integra la pauta de planificación y está en opencode."""
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def test_constructor_planifica_y_esta_sincronizado():
    agente = (RAIZ / ".claude/agents/constructor.md").read_text()
    assert "name: constructor" in agente
    assert "Pauta de planificación" in agente
    assert (RAIZ / ".opencode/agent/constructor.md").is_file()


def _despachador():
    import sys
    sys.path.insert(0, str(RAIZ / "scripts"))
    import config_despachador, despachador
    return config_despachador, despachador


def _plantilla(d, modo="completo"):
    return d.plantilla_de((RAIZ / "scripts" / "prompt-agente.md").read_text(encoding="utf-8"), modo)


def test_constructor_es_opt_in_no_activado():
    cfg_mod, _ = _despachador()
    cfg = cfg_mod.cargar(RAIZ / "config" / "despachador.json", {})
    assert cfg.esquema_agentes == "tres_agentes"


def test_prompt_constructor_sustituye_delegaciones():
    _, d = _despachador()
    prompt = d.prompt_constructor(_plantilla(d))
    assert "Delega en `constructor`" in prompt
    assert "Delega en `planificador`" not in prompt and "Delega en `programador`" not in prompt
    assert "Delega en `revisor`" in prompt
    assert d.aviso_delegacion({"constructor": 1, "revisor": 1}) == ""


def test_prompt_constructor_falla_si_cambia_la_plantilla():
    import pytest
    _, d = _despachador()
    with pytest.raises(RuntimeError, match="constructor"):
        d.prompt_constructor("plantilla sin las frases esperadas")


def test_plantilla_hallazgos_no_delega_en_programador():
    # No hay frase que sustituir: la vuelta de corrección ya no delega en planificador ni programador
    _, d = _despachador()
    hallazgos = _plantilla(d, "hallazgos")
    assert "Delega en `programador`" not in hallazgos and "Delega en `planificador`" not in hallazgos


def test_constructor_es_rol_de_ajuste_por_talla():
    cfg_mod, _ = _despachador()
    assert "constructor" in cfg_mod.ROLES
    import json
    datos = json.loads((RAIZ / "config" / "despachador.json").read_text())
    for talla in ("xs", "s", "m", "l"):
        assert "constructor" in datos["tallas"][talla]["roles"]


def test_agentes_ajustados_incluye_constructor():
    _, d = _despachador()
    agentes = d.agentes_ajustados(RAIZ, {"roles": {"constructor": {"modelo": "sonnet", "esfuerzo": "high"}}})
    assert agentes["constructor"]["model"] == "sonnet" and agentes["constructor"]["effort"] == "high"


def test_esquema_efectivo_cae_a_tres_agentes_fuera_de_claude():
    _, d = _despachador()
    assert d.esquema_efectivo("constructor", "claude") == "constructor"
    assert d.esquema_efectivo("constructor", "codex") == "tres_agentes"
    assert d.esquema_efectivo("constructor", "opencode") == "tres_agentes"
    assert d.esquema_efectivo("tres_agentes", "codex") == "tres_agentes"
