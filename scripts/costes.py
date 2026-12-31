"""Presupuesto y coste real por ticket (ARQ-30).

De cada ejecución del agente se guarda su coste en USD-eq y sus tokens en una propiedad de la
incidencia de Jira (`consumo-agentes`), y de ahí se rellenan los campos numéricos que existan.
Los totales son siempre la suma de las ejecuciones (indexadas por el nombre del log), así que
repetir una escritura no duplica nada.

Los euros son imputados: reparten la cuota fija de Claude Pro, no son un gasto adicional.
No importa el despachador: la función `api` de Jira se recibe como parámetro.
"""
from __future__ import annotations

import json
import math
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, Iterable, Mapping, Optional

PROPIEDAD = "consumo-agentes"
# Nombres de los campos numéricos en Jira (se localizan por nombre; sus IDs no van en el repo)
CAMPO_PRESUPUESTO = "Presupuesto (EUR)"
CAMPO_COSTE = "Coste real (EUR)"
CAMPO_CUOTA = "Cuota real (%)"
CAMPO_TOKENS = "Tokens"
# nombre propio -> nombre en `modelUsage`
TIPOS_TOKENS = {"entrada": "inputTokens", "salida": "outputTokens",
                "cache_lectura": "cacheReadInputTokens", "cache_creacion": "cacheCreationInputTokens"}
SEMANAS_POR_MES = 365.25 / 84


# --- Conversión ----------------------------------------------------------------------------
@dataclass(frozen=True)
class Factores:
    pro_eur_mes: float = 18.0          # cuota mensual de Claude Pro, sin IVA
    iva: float = 21.0                  # %
    capacidad_semanal: float = 120.0   # USD-eq que da la cuota de una semana

    @property
    def eur_semana(self) -> float:
        return self.pro_eur_mes * (1 + self.iva / 100) / SEMANAS_POR_MES


def factores_desde_env(env: Mapping[str, str]) -> Factores:
    """DESPACHADOR_PRO_EUR_MES, DESPACHADOR_IVA y DESPACHADOR_CAPACIDAD_SEMANAL (admiten coma)."""
    def num(clave: str, defecto: float, positivo: bool = False) -> float:
        texto = (env.get(clave) or "").strip().replace(",", ".")
        if not texto:
            return defecto
        try:
            valor = float(texto)
        except ValueError:
            raise ValueError(f"{clave}: «{texto}» no es un número") from None
        if not math.isfinite(valor) or valor < 0 or (positivo and valor == 0):
            raise ValueError(f"{clave}: debe ser {'mayor que 0' if positivo else '0 o más'}, no {texto}")
        return valor

    return Factores(num("DESPACHADOR_PRO_EUR_MES", Factores.pro_eur_mes),
                    num("DESPACHADOR_IVA", Factores.iva),
                    num("DESPACHADOR_CAPACIDAD_SEMANAL", Factores.capacidad_semanal, positivo=True))


def a_eur(usd: float, f: Factores) -> float:
    return usd * f.eur_semana / f.capacidad_semanal


def a_cuota(usd: float, f: Factores) -> float:
    """% de la cuota semanal."""
    return usd / f.capacidad_semanal * 100


def presupuesto_de(talla, f: Factores) -> dict:
    """Presupuesto de un ticket a partir de su talla: previsto = coste medio, tope = tope."""
    return {"talla": talla.nombre, "previsto_usd": talla.coste_medio, "tope_usd": talla.tope,
            "previsto_eur": round(a_eur(talla.coste_medio, f), 6), "tope_eur": round(a_eur(talla.tope, f), 6),
            "factores": asdict(f)}


def texto_coste(usd: float, talla, factores: Optional[Factores] = None,
                env: Mapping[str, str] = os.environ) -> str:
    """Añadido para el comentario de resultado. Nunca lanza: si algo va mal, cadena vacía."""
    try:
        f = factores or factores_desde_env(env)
        return (f" ≈ {a_eur(usd, f):.4f} EUR, {a_cuota(usd, f):.2f} % de la cuota semanal; "
                f"tope de la talla {a_eur(talla.tope, f):.4f} EUR")
    except Exception:
        return ""


# --- Lectura de una ejecución --------------------------------------------------------------
def _numero(valor) -> Optional[float]:
    valido = isinstance(valor, (int, float)) and not isinstance(valor, bool)
    return float(valor) if valido and math.isfinite(valor) and valor >= 0 else None


