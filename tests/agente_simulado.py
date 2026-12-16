"""Traspasos del agente simulado en las pruebas del despachador."""
import json


def completar_fases(d, clave, texto="Plan de prueba"):
    carpeta = d.traspasos.AlmacenEjecuciones(d.LOGS).raiz / clave
    puntero = json.loads((carpeta / "incompleta.json").read_text())
    estado = carpeta / puntero["execution_id"] / "estado.json"
    plan = estado.parent / "plan.md"
    plan.write_text(texto)
    d.traspasos.checkpoint(estado, "planificada", plan)
    d.traspasos.checkpoint(estado, "implementada")
    hallazgos = estado.parent / "hallazgos.md"
    hallazgos.write_text("APROBADO")
    d.traspasos.checkpoint(estado, "revisada", findings_path=hallazgos)
    d.traspasos.checkpoint(estado, "completada")
