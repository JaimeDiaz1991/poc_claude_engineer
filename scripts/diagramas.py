"""Diagramas SVG de la documentación (ARQ-268): animados con CSS, sin JavaScript ni dependencias.

Puro y determinista: mismos datos, mismos bytes. Lo invoca `scripts/documentacion.py generar`.

Regla de diseño: el estado base (sin animar) de cada SVG es ya el diagrama completo y legible. La
animación solo se añade encima con `@keyframes`, así que la versión estática y la de quien pide «reducir
movimiento» son el mismo dibujo. Gramática visual: docs/documentacion-viva.md.
"""
from __future__ import annotations

from html import escape

TEMAS = {
    "claro": {"fondo": "#faf8f3", "tarjeta": "#ffffff", "marco": "#f1ede3", "linea": "#d9d3c4", "tinta": "#2b2a33",
              "suave": "#5f5c69", "flujo": "#8b8699", "control": "#4b44a8", "agente": "#1c68c4", "motor": "#a8440b",
              "dato": "#6b6878", "persona": "#6a4ce2", "puerta": "#006e5a", "externo": "#6b6878",
              "bien": "#00731a", "mal": "#c22f30", "sobre": "#ffffff"},
    "oscuro": {"fondo": "#1d1c22", "tarjeta": "#2a2931", "marco": "#24232a", "linea": "#4a4756", "tinta": "#ecebf0",
               "suave": "#b0adbb", "flujo": "#8f8a9e", "control": "#a5a0f5", "agente": "#5aa5f5", "motor": "#f08a4f",
               "dato": "#a9a5b8", "persona": "#ab9df5", "puerta": "#2cc4a8", "externo": "#a9a5b8",
               "bien": "#3fc455", "mal": "#f27a7b", "sobre": "#1d1c22"},
}
SANS = "ui-sans-serif,-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif"
MONO = "ui-monospace,SFMono-Regular,Menlo,Consolas,monospace"
NOMBRE_TIPO = {"agente": "AGENTE", "motor": "MOTOR IA", "dato": "REGISTRO", "persona": "PERSONA", "puerta": "PUERTA",
               "externo": "EXTERNO", "control": "ORQUESTADOR"}


def num(v: float) -> str:
    """Número corto y estable para atributos y CSS."""
    return f"{v:.2f}".rstrip("0").rstrip(".")


def eq(v: float, decimales: int = 2) -> str:
    return f"{v:.{decimales}f}".replace(".", ",") + " $eq"


