"""ARQ-338: órdenes `/cambios` y `/rechazar` en los PR que esperan a una persona, y aviso cuando se pueden fusionar.

El despachador comenta con la misma cuenta que la persona: todo comentario suyo lleva MARCA y nunca es una
orden. Solo cuentan los autores de `cuentas_revision`. `d` es el módulo del despachador y `ap` atender_pr.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Callable

import senales

MARCA = "<!-- despachador -->"
ORDEN = re.compile(r"/(cambios|rechazar)(?:\s+(.*))?$")
PETICION_OFICINA = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
MARCA_OFICINA = re.compile(r"<!-- oficina:(" + PETICION_OFICINA.pattern + r") -->\Z")
PIE_OFICINA = re.compile(r"\n\nCommit visto: `[0-9a-f]{40}`\n\n" + MARCA_OFICINA.pattern)


def comentar_pr(d, proyecto, url: str, texto: str) -> None:
    d.sh("gh", "pr", "comment", url, "--body", f"{texto}\n\n{MARCA}", cwd=proyecto.repo)


def _responder(d, proyecto, url: str, texto: str) -> None:
    """Como comentar_pr, pero una respuesta que no sale no deshace lo ya hecho."""
    try:
        comentar_pr(d, proyecto, url, texto)
    except Exception as e:  # noqa: BLE001
        d.log(f"No pude contestar en {url}: {e}")


def leer_comentarios(d, proyecto, url: str, ejecutar=None) -> list[dict]:
    numero = url.rstrip("/").rsplit("/", 1)[-1]
    codigo, salida, error = (ejecutar or d.sh_resultado)(
        "gh", "api", "--paginate", f"repos/{d.repo_de_url_pr(url)}/issues/{numero}/comments?per_page=100",
        "--jq", ".[] | {id, body, user: .user.login}", cwd=proyecto.repo)
    if codigo != 0:
        raise RuntimeError(f"no pude leer los comentarios: {error[-200:]}")
    return [json.loads(linea) for linea in salida.split("\n") if linea.strip()]


def de_autorizados(comentarios: list[dict], cuentas) -> list[dict]:
    """El repo es público: ni las órdenes ni las marcas de un tercero cuentan."""
    autorizadas = {c.casefold() for c in cuentas}
    return [c for c in comentarios if str(c.get("user") or "").casefold() in autorizadas]


def ordenes(comentarios: list[dict], cuentas, hechas) -> list[tuple[int, str, str]]:
    """Órdenes pendientes (id, orden, texto), en el orden en que se escribieron."""
    validos = de_autorizados(comentarios, cuentas)
    hechas = set(hechas) | {int(n) for c in validos for n in re.findall(r"<!-- orden:(\d+) -->", c.get("body") or "")}
    pendientes = []
    for c in validos:
        cuerpo = (c.get("body") or "").replace("\r\n", "\n")
        primera, _, resto = cuerpo.partition("\n")
        m = ORDEN.match(primera.rstrip())
        if m and MARCA not in cuerpo and c["id"] not in hechas:
            texto = f"{m.group(2) or ''}\n{resto}".rstrip()
            pendientes.append((c["id"], m.group(1), PIE_OFICINA.sub("", texto).strip()))
    return pendientes


def _avisar_fusionable(d, ap, proyecto, pr: dict, datos: dict, comentarios: list[dict], cuentas) -> None:
    sha = pr.get("headRefOid")
    if (not sha or pr.get("mergeable") != "MERGEABLE"
            or sha in (datos.get("aviso"), datos.get("sin_validar"))
            or ap._leer_registro(d.LOGS).get(pr["url"], {}).get("validacion_auth")):
        return
    if pr.get("reviewDecision") == "CHANGES_REQUESTED":
        return  # el programador aún va a subir cambios
    marca = f"<!-- aviso:{sha} -->"
    if any(marca in (c.get("body") or "") and MARCA in c["body"] for c in de_autorizados(comentarios, cuentas)):
        return
    checks = ap._json(d, proyecto.repo, "gh", "pr", "checks", pr["url"], "--json",
                      "name,bucket,workflow,startedAt,link")
    if d.clasificar_checks(checks, proyecto.checks)[0] != "ok":
        return
    if any(c.get("name") == ap.validador.CONTEXTO for c in ap.rojos_de(d, checks, proyecto.checks)):
        return  # validación de aceptación fallida: aún no está para fusionar
    validaciones = [c for c in checks if c.get("name") == ap.validador.CONTEXTO]
    if validaciones:
        ultima = max(validaciones, key=d._inicio_check)
        if ultima.get("bucket") != "pass":
            return  # la validación de aceptación falla o sigue pendiente
    aviso = (f"👤 Ya se puede revisar y fusionar: {pr['url']}\n"
             "Tienes tres opciones:\n"
             "1. Aprobar: pulsa «Squash and merge».\n"
             "2. Pedir cambios: comenta en el PR `/cambios <qué hay que cambiar>`.\n"
             "3. Rechazar: comenta en el PR `/rechazar <motivo>`.")
    if not cuentas:
        aviso += "\n(Las órdenes están desactivadas: `cuentas_revision` está vacía.)"
    comentar_pr(d, proyecto, pr["url"], f"{aviso}\n{marca}")
    d.comentar_info(pr["clave"], aviso)
    datos["aviso"] = sha


def _rechazar(d, ap, proyecto, pr: dict, motivo: str) -> None:
    """Cierra el PR y borra la rama (guardando antes sus commits). El ticket lo devuelve conciliar_revisiones."""
    clave, rama, url = pr["clave"], pr["headRefName"], pr["url"]
    ap._sin_automerge(d, pr, proyecto.repo)
    d.comentar(clave, f"🤖 PR rechazado desde su comentario: {url}\nMotivo: {motivo or '(sin motivo)'}")
    d.sh("gh", "pr", "close", url, cwd=proyecto.repo)
    ap.validador.borrar_reintento(d.LOGS, clave)  # un PR rechazado no se vuelve a validar
    try:
        d.git_fetch(rama, proyecto.repo)
        sha = d.sh("git", "rev-parse", f"origin/{rama}", cwd=proyecto.repo)
        d.sh("git", "branch", "-f", f"rescate/{rama}-{sha[:7]}", sha, cwd=proyecto.repo)
        d.sh("git", "push", "origin", "--delete", rama, cwd=proyecto.repo, timeout=300)
        _responder(d, proyecto, url, "🤖 PR cerrado y rama borrada. El ticket vuelve a «Tareas por hacer» bloqueado.")
    except Exception as e:  # noqa: BLE001
        d.log(f"{clave}: cerré {url} pero no pude borrar la rama {rama}: {e}")
        d.comentar_info(clave, f"🤖 Cerré el PR pero no pude borrar la rama {rama}: bórrala antes de reintentar.")
        _responder(d, proyecto, url, "🤖 PR cerrado, pero no pude borrar la rama: hay que borrarla a mano.")


def _cambios(d, ap, proyecto, pr: dict, t: dict, texto: str, datos: dict, ident: int,
             corregir: Callable, consumir: Callable) -> None:
    """El programador corrige en la misma rama; push sin --force y validación del SHA nuevo."""
    url, rama = pr["url"], pr["headRefName"]
    ruta: Path = ap._abrir_worktree(d, proyecto, pr["clave"], rama)
    reanudada = datos.get("revalidar_orden") == ident
    subido = reanudada
    fallo_auth = False
    cambios = datos.get("cambios", 0)
    try:
        ap._sin_automerge(d, pr, ruta)
        if not reanudada:
            datos["cambios"] = cambios + 1
        consumir(True)  # antes de lanzar: una pasada interrumpida no repite la orden
        try:
            sha = d.sh("git", "rev-parse", "HEAD", cwd=ruta)
            if reanudada:
                anterior = datos["sin_validar"]
                if sha != anterior and d.sh_resultado(
                    "git", "merge-base", "--is-ancestor", anterior, sha, cwd=ruta
                )[0] != 0:
                    raise RuntimeError(d._TEXTOS_AUTH["claude_auth_orden_sin_cambios"])
            else:
                antes = sha
                corregir(t, ruta, texto, datos["cambios"], "revisión humana")
                sha = d.sh("git", "rev-parse", "HEAD", cwd=ruta)
                if sha == antes:
                    raise d.ErrorSinCambios("No hay ningún commit nuevo.")
                d.sh("git", "push", "origin", rama, cwd=ruta, timeout=300)
                subido = True
            datos["sin_validar"] = sha  # sin aviso hasta validar este SHA
            d.esperar_cabeza(url, ruta, sha)
            t["validacion"] = d.validar(t, ruta, sha)[0]
            d.validar_contra_preview(t, ruta, url, sha)
            d.publicar_validacion(t, ruta, rama, url, sha)
            datos.pop("sin_validar")
            fin = "🤖 Cambios subidos. Te aviso cuando los checks estén en verde."
        except d.ErrorAutenticacionClaude:
            fallo_auth = True
            if subido:
                datos["revalidar_orden"] = ident
            else:
                datos["cambios"] = cambios
            consumir(False)
            raise
        except d.ErrorLimiteUso:
            if reanudada:
                consumir(False)
            elif subido:
                _responder(d, proyecto, url, "🤖 Cambios subidos, pero la validación quedó sin hacer por el "
                                             "límite de uso.")
            else:
                consumir(False)  # el límite de uso no consume la orden
            raise
        except d.ErrorTope as e:
            d.log(f"{t['clave']}: {e}")
            fin = "🤖 No puedo hacer los cambios: el ticket ha agotado su tope de gasto."
        except d.ErrorSinCambios as e:
            fin = "🤖 No he cambiado nada.\n\n" + d.texto_de_tercero_para_pr(senales.quitar_secretos(str(e)), 1500)
        except Exception as e:  # noqa: BLE001 — el detalle no se publica: el repo es público
            d.log(f"{t['clave']}: no pude aplicar /cambios en {url}: {e}")
            d.comentar_info(t["clave"], f"🤖 No pude aplicar /cambios en {url}: {str(e)[:1000]}")
            previo = ap.validador.leer_reintento(d.LOGS, t["clave"])
            if previo and previo.get("url_pr") == url:  # nadie lo reintentaría solo: decide la persona
                ap.validador.guardar_reintento(d.LOGS, t["clave"], {**previo, "pendiente": False, "turno": False})
            fin = ("🤖 Los cambios están subidos, pero la validación no se superó o no se pudo publicar. "
                   "Puedes repetir `/cambios <qué corregir>`."
                   if subido else "🤖 No pude hacer los cambios (detalle en Jira). Repite `/cambios` para reintentar.")
        if reanudada:
            datos.pop("revalidar_orden", None)
        consumir(True, fin)
    finally:
        if not fallo_auth:
            d.anotar_estado(t, "bloqueado", "espera revisión humana", motivo=f"PR abierto: {url}")
        ap._cerrar_worktree(d, proyecto, ruta)


def atender(d, ap, proyecto, prs: list[dict], estado: dict, detalle: Callable, corregir: Callable,
            puede_modelo: Callable) -> bool:
    """Atiende como mucho una orden por proyecto y manda los avisos. True si ejecutó una orden."""
    cuentas = d.cargar_config().cuentas_revision
    ejecutada = False
    for pr in prs:
        clave = ap.clave_propia(pr, proyecto.clave)
        if not clave or d.riesgo.ETIQUETA_HUMANO not in [e.get("name") for e in pr.get("labels") or []]:
            continue
        pr = {**pr, "clave": clave}
        try:
            comentarios = leer_comentarios(d, proyecto, pr["url"])
            datos = estado.setdefault(pr["url"], {})
            pendientes = ordenes(comentarios, cuentas, datos.get("ordenes", []))
            if not pendientes:
                _avisar_fusionable(d, ap, proyecto, pr, datos, comentarios, cuentas)
            elif not ejecutada:
                ejecutada = _ejecutar(d, ap, proyecto, pr, estado, pendientes, comentarios,
                                      detalle, corregir, puede_modelo)
        except d.ErrorAutenticacionClaude:
            ejecutada = True  # queda pendiente, sin gastar intento ni lanzar otra orden en el proyecto
        except d.ErrorLimiteUso:
            raise
        except Exception as e:  # noqa: BLE001
            d.log(f"{clave}: no pude atender las órdenes de {pr['url']}: {e}")
    return ejecutada


def _ejecutar(d, ap, proyecto, pr, estado, pendientes, comentarios, detalle, corregir, puede_modelo) -> bool:
    url, datos = pr["url"], estado[pr["url"]]
    rechazos = [o for o in pendientes if o[1] == "rechazar"]
    ident, orden, texto = (rechazos or pendientes)[0]  # un /rechazar pendiente gana
    anuladas = [o[0] for o in pendientes] if rechazos else [ident]

    def consumir(si: bool, respuesta: str = "") -> None:
        hechas = set(datos.get("ordenes", []))
        datos["ordenes"] = sorted(hechas | set(anuladas) if si else hechas - set(anuladas))
        ap._guardar_estado(d, estado)
        if respuesta:
            marcas = "".join(f"<!-- orden:{n} -->" for n in anuladas)
            _responder(d, proyecto, url, f"{respuesta}\n{marcas}")

    def acusar(mensaje: str, tipo: str) -> None:
        marca = f"<!-- {tipo}:{ident} -->"
        if marca in datos.get("acuses", []) or any(marca in (c.get("body") or "") for c in de_autorizados(comentarios, d.cargar_config().cuentas_revision)):
            return
        comentar_pr(d, proyecto, url, f"{mensaje}\n{marca}")
        datos.setdefault("acuses", []).append(marca)
        ap._guardar_estado(d, estado)

    if orden == "cambios" and not texto:
        consumir(True, "🤖 Falta decir qué cambiar: `/cambios <texto>`.")
        return False
    if orden == "rechazar":
        acusar("🤖 Recibido `/rechazar`: cierro el PR.", "recibida")
        _rechazar(d, ap, proyecto, pr, texto)
        consumir(True, "🤖 Orden cumplida.")
        return True
    t = detalle(pr["clave"])
    motivo = puede_modelo(t)
    if motivo:
        if motivo != f"claude: {d._SESION_CLAUDE}":
            d.log(f"{pr['clave']}: /cambios pendiente: {motivo}")
        acusar("🤖 Recibido `/cambios`: queda pendiente hasta que pueda lanzar al programador.", "pendiente")
        return False
    acusar("🤖 Recibido `/cambios`: el programador se pone con ello.", "recibida")
    _cambios(d, ap, proyecto, pr, t, d.acotar(texto), datos, ident, corregir, consumir)
    return True
