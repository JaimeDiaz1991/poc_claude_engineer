# ARQ-59: init y doctor
1. `scripts/init-proyecto.py`: actualiza `config/proyecto.json`, copia plantillas (`plantillas/`) sin sobrescribir e imprime los pasos manuales.
2. `scripts/doctor.py`: comprobaciones de solo lectura con arreglo sugerido.
3. Tests en `tests/test_init_doctor.py` y sección en el README.

Decisión: transiciones, secretos y ruleset no se crean automáticamente (jira-cli no crea transiciones; el resto cambia GitHub): se dan instrucciones y `doctor` los verifica.