class Lienzo:
    def __init__(self, ancho: int, alto: int, tema: str, animado: bool, titulo: str, descripcion: str):
        self.ancho, self.alto, self.c, self.animado = ancho, alto, TEMAS[tema], animado
        self.titulo, self.descripcion = titulo, descripcion
        self.cuerpo: list[str] = []
        self.css: list[str] = []
        self.n = 0

    # --- primitivas ---
    def pon(self, xml: str) -> None:
        self.cuerpo.append(xml)

    def rect(self, x, y, w, h, relleno, borde="none", r=10, grosor=1.5, extra="") -> None:
        self.pon(f'<rect x="{num(x)}" y="{num(y)}" width="{num(w)}" height="{num(h)}" rx="{num(r)}" '
                 f'fill="{relleno}" stroke="{borde}" stroke-width="{num(grosor)}"{extra}/>')

    def texto(self, x, y, s, tam=14, color=None, peso=400, ancla="start", mono=False, extra="") -> None:
        clase = ' class="m"' if mono else ""
        self.pon(f'<text x="{num(x)}" y="{num(y)}" font-size="{num(tam)}" fill="{color or self.c["tinta"]}" '
                 f'font-weight="{peso}" text-anchor="{ancla}"{clase}{extra}>{escape(s)}</text>')

    def anima(self, reglas: list[tuple[float, str]], total: float, ritmo="linear") -> str:
        """Crea unos @keyframes a partir de (segundo, declaraciones) y devuelve el atributo class."""
        if not self.animado:
            return ""
        self.n += 1
        nombre = f"a{self.n}"
        pasos = "".join(f"{num(min(s / total, 1) * 100)}%{{{d}}}" for s, d in reglas)
        self.css.append(f"@keyframes {nombre}{{{pasos}}}.{nombre}{{animation:{nombre} {num(total)}s {ritmo} infinite}}")
        return f' class="{nombre}"'

    def ventana(self, desde: float, hasta: float, total: float, dentro="opacity:1", fuera="opacity:0") -> str:
        """Visible solo entre dos instantes, con fundido corto."""
        f = 0.25
        reglas = [(0, dentro if desde <= 0 else fuera)]
        if desde > 0:
            reglas += [(desde, fuera), (desde + f, dentro)]
        reglas += [(hasta - f, dentro), (hasta, fuera)] if hasta < total else [(total - f, dentro)]
        reglas.append((total, fuera))
        return self.anima(reglas, total)

    # --- piezas con significado ---
    def nodo(self, x, y, w, h, tipo, titulo, *lineas, numero=None, rotulo=None) -> None:
        """Tarjeta con forma propia por tipo: nunca se distingue solo por el color (lleva rótulo y silueta)."""
        c = self.c[tipo]
        discontinuo = ' stroke-dasharray="6 4"' if tipo == "externo" else ""
        if tipo == "dato":  # cilindro
            e = 7
            self.pon(f'<path d="M{num(x)} {num(y + e)}a{num(w / 2)} {e} 0 0 1 {num(w)} 0v{num(h - 2 * e)}'
                     f'a{num(w / 2)} {e} 0 0 1 {num(-w)} 0z" fill="{self.c["tarjeta"]}" stroke="{c}" stroke-width="1.5"/>')
            self.pon(f'<path d="M{num(x)} {num(y + e)}a{num(w / 2)} {e} 0 0 0 {num(w)} 0" fill="none" stroke="{c}" stroke-width="1.5"/>')
        elif tipo == "puerta":  # esquinas cortadas
            k = 12
            self.pon(f'<path d="M{num(x + k)} {num(y)}H{num(x + w - k)}L{num(x + w)} {num(y + k)}V{num(y + h - k)}'
                     f'L{num(x + w - k)} {num(y + h)}H{num(x + k)}L{num(x)} {num(y + h - k)}V{num(y + k)}z" '
                     f'fill="{self.c["tarjeta"]}" stroke="{c}" stroke-width="1.5"/>')
        else:
            radio = {"agente": h / 2.6, "persona": h / 2.6, "motor": 4, "externo": 4}.get(tipo, 10)
            self.rect(x, y, w, h, self.c["tarjeta"], c, radio, extra=discontinuo)
            if tipo == "control":
                self.rect(x + 4, y + 4, w - 8, h - 8, "none", c, 7, 1)
        cx = x + w / 2
        alto = 15 + 19 + 16 * len(lineas)
        ty = y + (h - alto) / 2 + 11 + (4 if tipo == "dato" else 0)
        etiqueta = rotulo or NOMBRE_TIPO[tipo]
        self.texto(cx, ty, f"{numero} · {etiqueta}" if numero else etiqueta, 10.5, c, 700, "middle", extra=' letter-spacing=".8"')
        self.texto(cx, ty + 19, titulo, 15, peso=650, ancla="middle")
        for i, linea in enumerate(lineas):
            self.texto(cx, ty + 36 + 16 * i, linea, 12.5, self.c["suave"], ancla="middle")

    def flujo(self, puntos, color=None, punta=True, dato=False, viaje=0.0) -> None:
        """Línea ortogonal. `dato`: discontinua (información). `viaje`: segundos por vuelta del pulso que la recorre."""
        color = color or self.c["flujo"]
        d = "M" + "L".join(f"{num(x)} {num(y)}" for x, y in puntos)
        trazo = ' stroke-dasharray="5 5"' if dato else ""
        self.pon(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="2" stroke-linejoin="round"{trazo}/>')
        if punta:
            (x1, y1), (x2, y2) = puntos[-2], puntos[-1]
            dx, dy = (x2 > x1) - (x2 < x1), (y2 > y1) - (y2 < y1)
            a = 7
            esquinas = [(x2, y2), (x2 - dx * a - dy * a * .6, y2 - dy * a - dx * a * .6),
                        (x2 - dx * a + dy * a * .6, y2 - dy * a + dx * a * .6)]
            self.pon(f'<path d="M{"L".join(f"{num(x)} {num(y)}" for x, y in esquinas)}z" fill="{color}"/>')
        if viaje and self.animado:
            largo = sum(abs(b[0] - a[0]) + abs(b[1] - a[1]) for a, b in zip(puntos, puntos[1:]))
            t, reglas = 0.0, [(0, f"transform:translate({num(puntos[0][0])}px,{num(puntos[0][1])}px);opacity:0")]
            for a, b in zip(puntos, puntos[1:]):
                t += (abs(b[0] - a[0]) + abs(b[1] - a[1])) / largo * viaje * .8
                reglas.append((t, f"transform:translate({num(b[0])}px,{num(b[1])}px);opacity:1"))
            reglas.insert(1, (viaje * .06, "opacity:1"))
            reglas.append((viaje * .86, f"transform:translate({num(puntos[-1][0])}px,{num(puntos[-1][1])}px);opacity:0"))
            reglas.append((viaje, f"transform:translate({num(puntos[-1][0])}px,{num(puntos[-1][1])}px);opacity:0"))
            self.pon(f'<circle r="4.5" fill="{self.c["control"]}" opacity="0"{self.anima(reglas, viaje)}/>')

    def rotulo(self, x, y, s, ancla="middle", tam=12) -> None:
        """Etiqueta de una flecha, con halo del color de fondo para que la línea no la tape."""
        self.texto(x, y, s, tam, self.c["suave"], ancla=ancla,
                   extra=f' paint-order="stroke" stroke="{self.c["fondo"]}" stroke-width="5" stroke-linejoin="round"')

    def svg(self) -> str:
        estilo = f"text{{font-family:{SANS}}}.m{{font-family:{MONO}}}" + "".join(self.css)
        if self.animado:
            estilo += "@media (prefers-reduced-motion:reduce){*{animation:none!important}}"
        return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.ancho} {self.alto}" width="{self.ancho}" '
                f'height="{self.alto}" role="img" aria-labelledby="t d">\n'
                f'<!-- GENERADO por scripts/documentacion.py: no lo edites a mano. -->\n'
                f'<title id="t">{escape(self.titulo)}</title>\n<desc id="d">{escape(self.descripcion)}</desc>\n'
                f'<style>{estilo}</style>\n'
                f'<rect width="{self.ancho}" height="{self.alto}" rx="14" fill="{self.c["fondo"]}"/>\n'
                + "\n".join(self.cuerpo) + "\n</svg>\n")


