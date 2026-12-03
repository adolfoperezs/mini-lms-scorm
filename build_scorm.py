#!/usr/bin/env python3
"""Genera paquetes SCORM 1.2 a partir de un zip de materiales de unidad (como el de revisión de C01).

Uso:
    python build_scorm.py                                     # C01: un paquete por cada video del zip
    python build_scorm.py --zip unidades/x/x-materiales.zip --video ruta/al/video.mp4
    python build_scorm.py --variantes tavus                   # solo uno de los videos
    python build_scorm.py --nota-aprobacion 80                # añade masteryscore y estado passed/failed
"""

import argparse
import hashlib
import html
import json
import re
import shutil
import sys
import tempfile
import textwrap
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

RAIZ = Path(__file__).resolve().parent
PLANTILLA = RAIZ / "plantilla"
ZIP_POR_DEFECTO = RAIZ.parent / "c01-materiales-videos-nuevos-REVISION.zip"

# Nombres con mayúsculas propias; el resto de los videos se rotula con el nombre del archivo.
ETIQUETAS_VIDEO = {"tavus": "Tavus", "heygen": "HeyGen", "presentador": "Presentador"}
# Clave de sección del SCO -> ruta base (sin extensión) dentro del zip de materiales.
DOCUMENTOS = {
    "guia": "materiales/guia/participant-guide",
    "practica": "materiales/practica/practice-worksheet",
    "prompts": "materiales/prompts/prompt-workbook",
}
TEXTO_DESCARGA = {
    "guia": "Descargar la guía en PDF",
    "practica": "Descargar la hoja de práctica en PDF",
    "prompts": "Descargar el cuaderno de prompts en PDF",
}
QUIZ = "uso-interno/evaluacion/quiz-bank.json"


def leer_fuente(ruta_zip):
    """Devuelve ({entrada: bytes}, manifest) tras comprobar las huellas SHA-256 declaradas en manifest.json."""
    with zipfile.ZipFile(ruta_zip) as z:
        archivos = {n: z.read(n) for n in z.namelist() if not n.endswith("/")}
    manifiesto = json.loads(archivos["manifest.json"])
    for art in manifiesto["sourceArtifacts"]:
        datos = archivos.get(art["entry"])
        if datos is None:
            sys.exit(f"Falta {art['entry']} en {ruta_zip.name}")
        if hashlib.sha256(datos).hexdigest() != art["sha256"]:
            sys.exit(f"La huella SHA-256 de {art['entry']} no coincide con manifest.json")
    return archivos, manifiesto


def videos_disponibles(archivos, externos):
    """{clave: (etiqueta, nombre_archivo, origen, del_zip, srt)} con los videos del zip y los indicados con --video.

    srt es el texto de los subtítulos (.srt con el mismo nombre que el video, junto a él) o None.
    """
    videos = {}

    def agregar(nombre, origen, del_zip, srt=None):
        stem = Path(nombre).stem.lower()
        primero = stem.split("-")[0]
        clave = primero if primero in ETIQUETAS_VIDEO else re.sub(r"[^a-z0-9]+", "-", stem).strip("-")[:40] or "video"
        base, n = clave, 2
        while clave in videos:
            clave, n = f"{base}-{n}", n + 1
        videos[clave] = (ETIQUETAS_VIDEO.get(clave, Path(nombre).stem), Path(nombre).name, origen, del_zip, srt)

    for entrada in sorted(archivos):
        if entrada.startswith("videos-nuevos/") and entrada.lower().endswith(".mp4"):
            srt = archivos.get(entrada[:-4] + ".srt")
            agregar(entrada, archivos[entrada], True, srt.decode("utf-8-sig") if srt else None)
    for ruta in externos:
        if not ruta.is_file():
            sys.exit(f"No se encontró el video: {ruta}")
        srt = ruta.with_suffix(".srt")
        agregar(ruta.name, ruta, False, srt.read_text(encoding="utf-8-sig") if srt.is_file() else None)
    return videos


