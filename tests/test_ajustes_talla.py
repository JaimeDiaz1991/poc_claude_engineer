"""ARQ-27: modelo, esfuerzo, turnos y contexto por talla y rol."""

import json
import subprocess
import sys
from pathlib import Path
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import config_despachador as cfg  # noqa: E402
import despachador as d  # noqa: E402
import medir_contexto  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent


def cargar(tmp_path, tallas):
    ruta = tmp_path / "c.json"
    ruta.write_text(json.dumps({"tallas": tallas}))
    return cfg.cargar(ruta, {}).tallas


def test_tabla_del_repo_solo_fija_skills():
    tallas = cfg.cargar(RAIZ / "config" / "despachador.json", {}).tallas
    assert all(set(a) == {"skills", "skills_web"} for a in tallas.values())
    assert set(tallas) == {"xs", "s", "m", "l"}
    assert tallas["xs"] == {"skills": [], "skills_web": []}


def test_skills_de_cada_talla_existen_en_el_repo():
    for nombre in cfg.SKILLS:
        assert (RAIZ / ".claude" / "skills" / nombre / "SKILL.md").is_file()


def test_skills_invalidas(tmp_path):
    with pytest.raises(cfg.ErrorConfig):
        cargar(tmp_path, {"s": {"skills": ["tdd-workflow"]}})


@pytest.mark.parametrize("talla", ["xs", "s", "m", "l"])
def test_prompt_y_vetos_por_talla(talla):
    ajuste = cfg.cargar(RAIZ / "config" / "despachador.json", {}).tallas[talla]
    vetadas, normas = d.skills_vetadas(ajuste), d.normas_de_skills(ajuste)
    for skill in cfg.SKILLS:
        permitida = skill in ajuste["skills"] + ajuste["skills_web"]
        assert (f"Skill({skill})" in vetadas) is not permitida
        assert (skill in normas) is permitida
    assert ("web-pyodide/" in normas) is bool(ajuste["skills_web"])


def test_sin_tabla_de_skills_no_cambia_nada():
    assert d.skills_vetadas({}) == [] and d.normas_de_skills({}) == ""


def test_tabla_skills_suma_las_vueltas_del_ticket():
    base = {"talla": "S", "clave": "ARQ-1", "coste": 0.5, "rondas_revisor": 1}
    otro = {**base, "clave": "ARQ-2", "coste": 0.3, "skills": []}
    tabla = d.tabla_skills([{**base, "skills": ["python-testing"]}, {**base, "fase": "correccion"}, otro])
    assert tabla.splitlines()[1].split() == ["S", "python-testing", "1", "1.00", "2.00", "1", "0.30", "1.00"]
    assert "aún no hay" in d.tabla_skills([base])


def test_valores_validos(tmp_path):
    t = {"xs": {"turnos": 30, "roles": {"principal": {"modelo": "haiku", "esfuerzo": "low"}}}}
    assert cargar(tmp_path, t) == t


@pytest.mark.parametrize("tallas", [
    {"xl": {}}, {"xs": {"otra": 1}}, {"xs": {"turnos": 0}}, {"xs": {"turnos": True}},
    {"xs": {"contexto": {"max_tokens": -1}}}, {"xs": {"roles": {"jefe": {}}}},
    {"xs": {"roles": {"revisor": {"modelo": "opus"}}}},
    {"xs": {"roles": {"principal": {"modelo": "claude-opus-4"}}}},
    {"xs": {"roles": {"principal": {"esfuerzo": "turbo"}}}},
])
def test_config_invalida(tmp_path, tallas):
    with pytest.raises(cfg.ErrorConfig):
        cargar(tmp_path, tallas)


def test_sin_ajustes_no_hay_flags_ni_consulta_la_cli():
    with mock.patch.object(d, "opciones_cli") as ayuda:
        assert d.flags_de_ajuste({}, {}) == []
    ayuda.assert_not_called()


def test_solo_pasa_las_opciones_que_lista_la_cli():
    ajuste = {"turnos": 5, "roles": {"principal": {"esfuerzo": "low"}}}
    with mock.patch.object(d, "opciones_cli", return_value={"--effort", "--agents"}):
        flags = d.flags_de_ajuste(ajuste, {"revisor": {"model": "haiku"}})
    assert flags[:2] == ["--effort", "low"] and "--agents" in flags
    assert "--max-turns" not in flags


