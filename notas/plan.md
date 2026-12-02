# Plan CONV-9: instalar dependencias npm antes de npm test

## Objetivo
En `verificar()` de `scripts/despachador.py`, ejecutar `npm ci` (si existe `package-lock.json`) antes de `npm test`, para que funcione en worktrees recién creados sin `node_modules`.

## Pasos
1. Escribir primero los tests en `tests/test_despachador.py` (ver abajo) y comprobar que fallan.
2. En `verificar()` (línea ~562), dentro del `if package.json existe`: si `(ruta / "package-lock.json").exists()`, llamar `sh("npm", "ci", cwd=ruta, timeout=900)` antes de `sh("npm", "test", ...)`.
3. Sin lockfile: no ejecutar `npm ci` (falla sin lock); se mantiene solo `npm test`. Decisión a confirmar, ver dudas.
4. Ejecutar `python3 -m pytest -q` completo.

## Tests
Usar un directorio temporal y `mock.patch.object(d, "sh", ...)` que registre las llamadas. Simular git status vacío y `rev-list` distinto de "0" (ver el patrón `sh_falso` en torno a la línea 360).
- Con `package.json` y `package-lock.json`: las llamadas incluyen `npm ci` y luego `npm test`, en ese orden, después de pytest.
- Con `package.json` sin lock: solo `npm test`, sin `npm ci`.
- Sin `package.json`: ni `npm ci` ni `npm test`.
- Si `npm ci` falla (excepción), `npm test` no se ejecuta y la excepción se propaga.

## Riesgos y dudas
- `npm ci` borra `node_modules` y exige lock sincronizado con `package.json`. Esto es correcto para CI y worktrees nuevos.
- Sin lockfile no se instala nada, así que `npm test` puede seguir fallando. Alternativa: usar `npm install`. Se propone no hacerlo, para no modificar el árbol de trabajo y ensuciar el repo.
- El timeout de 900 s puede quedarse corto en instalaciones grandes. Es aceptable por ahora.
- Los comandos de `sh` se mockean, así que no hay prueba real con npm. BOLO la tendrá cuando BOLO-3 añada `package.json`.
