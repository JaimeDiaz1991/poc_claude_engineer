# Extender la factoría

Cómo añadir una pieza sin tocar el núcleo más de lo necesario y sin dejar documentación atrás.

```mermaid
flowchart LR
    idea["Idea"] --> poc["PoC con métrica y tope"]
    poc --> dec{"Decisión registrada"}
    dec -->|adoptar| pieza["Añadir la pieza"]
    dec -->|"ajustar o descartar"| fin["Fin"]
    pieza --> gen["documentacion.py generar"]
    gen --> imp["documentacion.py impacto"]
    imp --> pr["PR: código, tests y docs"]
```

Las herramientas, skills y modelos nuevos pasan antes por el [laboratorio de innovación](../laboratorio-innovacion.md).

| Quiero añadir… | Dónde | Después |
|---|---|---|
| **Un proyecto** | `python3 scripts/init-proyecto.py`, luego `doctor.py` | Nada en el núcleo. [Guía](../adoptar-en-un-proyecto.md) |
| **Un agente** | `.claude/agents/<nombre>.md` con `description` y `tools` | `python3 scripts/sincronizar-agentes.py` lo lleva a opencode. Explica su papel en [agentes y contexto](agentes-y-contexto.md) |
| **Una skill** | `.claude/skills/<nombre>/` y su entrada en el *lock* | Revisión manual obligatoria. [Política](../skills.md) |
| **Un motor** | Ver abajo | [Motores](motores-y-recuperacion.md) y su [tarifa](../costes.md#modelo-económico) |
| **Una fase o puerta** | Función propia en `scripts/`, llamada desde `procesar_ticket` o `publicar` | [Flujo](../flujo-de-trabajo.md); un ADR si cambia un contrato |
| **Un bloque de prompt por producto** | `<!-- BLOQUE:nombre -->` en `scripts/prompt-agente.md` y `bloques` en el proyecto | [Contrato](../config-proyecto.md#prompt-neutral-de-la-factoría) |
| **Un workflow** | `.github/workflows/`, acciones fijadas por SHA | [Seguridad](../seguridad.md) |

En todos los casos: `python3 scripts/documentacion.py generar`. El inventario recoge la pieza nueva y el CI falla si se te olvida.

## Un motor nuevo

1. Declara su `ContratoMotor` en `CONTRATOS` ([`motores.py`](../../scripts/motores.py)): tallas, política de coste y nombre del adaptador. Un coste `desconocido` no pasa el *preflight*.
2. Implementa `diagnosticar()` y `ejecutar()`, y regístralo en `ADAPTADORES_EJECUCION`. [`motor_codex.py`](../../scripts/motor_codex.py) es el ejemplo más completo.
3. Quita las credenciales del entorno del proceso hijo y limita la escritura al worktree.
4. Añade su tarifa en `config/tarifas.json`, o declara que el coste no se conoce.
5. Cubre el contrato en `tests/test_contrato_motores.py`.
6. El diagrama de arquitectura tiene sitio para tres motores: con un cuarto, el generador se detiene y te pide ampliar `diagramas.arquitectura()`.