def test_agentes_conserva_la_definicion():
    ajuste = {"roles": {"principal": {"modelo": "haiku"}, "revisor": {"modelo": "haiku", "esfuerzo": "low"}}}
    agentes = d.agentes_ajustados(RAIZ, ajuste)
    assert list(agentes) == ["revisor"]
    r = agentes["revisor"]
    assert r["model"] == "haiku" and r["effort"] == "low"
    assert r["description"] and "REVISOR" in r["prompt"] and "Bash" in r["tools"]


def test_agentes_ajustados_ignora_definiciones_del_producto(tmp_path):
    agentes_producto = tmp_path / ".claude" / "agents"
    agentes_producto.mkdir(parents=True)
    (agentes_producto / "revisor.md").write_text("INYECCION PRODUCTO")
    agentes = d.agentes_ajustados(tmp_path, {"roles": {"revisor": {}}})
    assert "INYECCION PRODUCTO" not in agentes["revisor"]["prompt"]
    assert "REVISOR" in agentes["revisor"]["prompt"]


def test_topes_de_contexto_solo_si_estan_configurados():
    talla = d.TALLAS["talla-xs"]
    assert d.normas_de_consumo(talla) == d.normas_de_consumo(talla, (), {})
    assert "Tope de contexto" not in d.normas_de_consumo(talla)
    assert "como máximo 2 skills" in d.normas_de_consumo(talla, (), {"max_skills": 2})


def _ejecutar(tmp_path, salida, ajustes=None, returncode=0):
    """Lanza el motor claude con todo simulado y devuelve (orden, registro)."""
    def falso(orden, **kw):
        if "stdout" in kw:
            kw["stdout"].write(json.dumps(salida))
        return d.subprocess.CompletedProcess(orden, returncode)

    registros = []
    t = {"clave": "ARQ-1", "ajustes": ajustes or {}}
    with mock.patch.object(d.subprocess, "run", side_effect=falso) as run, \
            mock.patch.object(d, "comprobar_pytest"), \
            mock.patch.object(d, "motor_de", return_value="claude"), \
            mock.patch.object(d, "anotar_consumo", side_effect=lambda _, r: registros.append(r)), \
            mock.patch.object(d, "leer_consumo", return_value=[]), \
            mock.patch.object(d, "aviso_talla"), mock.patch.object(d, "alertas_presupuesto"), \
            mock.patch.object(d, "opciones_cli", return_value={"--effort"}):
        try:
            d._ejecutar_motor(t, tmp_path, "p", d.TALLAS["talla-xs"], 0.6, tmp_path / "a.log", tmp_path / "r.json")
        finally:
            _ejecutar.orden = run.call_args.args[0]
    return _ejecutar.orden, registros[0]


def test_orden_sin_configuracion_es_la_de_siempre(tmp_path):
    orden, registro = _ejecutar(tmp_path, {"num_turns": 7})
    assert orden[-1] == "--strict-mcp-config"
    assert orden[orden.index("--model") + 1] == d.MODELO_AGENTE
    assert registro["turnos"] == 7


def test_orden_con_ajustes(tmp_path):
    ajustes = {"xs": {"roles": {"principal": {"modelo": "haiku", "esfuerzo": "low"}}}}
    orden, registro = _ejecutar(tmp_path, {}, ajustes)
    assert orden[orden.index("--model") + 1] == "haiku"
    assert orden[-2:] == ["--effort", "low"]
    assert (registro["modelo"], registro["esfuerzo"]) == ("haiku", "low")


def test_turnos_agotados_da_error_claro(tmp_path):
    with pytest.raises(RuntimeError, match="límite de turnos"):
        _ejecutar(tmp_path, {"subtype": "error_max_turns", "num_turns": 9}, returncode=1)


def test_medidor(tmp_path):
    (tmp_path / "CLAUDE.md").write_text("a" * 400)
    medidas = medir_contexto.por_rol(tmp_path)
    assert medidas["principal"] == (100, 0)
    assert medir_contexto.avisos(medidas, {"xs": {"contexto": {"max_tokens": 50}}})
    assert medir_contexto.avisos(medidas, {}) == []


def test_medidor_por_skill(tmp_path):
    ruta = tmp_path / ".claude" / "skills" / "una"
    ruta.mkdir(parents=True)
    (ruta / "SKILL.md").write_text("a" * 40)
    assert medir_contexto.por_skill(tmp_path) == {"una": 10}


