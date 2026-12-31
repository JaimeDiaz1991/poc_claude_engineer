"""ARQ-96: clasificación de riesgo de un PR y decisión de quién lo fusiona. Puro, sin red.

Las rutas de riesgo alto de aquí son fijas: config/proyecto.json solo puede añadir más."""
from fnmatch import fnmatchcase

NIVELES = ("bajo", "medio", "alto", "reservado")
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


# ARQ-321: con `fusion_automatica`, esto es lo único (además de las comprobaciones) que espera a una persona
RUTAS_RESERVADAS = {
    "GitHub y configuración de agentes": (".github/*", ".claude/*", ".codex/*", ".opencode/*", "opencode.json"),
    "reglas, misión e instrucciones": ("factory_rules.md", "mission.md", "docs/misiones/*", "config/*",
                                       "claude.md", "*/claude.md", "agents.md", "*/agents.md"),
    "secretos o permisos": RUTAS_ALTAS["secretos o permisos"] + ("*permiso*", "*permission*"),
    "la propia puerta": ("scripts/riesgo.py", "tests/test_riesgo*", "tests/test_puerta*", "scripts/validador.py",
                         "tests/test_validador*", "scripts/config_proyecto.py",
                         "scripts/despachador.py", "scripts/revision_opencode.py", "scripts/revisar_claude.py", "scripts/acciones_oficina.py",
                         "scripts/alta_proyecto.py")
                        + RUTAS_ALTAS["puerta de CI o publicación"],
    "dinero": ("*gasto*", "*tarifa*", "*tope*", "*coste*", "*presupuesto*", "*sacos*",
               "scripts/config_despachador.py"),
    "publicación en redes": ("*rrss*", "*redaccion*", "*instagram*"),
    "dependencias": RUTAS_ALTAS["dependencias"] + ("*yarn.lock", "*pnpm-lock.yaml", "*poetry.lock", "*pipfile*"),
    "migraciones o borrado de datos": RUTAS_ALTAS["datos de usuario o migraciones"]
                                      + ("*borra*", "*purga*", "*delete*"),
}
# Aquí el borrado no se ve en el nombre: quitar líneas o el fichero es borrar datos
RUTAS_DATOS = ("data/*", "*/data/*", "datos/*", "*.csv", "*.jsonl", "*.db", "*.sqlite*")


def _tocados(ficheros, patrones) -> list[str]:
    return [r for r, _ in ficheros if any(fnmatchcase(r.lower(), p.lower()) for p in patrones)]


def _lineas(ficheros) -> int:
    return sum(max(n, 0) for r, n in ficheros if not r.startswith("notas/"))


def _aprobado(veredicto: str) -> bool:
    texto = (veredicto or "").upper().replace("_", " ")
    return ("CAMBIOS NECESARIOS" not in texto and "RECHAZ" not in texto
            and texto.lstrip(" *#_").startswith("APROBADO"))


def reservados(ficheros, politica=None) -> list[str]:
    """Reglas reservadas que toca el diff. `rutas_riesgo_alto` del proyecto también reserva."""
    politica = politica or {}
    extra = politica.get("rutas_altas", ())
    reglas = [f"reservado ({motivo}): {', '.join(t[:3])}"
              for motivo, patrones in {**RUTAS_RESERVADAS, "rutas del proyecto": extra}.items()
              if (t := _tocados(ficheros, patrones))]
    datos = _tocados(ficheros, RUTAS_DATOS)
    if (borrados := politica.get("borrados")) is not None:  # sin ese dato, cualquier cambio cuenta
        datos = [r for r in datos if r in borrados]
    if datos:
        reglas.append(f"reservado (borrado de datos): {', '.join(datos[:3])}")
    return reglas


