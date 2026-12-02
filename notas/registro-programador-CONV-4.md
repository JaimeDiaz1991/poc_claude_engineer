# Registro del programador: CONV-4 (escala Rankine)

- Tests primero: Python (`tests/test_temperatura.py`) y JS (`tests-js/*.test.js`); fallaron antes de implementar.
- Python (`src/temperatura.py`) y JS (`web/temperatura.js`): `CERO_ABSOLUTO["R"] = 0`, alias "r"/"rankine",
  6 fórmulas nuevas copiadas literalmente del plan (sin `* 1.8`).
- Decisión: "°R"/"ºR" NO son alias (siguen en la lista de unidades desconocidas en ambos lenguajes).
- Paridad: 64 filas nuevas en `PARIDAD_PYTHON`, generadas con `repr()` de Python (script ad hoc, no guardado).
- Web: símbolo "°R" en `web/formato.js`, opción «Rankine (°R)» en «De» y «A», descripción en index.html y manifest.
- Service worker: VERSION "v2" -> "v3" y `npm run sellar-sw`. VERSION de la raíz sin tocar.
- Resultado: `python3 -m pytest -q` 30 passed; `npm test` 63 pass, 0 fail.
- Ida y vuelta en los límites (riesgo 2 del plan): no hizo falta ninguna excepción, todo exacto.
