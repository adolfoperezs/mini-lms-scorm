"""Convierte los materiales en Markdown al HTML imprimible de las unidades y, si hay navegador, a PDF.

Admite solo el subconjunto de Markdown que usan los materiales:
    # / ## / ###            encabezados (h1 = título del documento)
    párrafos                líneas consecutivas se unen con un espacio
    - texto / 1. texto      listas
    - [ ] texto             casilla de verificación (se imprime como □)
    ______                  línea para responder (5 o más guiones bajos)
    <!-- page -->           salto de página
    **negrita**, *cursiva*, [texto](https://...)
"""

import html
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

CSS = (
    "@page{size:Letter;margin:17mm 19mm}*{box-sizing:border-box}body{font:11pt/1.42 Arial,sans-serif;color:#172536;margin:0}"
    "h1{font-size:25pt;line-height:1.12;color:#000;margin:0 0 16pt}h2{font-size:16pt;line-height:1.2;margin:22pt 0 10pt;break-after:avoid}"
    "h3{font-size:12pt;margin:16pt 0 7pt;break-after:avoid}p{margin:0 0 10pt}li{margin:5pt 0}ul,ol{padding-left:18pt;margin:8pt 0 14pt}"
    "a{color:#123e7a;text-underline-offset:2px;overflow-wrap:anywhere}.page{break-after:page}.page:last-child{break-after:auto}"
    ".response-line{border-bottom:1px solid #788493;height:18pt;margin:0 0 7pt}strong{font-weight:700}nav{margin:20px 0} "
    "@media screen{body{max-width:850px;padding:45px;margin:auto}.page{padding:0 0 40px;margin-bottom:32px;border-bottom:1px solid #c8ced4}} "
    "@media print{nav{display:none}}"
)
LINEA_RESPUESTA = '<p class="response-line" aria-label="Espacio para respuesta">&nbsp;</p>'

RE_ENCABEZADO = re.compile(r"^(#{1,6})\s+(.*)$")
RE_RESPUESTA = re.compile(r"^_{5,}$")
RE_CASILLA = re.compile(r"^[-*]\s+\[[ xX]\]\s+(.*)$")
RE_VINETA = re.compile(r"^[-*]\s+(.*)$")
RE_NUMERO = re.compile(r"^\d+[.)]\s+(.*)$")
RE_SALTO = re.compile(r"^<!--\s*page\s*-->$", re.I)


def en_linea(texto):
    """Formato en línea: escapa HTML y aplica enlaces, negrita y cursiva."""
    t = html.escape(texto, quote=False)
    t = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<a href="\2">\1</a>', t)
    t = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", t)
    t = re.sub(r"(?<![*\w])\*(?!\s)(.+?)(?<!\s)\*(?![*\w])", r"<em>\1</em>", t)
    return t


def texto_plano(texto):
    return re.sub(r"<[^>]+>", "", en_linea(texto))


