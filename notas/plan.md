# ARQ-58: mover el conversor a examples/conversor-temperaturas/

1. `git mv` de src/, web/, web-pyodide/, tests-js/, wrangler.jsonc, package.json, sus dos tests y sus scripts.
2. Opción genérica `cloudflare.carpeta` en config/proyecto.json: publicar.yml monta y despliega desde ella.
3. pytest.ini limita la raíz al motor; ci.yml prueba aparte cada examples/*/ dentro del mismo check `tests`.
4. README propio, proyecto.json de ejemplo y documentación.

Despliegue: mismo worker y URL. La VERSION raíz sigue igual; la de web/sw.js no sube porque web/ no cambia.
