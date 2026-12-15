# ARQ-185: Optimizar selectores de idioma

1. **Test (tests/test_conversor_temperaturas.py):** Escribir un test unitario para verificar el comportamiento actual de los selectores de idioma en `examples/conversor-temperaturas/index.js`. (Usar skill `python-testing`).
2. **Code (src/examples/conversor-temperaturas/index.js):** Implementar la optimización de los selectores de idioma, haciendo que sean más pequeños sin alterar la funcionalidad.
3. **Verification:** Ejecutar `python3 -m pytest -q` y `npm test` (si aplica) para verificar la cobertura y el funcionamiento.
4. **Correction Loop:** Si los tests fallan, corregir el código en `examples/conversor-temperaturas/index.js` y re-ejecutar (máx. 3 intentos).
5. **Review:** Mover el ticket a `In Review` y solicitar revisión.

Límites: El foco es la optimización del tamaño, no la funcionalidad lingüística. Se debe mantener la paridad funcional.