def markdown_a_html(md):
    """Devuelve (html, avisos). El HTML replica la estructura de los materiales de C01."""
    avisos = []
    paginas = [[]]
    indice = []
    contador = 0
    parrafo = []
    lista = None  # (etiqueta, [items])

    def cerrar_parrafo():
        if parrafo:
            paginas[-1].append(f"<p>{en_linea(' '.join(parrafo))}</p>")
            parrafo.clear()

    def cerrar_lista():
        nonlocal lista
        if lista:
            etiqueta, items = lista
            paginas[-1].append(f"<{etiqueta}>\n" + "\n".join(f"<li>{i}</li>" for i in items) + f"\n</{etiqueta}>")
            lista = None

    def agregar_item(etiqueta, contenido):
        nonlocal lista
        cerrar_parrafo()
        if lista and lista[0] != etiqueta:
            cerrar_lista()
        if not lista:
            lista = (etiqueta, [])
        lista[1].append(contenido)

    for n, cruda in enumerate(md.splitlines(), 1):
        linea = cruda.strip()
        if not linea:
            cerrar_parrafo()
            cerrar_lista()
            continue
        if RE_SALTO.match(linea):
            cerrar_parrafo()
            cerrar_lista()
            paginas.append([])
            continue
        m = RE_ENCABEZADO.match(linea)
        if m:
            cerrar_parrafo()
            cerrar_lista()
            nivel = len(m.group(1))
            if nivel > 3:
                avisos.append(f"línea {n}: encabezado de nivel {nivel} convertido a ###")
                nivel = 3
            contador += 1
            ident = f"s{contador}"
            paginas[-1].append(f'<h{nivel} id="{ident}">{en_linea(m.group(2))}</h{nivel}>')
            if nivel == 2:
                indice.append(f'<a href="#{ident}">{en_linea(m.group(2))}</a>')
            continue
        if RE_RESPUESTA.match(linea):
            cerrar_parrafo()
            cerrar_lista()
            paginas[-1].append(LINEA_RESPUESTA)
            continue
        m = RE_CASILLA.match(linea)
        if m:
            agregar_item("ul", "□ " + en_linea(m.group(1)))
            continue
        m = RE_VINETA.match(linea)
        if m:
            agregar_item("ul", en_linea(m.group(1)))
            continue
        m = RE_NUMERO.match(linea)
        if m:
            agregar_item("ol", en_linea(m.group(1)))
            continue
        if lista and cruda[:1] in (" ", "\t"):
            lista[1][-1] += " " + en_linea(linea)  # continuación de un ítem
            continue
        if linea.startswith(("|", ">", "```", "![")):
            avisos.append(f"línea {n}: sintaxis no admitida ({linea[:12]}…), se imprime como párrafo")
        cerrar_lista()
        parrafo.append(linea)
    cerrar_parrafo()
    cerrar_lista()

    paginas = [p for p in paginas if p]
    titulo_m = re.search(r"^#\s+(.*)$", md, re.M)
    if not titulo_m:
        avisos.append("el documento no tiene título (# …)")
    titulo = texto_plano(titulo_m.group(1)) if titulo_m else "Documento"
    cuerpo = '\n</section><section class="page">\n'.join("\n".join(p) for p in paginas)
    salida = (
        f'<!doctype html><html lang="es"><head><meta charset="utf-8"><title>{titulo}</title><style>{CSS}</style></head>'
        f'<body><nav aria-label="Índice">{" · ".join(indice)}</nav><main><section class="page">{cuerpo}</section></main></body></html>'
    )
    return salida, avisos


def quiz_a_markdown(quiz, curso):
    """Versión legible del banco de preguntas para revisión humana (formato de quiz-bank.md de C01)."""
    items = quiz["items"]
    umbral = "sin umbral oficial" if quiz.get("passMark") is None else f"umbral de aprobación {quiz['passMark']} %"
    partes = [
        f"# Banco formativo {curso}",
        "",
        f"{len(items)} preguntas. Un punto por pregunta; {umbral}. Clave y retroalimentación para edición y revisión humana.",
    ]
    for it in items:
        partes += ["", f"## {it['id']} {it['question']}",
                   f"Fuente: {it['sourceSection']}. Puntos: {it['points']}. Clave: {'ABC'[it['correct']]}"]
        for j, op in enumerate(it["options"]):
            partes += ["", f"**{'ABC'[j]}. {op['text']}**", op["feedback"]]
    return "\n".join(partes) + "\n"


def buscar_navegador():
    """Edge o Chrome para imprimir PDF en modo headless; NAVEGADOR_PDF tiene prioridad."""
    candidatos = [
        os.environ.get("NAVEGADOR_PDF"),
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        shutil.which("chromium"), shutil.which("google-chrome"), shutil.which("microsoft-edge"),
    ]
    return next((c for c in candidatos if c and Path(c).is_file()), None)


def html_a_pdf(ruta_html, ruta_pdf, navegador, espera_max=60):
    destino = Path(ruta_pdf).resolve()
    destino.unlink(missing_ok=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as perfil:
        subprocess.run(
            [navegador, "--headless=new", "--disable-gpu", "--no-pdf-header-footer", "--no-first-run",
             f"--user-data-dir={perfil}", f"--print-to-pdf={destino}", Path(ruta_html).resolve().as_uri()],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120,
        )
        # En Windows el proceso lanzador puede terminar antes de que el PDF esté escrito.
        tamano = -1
        for _ in range(espera_max * 4):
            if destino.is_file() and destino.stat().st_size == tamano and tamano > 0:
                return
            tamano = destino.stat().st_size if destino.is_file() else -1
            time.sleep(0.25)
    raise RuntimeError(f"el navegador no generó {destino}")