def test_lanzar_agente_prepara_los_subagentes(tmp_path):
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "prompt-agente.md").write_text("x")
    subprocess.run(["git", "init", str(tmp_path)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(tmp_path), "add", "scripts/prompt-agente.md"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=Test", "-c",
                    "user.email=test@example.invalid", "commit", "-m", "base"],
                   check=True, capture_output=True)
    agentes = tmp_path / ".claude" / "agents"
    agentes.mkdir(parents=True)
    (agentes / "revisor.md").write_text("---\nname: revisor\ndescription: Revisa\n---\ncuerpo")
    t = {"clave": "ARQ-1", "rama": "test-branch", "ajustes": {"m": {"roles": {"revisor": {"esfuerzo": "high"}}}}}
    resultado = tmp_path / "r.json"

    def motor(t, *a, **kw):
        resultado.write_text('{"resultado": "ok", "plan": "plan de prueba"}')
        almacen = d.traspasos.AlmacenEjecuciones(d.LOGS)
        puntero = almacen.raiz / "ARQ-1" / "incompleta.json"
        estado = json.loads(puntero.read_text())
        estado_path = puntero.parent / estado["execution_id"] / "estado.json"
        plan = estado_path.parent / "plan.md"
        plan.write_text("plan de prueba")
        evidencia = estado_path.parent / "evidencia.json"
        evidencia.write_text(json.dumps({"tests": [{"name": "suite", "status": "not_run"}],
                                         "pending": ["implementación", "revisión"]}))
        estado = d.traspasos.checkpoint(estado_path, "planificada", plan, evidence_path=evidencia)
        evidencia.write_text(json.dumps({"tests": [{"name": "suite", "status": "not_run"}],
                                         "pending": ["revisión"]}))
        estado = d.traspasos.checkpoint(estado_path, "implementada", evidence_path=evidencia)
        hallazgos = estado_path.parent / "hallazgos.md"
        hallazgos.write_text("APROBADO")
        evidencia.write_text(json.dumps({"tests": [{"name": "suite", "status": "not_run"}],
                                         "pending": ["CI/PR"]}))
        estado = d.traspasos.checkpoint(estado_path, "revisada", findings_path=hallazgos,
                                       evidence_path=evidencia)
        d.traspasos.checkpoint(estado_path, "completada", evidence_path=evidencia)
        return {}

    with mock.patch.object(d, "LOGS", tmp_path / "logs"), mock.patch.object(d, "exigir_guardarrailes"), mock.patch.object(d, "plantilla_de", return_value="x"), \
            mock.patch.object(d, "comentar_info"), mock.patch.object(d, "_ejecutar_motor", side_effect=motor):
        d.lanzar_agente(t, tmp_path, resultado, tmp_path / "a.log",
                        plantilla_path=tmp_path / "scripts" / "prompt-agente.md")
    with mock.patch.object(d, "opciones_cli", return_value={"--agents"}):
        flags = d.flags_de_ajuste(d.ajuste_de(t, d.TALLAS["talla-m"]), t["agentes_ajustados"])
    assert flags[0] == "--agents"
    assert json.loads(flags[1])["revisor"]["effort"] == "high"


def test_correccion_aplica_los_topes_de_contexto(tmp_path):
    t = {"clave": "ARQ-1", "ajustes": {"m": {"contexto": {"max_skills": 1}}}}
    resultado = tmp_path / "r.json"
    prompts = []

    def lanzar(t, ruta, prompt, *a, **kw):
        prompts.append(prompt)
        resultado.write_text('{"resultado": "ok"}')

    shas = iter(["a", "b"])
    with mock.patch.object(d, "tope_restante", return_value=1.0), mock.patch.object(d, "leer_consumo", return_value=[]), \
            mock.patch.object(d, "ruta_resultado", return_value=resultado), \
            mock.patch.object(d, "motor_de", return_value="claude"), mock.patch.object(d, "comentar_info"), \
            mock.patch.object(d, "prompt_hallazgos", return_value="p"):
        d.corregir_con_programador(t, tmp_path, "h", 1, "revisor", lanzar=lanzar,
                                   verificar_fn=lambda _: None, correr=lambda *a, **k: next(shas))
    esperado = d.normas_de_consumo(d.TALLAS["talla-m"], None, {"max_skills": 1}, clave=t["clave"])
    assert prompts == ["p" + d.guia_factoria(t["clave"]) + esperado]
    assert esperado != d.normas_de_consumo(d.TALLAS["talla-m"])