def fragmento(html_doc, clave):
    """Extrae el <main> de un material HTML y lo adapta para insertarlo como sección del SCO."""
    m = re.search(r"<main>(.*)</main>", html_doc, re.S)
    if not m:
        sys.exit(f"No se encontró <main> en el material '{clave}'")
    frag = m.group(1)
    # Los tres materiales usan los mismos id (s1, s2...): se prefijan para que no choquen.
    frag = re.sub(r'(id|href)="(#?)(s\d+)"', rf'\1="\2{clave}-\3"', frag)
    # El h1 de la página es el título del curso, así que cada material baja un nivel.
    for n in (3, 2, 1):
        frag = re.sub(rf"<(/?)h{n}\b", rf"<\1h{n + 1}", frag)
    # Dentro del marco del LMS, los enlaces externos deben abrirse aparte.
    frag = re.sub(r'<a href="(https?://[^"]+)"', r'<a href="\1" target="_blank" rel="noopener">', frag)
    return frag.strip()


def json_en_script(obj):
    return json.dumps(obj, ensure_ascii=False).replace("</", "<\\/")


RE_TIEMPO_SRT = re.compile(r"(\d{2}:\d{2}:\d{2}),(\d{3})")


def srt_a_vtt(srt):
    """Convierte subtítulos SRT a WebVTT, el formato que entiende <track>."""
    cuerpo = srt.replace("\r\n", "\n").replace("\r", "\n").strip()
    return "WEBVTT\n\n" + RE_TIEMPO_SRT.sub(r"\1.\2", cuerpo) + "\n"


def srt_a_texto(srt, titulo):
    """Transcripción en texto plano: solo las líneas de diálogo, unidas en párrafos de ~100 caracteres."""
    lineas = []
    for linea in srt.replace("\r", "").split("\n"):
        linea = linea.strip()
        if linea and not linea.isdigit() and "-->" not in linea:
            lineas.append(linea)
    return f"Transcripción · {titulo}\n\n" + textwrap.fill(" ".join(lineas), 100) + "\n"


def seccion_video(nombre, nota, vtt=None, transcripcion=None):
    pista = (f'\n      <track kind="captions" srclang="es" label="Español" src={quoteattr("media/" + vtt)}>\n    '
             if vtt else "")
    descarga = (f'    <p class="descarga"><a href={quoteattr("materiales/" + transcripcion)} download>'
                "Descargar la transcripción</a></p>\n" if transcripcion else "")
    return (
        '<section id="sec-video" class="seccion" data-clave="video" data-titulo="Video" hidden>\n'
        "    <h2>Video introductorio</h2>\n"
        f"{descarga}"
        f'    <video id="video" controls preload="metadata" playsinline src={quoteattr("media/" + nombre)}>{pista}</video>\n'
        f'    <p class="nota">{html.escape(nota)}</p>\n'
        "  </section>"
    )


def manifiesto_xml(ident, titulo, ficheros, nota):
    mastery = f"\n        <adlcp:masteryscore>{nota}</adlcp:masteryscore>" if nota is not None else ""
    lista = "\n".join(f"      <file href={quoteattr(f)}/>" for f in ficheros)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<manifest identifier="{ident}" version="1.0"
          xmlns="http://www.imsproject.org/xsd/imscp_rootv1p1p2"
          xmlns:adlcp="http://www.adlnet.org/xsd/adlcp_rootv1p2">
  <metadata>
    <schema>ADL SCORM</schema>
    <schemaversion>1.2</schemaversion>
  </metadata>
  <organizations default="org-{ident}">
    <organization identifier="org-{ident}">
      <title>{escape(titulo)}</title>
      <item identifier="item-{ident}" identifierref="sco-{ident}" isvisible="true">
        <title>{escape(titulo)}</title>{mastery}
      </item>
    </organization>
  </organizations>
  <resources>
    <resource identifier="sco-{ident}" type="webcontent" adlcp:scormtype="sco" href="index.html">
{lista}
    </resource>
  </resources>