def _salida_final(texto: str) -> Optional[dict]:
    """El último objeto JSON de resultado del log (puede haber avisos antes). Los objetos internos
    de un JSON truncado se descartan porque no tienen ni coste total ni `modelUsage`."""
    decodificador, encontrado, i = json.JSONDecoder(), None, texto.find("{")
    while i >= 0:
        try:
            objeto, fin = decodificador.raw_decode(texto, i)
        except json.JSONDecodeError:
            i = texto.find("{", i + 1)
            continue
        if isinstance(objeto, dict) and ("total_cost_usd" in objeto or "modelUsage" in objeto):
            encontrado = objeto
        i = texto.find("{", fin)
    return encontrado


def ejecucion_desde_log(ruta: Path) -> dict:
    """{id, usd, tokens, estado} de un log de `claude -p --output-format json`. Sin datos fiables:
    estado «sin-dato» y usd None (no es lo mismo que un coste 0). No copia nada más del log."""
    sin_dato = {"id": ruta.stem, "usd": None, "tokens": None, "estado": "sin-dato"}
    try:
        salida = _salida_final(ruta.read_text(errors="replace"))
    except OSError:
        return sin_dato
    if salida is None:
        return sin_dato
    modelos = [m for m in (salida.get("modelUsage") or {}).values() if isinstance(m, dict)]
    usd = _numero(salida.get("total_cost_usd"))
    if usd is None:
        costes = [x for x in (_numero(m.get("costUSD")) for m in modelos) if x is not None]
        if not costes:
            return sin_dato
        usd = sum(costes)
    # `usage` se queda muy corto (no cuenta los subagentes): se suman todos los de `modelUsage`
    tokens = {nombre: int(sum(_numero(m.get(origen)) or 0 for m in modelos))
              for nombre, origen in TIPOS_TOKENS.items()}
    if salida.get("api_error") == "usage_limit_reached":
        estado = "limite"
    elif salida.get("is_error") or salida.get("subtype", "success") != "success":
        estado = "error"
    else:
        estado = "ok"
    return {"id": ruta.stem, "usd": round(usd, 6), "tokens": tokens, "estado": estado}


# --- Registro de un ticket -----------------------------------------------------------------
def registro_vacio() -> dict:
    return {"version": 1, "presupuesto": None, "ejecuciones": {}}


def fusionar(registro: dict, ejecuciones: Iterable[dict]) -> dict:
    """Copia del registro con las ejecuciones añadidas por id. «sin-dato» nunca pisa datos."""
    todas = dict(registro.get("ejecuciones") or {})
    for e in ejecuciones:
        nueva = {k: v for k, v in e.items() if k != "id"}
        anterior = todas.get(e["id"])
        if anterior is None or nueva["usd"] is not None or anterior.get("usd") is None:
            todas[e["id"]] = nueva
    return {**registro, "ejecuciones": todas}


def fijar_presupuesto(registro: dict, presupuesto: dict) -> dict:
    """El presupuesto se fija una sola vez."""
    return registro if registro.get("presupuesto") else {**registro, "presupuesto": presupuesto}


def factores_de(registro: dict, actuales: Optional[Factores]) -> Optional[Factores]:
    """Los factores congelados con el presupuesto; sin presupuesto, los actuales."""
    guardados = (registro.get("presupuesto") or {}).get("factores")
    return Factores(**guardados) if guardados else actuales


def totales(registro: dict) -> dict:
    todas = list((registro.get("ejecuciones") or {}).values())
    con_dato = [e for e in todas if e.get("usd") is not None]
    return {"ejecuciones": len(todas), "sin_dato": len(todas) - len(con_dato),
            "usd": round(sum(e["usd"] for e in con_dato), 6),
            "tokens": sum(sum((e.get("tokens") or {}).values()) for e in con_dato)}


def _epica(issue: dict) -> Optional[str]:
    """La épica es el `parent` directo de tipo Epic; cualquier otro padre no cuenta."""
    padre = (issue.get("fields") or {}).get("parent") or {}
    tipo = ((padre.get("fields") or {}).get("issuetype") or {}).get("name")
    return padre.get("key") if tipo == "Epic" else None


def sumas_por_epica(tickets: Iterable[tuple], actuales: Factores) -> dict:
    """Agrega pares (issue de Jira, registro) por épica; los tickets sin épica van bajo None.
    Cada ticket se convierte a EUR con los factores congelados en su presupuesto. Un ticket sin
    ningún dato se cuenta en `sin_dato`, no como coste 0 conocido."""
    sumas: dict = {}
    for issue, registro in tickets:
        s = sumas.setdefault(_epica(issue), {"tickets": 0, "sin_dato": 0, "usd": 0.0, "eur": 0.0, "tokens": 0})
        t = totales(registro)
        s["tickets"] += 1
        s["sin_dato"] += t["ejecuciones"] == t["sin_dato"]
        s["usd"] = round(s["usd"] + t["usd"], 6)
        s["eur"] = round(s["eur"] + round(a_eur(t["usd"], factores_de(registro, actuales)), 6), 6)
        s["tokens"] += t["tokens"]
    return sumas