# --- 1. El viaje de un ticket ------------------------------------------------------------------
def viaje(tema: str, animado: bool, caso: dict) -> str:
    """Recorrido completo con el coste acumulado. Los importes salen de `caso` (docs/datos/consumo.json)."""
    pasos = caso["pasos"]
    acumulado, sumas = 0.0, []
    for p in pasos:
        acumulado += p["coste"]
        sumas.append(acumulado)
    total = acumulado
    L = Lienzo(960, 500, tema, animado, f"El viaje de un ticket: {caso['clave']}, caso real",
               f"El ticket sale de Jira, el despachador lo elige y el agente planifica, implementa y revisa. La validación "
               f"falla, vuelve a implementar, se valida de nuevo, abre un PR con CI, lo fusiona una persona y se publica. "
               f"Coste registrado: {eq(total)}.")
    c = L.c
    L.texto(32, 42, "El viaje de un ticket", 21, peso=700)
    L.texto(32, 63, f"{caso['clave']} · ejecución real · talla {caso['talla']} · motor {caso['motor']} ({caso['modelo']})",
            13, c["suave"])

    W, H, y1, y2 = 160, 88, 88, 246
    col = [32 + i * 184 for i in range(5)]
    m1, m2 = y1 + H / 2, y2 + H / 2
    cx = [x + W / 2 for x in col]
    L.flujo([(col[0] + W, m1), (col[1] - 2, m1)])
    L.flujo([(col[1] + W, m1), (col[2] - 2, m1)])
    L.flujo([(col[2] + W, m1), (col[3] - 2, m1)])
    L.flujo([(col[3] + W, m1), (col[4] - 2, m1)])
    L.flujo([(cx[4] + 30, y1 + H), (cx[4] + 30, y2 - 2)])
    L.flujo([(col[4], m2), (col[3] + W + 2, m2)])
    L.flujo([(col[3], m2), (col[2] + W + 2, m2)])
    L.flujo([(col[2], m2), (col[1] + W + 2, m2)])
    L.flujo([(col[1], m2), (cx[0], m2), (cx[0], y1 + H + 2)], dato=True)
    medio = (y1 + H + y2) / 2
    L.flujo([(cx[4] - 40, y2), (cx[4] - 40, medio), (cx[3], medio), (cx[3], y1 + H + 2)], c["mal"], dato=True)
    L.rotulo((cx[3] + cx[4] - 40) / 2, medio - 8, "✗ falla: corrige")
    L.rotulo(cx[4] + 38, medio + 4, "valida", "start")
    L.rotulo(cx[0] + 10, medio + 24, "cierra el ticket", "start")

    nodos = [(0, y1, "externo", "Ticket", "Jira, con criterios"), (1, y1, "control", "Despachador", "elige y reclama"),
             (2, y1, "agente", "Planifica", "checkpoint 1"), (3, y1, "agente", "Implementa", "código y tests"),
             (4, y1, "agente", "Revisa", "contexto separado"), (4, y2, "puerta", "Validación", "criterios, copia limpia"),
             (3, y2, "puerta", "PR + CI", "tests y revisión"), (2, y2, "persona", "Fusión", "riesgo alto"),
             (1, y2, "externo", "Publicación", f"release {caso['version']}")]
    for i, (k, y, tipo, titulo, linea) in enumerate(nodos, 1):
        L.nodo(col[k], y, W, H, tipo, titulo, linea, numero=i)

    # Guion: (nodo, segundos parado, texto, importes ya gastados)
    n = [(cx[k], y) for k, y, *_ in nodos]
    f = {p["id"]: p for p in pasos}
    guion = [
        (0, 1.6, "1 · Una persona escribe la necesidad con criterios de aceptación", 0),
        (1, 2.0, f"2 · El despachador la elige: cabe en el presupuesto (tope {eq(caso['tope'])})", 0),
        (2, 1.6, "3 · El agente fija un plan y lo guarda como checkpoint", 0),
        (3, 1.8, "4 · Implementa con tests en un worktree aislado", 0),
        (4, 1.8, f"5 · Un revisor con contexto separado aprueba: {eq(f['construccion']['coste'])} en {f['construccion']['minutos']:.0f} min".replace(".", ","), 1),
        (5, 2.2, "6 · Un validador independiente comprueba los criterios… y uno falla", 2),
        (3, 2.2, "4 · Vuelve al agente solo con los escenarios fallidos", 3),
        (5, 2.0, "6 · Segunda validación: todos los escenarios pasan", 4),
        (6, 1.8, "7 · Pull request: CI y revisión externa", 4),
        (7, 2.0, "8 · Toca el motor, así que el riesgo es alto: fusiona una persona", 4),
        (8, 2.4, f"9 · Publicado en {caso['version']} y ticket cerrado", 4),
    ]
    rutas = {(4, 5): [(cx[4] + 30, y1 + H), (cx[4] + 30, y2)],
             (5, 3): [(cx[4] - 40, y2), (cx[4] - 40, medio), (cx[3], medio), (cx[3], y1 + H)],
             (3, 5): [(cx[3], y1 + H), (cx[3], medio), (cx[4] - 40, medio), (cx[4] - 40, y2)]}
    paso = 0.7
    T = sum(g[1] for g in guion) + paso * (len(guion) - 1) + 0.8
    borde = lambda i: (n[i][0], n[i][1])  # el testigo se posa en el borde superior de la tarjeta
    t, mov, entradas = 0.0, [], []
    for j, (i, dur, _, _) in enumerate(guion):
        x, y = borde(i)
        mov += [(t, (x, y)), (t + dur, (x, y))]
        entradas.append((t, t + dur))
        t += dur
        if j + 1 < len(guion):
            for q, (px, py) in enumerate(rutas.get((i, guion[j + 1][0]), []), 1):
                mov.append((t + paso * q / (len(rutas[(i, guion[j + 1][0])]) + 1), (px, py)))
            t += paso
    if animado:
        for i in range(len(nodos)):
            reglas = [(0.0, "opacity:0")] if not (guion[0][0] == i) else [(0.0, "opacity:1")]
            for j, (a, b) in enumerate(entradas):
                if guion[j][0] == i:
                    if a > 0:
                        reglas += [(a - .15, "opacity:0"), (a, "opacity:1")]
                    reglas += [(b, "opacity:1"), (b + .3, "opacity:0")]
            reglas.append((T, "opacity:0"))
            k, y = nodos[i][0], nodos[i][1]
            color = c[nodos[i][2]]
            L.rect(col[k] - 5, y - 5, W + 10, H + 10, "none", color, 16, 3, f' opacity="0"{L.anima(reglas, T)}')
        reglas = [(s, f"transform:translate({num(x)}px,{num(y)}px);opacity:1") for s, (x, y) in mov]
        x, y = mov[-1][1]
        reglas.append((T, f"transform:translate({num(x)}px,{num(y)}px);opacity:0"))
        L.pon(f'<g opacity="0"{L.anima(reglas, T, "ease-in-out")}><circle r="11" fill="{c["fondo"]}" stroke="{c["control"]}" '
              f'stroke-width="3"/><path d="M-4 -3h8M-4 0h8M-4 3h5" stroke="{c["control"]}" stroke-width="1.5"/></g>')

    # Panel inferior: qué pasa ahora y cuánto llevamos
    py = 366
    L.rect(32, py, 896, 108, c["marco"], c["linea"], 10, 1)
    oculto = L.anima([(0, "opacity:0"), (T, "opacity:0")], T)
    resumen = f"{len(pasos)} llamadas al motor · una validación fallida y corregida · la revisión del PR en GitHub no está incluida"
    L.texto(52, py + 30, resumen, 14.5, peso=600, extra=oculto)
    if animado:
        for (a, b), (_, _, texto, _) in zip(entradas, guion):
            L.texto(52, py + 30, texto, 15.5, peso=600, extra=f' opacity="0"{L.ventana(a, min(b + paso, T), T)}')
    bx, bw, by = 52, 700, py + 46
    L.rect(bx, by, bw, 14, c["tarjeta"], c["linea"], 3, 1)
    x = bx
    inicio = {}
    for (a, _), g in zip(entradas, guion):
        for q in range(g[3]):
            inicio.setdefault(q, a)
    for q, p in enumerate(pasos):
        w = p["coste"] / total * bw
        color = c["puerta"] if p["tipo"] == "validacion" else c["agente"]
        extra = ""
        if animado:
            a = inicio[q]
            extra = L.anima([(0, "transform:scaleX(0)"), (a, "transform:scaleX(0)"), (a + 1, "transform:scaleX(1)"),
                             (T - .3, "transform:scaleX(1)"), (T, "transform:scaleX(0)")], T)
            extra += ' style="transform-box:fill-box;transform-origin:left"'
        L.rect(x + 1, by + 1, w - 2, 12, color, r=2, extra=extra)
        L.texto(x + w / 2, by + 32, p["etiqueta"], 12, c["suave"], ancla="middle")
        L.texto(x + w / 2, by + 48, eq(p["coste"]).replace(" $eq", ""), 12, c["tinta"], 600, "middle", True)
        x += w
    L.texto(906, by - 1, "COSTE ACUMULADO", 10.5, c["suave"], 700, "end", extra=' letter-spacing=".6"')
    if animado:
        hitos = [(0.0, 0.0)] + [(inicio[q] + .5, s) for q, s in enumerate(sumas)]
        for q, (a, s) in enumerate(hitos):
            fin = hitos[q + 1][0] if q + 1 < len(hitos) else T
            L.texto(906, by + 24, eq(s), 21, peso=700, ancla="end", mono=True, extra="")
            L.cuerpo[-1] = L.cuerpo[-1].replace(' class="m"', "").replace("<text ", f'<text font-family="{MONO}" opacity="0"{L.ventana(a, fin, T)} ')
        L.pon(f"<g{oculto}>")
    L.texto(906, by + 24, eq(total), 21, peso=700, ancla="end", mono=True)
    if animado:
        L.pon("</g>")
    L.texto(906, by + 46, "cuota, no factura", 11.5, c["suave"], ancla="end")
    return L.svg()


