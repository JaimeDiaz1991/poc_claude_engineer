#!/usr/bin/env python3
"""Importador privado Jira -> GitHub Issues (ARQ-392). Dry-run por defecto.

Contrato y uso: docs/importador-jira-github.md
"""
import argparse
import gzip
import hashlib
import json
import os
import re
import sys
import time
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

from jira_github_api import Cliente, ErrorApi, Incierto, transporte_urllib

ESTADOS = ("todo", "in_progress", "in_review", "done")
MARCA = re.compile(r"<!-- factory-work-item:v1 jira_id=(\S+) jira_key=(\S+) -->")
MARCA_COMENTARIO = re.compile(r"<!-- factory-comment:v1 jira_id=\S+ comment_id=(\S+) -->")
MAX_CUERPO = 65536
RELACIONES = "\n\n<!-- factory-relations:v1 -->\n## Relaciones\n"


class Abortar(Exception):
    pass


# --- Origen ---

def cargar(carpeta):
    """Lee los shards declarados en manifest.json. Cualquier incoherencia aborta."""
    carpeta = Path(carpeta).resolve()
    manifiesto = json.loads((carpeta / "manifest.json").read_text(encoding="utf-8"))
    formato_parts = isinstance(manifiesto, dict) and "parts" in manifiesto
    lista = (manifiesto["parts"] if formato_parts else
             next((manifiesto[k] for k in ("shards", "files", "archivos") if k in manifiesto), manifiesto))
    if formato_parts and (not isinstance(lista, list) or type(manifiesto.get("source_count")) is not int):
        raise Abortar("manifest: parts exige lista y recuento total entero")
    if isinstance(lista, dict):
        lista = [{"file": nombre, "sha256": h} for nombre, h in lista.items()]
    declarados, tickets = set(), []
    for entrada in lista:
        if formato_parts and (not isinstance(entrada, dict) or not isinstance(entrada.get("path"), str)
                              or any(type(entrada.get(k)) is not int or entrada[k] < 0
                                     for k in ("count", "size_bytes"))):
            raise Abortar("manifest: parts exige path, count y size_bytes")
        nombre = next((entrada[k] for k in ("path", "file", "name") if k in entrada), None)
        if not nombre or not entrada.get("sha256"):
            raise Abortar("manifest: entrada sin fichero o sin sha256")
        relativo = Path(nombre)
        prefijo_partes = ("migration", "archive", carpeta.name)
        if formato_parts:
            if relativo.parts[:-1] != prefijo_partes or not relativo.name.endswith(".json.gz"):
                raise Abortar("manifest: ruta parts fuera del prefijo del snapshot")
            relativo = Path(relativo.name)
        ruta = (carpeta / relativo).resolve()
        if Path(nombre).is_absolute() or ".." in Path(nombre).parts or carpeta not in ruta.parents:
            raise Abortar("manifest: ruta fuera de la carpeta de origen")
        datos = ruta.read_bytes()
        if hashlib.sha256(datos).hexdigest() != entrada["sha256"]:
            raise Abortar(f"manifest: sha256 distinto en {nombre}")
        if "size_bytes" in entrada and entrada["size_bytes"] != len(datos):
            raise Abortar(f"manifest: tamaño distinto en {nombre}")
        parte = json.loads(gzip.decompress(datos))
        if "count" in entrada and entrada["count"] != len(parte):
            raise Abortar(f"manifest: recuento distinto en {nombre}")
        declarados.add(ruta)
        for t in parte:
            f = t["fields"]
            textos = [f.get("description")] + [c.get("body") for c in (f.get("comment") or {}).get("comments", [])]
            if any(x is not None and not isinstance(x, str) for x in textos):
                raise Abortar(f"origen: {t['key']}: descripción o comentario que no es texto")
            tickets.append({**t, "id": str(t["id"]), "_shard": {"file": nombre, "sha256": entrada["sha256"]}})
    if {p.resolve() for p in carpeta.rglob("*.gz")} - declarados:
        raise Abortar("manifest: hay shards sin listar")
    if isinstance(manifiesto, dict) and "source_count" in manifiesto and manifiesto["source_count"] != len(tickets):
        raise Abortar("manifest: recuento total distinto")
    for campo in ("id", "key"):
        if len({t[campo] for t in tickets}) != len(tickets):
            raise Abortar(f"origen: {campo} duplicada")
    return tickets


