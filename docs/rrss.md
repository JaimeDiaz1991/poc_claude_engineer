# Módulo RRSS opcional de la factoría (ARQ-213)

`scripts/rrss.py` genera calendarios técnicos y paquetes locales de borradores. No se importa desde el despachador, así que los tickets normales no cargan prompts, agentes ni recursos RRSS. Se activa solo desde una integración explícita con un perfil `enabled: true`.

## Frontera

- El producto entrega perfil de marca, pilares, fuentes HTTPS verificadas, estrategia y piezas editoriales aprobadas.
- La factoría valida el contrato, crea calendario CSV, prompts, subtítulos y un JSON local de borrador con el nombre histórico `buffer.json`. Ese archivo no es una solicitud compatible con la API de Buffer; un adaptador futuro debe traducirlo al contrato vigente de esa API.
- `metadata.json` conserva fuentes, fecha programada, aprobación obligatoria y clave de idempotencia sin cambiar el esquema anterior de `buffer.json`.
- La función `entregar()` es dry-run por defecto. Publicar requiere aprobación explícita, presupuesto finito y un adaptador `PublicadorRRSS` que deduplique por la clave determinista recibida; la factoría valida esa clave contra el borrador y la fecha. Solo devuelve el identificador remoto, no la respuesta sin filtrar del adaptador; las pruebas usan un publicador falso.
- Las credenciales no pertenecen al perfil, a la pieza ni a los artefactos. El adaptador de publicación las obtiene de su proveedor seguro fuera de esta configuración.
- No se trasladan descubrimiento de conciertos ni datos de negocio del producto.

## Contrato de entrada

Perfil: `project`, `enabled`, `style`, `weekdays`, `pillars`, `sources` y `approval_required`. Pieza: `project`, `id`, `title`, `caption`, `sources` y `shots`; cada plano contiene `seconds`, `prompt`, `overlay` y `sound`, con `still` opcional.

Los nombres de archivo existentes (`buffer.json`, `prompts.md`, `subtitulos.srt`, `calendario.csv` y, si hay imágenes, `motores.md`) se mantienen. `escribir_paquete()` permite reintentos idénticos y rechaza sustituir un borrador distinto.

## Verificación

```sh
python3 -m pytest -q -p no:cacheprovider tests/test_rrss.py
```

Las pruebas usan dos marcas ficticias, verifican aislamiento de fuentes, desactivación, aprobación, presupuesto, idempotencia y preservación de borradores. No realizan llamadas de red ni publicaciones.