# --- 2. Arquitectura ---------------------------------------------------------------------------
def arquitectura(tema: str, animado: bool, motores: list[dict]) -> str:
    L = Lienzo(960, 590, tema, animado, "Arquitectura de la factoría",
               "Una persona crea tickets en Jira. El núcleo de la factoría elige el ticket, llama a un motor de IA a través de "
               "un contrato común, guarda checkpoints y gasto, valida el resultado, abre un PR y, según el riesgo del diff, "
               "decide quién lo fusiona. El código vive en un worktree del repositorio del producto y se publica al fusionar.")
    c = L.c
    L.texto(32, 42, "Arquitectura de la factoría", 21, peso=700)
    L.texto(32, 63, "El núcleo orquesta; los motores se intercambian; el producto conserva su repo, su CI y sus reglas",
            13, c["suave"])
    L.rect(236, 84, 448, 358, c["marco"], c["linea"], 14, 1.5)
    L.texto(256, 108, "NÚCLEO DE LA FACTORÍA", 11, c["control"], 700, extra=' letter-spacing="1"')
    L.rect(728, 84, 200, 358, c["marco"], c["linea"], 14, 1.5)
    L.texto(748, 108, "MOTORES", 11, c["motor"], 700, extra=' letter-spacing="1"')
    W, H = 188, 84
    x1, x2, f1, f2, f3, f4 = 256, 476, 122, 236, 342, 484
    A = 160
    # flujos (debajo de las tarjetas)
    L.flujo([(32 + A, f1 + 42), (x1 - 2, f1 + 42)], viaje=3)
    L.flujo([(x1 + W, f1 + 42), (x2 - 2, f1 + 42)], c["control"], viaje=2.4)
    L.flujo([(x2 + W, f1 + 42), (726, f1 + 42)], c["control"], viaje=2.4)
    L.flujo([(x1 + W / 2, f2), (x1 + W / 2, f1 + H + 2)], dato=True)
    L.flujo([(x2 + W / 2 - 30, f1 + H), (x2 + W / 2 - 30, f2 - 2)], dato=True)
    L.flujo([(x2 + W / 2 + 30, f2), (x2 + W / 2 + 30, f1 + H + 2)], dato=True)
    L.flujo([(828, 442), (828, f4 - 2)], viaje=2.4)
    L.flujo([(740, f4 + 42), (x2 + W / 2 + 36, f4 + 42), (x2 + W / 2 + 36, f3 + H + 2)], viaje=3)
    L.flujo([(x2 + W / 2 - 36, f3 + H), (x2 + W / 2 - 36, f4 + 42), (x1 + W + 2, f4 + 42)], c["control"], viaje=2.4)
    L.flujo([(x1 + W / 2 - 30, f4), (x1 + W / 2 - 30, f3 + H + 2)], dato=True)
    L.flujo([(x1 + W / 2 + 30, f3 + H), (x1 + W / 2 + 30, f4 - 2)], c["control"])
    L.flujo([(112, f2 + H), (112, f3 - 2)])
    L.flujo([(x1, f4 + 42), (32 + A + 2, f4 + 42)], viaje=3)
    L.flujo([(32, f4 + 42), (16, f4 + 42), (16, f1 + 42), (30, f1 + 42)], dato=True, viaje=4)
    L.flujo([(112, f2), (112, f1 + H + 2)])
    L.flujo([(x1, f3 + 42), (212, f3 + 42), (212, f2 + 42), (32 + A + 2, f2 + 42)], c["persona"], dato=True)
    L.nodo(32, f1, A, H, "externo", "Jira", "tickets y estados")
    L.nodo(32, f2, A, H, "persona", "Persona", "pide, decide, fusiona")
    L.nodo(32, f3, A, H, "control", "Oficina", "panel web local", rotulo="PANEL")
    L.nodo(x1, f1, W, H, "control", "Selección", "prioridad · talla · cuota")
    L.nodo(x2, f1, W, H, "control", "Contrato de motor", "preflight y tope de gasto", rotulo="ADAPTADORES")
    L.nodo(x1, f2, W, H, "dato", "Consumo", "tokens y coste por fase")
    L.nodo(x2, f2, W, H, "dato", "Checkpoints", "plan · hallazgos · fase")
    L.nodo(x1, f3, W, H, "puerta", "Riesgo", "alto: siempre persona")
    L.nodo(x2, f3, W, H, "puerta", "Validación", "criterios, copia limpia")
    for i, m in enumerate(motores):
        L.nodo(744, f1 + i * 106, 168, H, "motor", m["nombre"], m["linea"])
    L.nodo(740, f4, 188, H, "externo", "Repo del producto", "worktree por ticket", rotulo="GIT")
    L.nodo(x1, f4, W, H, "puerta", "PR + CI", "ruleset de main", rotulo="GITHUB")
    L.nodo(32, f4, A, H, "externo", "Publicación", "Actions, web y release")
    L.rotulo(x1 + W / 2 - 38, 466, "diff", "end")
    L.rotulo(x1 + W / 2 + 38, 466, "quién fusiona", "start")
    L.rotulo(x2 + W / 2 - 44, f4 + 34, "abre PR", "end")
    L.rotulo(840, 466, "commits", "start")
    L.rotulo(678, f4 + 34, "rama")
    return L.svg()


