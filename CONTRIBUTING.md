# Contribuir

Las normas de trabajo (ticket, rama, tests, PR) están en la [guía de usuario](USER_GUIDE.md#cómo-contribuir). Aquí solo lo imprescindible para que tu PR pase.

```sh
python3 -m pip install -r requirements-dev.txt
python3 -m pytest -q                           # incluye la comprobación de la documentación
python3 scripts/documentacion.py impacto       # qué documentos afecta tu rama
python3 scripts/documentacion.py generar       # regenera diagramas e inventario si hace falta
```

Un cambio está terminado cuando su documentación también lo está, en el mismo PR. Si no hace falta tocarla, dilo en un commit:

```
Docs: no aplica — refactor interno sin cambio de comportamiento
```

Qué se considera un cambio documentable y cómo añadir un agente, un motor o un workflow: [documentación viva](docs/documentacion-viva.md) y [extender la factoría](docs/arquitectura/extender.md).
