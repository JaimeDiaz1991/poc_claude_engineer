# ADR-392: Importador de Jira a GitHub Issues

## Contexto

Hay que migrar un archivo JSON de Jira (shards gzip con manifest SHA-256) a trackers privados de GitHub. Parte de las issues ya existe, este repo es público y Jira sigue siendo el proveedor activo.

## Decisión

- Script Python con biblioteca estándar; API REST de GitHub tras un transporte inyectable; token leído de una variable de entorno.
- Dry-run por defecto. La aplicación exige `--apply`, confirmar el repositorio y una configuración que ya no declare `jira` como proveedor activo.
- Identidad por origen (sitio, id, clave), compatible con el marcador `factory-work-item:v1` existente; el sitio va en los metadatos. El marcador en GitHub manda sobre el mapping local, que es caché persistente con el formato `schema_version: 1`.
- Las issues existentes no se reescriben ni se recrean; las diferencias se informan.
- Los finalizados sin dependientes abiertos y el historial quedan en el archivo de origen.
- Configuración del importador en un fichero externo, con repositorio de issues por proyecto distinto del de código.

## Alternativas descartadas

- Importador nativo o herramientas de terceros: no respetan el marcador ni el mapping existentes y añaden dependencias o servicios.
- `gh` como transporte: añade un binario obligatorio y complica probar los límites de peticiones.
- GitHub App: acopla la herramienta a una instalación concreta.
- Reconciliar con la API de búsqueda: su índice va con retraso y permitiría duplicados.

## Consecuencias

Cada ejecución lista todas las issues del destino. Cambiar el formato del marcador o del mapping exige migrar lo ya importado. Las relaciones se conservan como referencias y metadatos, no como subissues o dependencias nativas.
