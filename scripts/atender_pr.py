"""ARQ-336: poner al día los PR abiertos del despachador, también los que esperan a una persona.

Uno por proyecto y pasada. Sin modelo si solo choca VERSION o si hay un check rojo ya arreglado en main;
con otros conflictos vuelve el programador a la misma rama. Nunca fusiona ni usa --force.

`d` es el módulo del despachador: se recibe para no importarlo dos veces (se ejecuta como __main__).
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Callable, Optional

FIRMA = "por el despachador de agentes."  # la llevan los dos cuerpos de PR del despachador
ESTADO = "atender-pr.json"
MAX_INTENTOS = 2
CAMPOS = ("number,url,title,body,headRefName,baseRefName,isCrossRepository,mergeable,"
          "reviewDecision,autoMergeRequest")


def _json(d, ruta: Path, *args: str):
    codigo, salida, error = d.sh_resultado(*args, cwd=ruta)
    # `gh pr checks` sale con código distinto de 0 si hay checks rojos o pendientes, pero imprime el JSON
    if salida:
        return json.loads(salida)
    if codigo != 0 and "no checks reported" not in error.lower():
        raise RuntimeError(f"Falló `{' '.join(args[:3])}`: {error[-200:]}")
    return []


def clave_propia(pr: dict, proyecto: str) -> Optional[str]:
    """Clave del ticket si el PR lo abrió el despachador en este repo contra main; si no, None."""
    m = re.match(rf"({re.escape(proyecto)}-\d+)-", pr.get("headRefName") or "")
    if (not m or pr.get("isCrossRepository") or pr.get("baseRefName") != "main"
            or FIRMA not in (pr.get("body") or "")):
        return None
    return m.group(1)


def candidatos(d, proyecto) -> list[dict]:
    """PR propios que chocan o tienen un check rojo, el más cercano a fusionarse primero."""
    lista = []
    for pr in _json(d, proyecto.repo, "gh", "pr", "list", "--state", "open", "--limit", "100", "--json", CAMPOS):
        clave = clave_propia(pr, proyecto.clave)
        if not clave or pr.get("mergeable") not in ("MERGEABLE", "CONFLICTING"):
            continue  # UNKNOWN: GitHub aún lo está calculando
        checks = _json(d, proyecto.repo, "gh", "pr", "checks", pr["url"], "--json",
                       "name,bucket,workflow,startedAt,link")
        estado, problemas = d.clasificar_checks(checks, proyecto.checks)
        rojos = [c["name"] for c in problemas] if estado == "fallo" else []
        if pr["mergeable"] == "MERGEABLE" and not rojos:
            continue  # verde o aún en marcha, y sin conflicto: no se toca
        orden = (pr.get("reviewDecision") == "CHANGES_REQUESTED", len(problemas),
                 pr.get("reviewDecision") != "APPROVED", pr["number"])
        lista.append({**pr, "clave": clave, "rojos": rojos, "orden": orden})
    return sorted(lista, key=lambda x: x["orden"])


def verdes_en_main(d, proyecto, url: str) -> set[str]:
    datos = _json(d, proyecto.repo, "gh", "api",
                  f"repos/{d.repo_de_url_pr(url)}/commits/main/check-runs?per_page=100")
    ultimos: dict = {}
    for c in sorted((datos or {}).get("check_runs", []), key=lambda c: c.get("started_at") or ""):
        ultimos[c.get("name")] = c.get("conclusion")
    return {nombre for nombre, fin in ultimos.items() if fin == "success"}


def _leer_estado(d) -> dict:
    try:
        return json.loads((d.LOGS / ESTADO).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _guardar_estado(d, estado: dict) -> None:
    d.LOGS.mkdir(parents=True, exist_ok=True)
    (d.LOGS / ESTADO).write_text(json.dumps(estado, indent=1), encoding="utf-8")


def _contiene_main(d, ruta: Path) -> bool:
    return d.sh_resultado("git", "merge-base", "--is-ancestor", "origin/main", "HEAD", cwd=ruta)[0] == 0


def _chocan(d, ruta: Path) -> list[str]:
    """Ficheros en conflicto al fusionar origin/main; deja el worktree como estaba."""
    codigo, salida, error = d.sh_resultado("git", "merge", "--no-commit", "--no-ff", "origin/main", cwd=ruta)
    ficheros = d.sh("git", "diff", "--name-only", "--diff-filter=U", cwd=ruta).splitlines()
    d.sh("git", "merge", "--abort", cwd=ruta, check=False)
    if codigo != 0 and not ficheros:
        raise RuntimeError(f"no pude probar la fusión con main: {(error or salida)[-200:]}")
    return ficheros


def _abrir_worktree(d, proyecto, clave: str, rama: str) -> Path:
    d.git_fetch("main", proyecto.repo)
    d.git_fetch(rama, proyecto.repo)
    ruta = d.preparar_raiz_worktrees(proyecto) / f"{clave}-pr"
    _cerrar_worktree(d, proyecto, ruta)  # restos de una pasada interrumpida
    if not d.rescatar_rama(rama, proyecto.repo):
        raise RuntimeError(f"la rama local {rama} tiene commits que no pude guardar en rescate/")
    d.sh("git", "worktree", "add", "-B", rama, str(ruta), f"origin/{rama}", cwd=proyecto.repo)
    return ruta


def _cerrar_worktree(d, proyecto, ruta: Path) -> None:
    if ruta.exists():
        d.sh("git", "worktree", "remove", "--force", str(ruta), cwd=proyecto.repo, check=False)
        shutil.rmtree(ruta, ignore_errors=True)


def _sin_automerge(d, pr: dict, ruta: Path) -> None:
    """Con auto-merge activo, el push podría fusionar sin pasar por la puerta de riesgo."""
    if pr.get("autoMergeRequest") and not d.automerge_parado(d.desactivar_automerge(pr["url"], ruta)):
        raise RuntimeError("no pude desactivar el auto-merge: no subo nada")


def poner_al_dia(d, t: dict, ruta: Path, pr: dict) -> None:
    """Integra main, recalcula VERSION si hace falta y sube a la misma rama (sin --force)."""
    rama = pr["headRefName"]
    d.integrar_main(ruta)
    base = d.version_en(ruta, "origin/main")
    nueva = ""
    if base:
        nueva = d.subir_version(d.version_de_partida(ruta, base, rama), t["tipo"])
        while True:
            tag = d.commit_del_tag(ruta, nueva)
            if tag is None:
                raise RuntimeError(f"no pude comprobar si el tag v{nueva} está libre")
            if not tag:
                break
            nueva = d.subir_version(nueva, t["tipo"])
        if (ruta / "VERSION").read_text().strip() != nueva:
            (ruta / "VERSION").write_text(nueva + "\n")
            d.sh("git", "commit", "-am", f"{t['clave']}: versión {nueva}", cwd=ruta)
    d.sh("git", "push", "origin", rama, cwd=ruta, timeout=300)
    titulo = re.sub(r"\(v\d+\.\d+\.\d+\)$", f"(v{nueva})", pr.get("title") or "")
    if nueva and titulo != pr.get("title"):
        d.sh("gh", "pr", "edit", pr["url"], "--title", titulo, cwd=ruta, check=False)


def resolver_con_programador(d, t: dict, ruta: Path, chocan: list[str], vuelta: int,
                             corregir: Callable) -> None:
    d.sh_resultado("git", "merge", "--no-edit", "origin/main", cwd=ruta)  # queda a medias, con los conflictos
    if "VERSION" in chocan:
        d.sh("git", "checkout", "--theirs", "--", "VERSION", cwd=ruta)
        d.sh("git", "add", "VERSION", cwd=ruta)
    otros = [f for f in chocan if f != "VERSION"]
    corregir(t, ruta, "Hay una fusión de origin/main a medias con conflictos en: " + ", ".join(otros) +
             ". Resuélvelos conservando los dos cambios, pasa los tests y termina la fusión con `git commit`. "
             "No abortes la fusión, no hagas rebase ni push y no cambies VERSION.", vuelta, "conflicto")
    if not _contiene_main(d, ruta):
        raise RuntimeError("el programador no terminó la fusión con main")
    if d.sh_resultado("git", "grep", "-nE", "^(<<<<<<<|>>>>>>>) ", "HEAD", "--", *otros, cwd=ruta)[0] == 0:
        raise RuntimeError("quedan marcas de conflicto en " + ", ".join(otros))


def _avisar_agotado(d, estado: dict, pr: dict, chocan: list[str]) -> None:
    datos = estado.setdefault(pr["url"], {})
    if datos.get("avisado") == chocan:
        return
    d.comentar(pr["clave"], f"🤖 No pude poner al día el PR {pr['url']}: agotados los intentos del programador. "
                            f"Siguen chocando con main: {', '.join(chocan)}. Hay que resolverlo a mano.")
    datos["avisado"] = chocan


def _atender(d, proyecto, pr: dict, estado: dict, detalle: Callable, corregir: Callable,
             puede_modelo: Callable) -> bool:
    """True si este PR gasta el turno del proyecto en esta pasada."""
    clave, datos = pr["clave"], estado.get(pr["url"], {})
    if pr["mergeable"] == "MERGEABLE":
        arreglados = sorted(set(pr["rojos"]) - set(datos.get("repetidos", [])))
        arreglados = sorted(set(arreglados) & verdes_en_main(d, proyecto, pr["url"])) if arreglados else []
        if not arreglados:
            return False
    ruta = _abrir_worktree(d, proyecto, clave, pr["headRefName"])
    try:
        chocan = _chocan(d, ruta)
        if pr["mergeable"] == "MERGEABLE" and (chocan or _contiene_main(d, ruta)):
            return False  # ya contiene main (el rojo es del diff) o GitHub aún no refleja el conflicto
        dificil = [f for f in chocan if f != "VERSION"]
        if dificil:
            intentos = datos.get("intentos", 0)
            if intentos >= MAX_INTENTOS:
                _avisar_agotado(d, estado, pr, dificil)
                return False
            t = detalle(clave)
            motivo = puede_modelo(t)
            if motivo:
                d.log(f"{clave}: el PR choca en {', '.join(dificil)} y ahora no puedo lanzar al programador: {motivo}")
                return False
        else:
            t = detalle(clave)
        _sin_automerge(d, pr, ruta)
        d.log(f"{clave}: pongo al día {pr['url']}" + (f" (chocan: {', '.join(chocan)})" if chocan else ""))
        try:
            if dificil:
                datos = estado.setdefault(pr["url"], {})
                datos["intentos"] = intentos + 1
                _guardar_estado(d, estado)
                try:
                    resolver_con_programador(d, t, ruta, chocan, intentos + 1, corregir)
                    poner_al_dia(d, t, ruta, pr)
                except d.ErrorLimiteUso:
                    datos["intentos"] = intentos  # el límite de uso no gasta intento
                    raise
                except d.ErrorTope as e:
                    datos["intentos"] = MAX_INTENTOS
                    d.log(f"{clave}: {e}")
                    _avisar_agotado(d, estado, pr, dificil)
                except Exception:
                    if intentos + 1 >= MAX_INTENTOS:
                        _avisar_agotado(d, estado, pr, dificil)
                    raise
                finally:  # el programador deja el estado en «corrigiendo»
                    d.anotar_estado(t, "bloqueado", "espera revisión humana", motivo=f"PR abierto: {pr['url']}")
            else:
                poner_al_dia(d, t, ruta, pr)
                if pr["rojos"] and pr["mergeable"] == "MERGEABLE":
                    estado.setdefault(pr["url"], {})["repetidos"] = sorted(
                        set(datos.get("repetidos", [])) | set(pr["rojos"]))
            estado.get(pr["url"], {}).pop("fallos", None)
        except d.ErrorLimiteUso:
            raise
        except Exception as e:  # ya se tocó algo: no se sigue con otro PR en esta pasada
            d.log(f"{clave}: no pude poner al día {pr['url']}: {e}")
            datos = estado.setdefault(pr["url"], {})
            datos["fallos"] = datos.get("fallos", 0) + 1
        return True
    finally:
        _cerrar_worktree(d, proyecto, ruta)


def atender_prs(d, *, detalle: Callable, puede_modelo: Callable, corregir: Optional[Callable] = None) -> None:
    """Como mucho un PR por proyecto. Nunca lanza salvo ErrorLimiteUso."""
    corregir = corregir or d.corregir_con_programador
    estado = _leer_estado(d)
    try:
        for proyecto in d.PROYECTOS.values():
            try:
                lista = candidatos(d, proyecto)
            except Exception as e:
                d.log(f"{proyecto.clave}: no pude mirar los PR abiertos: {e}")
                continue
            # los que ya fallaron van detrás: uno que siempre falla no tapa a los demás
            for pr in sorted(lista, key=lambda x: estado.get(x["url"], {}).get("fallos", 0)):
                try:
                    if _atender(d, proyecto, pr, estado, detalle, corregir, puede_modelo):
                        break
                except d.ErrorLimiteUso:
                    raise
                except Exception as e:
                    d.log(f"{pr['clave']}: no pude atender {pr['url']}: {e}")
    finally:
        _guardar_estado(d, estado)