</manifest>
"""


def construir(archivos, manifiesto, clave_video, video, nota, salida):
    unidad = manifiesto["unitId"]
    curso = manifiesto.get("courseId", unidad.split("-")[0]).upper()
    ident = f"{unidad}-{clave_video}" if video else unidad
    guia = archivos[DOCUMENTOS["guia"] + ".html"].decode("utf-8")
    titulo = html.unescape(re.search(r"<title>(.*?)</title>", guia).group(1))
    antetitulo = manifiesto.get("unitLabel") or f"{curso} · Módulo piloto"

    # El armado ocurre en la carpeta temporal del sistema: así no hay que borrar nada dentro de la carpeta del
    # proyecto, que puede estar sincronizada o protegida contra eliminación.
    tmp = Path(tempfile.mkdtemp(prefix=f"scorm-{ident}-")) / ident
    shutil.copytree(PLANTILLA, tmp, ignore=shutil.ignore_patterns("index.html"))

    if video:
        etiqueta, nombre_mp4, origen, del_zip, srt = video
        (tmp / "media").mkdir()
        if del_zip:
            (tmp / "media" / nombre_mp4).write_bytes(origen)
        else:
            shutil.copyfile(origen, tmp / "media" / nombre_mp4)
        muestra = manifiesto.get("videoSamples") if del_zip else None
        if muestra and muestra.get("approximateSecondsEach"):
            nota_video = f"Muestra continua de aproximadamente {muestra['approximateSecondsEach']} segundos ({etiqueta})."
        else:
            nota_video = f"Video de la unidad ({etiqueta})."
        vtt = transcripcion = None
        if srt:
            stem = Path(nombre_mp4).stem
            vtt = f"{stem}.vtt"
            transcripcion = f"transcripcion-{stem}.txt"
            (tmp / "media" / vtt).write_text(srt_a_vtt(srt), encoding="utf-8")
            (tmp / "materiales").mkdir(exist_ok=True)
            (tmp / "materiales" / transcripcion).write_text(srt_a_texto(srt, titulo), encoding="utf-8")
            nota_video += " Incluye subtítulos en español (botón CC del reproductor) y transcripción descargable."
        elif muestra and muestra.get("separateCaptionsOrTranscriptSupplied") is False:
            nota_video += " Esta muestra no incluye subtítulos ni transcripción."
        antetitulo += f" · Video {etiqueta}"
        titulo_paquete = f"{curso} · {titulo} (video {etiqueta})"
    else:
        titulo_paquete = f"{curso} · {titulo}"

    descargas = {}
    for clave, base in DOCUMENTOS.items():
        pdf = base + ".pdf"
        if pdf in archivos:
            (tmp / "materiales").mkdir(exist_ok=True)
            (tmp / "materiales" / Path(pdf).name).write_bytes(archivos[pdf])
            descargas[clave] = (f'<p class="descarga"><a href="materiales/{Path(pdf).name}" download>'
                                f"{TEXTO_DESCARGA[clave]}</a></p>")
        else:
            descargas[clave] = ""

    quiz = json.loads(archivos[QUIZ])
    valores = {
        "TITULO": html.escape(titulo, quote=False),
        "ANTETITULO": html.escape(antetitulo, quote=False),
        "SECCION_VIDEO": seccion_video(nombre_mp4, nota_video, vtt, transcripcion) if video else "",
        "GUIA": fragmento(guia, "guia"),
        "PRACTICA": fragmento(archivos[DOCUMENTOS["practica"] + ".html"].decode("utf-8"), "practica"),
        "PROMPTS": fragmento(archivos[DOCUMENTOS["prompts"] + ".html"].decode("utf-8"), "prompts"),
        "DESCARGA_GUIA": descargas["guia"],
        "DESCARGA_PRACTICA": descargas["practica"],
        "DESCARGA_PROMPTS": descargas["prompts"],
        "QUIZ_JSON": json_en_script({
            "id": quiz["id"],
            "items": [{k: it[k] for k in ("id", "question", "options", "correct", "points")} for it in quiz["items"]],
        }),
        "CONFIG_JSON": json_en_script({"unidad": unidad, "variante": video[0] if video else None, "notaAprobacion": nota}),
    }
    plantilla = (PLANTILLA / "index.html").read_text(encoding="utf-8")
    # Una sola pasada para que el contenido insertado nunca se interprete como marcador.
    pagina = re.sub(r"\{\{(\w+)\}\}", lambda m: valores[m.group(1)], plantilla)
    (tmp / "index.html").write_text(pagina, encoding="utf-8")

    ficheros = sorted(p.relative_to(tmp).as_posix() for p in tmp.rglob("*") if p.is_file())
    (tmp / "imsmanifest.xml").write_text(manifiesto_xml(ident, titulo_paquete, ficheros, nota), encoding="utf-8")

    destino_zip = salida / f"{ident}-scorm12.zip"
    with zipfile.ZipFile(destino_zip, "w") as z:
        for rel in ["imsmanifest.xml"] + ficheros:
            modo = zipfile.ZIP_STORED if rel.endswith((".mp4", ".pdf")) else zipfile.ZIP_DEFLATED
            z.write(tmp / rel, rel, compress_type=modo)
    shutil.rmtree(tmp.parent, ignore_errors=True)

    # El mini-LMS prueba la carpeta extraída del propio zip: lo que se prueba es exactamente lo que se entrega.
    # Se extrae encima de la versión anterior (sobrescribir no requiere permiso de borrado) y luego se intenta
    # quitar lo que ya no está en el zip; si no se puede, se avisa.
    carpeta = salida / ident
    with zipfile.ZipFile(destino_zip) as z:
        vigentes = set(z.namelist())
        z.extractall(carpeta)
    for p in sorted(carpeta.rglob("*"), reverse=True):
        rel = p.relative_to(carpeta).as_posix()
        if p.is_file() and rel not in vigentes:
            try:
                p.unlink()
            except OSError:
                print(f"Aviso: {carpeta.name}/{rel} ya no está en el zip y no se pudo borrar (no afecta al paquete).")

    return {
        "id": ident,
        "titulo": titulo_paquete,
        "variante": video[0] if video else "Sin video",
        "carpeta": ident,
        "zip": destino_zip.name,
        "bytes": destino_zip.stat().st_size,
        "notaAprobacion": nota,
    }


def nota_valida(texto):
    valor = int(texto)
    if not 0 <= valor <= 100:
        raise argparse.ArgumentTypeError("debe estar entre 0 y 100")
    return valor


def main():
    p = argparse.ArgumentParser(description="Genera paquetes SCORM 1.2 a partir de un zip de materiales de unidad.")
    p.add_argument("--zip", type=Path, default=ZIP_POR_DEFECTO, help="zip de materiales de origen")
    p.add_argument("--video", type=Path, action="append", default=[],
                   help="video externo (.mp4); se puede repetir. Se suma a los de videos-nuevos/ del zip")
    p.add_argument("--variantes", nargs="+", help="genera solo estos videos (por defecto, todos)")
    p.add_argument("--nota-aprobacion", type=nota_valida, default=None,
                   help="0-100; por defecto se usa passMark del banco de preguntas; sin valor, la unidad termina en 'completed'")
    p.add_argument("--salida", type=Path, default=RAIZ / "dist")
    args = p.parse_args()

    if not args.zip.is_file():
        sys.exit(f"No se encontró el zip de origen: {args.zip}")
    archivos, manifiesto = leer_fuente(args.zip)
    if "unitId" not in manifiesto:
        sys.exit("manifest.json no indica 'unitId'")
    nota = args.nota_aprobacion if args.nota_aprobacion is not None else json.loads(archivos[QUIZ]).get("passMark")

    videos = videos_disponibles(archivos, args.video)
    if args.variantes:
        desconocidas = sorted(set(args.variantes) - set(videos))
        if desconocidas:
            sys.exit(f"Variantes desconocidas: {', '.join(desconocidas)}. Disponibles: {', '.join(videos) or 'ninguna'}")
        videos = {k: v for k, v in videos.items() if k in args.variantes}
    if not videos:
        print("Aviso: la unidad no tiene video; el paquete se genera sin la sección de video.")
    args.salida.mkdir(parents=True, exist_ok=True)

    indice = args.salida / "packages.json"
    paquetes = {p["id"]: p for p in json.loads(indice.read_text(encoding="utf-8"))} if indice.exists() else {}
    for clave, video in (videos.items() or [(None, None)]):
        paq = construir(archivos, manifiesto, clave, video, nota, args.salida)
        paquetes[paq["id"]] = paq
        print(f"OK  {paq['zip']}  ({paq['bytes'] / 1e6:.1f} MB)")
    indice.write_text(json.dumps(list(paquetes.values()), ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Paquetes en: {args.salida}")


if __name__ == "__main__":
    main()
