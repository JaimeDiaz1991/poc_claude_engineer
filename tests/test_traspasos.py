"""Contrato aislado y recuperable de contexto entre fases (ARQ-201)."""
import json
import subprocess

import pytest
from unittest import mock

from scripts.traspasos import AlmacenEjecuciones, ErrorRegistro, checkpoint


def evidencia(pendiente=()):
    return {"tests": [{"name": "suite del proyecto", "status": "not_run"}],
            "pending": list(pendiente)}


def escribir_evidencia(path, pendiente=()):
    path.write_text(json.dumps(evidencia(pendiente)))
    return path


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


def test_checkpoint_registra_revision_cambios_pruebas_y_pendientes(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", str(repo)], check=True, capture_output=True)
    (repo / "base.py").write_text("base\n")
    subprocess.run(["git", "-C", str(repo), "add", "base.py"], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=Test", "-c",
                    "user.email=test@example.invalid", "commit", "-m", "base"],
                   check=True, capture_output=True)
    (repo / "base.py").write_text("cambio\n")
    (repo / "nuevo.py").write_text("nuevo\n")
    (repo / "base.py").rename(repo / "renombrado.py")
    subprocess.run(["git", "-C", str(repo), "add", "--all"], check=True)

    almacen = AlmacenEjecuciones(tmp_path / "logs")
    registro = almacen.iniciar("ARQ-212", "ARQ-212-test", repo)
    evidencia = {"tests": [{"name": "tests/test_traspasos.py", "status": "passed"}],
                 "pending": ["revisión independiente"]}
    registro = almacen.guardar(registro, "planificada", plan="plan", evidencia=evidencia)

    assert len(registro["git_revision"]) in (40, 64)
    assert sorted(registro["changes"]) == ["base.py", "nuevo.py", "renombrado.py"]
    assert registro["tests"] == evidencia["tests"]
    assert registro["pending"] == evidencia["pending"]


def test_checkpoint_rechaza_credenciales_y_migra_estado_v1(tmp_path):
    almacen = AlmacenEjecuciones(tmp_path / "logs")
    registro = almacen.iniciar("ARQ-212", "ARQ-212-test", tmp_path)
    with pytest.raises(ErrorRegistro, match="credenciales"):
        almacen.guardar(registro, "planificada", plan="plan",
                        evidencia={"tests": [], "pending": ["token=abc123"]})

    estado_path = almacen.ruta("ARQ-212", registro["execution_id"]) / "estado.json"
    antiguo = json.loads(estado_path.read_text())
    antiguo["schema_version"] = 1
    for campo in ("git_revision", "changes", "tests", "pending"):
        antiguo.pop(campo)
    estado_path.write_text(json.dumps(antiguo))
    migrado = almacen.leer("ARQ-212", registro["execution_id"], "ARQ-212-test", tmp_path)
    assert migrado["schema_version"] == 2
    assert migrado["changes"] == migrado["tests"] == migrado["pending"] == []


def test_checkpoint_no_lee_artefactos_fuera_de_logs_ni_con_credenciales(tmp_path):
    almacen = AlmacenEjecuciones(tmp_path / "logs")
    registro = almacen.iniciar("ARQ-212", "ARQ-212-test", tmp_path)
    estado_path = almacen.ruta("ARQ-212", registro["execution_id"]) / "estado.json"
    plan_externo = tmp_path / "secreto.md"
    plan_externo.write_text("plan")
    with pytest.raises(ErrorRegistro, match="dentro de su ejecución"):
        checkpoint(estado_path, "planificada", plan_externo)

    plan = estado_path.parent / "plan.md"
    plan.write_text("password=privado")
    with pytest.raises(ErrorRegistro, match="credenciales"):
        checkpoint(estado_path, "planificada", plan)


def test_checkpoint_legacy_marca_evidencia_incompleta_y_exige_git_con_evidencia(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent.resolve()))
    almacen = AlmacenEjecuciones(tmp_path / "logs")
    registro = almacen.iniciar("ARQ-212", "ARQ-212-test", tmp_path)
    estado_path = almacen.ruta("ARQ-212", registro["execution_id"]) / "estado.json"
    plan = estado_path.parent / "plan.md"
    plan.write_text("plan")
    registro = checkpoint(estado_path, "planificada", plan)
    assert registro["tests"] == [{"name": "suite del proyecto", "status": "not_run"}]
    assert registro["pending"] == ["implementación", "pruebas", "revisión"]
    assert registro["git_snapshot_error"]
    evidence_path = escribir_evidencia(estado_path.parent / "evidencia.json")
    # La fase ya se confirmó; la API requiere la transición siguiente para probar modo estricto.
    registro["phase"] = "iniciada"
    (estado_path.parent / "estado.json").write_text(json.dumps(registro))
    with pytest.raises(ErrorRegistro, match="revisión o cambios de Git"):
        checkpoint(estado_path, "planificada", plan, evidence_path=evidence_path)


def test_flujo_claude_reanuda_desde_el_ultimo_checkpoint(tmp_path):
    import despachador as d

    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    (repo / "scripts" / "prompt-agente.md").write_text("ticket {clave}; resultado {resultado}")
    subprocess.run(["git", "init", str(repo)], check=True, capture_output=True)
    (repo / "scripts" / "prompt-agente.md").write_text("ticket {clave}; resultado {resultado}")
    subprocess.run(["git", "-C", str(repo), "add", "scripts/prompt-agente.md"], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=Test", "-c",
                    "user.email=test@example.invalid", "commit", "-m", "base"],
                   check=True, capture_output=True)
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
        checkpoint(estado_path, "planificada", plan, evidence_path=escribir_evidencia(
            estado_path.parent / "evidencia.json", ["programación", "pruebas", "revisión"]))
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
        checkpoint(estado_path, "implementada", evidence_path=escribir_evidencia(
            estado_path.parent / "evidencia.json", ["pruebas", "revisión"]))
        hallazgos = estado_path.parent / "hallazgos.md"
        hallazgos.write_text("APROBADO")
        checkpoint(estado_path, "revisada", findings_path=hallazgos,
                   evidence_path=escribir_evidencia(estado_path.parent / "evidencia.json", ["pruebas", "CI/PR"]))
        checkpoint(estado_path, "completada", evidence_path=escribir_evidencia(
            estado_path.parent / "evidencia.json", ["pruebas", "CI/PR"]))
        resultado.write_text(json.dumps({"resultado": "ok", "plan": "plan aprobado", "resumen": "hecho"}))
        return {"total_cost_usd": 0}

    with mock.patch.object(d, "LOGS", logs), mock.patch.object(d, "exigir_guardarrailes"), \
            mock.patch.object(d, "comentar_info"), mock.patch.object(d, "_ejecutar_motor", side_effect=completar):
        d.lanzar_agente(ticket, repo, resultado, logs / "segunda.log",
                        plantilla_path=repo / "scripts" / "prompt-agente.md")

    assert f"Fase confirmada: planificada" in prompts[0]
    assert f"{d.RAIZ_DESPACHADOR}/scripts/traspasos.py checkpoint" in prompts[0]
    assert "FASE [--plan PLAN] [--findings HALLAZGOS]" in prompts[0]
    assert "--evidence EVIDENCIA" in prompts[0]
    assert "revisión Git" in prompts[0]
    assert "plan aprobado" in prompts[0]
    assert not puntero.exists()