# --- 3. Qué pasa si el motor se agota ----------------------------------------------------------
def recuperacion(tema: str, animado: bool, tallas_local: str) -> str:
    L = Lienzo(960, 432, tema, animado, "Qué pasa cuando un motor agota su cuota",
               "Con cuota, el ticket va al motor principal. Si llega el límite de uso, el ticket vuelve a la cola sin bloquearse, "
               "se conservan worktree y checkpoints, y el despachador pausa hasta el reinicio. Mientras tanto solo avanzan en "
               "opencode local los tickets que una persona etiquetó. Tras el reinicio se retoma desde el último checkpoint.")
    c = L.c
    L.texto(32, 42, "Cuando un motor agota su cuota", 21, peso=700)
    L.texto(32, 63, "Un trabajo a medias conserva sus fases confirmadas. Pasar a otro motor exige que una persona marque el ticket.",
            13, c["suave"])
    detras = len(L.cuerpo)  # los testigos se pintan aquí, para pasar por detrás de las tarjetas
    L.nodo(32, 150, 160, 88, "externo", "Cola", "Jira: Tareas por hacer")
    L.nodo(262, 150, 176, 88, "puerta", "¿Hay cuota?", "cuota real y topes", rotulo="DECISIÓN")
    L.nodo(536, 92, 180, 84, "motor", "Claude", "motor por defecto")
    L.nodo(536, 226, 180, 84, "motor", "opencode + Ollama", f"local · tallas {tallas_local}")
    L.nodo(786, 92, 142, 84, "dato", "Checkpoints", "y worktree")
    L.nodo(786, 226, 142, 84, "puerta", "PR + CI", "revisión y tests")
    ida = [(192, 194), (260, 194)]
    a_claude = [(438, 178), (488, 178), (488, 134), (534, 134)]
    a_local = [(438, 212), (488, 212), (488, 268), (534, 268)]
    vuelta = [(626, 92), (626, 82), (112, 82), (112, 148)]
    L.flujo(ida)
    L.flujo(a_claude, c["bien"])
    L.flujo(a_local, dato=True)
    L.flujo([(716, 134), (784, 134)], dato=True)
    L.flujo([(716, 268), (784, 268)])
    L.flujo(vuelta, c["mal"], dato=True)
    L.rotulo(330, 100, "límite de uso: vuelve a la cola, sin «bloqueado»")
    L.rotulo(484, 126, "sí", "end")
    L.rotulo(484, 262, "no", "end")
    L.rotulo(626, 330, "solo con la etiqueta «motor-opencode»")
    fases = [("1 · Con cuota", "El ticket va a Claude y confirma cada fase en un checkpoint.", ida + a_claude, "agente"),
             ("2 · Límite de uso", "Vuelve a la cola. Si el agente iba a medias, guarda plan y fase. Pausa.", vuelta, "agente"),
             ("3 · Durante la pausa", "Solo avanza en local lo que una persona marcó como apto.", ida + a_local, "otro"),
             ("4 · Tras el reinicio", "Claude retoma el ticket desde la última fase confirmada.", ida + a_claude, "agente")]
    D, T = 4.0, 16.0
    for i, (titulo, texto, puntos, _) in enumerate(fases):
        x = 32 + i * 227
        L.rect(x, 344, 215, 72, c["marco"], c["linea"], 8, 1)
        if animado:
            L.rect(x, 344, 215, 72, "none", c["control"], 8, 2.5, f' opacity="0"{L.ventana(i * D, (i + 1) * D, T)}')
        L.texto(x + 12, 363, titulo, 13, peso=700)
        palabras, lineas = texto.split(), [""]
        for p in palabras:
            if len(lineas[-1]) + len(p) > 35:
                lineas.append("")
            lineas[-1] = (lineas[-1] + " " + p).strip()
        for q, linea in enumerate(lineas):
            L.texto(x + 12, 380 + q * 14, linea, 11.5, c["suave"])
        if animado:
            largo = sum(abs(b[0] - a[0]) + abs(b[1] - a[1]) for a, b in zip(puntos, puntos[1:]))
            s, reglas = 0.0, [(0, "opacity:0")]
            pos = lambda p: f"transform:translate({num(p[0])}px,{num(p[1])}px)"
            reglas = [(0, pos(puntos[0]) + ";opacity:0"), (max(i * D, .01), pos(puntos[0]) + ";opacity:0"),
                      (i * D + .3, pos(puntos[0]) + ";opacity:1")]
            for a, b in zip(puntos, puntos[1:]):
                s += (abs(b[0] - a[0]) + abs(b[1] - a[1])) / largo
                reglas.append((i * D + .3 + s * 2.6, pos(b) + ";opacity:1"))
            reglas += [(i * D + 3.6, pos(puntos[-1]) + ";opacity:1"), (i * D + 3.9, pos(puntos[-1]) + ";opacity:0"),
                       (T, pos(puntos[-1]) + ";opacity:0")]
            color = c["motor"] if i == 2 else c["mal"] if i == 1 else c["control"]
            L.cuerpo.insert(detras, f'<circle r="8" fill="{color}" stroke="{c["fondo"]}" stroke-width="2" opacity="0"{L.anima(reglas, T)}/>')
    return L.svg()