def estado_canonico(estado, mapa):
    nombre, categoria = estado["name"], estado["statusCategory"]["key"]
    if categoria in ("done", "new"):
        return "done" if categoria == "done" else "todo"
    if categoria != "indeterminate":
        return None
    if nombre in mapa:
        return mapa[nombre] if mapa[nombre] in ESTADOS else None
    if re.search("revis|review", nombre, re.I):
        return "in_review"
    return "in_progress" if re.search("curso|progress", nombre, re.I) else None


def bloqueantes(campos):
    # inwardIssue en un enlace "Blocks" es quien bloquea a este ticket
    return [e["inwardIssue"]["key"] for e in campos.get("issuelinks", [])
            if e["type"]["name"] == "Blocks" and "inwardIssue" in e]


def inventario(tickets, mapa):
    """Devuelve (registros por clave, excepciones). Materializa abiertos, ancestros y bloqueantes."""
    registros, fallos = {}, []
    for t in sorted(tickets, key=lambda t: (t["key"].split("-")[0], int(t["key"].split("-")[1]))):
        estado = estado_canonico(t["fields"]["status"], mapa)
        if not estado:
            fallos.append((t["key"], "estado_desconocido"))
        registros[t["key"]] = {"t": t, "estado": estado, "materializar": False}
    pendientes = [k for k, r in registros.items() if r["estado"] != "done"]
    while pendientes:
        clave = pendientes.pop()
        if registros[clave]["materializar"]:
            continue
        registros[clave]["materializar"] = True
        campos = registros[clave]["t"]["fields"]
        padre = [campos["parent"]["key"]] if campos.get("parent") else []
        for otra in padre + bloqueantes(campos):
            if otra in registros:
                pendientes.append(otra)
            else:
                fallos.append((clave, "referencia_ausente"))
    return registros, fallos


def contar(registros):
    proyectos = {}
    for r in registros.values():
        c = proyectos.setdefault(r["t"]["fields"]["project"]["key"], Counter(dict.fromkeys(("total",) + ESTADOS, 0)))
        c["total"] += 1
        if r["estado"]:
            c[r["estado"]] += 1
    materializar = sum(r["materializar"] for r in registros.values())
    return {"total": len(registros), "materializar": materializar,
            "archivados": len(registros) - materializar, "proyectos": proyectos}


def comparar(esperado, real, prefijo=""):
    if isinstance(esperado, dict):
        real = real if isinstance(real, dict) else {}
        return [f for k in sorted(set(esperado) | set(real))
                for f in comparar(esperado.get(k, 0), real.get(k, 0), f"{prefijo}:{k}" if prefijo else k)]
    return [] if esperado == real else [(prefijo, "recuento_distinto")]


# --- Render ---

def neutro(texto):
    """Evita menciones y marcadores inyectados desde el texto de origen."""
    return (texto or "").replace("<!--", "<!\u200b--").replace("@", "@\u200b")


def nombre_de(valor, campo="name"):
    return (valor or {}).get(campo)


def etiquetas(r):
    f = r["t"]["fields"]
    propias = [f"project:{f['project']['key']}", f"status:{r['estado']}",
               f"priority:{(nombre_de(f.get('priority')) or 'medium').lower()}", "jira-import"]
    originales = [e.replace(",", " ")[:50] for e in f.get("labels", [])
                  if not e.startswith(("project:", "status:", "priority:"))]
    return propias + [e for e in originales if e not in propias]


def metadatos(r, cfg):
    t, f = r["t"], r["t"]["fields"]
    campos = {nombre: c.get("value") for nombre, c in (f.get("customFields") or {}).items()}
    return {
        "schema_version": 1, "importador": "arq-392", "source": "jira", "site": cfg["sitio"],
        "origin_id": t["id"], "key": t["key"], "project": f["project"]["key"],
        "code_repository": cfg["_proyectos"][f["project"]["key"]]["repo_codigo"],
        "status": r["estado"], "jira_status": f["status"]["name"], "type": nombre_de(f.get("issuetype")),
        "priority": nombre_de(f.get("priority")), "labels": f.get("labels", []),
        "parent": nombre_de(f.get("parent"), "key"),
        "links": [{"type": e["type"]["name"], "direction": d, "key": e[d]["key"]}
                  for e in f.get("issuelinks", []) for d in ("inwardIssue", "outwardIssue") if d in e],
        "size": next((v for n, v in campos.items() if re.search("talla|tama|size", n, re.I)), None),
        "metrics": campos, "versions": [v["name"] for v in f.get("fixVersions", [])],
        "created": f.get("created"), "updated": f.get("updated"),
        "authorship": {p: nombre_de(f[p], "displayName") for p in ("creator", "reporter", "assignee") if f.get(p)},
        "snapshot": t.get("_shard"), "history_count": t.get("changelog", {}).get("total", 0),
    }