def impedimentos(ficheros, veredicto="", validado=False, politica=None) -> list[str]:
    """Lo que impide usar el permiso de fusión automática. Los checks los exige la puerta de fusión."""
    faltan = []
    if not ficheros:
        faltan.append("no se pudo leer el diff")
    elif _lineas(ficheros) > (politica or {}).get("max_lineas_medio", 600):
        faltan.append(f"diff muy grande ({_lineas(ficheros)} líneas)")
    if not _aprobado(veredicto):
        faltan.append("el revisor interno no ha aprobado este cambio")
    if not validado:
        faltan.append("sin validación de aceptación «ok»")
    return faltan


def parsear_numstat(salida: str) -> list[tuple[str, int]]:
    """Salida de `git diff --numstat --no-renames -z` → [(ruta, líneas)]; -1 si es binario."""
    ficheros = []
    for trozo in salida.split("\0"):
        partes = trozo.strip("\n").split("\t", 2)
        if len(partes) == 3:
            mas, menos, ruta = partes
            ficheros.append((ruta, int(mas) + int(menos) if mas.isdigit() and menos.isdigit() else -1))
    return ficheros


def parsear_borrados(salida: str) -> set[str]:
    """Rutas de la misma salida que quitan líneas; un binario («-») cuenta, no se puede saber."""
    partes = (trozo.strip("\n").split("\t", 2) for trozo in salida.split("\0"))
    return {p[2] for p in partes if len(p) == 3 and p[1] != "0"}


def clasificar(ficheros, talla="", validacion=None, veredicto="", politica=None) -> tuple[str, list[str]]:
    """(nivel, motivos). `ficheros` = [(ruta, líneas)]; `validacion`: «ok», «fallo», «error», «sin_comprobar» o None."""
    politica = politica or {}
    if not ficheros:
        return "alto", ["no se pudo leer el diff"]
    altos, medios = [], []
    codigo = [(r, n) for r, n in ficheros if not r.startswith("notas/")]
    for motivo, patrones in {**RUTAS_ALTAS, "rutas del proyecto": politica.get("rutas_altas", ())}.items():
        tocados = _tocados(ficheros, patrones)
        if tocados:
            altos.append(f"{motivo}: {', '.join(tocados[:3])}")
    lineas = _lineas(ficheros)
    if lineas > politica.get("max_lineas_medio", 600):
        altos.append(f"diff muy grande ({lineas} líneas)")
    elif lineas > politica.get("max_lineas_bajo", 150):
        medios.append(f"diff de {lineas} líneas")
    if any(n < 0 for _, n in codigo):
        medios.append("ficheros binarios")
    if talla not in ("XS", "S"):
        medios.append(f"talla {talla or 'desconocida'}")
    if validacion in ("fallo", "error", "sin_comprobar"):
        altos.append(f"validación de aceptación: {validacion}")
    texto = (veredicto or "").upper().replace("_", " ")
    if "CAMBIOS NECESARIOS" in texto or "RECHAZ" in texto:
        altos.append("el revisor no aprueba")
    elif not _aprobado(veredicto):
        medios.append("sin veredicto de aprobación del revisor")
    if politica.get("fusion_automatica") and (reglas := reservados(ficheros, politica)):
        return "reservado", reglas + altos + medios
    if altos:
        return "alto", altos + medios
    if medios:
        return "medio", medios
    return "bajo", ["cambio pequeño sin rutas sensibles"]


def decidir(nivel: str, autonomia: int, validado: bool, faltan=None) -> tuple[bool, str]:
    """(¿se fusiona solo?, motivo). Los E2E van en el check `tests`, que la puerta de fusión ya exige."""
    if nivel == "reservado":
        return False, "ruta reservada: siempre lo fusiona una persona"
    if faltan is not None and nivel != "bajo":  # ARQ-321: proyecto con `fusion_automatica`
        if autonomia < 2:
            return False, f"autonomía {autonomia}: lo fusiona una persona"
        if faltan:
            return False, f"permiso de fusión automática sin cumplir: {'; '.join(faltan)}"
        return True, (f"permiso de fusión automática: riesgo {nivel} no reservado, revisor interno y validación "
                      "ok; el despachador fusiona solo con `tests` y `revision-claude` en verde")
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