# --- Jira ----------------------------------------------------------------------------------
def _leer_registro(clave: str, api: Callable) -> dict:
    """Solo un 404 significa «todavía no hay registro»; lo demás se propaga para no pisarlo."""
    try:
        valor = api("GET", f"/rest/api/3/issue/{clave}/properties/{PROPIEDAD}")["value"]
    except Exception as e:
        if getattr(e, "code", None) == 404:
            return registro_vacio()
        raise
    if not isinstance(valor, dict) or not isinstance(valor.get("ejecuciones"), dict):
        raise ValueError(f"la propiedad {PROPIEDAD} no tiene el formato esperado")
    return valor


def _escribir_campos(clave: str, api: Callable, registro: dict, f: Factores, log: Callable) -> int:
    """Devuelve cuántos campos se han escrito."""
    valores = {}
    presupuesto = registro.get("presupuesto")
    if presupuesto:
        valores[CAMPO_PRESUPUESTO] = presupuesto["previsto_eur"]
    t = totales(registro)
    if t["ejecuciones"] > t["sin_dato"]:  # sin ningún dato no se escribe un 0 engañoso
        valores[CAMPO_COSTE] = round(a_eur(t["usd"], f), 6)
        valores[CAMPO_CUOTA] = round(a_cuota(t["usd"], f), 4)
        valores[CAMPO_TOKENS] = t["tokens"]
    if not valores:
        return 0

    ruta = f"/rest/api/3/issue/{clave}"
    meta = api("GET", f"{ruta}/editmeta")["fields"]
    ids = {(datos.get("name") or ""): ident for ident, datos in meta.items()}
    faltan = [n for n in valores if n not in ids]
    if faltan:
        log(f"Costes {clave}: no existen estos campos en Jira: {', '.join(faltan)}")
    cambios = {ids[n]: v for n, v in valores.items() if n in ids}
    nombres = {ids[n]: n for n in valores if n in ids}

    id_presupuesto = ids.get(CAMPO_PRESUPUESTO)
    if id_presupuesto in cambios:  # si ya tiene valor (o no se puede saber), no se toca
        try:
            actual = api("GET", ruta, params={"fields": id_presupuesto})["fields"].get(id_presupuesto)
        except Exception as e:
            log(f"Costes {clave}: no pude leer «{CAMPO_PRESUPUESTO}»: {e}")
            actual = "desconocido"
        if actual is not None:
            del cambios[id_presupuesto]
    if not cambios:
        return 0

    try:
        api("PUT", ruta, {"fields": cambios})
        return len(cambios)
    except Exception:  # uno por uno, para que un campo problemático no impida los demás
        escritos = 0
        for ident, valor in cambios.items():
            try:
                api("PUT", ruta, {"fields": {ident: valor}})
                escritos += 1
            except Exception as e:
                log(f"Costes {clave}: no pude escribir «{nombres[ident]}»: {e}")
        return escritos


def registrar(clave: str, api: Callable, *, ejecuciones: Iterable[dict] = (), talla=None,
              env: Mapping[str, str] = os.environ, log: Callable = print,
              sin_campos: Optional[list] = None) -> Optional[dict]:
    """Añade ejecuciones y/o fija el presupuesto (con `talla`) de un ticket. Nunca lanza.
    Devuelve el registro guardado, o None si no se pudo guardar. Si se guarda pero no se escribe
    ningún campo, añade la clave a `sin_campos`."""
    escritos = 0
    try:
        actual = _leer_registro(clave, api)
        factores = None
        try:
            factores = factores_desde_env(env)
        except ValueError as e:  # los datos en bruto se guardan igualmente
            log(f"Costes {clave}: {e}")
        registro = fusionar(actual, ejecuciones)
        if talla is not None and factores is not None:
            registro = fijar_presupuesto(registro, presupuesto_de(talla, factores))
        if registro != actual:
            api("PUT", f"/rest/api/3/issue/{clave}/properties/{PROPIEDAD}", registro)
    except Exception as e:
        log(f"Costes {clave}: no se pudo guardar el registro: {e}")
        return None
    try:
        factores = factores_de(registro, factores)
        if factores is not None:
            escritos = _escribir_campos(clave, api, registro, factores, log)
    except Exception as e:
        log(f"Costes {clave}: no se pudieron rellenar los campos: {e}")
    if not escritos and sin_campos is not None:
        sin_campos.append(clave)
    return registro