def render(r, cfg):
    """Devuelve (issue, truncado)."""
    t = r["t"]
    meta = json.dumps(metadatos(r, cfg), ensure_ascii=False, indent=1)
    meta = meta.replace("<", "\\u003c").replace("`", "\\u0060")  # sigue siendo JSON equivalente
    cabecera = f"<!-- factory-work-item:v1 jira_id={t['id']} jira_key={t['key']} -->\n\n```json\n{meta}\n```\n\n"
    cuerpo = cabecera + neutro(t["fields"].get("description"))
    limite = MAX_CUERPO - 2000  # margen para la sección de relaciones
    titulo = f"{t['key']}: {neutro(t['fields']['summary'])}"[:256]
    return {"title": titulo, "body": cuerpo[:limite], "labels": etiquetas(r)}, len(cuerpo) > limite


def meta_de(cuerpo):
    """Primer objeto JSON con schema_version que aparezca en el cuerpo."""
    decodificador = json.JSONDecoder()
    for m in re.finditer(r"\{", cuerpo):
        try:
            objeto = decodificador.raw_decode(cuerpo, m.start())[0]
        except ValueError:
            continue
        if isinstance(objeto, dict) and "schema_version" in objeto:
            return objeto
    return {}


# --- Destino ---

def preflight(cliente, repo):
    info = cliente.repo(repo)
    if info.get("private") is not True or info.get("visibility", "private") != "private":
        raise Abortar(f"{repo}: el tracker no es privado")
    if not info.get("has_issues") or info.get("archived"):
        raise Abortar(f"{repo}: issues desactivadas o repositorio archivado")
    if not (info.get("permissions") or {}).get("push"):
        raise Abortar(f"{repo}: sin permiso de escritura")


def listar_issues(cliente, repo):
    return [i for i in cliente.listar(f"/repos/{repo}/issues?state=all") if "pull_request" not in i]


def host(valor):
    valor = str(valor or "")
    return urlsplit(valor if "//" in valor else f"//{valor}").hostname or ""


def buscar(issues, r, sitio):
    """(issue, código): issue ya existente para el ticket y/o motivo para no tocarlo."""
    t = r["t"]
    hallados, sin_marca = [], False
    for issue in issues:
        marca = MARCA.search(issue.get("body") or "")
        if marca and (marca[1] == t["id"] or marca[2] == t["key"]):
            hallados.append((issue, marca))
        elif not marca and issue.get("title", "").startswith(f"{t['key']}:"):
            sin_marca = True
    if len(hallados) > 1:
        return None, "marcador_duplicado"
    if not hallados:
        return None, "titulo_sin_marcador" if sin_marca else None
    issue, marca = hallados[0]
    if (marca[1], marca[2]) != (t["id"], t["key"]):
        return None, "marcador_en_conflicto"
    meta = meta_de(issue["body"])
    origen = host(meta.get("site") or meta.get("source"))
    if not meta.get("site") and meta.get("source") == "jira" and (
            str(meta.get("origin_id")), meta.get("key")) == (t["id"], t["key"]):
        etiquetas_issue = {e.get("name") for e in issue.get("labels", []) if isinstance(e, dict)}
        cabecera = issue["body"].partition("\n```json\n")[0]
        enlaces = re.findall(r"^\*\*Origen:\*\* (https://[^\s]+)$", cabecera, re.MULTILINE)
        if etiquetas_issue & {"source:jira", "jira-import"} and len(enlaces) == 1:
            url = urlsplit(enlaces[0])
            if url.path == f"/browse/{t['key']}" and not (url.username or url.password or url.query or url.fragment):
                origen = url.hostname or ""
    if "." not in origen:
        return issue, "sitio_indeterminado"
    return (issue, None) if origen == host(sitio) else (None, "sitio_distinto")


def crear(cliente, ruta, datos, encontrar):
    """POST sin reenvío: ante un resultado incierto solo relista, con esperas.

    Si no aparece se aborta; la siguiente ejecución reconcilia.
    """
    try:
        return cliente.pedir("POST", ruta, datos)
    except Incierto:
        for espera in (2, 8, 30):
            cliente.dormir(espera)
            hecho = encontrar()
            if hecho:
                return hecho
        raise


