"""ARQ-96: clasificación de riesgo de un PR y decisión de quién lo fusiona. Puro, sin red.

Las rutas de riesgo alto de aquí son fijas: config/proyecto.json solo puede añadir más."""
from fnmatch import fnmatchcase

NIVELES = ("bajo", "medio", "alto")
ETIQUETA_HUMANO = "revision-humana"
# fnmatch: «*» también cruza «/»; se comparan en minúsculas
RUTAS_ALTAS = {
    "workflows o configuración de GitHub": (".github/*",),
    "despachador o motor": ("scripts/*",),
    "guía o configuración de la factoría": (
        "factory_rules.md", "mission.md", "docs/misiones/*", "config/*", "claude.md", "agents.md",
        ".claude/*", ".opencode/*", "opencode.json"),
    "secretos o permisos": ("*.env", "*.env.*", ".env*", "*/.env*", "*secret*", "*secreto*", "*credential*",
                            "*.pem", "*.key"),
    "datos de usuario o migraciones": ("*migra*", "*.sql", "*storage*", "*almacen*"),
    "dependencias": ("*package.json", "*package-lock.json", "*requirements*.txt", "*pyproject.toml", "*uv.lock"),
    "puerta de CI o publicación": ("*conftest.py", "*pytest.ini", "*tox.ini", "*setup.cfg", "*wrangler.*",
                                   "*publicar.sh", "*publish.sh"),
}


def parsear_numstat(salida: str) -> list[tuple[str, int]]:
    """Salida de `git diff --numstat --no-renames -z` → [(ruta, líneas)]; -1 si es binario."""
    ficheros = []
    for trozo in salida.split("\0"):
        partes = trozo.strip("\n").split("\t", 2)
        if len(partes) == 3:
            mas, menos, ruta = partes
            ficheros.append((ruta, int(mas) + int(menos) if mas.isdigit() and menos.isdigit() else -1))
    return ficheros


def clasificar(ficheros, talla="", validacion=None, veredicto="", politica=None) -> tuple[str, list[str]]:
    """(nivel, motivos). `ficheros` = [(ruta, líneas)]; `validacion`: «ok», «fallo», «error» o None."""
    politica = politica or {}
    if not ficheros:
        return "alto", ["no se pudo leer el diff"]
    altos, medios = [], []
    codigo = [(r, n) for r, n in ficheros if not r.startswith("notas/")]
    for motivo, patrones in {**RUTAS_ALTAS, "rutas del proyecto": politica.get("rutas_altas", ())}.items():
        tocados = [r for r, _ in ficheros if any(fnmatchcase(r.lower(), p.lower()) for p in patrones)]
        if tocados:
            altos.append(f"{motivo}: {', '.join(tocados[:3])}")
    lineas = sum(max(n, 0) for _, n in codigo)
    if lineas > politica.get("max_lineas_medio", 600):
        altos.append(f"diff muy grande ({lineas} líneas)")
    elif lineas > politica.get("max_lineas_bajo", 150):
        medios.append(f"diff de {lineas} líneas")
    if any(n < 0 for _, n in codigo):
        medios.append("ficheros binarios")
    if talla not in ("XS", "S"):
        medios.append(f"talla {talla or 'desconocida'}")
    if validacion in ("fallo", "error"):
        altos.append(f"validación de aceptación: {validacion}")
    texto = (veredicto or "").upper().replace("_", " ")
    if "CAMBIOS NECESARIOS" in texto or "RECHAZ" in texto:
        altos.append("el revisor no aprueba")
    elif not texto.lstrip(" *#_").startswith("APROBADO"):
        medios.append("sin veredicto de aprobación del revisor")
    if altos:
        return "alto", altos + medios
    if medios:
        return "medio", medios
    return "bajo", ["cambio pequeño sin rutas sensibles"]


def decidir(nivel: str, autonomia: int, validado: bool) -> tuple[bool, str]:
    """(¿se fusiona solo?, motivo). Los E2E van en el check `tests`, que la puerta de fusión ya exige."""
    if nivel == "alto":
        return False, "riesgo alto: siempre lo fusiona una persona"
    if autonomia < 2:
        return False, f"autonomía {autonomia}: lo fusiona una persona"
    if nivel == "bajo":
        return True, "riesgo bajo"
    if autonomia < 3:
        return False, "riesgo medio con autonomía 2: solo se fusiona solo el riesgo bajo"
    if validado:
        return True, "riesgo medio con validación superada (y E2E exigidos por la puerta)"
    return False, "riesgo medio sin validación de aceptación"
