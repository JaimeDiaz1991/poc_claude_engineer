"""Recompone la página de la Oficina (HTML, CSS y JS separados) para los tests que la leen entera."""
import re
from pathlib import Path

OFICINA = Path(__file__).resolve().parent.parent / "oficina"


def html() -> str:
    """index.html con todo el CSS en un único <style> y todo el JS en un único <script>, en su orden."""
    pagina = (OFICINA / "index.html").read_text(encoding="utf-8")
    for patron, etiqueta in ((r'<link rel="stylesheet" href="/([a-z]+\.css)">\n', "style"),
                             (r'<script src="/([a-z]+\.js)"></script>\n', "script")):
        nombres = re.findall(patron, pagina)
        junto = "".join((OFICINA / n).read_text(encoding="utf-8") for n in nombres)
        inicio = pagina.index(re.search(patron, pagina).group(0))
        pagina = re.sub(patron, "", pagina)
        pagina = f"{pagina[:inicio]}<{etiqueta}>\n{junto}</{etiqueta}>\n{pagina[inicio:]}"
    return pagina