# --- Gráficos de coste (estáticos) -------------------------------------------------------------
def barras_fase(tema: str, _animado: bool, fases: list[dict], periodo: str) -> str:
    alto = 104 + 40 * len(fases)
    L = Lienzo(960, alto, tema, False, "Coste registrado por fase",
               "; ".join(f"{f['nombre']}: {eq(f['coste'], 1)} en {f['llamadas']} llamadas" for f in fases))
    c, total, tope = L.c, sum(f["coste"] for f in fases), max(f["coste"] for f in fases)
    L.texto(32, 42, "En qué fase se va el gasto", 21, peso=700)
    L.texto(32, 63, f"{eq(total, 1)} registrados en {sum(f['llamadas'] for f in fases)} llamadas · {periodo}", 13, c["suave"])
    for i, f in enumerate(fases):
        y = 88 + i * 40
        L.texto(230, y + 17, f["nombre"], 14, ancla="end")
        w = max(f["coste"] / tope * 470, 2)
        L.rect(244, y + 2, w, 22, c["agente"], r=4)
        L.texto(244 + w + 12, y + 18, f"{eq(f['coste'], 1)} · {f['coste'] / total * 100:.0f} % · {f['llamadas']} llamadas".replace("$eq", "$eq"),
                13, c["suave"])
    return L.svg()


