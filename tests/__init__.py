import os
import tempfile

# ARQ-164/ARQ-292: antes de importar el despachador, con pytest o con unittest: nunca los logs reales
os.environ["DESPACHADOR_LOGS"] = tempfile.mkdtemp(prefix="despachador-logs-")
