# ADR-291: motor «auto» y veto a Claude

- Estado: aceptada

## Contexto
Con un solo motor activo la factoría se para al agotar el límite de Claude; Jaime pide que siga 24/7 y poder vetar Claude.

## Decisión
`auto` no es un motor ni tiene contrato: el despachador elige en cada ticket el primero disponible de `motores_auto` y fija `DESPACHADOR_MOTOR` con el real. El motor de un ticket empezado se guarda en `logs/motor-ticket/`, con `logs/consumo.jsonl` de respaldo. El veto es un fichero (`logs/veto-claude`) comprobado antes de cada lanzamiento de Claude y que el despachador nunca borra.

## Consecuencias
Un ticket fijado a un motor no disponible espera. El enrutado por coste ya existente (ARQ-253) sí se aplica en auto, solo entre motores disponibles y en tickets sin empezar; lo que queda fuera de alcance es añadir una elección nueva por coste.