def tallas(tema: str, _animado: bool, filas: list[dict]) -> str:
    alto = 128 + 46 * len(filas)
    L = Lienzo(960, alto, tema, False, "Coste por ejecución según la talla",
               "; ".join(f"{f['talla']}: mediana {eq(f['mediana'])}, tope {eq(f['tope'])}, {f['n']} ejecuciones" for f in filas))
    c = L.c
    maximo = 3.0
    esc = lambda v: 130 + v / maximo * 560
    L.texto(32, 42, "Cuánto cuesta una ejecución, por talla", 21, peso=700)
    L.texto(32, 63, "Barra: mitad central de las ejecuciones (p25–p75) · punto: mediana · trazo vertical: tope configurado", 13, c["suave"])
    base = 88 + 46 * len(filas)
    for v in (0, 1, 2, 3):
        L.pon(f'<path d="M{num(esc(v))} 84V{base}" stroke="{c["linea"]}" stroke-width="1"/>')
        L.texto(esc(v), base + 20, eq(v, 0), 12, c["suave"], ancla="middle")
    for i, f in enumerate(filas):
        y = 88 + i * 46
        L.texto(100, y + 24, f["talla"], 16, peso=700, ancla="end")
        L.rect(esc(f["p25"]), y + 9, max(esc(f["p75"]) - esc(f["p25"]), 3), 20, c["agente"], r=4, extra=' fill-opacity=".45"')
        L.pon(f'<circle cx="{num(esc(f["mediana"]))}" cy="{y + 19}" r="6" fill="{c["agente"]}" stroke="{c["fondo"]}" stroke-width="2"/>')
        L.pon(f'<path d="M{num(esc(f["tope"]))} {y + 5}v28" stroke="{c["mal"]}" stroke-width="3"/>')
        L.texto(722, y + 24, f"mediana {eq(f['mediana'])} · {f['ok']} de {f['n']} bien", 13, c["suave"])
    return L.svg()
