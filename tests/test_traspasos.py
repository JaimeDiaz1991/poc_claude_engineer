"""Contrato aislado y recuperable de contexto entre fases (ARQ-201)."""
import json

import pytest
from unittest import mock

from scripts.traspasos import AlmacenEjecuciones, ErrorRegistro, checkpoint


def test_ejecuciones_concurrentes_se_aislan_y_reanudan(tmp_path):
    almacen = AlmacenEjecuciones(tmp_path)
    a = almacen.iniciar("ARQ-201", "ARQ-201-a", tmp_path / "wt-a")
    b = almacen.iniciar("ARQ-201", "ARQ-201-b", tmp_path / "wt-b")
    almacen.guardar(a, "planificada", plan="plan A")
    almacen.guardar(b, "planificada", plan="plan B")
    assert almacen.reanudar("ARQ-201", "ARQ-201-b", tmp_path / "wt-b")["plan"] == "plan B"
    with pytest.raises(ErrorRegistro, match="incompatible"):
        almacen.reanudar("ARQ-201", "ARQ-201-a", tmp_path / "wt-a")


def test_rechaza_transicion_sin_plan_y_registro_corrupto(tmp_path):
    almacen = AlmacenEjecuciones(tmp_path)
    registro = almacen.iniciar("ARQ-2", "ARQ-2-x", tmp_path / "wt")
    with pytest.raises(ErrorRegistro, match="falta el plan"):
        almacen.guardar(registro, "planificada")
    (tmp_path / "ejecuciones" / "ARQ-2" / "incompleta.json").write_text("no json")
    with pytest.raises(ErrorRegistro, match="corrupto"):
        almacen.reanudar("ARQ-2", "ARQ-2-x", tmp_path / "wt")


def test_escritura_atomica_y_purga_solo_completadas(tmp_path, monkeypatch):
    almacen = AlmacenEjecuciones(tmp_path)
    reg = almacen.iniciar("ARQ-2", "ARQ-2-x", tmp_path / "wt")
    reg = almacen.guardar(reg, "planificada", plan="plan")
    reg = almacen.guardar(reg, "implementada")
    reg = almacen.guardar(reg, "revisada", findings="APROBADO")
    reg = almacen.guardar(reg, "completada")
    archivo = almacen.ruta("ARQ-2", reg["execution_id"]) / "estado.json"
    assert json.loads(archivo.read_text())["phase"] == "completada"
    assert almacen.purgar_completadas(dias=0) == 1


def test_flujo_claude_reanuda_desde_el_ultimo_checkpoint(tmp_path):
    import despachador as d

    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    (repo / "scripts" / "prompt-agente.md").write_text("ticket {clave}; resultado {resultado}")
    logs = tmp_path / "logs"
    resultado = logs / "resultado.json"
    ticket = {"clave": "ARQ-201", "rama": "ARQ-201-test", "tipo": "Task", "resumen": "prueba",
              "descripcion": "", "talla": d.TALLAS["talla-s"]}
    almacen = AlmacenEjecuciones(logs)

    def fase_interrumpida(t, ruta, prompt, *args, **kwargs):
        estado = json.loads((almacen.raiz / "ARQ-201" / "incompleta.json").read_text())
        estado_path = almacen.raiz / "ARQ-201" / estado["execution_id"] / "estado.json"
        plan = estado_path.parent / "plan.md"
        plan.write_text("plan aprobado")
        checkpoint(estado_path, "planificada", plan)
        raise RuntimeError("interrupción simulada")

    with mock.patch.object(d, "LOGS", logs), mock.patch.object(d, "exigir_guardarrailes"), \
            mock.patch.object(d, "comentar_info"), mock.patch.object(d, "_ejecutar_motor", side_effect=fase_interrumpida):
        with pytest.raises(RuntimeError, match="interrupción simulada"):
            d.lanzar_agente(ticket, repo, resultado, logs / "primera.log",
                            plantilla_path=repo / "scripts" / "prompt-agente.md")

    puntero = almacen.raiz / "ARQ-201" / "incompleta.json"
    primera = json.loads(puntero.read_text())["execution_id"]
    prompts = []

    def completar(t, ruta, prompt, *args, **kwargs):
        prompts.append(prompt)
        estado_path = almacen.raiz / "ARQ-201" / primera / "estado.json"
        estado = almacen.leer("ARQ-201", primera, ticket["rama"], str(repo))
        assert estado["phase"] == "planificada"
        checkpoint(estado_path, "implementada")
        hallazgos = estado_path.parent / "hallazgos.md"
        hallazgos.write_text("APROBADO")
        checkpoint(estado_path, "revisada", findings_path=hallazgos)
        checkpoint(estado_path, "completada")
        resultado.write_text(json.dumps({"resultado": "ok", "plan": "plan aprobado", "resumen": "hecho"}))
        return {"total_cost_usd": 0}

    with mock.patch.object(d, "LOGS", logs), mock.patch.object(d, "exigir_guardarrailes"), \
            mock.patch.object(d, "comentar_info"), mock.patch.object(d, "_ejecutar_motor", side_effect=completar):
        d.lanzar_agente(ticket, repo, resultado, logs / "segunda.log",
                        plantilla_path=repo / "scripts" / "prompt-agente.md")

    assert f"Fase confirmada: planificada" in prompts[0]
    assert f"{d.RAIZ_DESPACHADOR}/scripts/traspasos.py checkpoint" in prompts[0]
    assert "FASE [--plan PLAN] [--findings HALLAZGOS]" in prompts[0]
    assert "plan aprobado" in prompts[0]
    assert not puntero.exists()