def guardar(ruta, datos):
    temporal = ruta.with_suffix(".tmp")
    temporal.write_text(json.dumps(datos, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    os.replace(temporal, ruta)


def comentarios(cliente, repo, issue, r, anotar):
    t = r["t"]
    bloque = t["fields"].get("comment") or {}
    origen = bloque.get("comments", [])
    if bloque.get("total", 0) != len(origen):
        anotar(t["key"], "comentarios_incompletos")
    if not origen:
        return
    ruta = f"/repos/{repo}/issues/{issue['number']}/comments"

    def presentes():
        return {(m[1] if (m := MARCA_COMENTARIO.match(c.get("body") or "")) else None): c
                for c in cliente.listar(ruta)}

    hay = presentes()
    for c in origen:
        if str(c["id"]) in hay:
            continue
        autor = neutro(nombre_de(c.get("author"), "displayName"))
        cuerpo = (f"<!-- factory-comment:v1 jira_id={t['id']} comment_id={c['id']} -->\n"
                  f"Autor original: {autor} · {c.get('created')}\n\n{neutro(c.get('body'))}")
        if len(cuerpo) > MAX_CUERPO:
            anotar(t["key"], "comentario_truncado")
        crear(cliente, ruta, {"body": cuerpo[:MAX_CUERPO]}, lambda: presentes().get(str(c["id"])))


def issue_propia(issue, sitio):
    """Los espejos legados pueden enlazarse, pero quedan fuera de las escrituras."""
    meta = meta_de(issue.get("body") or "")
    sitio_declarado = host(meta.get("site"))
    return bool(sitio_declarado and sitio_declarado == host(sitio) and meta.get("importador") == "arq-392")


def procesar_repo(cliente, repo, registros, cfg, opciones, anotar, acciones):
    mapa_ruta = opciones.salida / f"mapping-{repo.replace('/', '__')}.json"
    mapa = {"schema_version": 1, "repository": repo, "items": {}}
    if mapa_ruta.exists():
        mapa = json.loads(mapa_ruta.read_text(encoding="utf-8"))
        if mapa.get("repository") != repo or mapa.get("schema_version") != 1:
            raise Abortar("mapping de otro repositorio o versión")
    issues = listar_issues(cliente, repo) if cliente else []
    hechas = {}  # clave -> (issue, es del importador)
    dudosas = set()  # con excepción de identidad: no sirven para resolver referencias

    def anotar_mapa(clave, issue):
        mapa["items"][clave] = {"number": issue["number"], "url": issue.get("html_url"), "state": issue["state"]}
        if opciones.apply:
            guardar(mapa_ruta, mapa)

    for clave, r in registros.items():
        issue, codigo = buscar(issues, r, cfg["sitio"])
        if cliente and not issue and not codigo and clave in mapa["items"]:
            codigo = "mapping_sin_marcador"
        if codigo:
            anotar(clave, codigo)
            dudosas.add(clave)
        nueva, truncado = render(r, cfg)
        accion = "existente" if issue else "omitir" if codigo else "crear"
        if not cliente and clave in mapa["items"]:
            accion = "existente"
        acciones.append({"clave": clave, "repo": repo, "accion": accion})
        if truncado:
            anotar(clave, "cuerpo_truncado")
        if issue:
            propia = issue_propia(issue, cfg["sitio"])
            if not propia:
                if issue.get("title") != nueva["title"]:
                    anotar(clave, "diferencia_titulo")
                nombres = {e if isinstance(e, str) else e["name"] for e in issue.get("labels", [])}
                if not set(nueva["labels"][:3]) <= nombres:
                    anotar(clave, "diferencia_etiquetas")
        elif accion == "crear" and opciones.apply:
            def encontrar(r=r):
                encontrada, motivo = buscar(listar_issues(cliente, repo), r, cfg["sitio"])
                return encontrada if not motivo else None
            issue = crear(cliente, f"/repos/{repo}/issues", nueva, encontrar)
            propia = issue_propia(issue, cfg["sitio"])
        campos = r["t"]["fields"]
        relacionadas = [nombre_de(campos.get("parent"), "key")] + bloqueantes(campos)
        if any(k and k not in registros for k in relacionadas):
            anotar(clave, "relacion_omitida")  # otro tracker o clave ausente
        if issue and not propia and (campos.get("comment") or {}).get("comments"):
            anotar(clave, "comentarios_omitidos_existente")
        if not issue:
            continue
        if opciones.apply and propia and not codigo and r["estado"] == "done" and issue["state"] == "open":
            if issue.get("state_reason") == "reopened":  # la reabrió alguien: se respeta
                anotar(clave, "reabierta")
            else:
                issue = cliente.pedir("PATCH", f"/repos/{repo}/issues/{issue['number']}", {"state": "closed"})
        anotar_mapa(clave, issue)
        if not codigo:
            hechas[clave] = (issue, propia)

    resueltas = {k: v for k, v in mapa["items"].items() if k not in dudosas}
    if not (opciones.apply and opciones.fase == "historico"):
        return resueltas
    for clave, (issue, propia) in hechas.items():
        if not propia:  # las existentes no se comentan ni modifican nunca
            continue
        r = registros[clave]
        comentarios(cliente, repo, issue, r, anotar)
        meta = metadatos(r, cfg)
        lineas = [f"- {tipo}: #{mapa['items'][k]['number']} ({k})" for tipo, k in
                  [("padre", meta["parent"])] + [("bloqueado por", k) for k in bloqueantes(r["t"]["fields"])]
                  if k in mapa["items"]]
        if lineas and RELACIONES not in issue["body"]:
            cuerpo = issue["body"] + RELACIONES + "\n".join(lineas)
            cliente.pedir("PATCH", f"/repos/{repo}/issues/{issue['number']}", {"body": cuerpo[:MAX_CUERPO]})
    return resueltas


# --- Referencias ---

def revisar_referencias(ruta, registros, proyectos, anotar):
    """Relaciona cada referencia, tal cual llega, con sus claves. No ejecuta git ni renombra nada."""
    datos = json.loads(Path(ruta).read_text(encoding="utf-8"))
    claves_re = "|".join(map(re.escape, proyectos))
    patron = re.compile(rf"(?<![A-Za-z0-9])(?:{claves_re})-\d+(?!\d)", re.I)
    canonicas = {p.upper(): p for p in proyectos}
    prs, referencias = Counter(), []
    for tipo in ("prs", "branches", "worktrees", "commits"):
        for item in datos.get(tipo, []):
            texto = item if isinstance(item, str) else " ".join(
                str(item.get(k, "")) for k in ("branch", "title", "message", "path"))
            claves = sorted({f"{canonicas[p.upper()]}-{n}" for p, n in
                             (m.rsplit("-", 1) for m in patron.findall(texto))})
            referencias.append({"tipo": tipo, "referencia": item, "claves": claves})
            for clave in claves:
                if len(claves) > 1:
                    anotar(clave, "referencia_multiple")
                if clave not in registros:
                    anotar(clave, "referencia_clave_desconocida")
                elif tipo == "prs":
                    prs[clave] += 1
                    estado_pr = "" if isinstance(item, str) else str(item.get("state", "")).lower()
                    if registros[clave]["estado"] == "done" and estado_pr == "open":
                        anotar(clave, "hecha_con_pr_abierto")
    for clave, veces in prs.items():
        if veces > 1:
            anotar(clave, "referencia_multiple")
    return referencias


def resolver(referencias, registros, proyectos, issues):
    """Sustituye cada clave por su destino: issue conocida, pendiente, archivado o desconocida."""
    def destino(clave):
        r = registros.get(clave)
        if not r:
            return {"clave": clave, "destino": "desconocida"}
        base = {"clave": clave, "estado": r["estado"],
                "repo": proyectos[r["t"]["fields"]["project"]["key"]]["repo_issues"]}
        if clave in issues:
            return {**base, "destino": "issue", "numero": issues[clave]["number"], "url": issues[clave]["url"]}
        return {**base, "destino": "pendiente" if r["materializar"] else "archivado"}

    return [{**ref, "claves": [destino(c) for c in ref["claves"]]} for ref in referencias]


# --- CLI ---

def leer_argumentos(argv):
    p = argparse.ArgumentParser(description="Importador privado Jira -> GitHub (dry-run por defecto)")
    p.add_argument("--config", required=True)
    p.add_argument("--origen", required=True, help="carpeta con manifest.json y shards")
    p.add_argument("--salida", required=True, type=Path, help="carpeta fuera de cualquier repositorio")
    p.add_argument("--fase", choices=("abiertos", "historico"), default="abiertos")
    p.add_argument("--apply", action="store_true")
    p.add_argument("--confirmar-repo", action="append", default=[])
    p.add_argument("--sin-red", action="store_true")
    p.add_argument("--referencias")
    return p.parse_args(argv)


def ejecutar(opciones, transporte, dormir, entorno):
    cfg = json.loads(Path(opciones.config).read_text(encoding="utf-8"))
    cfg["_proyectos"] = {p["clave"]: p for p in cfg["proyectos"]}
    if not host(cfg["sitio"]):
        raise Abortar("sitio vacío o no válido")
    codigo = {p["repo_codigo"].lower() for p in cfg["proyectos"]}
    if any(p["repo_issues"].lower() in codigo for p in cfg["proyectos"]):
        raise Abortar("el repositorio de issues debe ser distinto del de código")
    opciones.salida = opciones.salida.resolve()
    if any((d / ".git").exists() for d in (opciones.salida, *opciones.salida.parents)):
        raise Abortar("--salida no puede estar dentro de un repositorio git")
    repos = sorted({p["repo_issues"] for p in cfg["proyectos"]})
    if opciones.apply:
        if opciones.sin_red:
            raise Abortar("--apply no admite --sin-red")
        if cfg.get("proveedor_activo") != "github":
            raise Abortar("apply bloqueado: el proveedor activo debe ser github explícitamente")
        if not set(repos) <= set(opciones.confirmar_repo):
            raise Abortar("apply exige --confirmar-repo por cada tracker")

    registros, fallos = inventario(cargar(opciones.origen), cfg.get("estados", {}))
    if set(contar(registros)["proyectos"]) - set(cfg["_proyectos"]):
        raise Abortar("hay proyectos de origen sin configurar")
    if "recuentos" in cfg:
        fallos += comparar(cfg["recuentos"], contar(registros))
    else:
        fallos.append(("TOTAL", "recuentos_no_configurados"))
    bloqueado = any(c in ("estado_desconocido", "recuento_distinto", "recuentos_no_configurados")
                    for _, c in fallos)
    excepciones, acciones, referencias, issues = [], [], [], {}

    def anotar(clave, codigo_fallo):
        fila = {"clave": clave, "codigo": codigo_fallo, "fase": opciones.fase}
        if fila not in excepciones:
            excepciones.append(fila)

    for fallo in fallos:
        anotar(*fallo)
    if opciones.referencias:
        referencias = revisar_referencias(opciones.referencias, registros, cfg["_proyectos"], anotar)
    opciones.salida.mkdir(parents=True, exist_ok=True)

    try:
        cliente = None
        if not opciones.sin_red:
            variable = cfg.get("token_env", "IMPORTADOR_GITHUB_TOKEN")
            if not entorno.get(variable):
                raise Abortar(f"falta la variable de entorno {variable}")
            cliente = Cliente(entorno[variable], transporte, dormir=dormir, pausa=cfg.get("pausa_escritura", 1.0))
            for repo in repos:  # todos los destinos se verifican antes de escribir nada
                preflight(cliente, repo)
        if not (opciones.apply and bloqueado):
            for repo in repos:
                propios = {k: r for k, r in registros.items() if r["materializar"] and r["estado"]
                           and cfg["_proyectos"][r["t"]["fields"]["project"]["key"]]["repo_issues"] == repo}
                issues.update(procesar_repo(cliente, repo, propios, cfg, opciones, anotar, acciones))
    finally:
        # También tras un fallo parcial queda constancia de lo ocurrido
        (opciones.salida / "excepciones.jsonl").write_text(
            "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in excepciones), encoding="utf-8")
    guardar(opciones.salida / "plan.json", {
        "fase": opciones.fase, "apply": opciones.apply, "bloqueado": bloqueado,
        "destino": "no verificado" if opciones.sin_red else "verificado",
        "recuentos": contar(registros), "resumen": Counter(a["accion"] for a in acciones), "acciones": acciones,
        "referencias": resolver(referencias, registros, cfg["_proyectos"], issues)})
    print(f"{'apply' if opciones.apply else 'dry-run'}: {len(acciones)} tickets, {len(excepciones)} excepciones")
    return 1 if bloqueado else 0


def main(argv=None, transporte=transporte_urllib, dormir=time.sleep, entorno=os.environ):
    opciones = leer_argumentos(argv)
    try:
        return ejecutar(opciones, transporte, dormir, entorno)
    except (Abortar, ErrorApi) as error:
        print(f"abortado: {error}", file=sys.stderr)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        # Solo el tipo: el mensaje podría arrastrar contenido del origen
        print(f"abortado: entrada no válida ({type(error).__name__})", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
