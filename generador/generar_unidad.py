#!/usr/bin/env python3
"""Genera una unidad nueva (guía, práctica, prompts, clave y preguntas) con la API de Claude.

Flujo:
    1. python generador/generar_unidad.py generar generador/ejemplo-brief.json
    2. Revisar y editar unidades/<unidad>/**/*.md y quiz-bank.json (ver REVISION.md)
    3. python generador/generar_unidad.py empaquetar unidades/<unidad>
    4. python build_scorm.py --zip unidades/<unidad>/<unidad>-materiales.zip --video ruta/al/video.mp4

Requiere `pip install -r generador/requirements.txt` y la variable ANTHROPIC_API_KEY.
"""

import argparse
import base64
import hashlib
import json
import re
import shutil
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import render

RAIZ = Path(__file__).resolve().parent
PROYECTO = RAIZ.parent
EJEMPLO_POR_DEFECTO = PROYECTO.parent / "c01-materiales-videos-nuevos-REVISION.zip"
SALIDA_POR_DEFECTO = PROYECTO / "unidades"

# Clave en la respuesta del modelo -> ruta base (sin extensión) dentro de la unidad, igual que en el zip de C01.
DOCUMENTOS = {
    "guia_md": "materiales/guia/participant-guide",
    "practica_md": "materiales/practica/practice-worksheet",
    "prompts_md": "materiales/prompts/prompt-workbook",
    "clave_md": "uso-interno/evaluacion/correction-key",
}
QUIZ_JSON = "uso-interno/evaluacion/quiz-bank.json"
QUIZ_MD = "uso-interno/evaluacion/quiz-bank.md"
CARPETAS_ENTREGA = ("materiales", "uso-interno", "videos-nuevos")

# USD por millón de tokens: entrada, salida, lectura de caché, escritura de caché (5 min).
PRECIOS = {
    "claude-opus-5-5": (4.00, 20.00, 0.20, 5.00),
    "claude-sonnet-5-5": (2.00, 10.00, 0.20, 2.50),
}

OPCION = {
    "type": "object",
    "properties": {"text": {"type": "string"}, "feedback": {"type": "string"}},
    "required": ["text", "feedback"],
    "additionalProperties": False,
}
PREGUNTA = {
    "type": "object",
    "properties": {
        "id": {"type": "string"},
        "sourceSection": {"type": "string"},
        "objective": {"type": "string"},
        "question": {"type": "string"},
        "correct": {"type": "integer", "enum": [0, 1, 2]},
        "options": {"type": "array", "items": OPCION},
    },
    "required": ["id", "sourceSection", "objective", "question", "correct", "options"],
    "additionalProperties": False,
}
ESQUEMA = {
    "type": "object",
    "properties": {
        "titulo": {"type": "string", "description": "Título de la unidad; igual al encabezado # de la guía."},
        "guia_md": {"type": "string"},
        "practica_md": {"type": "string"},
        "prompts_md": {"type": "string"},
        "clave_md": {"type": "string"},
        "preguntas": {"type": "array", "items": PREGUNTA},
        "advertencias": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["titulo", "guia_md", "practica_md", "prompts_md", "clave_md", "preguntas", "advertencias"],
    "additionalProperties": False,
}


# ---------- Brief y contexto ----------

def leer_brief(ruta):
    brief = json.loads(Path(ruta).read_text(encoding="utf-8"))
    faltan = [c for c in ("curso", "unidad", "tema", "resultado_aprendizaje") if not brief.get(c)]
    if faltan:
        sys.exit(f"El brief no tiene: {', '.join(faltan)}")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", brief["unidad"]):
        sys.exit("'unidad' solo admite minúsculas, números y guiones (ej.: c01-m01-k02)")
    brief.setdefault("etiqueta", "Módulo piloto")
    brief.setdefault("publico", "Personas adultas en contexto laboral, sin formación técnica previa")
    brief.setdefault("duracion_minutos", 20)
    brief.setdefault("preguntas", 5)
    brief.setdefault("nota_aprobacion", None)
    brief.setdefault("contexto", "")
    brief.setdefault("fuentes", [])
    brief.setdefault("referencias", [])
    brief.setdefault("produccion", "Producción educativa XeraX · Piloto v1")
    return brief


def unidad_de_ejemplo(ruta_zip):
    """La unidad C01 aprobada, como referencia de estructura y tono para el modelo."""
    with zipfile.ZipFile(ruta_zip) as z:
        partes = [f'<unidad_de_ejemplo curso="C01" unidad="c01-m01-k01">']
        for clave, base in DOCUMENTOS.items():
            partes.append(f'<documento clave="{clave}">\n{z.read(base + ".md").decode("utf-8").strip()}\n</documento>')
        items = json.loads(z.read(QUIZ_JSON))["items"]
        preguntas = [{k: it[k] for k in PREGUNTA["required"]} for it in items]
        partes.append(f'<documento clave="preguntas">\n{json.dumps(preguntas, ensure_ascii=False, indent=1)}\n</documento>')
        partes.append("</unidad_de_ejemplo>")
    return "\n\n".join(partes)


def bloques_fuentes(brief, base):
    bloques = []
    for rel in brief["fuentes"]:
        ruta = (base / rel).resolve()
        if not ruta.is_file():
            sys.exit(f"No se encontró la fuente: {rel}")
        ext = ruta.suffix.lower()
        if ext == ".pdf":
            fuente = {"type": "base64", "media_type": "application/pdf",
                      "data": base64.standard_b64encode(ruta.read_bytes()).decode("ascii")}
        elif ext in (".md", ".txt", ".csv", ".json", ".html", ".htm"):
            fuente = {"type": "text", "media_type": "text/plain", "data": ruta.read_text(encoding="utf-8")}
        else:
            sys.exit(f"Formato de fuente no admitido: {rel} (use .pdf, .md o .txt; exporte los .docx a PDF)")
        bloques.append({"type": "document", "source": fuente, "title": ruta.name})
    return bloques


def armar_solicitud(brief, base_brief, ruta_ejemplo):
    sistema = (RAIZ / "prompt_sistema.md").read_text(encoding="utf-8") + "\n\n" + unidad_de_ejemplo(ruta_ejemplo)
    datos_brief = {k: v for k, v in brief.items() if k != "fuentes"}
    nombres = ", ".join(Path(f).name for f in brief["fuentes"]) or "ninguno"
    instruccion = (
        "Genere la unidad descrita en este brief. Documentos fuente adjuntos: " + nombres + ".\n\n"
        f"<brief>\n{json.dumps(datos_brief, ensure_ascii=False, indent=2)}\n</brief>"
    )
    contenido = bloques_fuentes(brief, base_brief) + [{"type": "text", "text": instruccion}]
    # El prompt del sistema y la unidad de ejemplo no cambian entre unidades: se cachean.
    return [{"type": "text", "text": sistema, "cache_control": {"type": "ephemeral"}}], contenido


# ---------- API ----------

def costo(modelo, uso):
    if modelo not in PRECIOS:
        return None
    entrada, salida, lectura, escritura = PRECIOS[modelo]
    return round((uso["input_tokens"] * entrada + uso["output_tokens"] * salida
                  + uso["cache_read_input_tokens"] * lectura + uso["cache_creation_input_tokens"] * escritura) / 1e6, 4)


def cliente():
    try:
        import anthropic
    except ImportError:
        sys.exit("Falta el SDK de Anthropic: pip install -r generador/requirements.txt")
    return anthropic, anthropic.Anthropic()


def estimar(sistema, contenido, modelo):
    anthropic, client = cliente()
    conteo = client.messages.count_tokens(model=modelo, system=sistema, messages=[{"role": "user", "content": contenido}])
    entrada = conteo.input_tokens
    print(f"Entrada: {entrada:,} tokens (el prompt del sistema y el ejemplo se cachean entre unidades).")
    if modelo in PRECIOS:
        p_ent, p_sal, _, p_esc = PRECIOS[modelo]
        bajo = (entrada * p_ent + 15_000 * p_sal) / 1e6
        alto = (entrada * p_esc + 35_000 * p_sal) / 1e6
        print(f"Costo estimado con {modelo}: USD {bajo:.2f} a {alto:.2f} (salida de 15 a 35 mil tokens, incluido el razonamiento).")


def generar_con_api(sistema, contenido, modelo, esfuerzo, max_tokens):
    anthropic, client = cliente()
    print(f"Generando con {modelo} (esfuerzo {esfuerzo}). Suele tardar varios minutos…", flush=True)
    try:
        with client.beta.messages.stream(
            model=modelo,
            max_tokens=max_tokens,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",  # si un clasificador rechaza la solicitud, el servidor la reintenta con otro modelo
            system=sistema,
            messages=[{"role": "user", "content": contenido}],
            output_config={"effort": esfuerzo, "format": {"type": "json_schema", "schema": ESQUEMA}},
        ) as stream:
            recibidos = 0
            for trozo in stream.text_stream:
                recibidos += len(trozo)
                print(f"\r  {recibidos:,} caracteres recibidos", end="", flush=True)
            mensaje = stream.get_final_message()
        print()
    except anthropic.AuthenticationError:
        sys.exit("La API rechazó la credencial: revise ANTHROPIC_API_KEY.")
    except anthropic.RateLimitError:
        sys.exit("Límite de uso de la API alcanzado; espere unos minutos y vuelva a intentar.")
    except anthropic.APIStatusError as e:
        sys.exit(f"Error de la API ({e.status_code}): {e.message}")
    except anthropic.APIConnectionError:
        sys.exit("No se pudo conectar con la API de Anthropic.")

    if mensaje.stop_reason == "refusal":
        sys.exit("El modelo rechazó la solicitud. Revise el tema y las fuentes del brief.")
    if mensaje.stop_reason == "max_tokens":
        sys.exit(f"La respuesta se cortó al llegar a {max_tokens} tokens; vuelva a intentar con --max-tokens mayor.")

    textos = []
    for bloque in mensaje.content:
        if bloque.type == "fallback":
            textos = []  # solo cuenta lo que escribió el modelo que terminó la respuesta
        elif bloque.type == "text":
            textos.append(bloque.text)
    datos = json.loads("".join(textos))

    u = mensaje.usage
    uso = {
        "input_tokens": u.input_tokens,
        "output_tokens": u.output_tokens,
        "cache_read_input_tokens": u.cache_read_input_tokens or 0,
        "cache_creation_input_tokens": u.cache_creation_input_tokens or 0,
    }
    return {
        "modelo": mensaje.model,
        "id": mensaje.id,
        "fecha": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "esfuerzo": esfuerzo,
        "uso": uso,
        "costo_usd": costo(mensaje.model, uso),
        "datos": datos,
    }


# ---------- Validación ----------

def validar(datos, brief):
    """Devuelve (errores, avisos). Corrige en el lugar lo que es seguro corregir (ids de preguntas)."""
    errores, avisos = [], []
    for clave in DOCUMENTOS:
        md = datos[clave]
        if not md.lstrip().startswith("# "):
            avisos.append(f"{clave}: no empieza con un título «# …»")
        avisos += [f"{clave}: {a}" for a in render.markdown_a_html(md)[1]]
    if not any(render.RE_RESPUESTA.match(l.strip()) for l in datos["practica_md"].splitlines()):
        avisos.append("practica_md: no tiene líneas para responder")

    preguntas = datos["preguntas"]
    if len(preguntas) != brief["preguntas"]:
        avisos.append(f"se pidieron {brief['preguntas']} preguntas y llegaron {len(preguntas)}")
    for i, p in enumerate(preguntas, 1):
        p["id"] = f"q{i}"
        if len(p["options"]) != 3:
            avisos.append(f"q{i}: tiene {len(p['options'])} alternativas (se esperan 3)")
        if not 0 <= p["correct"] < len(p["options"]):
            errores.append(f"q{i}: la alternativa correcta ({p['correct']}) no existe")
        if not p["question"].strip() or any(not o["text"].strip() or not o["feedback"].strip() for o in p["options"]):
            errores.append(f"q{i}: hay textos o retroalimentaciones vacías")
        elif 0 <= p["correct"] < len(p["options"]) and not p["options"][p["correct"]]["feedback"].startswith("Correcto"):
            avisos.append(f"q{i}: la retroalimentación de la correcta no empieza con «Correcto.»")
    if len(preguntas) > 2 and len({p["correct"] for p in preguntas}) == 1:
        avisos.append("todas las preguntas tienen la correcta en la misma posición")

    permitidas = {r.get("url") for r in brief["referencias"] if isinstance(r, dict)}
    for clave in DOCUMENTOS:
        for url in re.findall(r"\]\((https?://[^)\s]+)\)", datos[clave]):
            if url not in permitidas:
                avisos.append(f"{clave}: verifique la URL {url}; no viene en las referencias del brief")
    return errores, avisos


# ---------- Escritura y empaquetado ----------

def escribir_unidad(respuesta, brief, carpeta, errores, avisos):
    datos = respuesta["datos"]
    for clave, base in DOCUMENTOS.items():
        destino = carpeta / (base + ".md")
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text(datos[clave].strip() + "\n", encoding="utf-8")
    quiz = {
        "id": f"{brief['unidad']}-formative-v1",
        "language": "es",
        "purpose": "formative",
        "passMark": brief["nota_aprobacion"],
        "source": "generado con la API de Claude; requiere revisión humana",
        "items": [{**{k: p[k] for k in ("id", "sourceSection", "objective")}, "points": 1,
                   **{k: p[k] for k in ("correct", "question", "options")}} for p in datos["preguntas"]],
    }
    (carpeta / QUIZ_JSON).write_text(json.dumps(quiz, ensure_ascii=False, indent=2), encoding="utf-8")
    (carpeta / "videos-nuevos").mkdir(exist_ok=True)
    (carpeta / "brief.json").write_text(json.dumps(brief, ensure_ascii=False, indent=2), encoding="utf-8")
    (carpeta / "respuesta-api.json").write_text(json.dumps(respuesta, ensure_ascii=False, indent=2), encoding="utf-8")

    lineas = [f"# Revisión de {brief['unidad']}", "", f"Título: {datos['titulo']}", ""]
    if respuesta.get("modelo"):
        uso = respuesta["uso"]
        lineas += [f"Generado con {respuesta['modelo']} (esfuerzo {respuesta.get('esfuerzo')}) el {respuesta['fecha']}.",
                   f"Tokens: {uso['input_tokens']:,} de entrada, {uso['output_tokens']:,} de salida, "
                   f"{uso['cache_read_input_tokens']:,} leídos de caché, {uso['cache_creation_input_tokens']:,} escritos en caché.",
                   f"Costo aproximado: USD {respuesta['costo_usd']}" if respuesta.get("costo_usd") is not None else "", ""]
    secciones = [("Errores (corregir antes de empaquetar)", errores),
                 ("Advertencias del modelo", datos["advertencias"]),
                 ("Avisos de la validación automática", avisos)]
    for titulo, items in secciones:
        lineas += [f"## {titulo}", ""] + ([f"- {i}" for i in items] or ["- Ninguno."]) + [""]
    lineas += ["## Antes de publicar", "",
               "- [ ] Leí los cinco materiales completos y los datos del caso coinciden en todos.",
               "- [ ] Verifiqué cada referencia y cada afirmación que no viene de las fuentes.",
               "- [ ] Probé las preguntas: una sola correcta y retroalimentación coherente.",
               "- [ ] Agregué el video en videos-nuevos/ o lo pasaré con --video a build_scorm.py.", ""]
    (carpeta / "REVISION.md").write_text("\n".join(lineas), encoding="utf-8")


def empaquetar(carpeta, sin_pdf=False):
    carpeta = Path(carpeta)
    brief = json.loads((carpeta / "brief.json").read_text(encoding="utf-8"))
    navegador = None if sin_pdf else render.buscar_navegador()
    if not sin_pdf and not navegador:
        print("Aviso: no se encontró Edge ni Chrome; se omiten los PDF (defina NAVEGADOR_PDF para indicarlo).")

    for base in DOCUMENTOS.values():
        md = (carpeta / (base + ".md")).read_text(encoding="utf-8")
        html, avisos = render.markdown_a_html(md)
        for a in avisos:
            print(f"Aviso en {base}.md: {a}")
        (carpeta / (base + ".html")).write_text(html, encoding="utf-8")
        pdf = carpeta / (base + ".pdf")
        if navegador:
            render.html_a_pdf(carpeta / (base + ".html"), pdf, navegador)
        elif pdf.exists():
            pdf.unlink()  # un PDF viejo ya no coincidiría con el Markdown editado
    quiz = json.loads((carpeta / QUIZ_JSON).read_text(encoding="utf-8"))
    (carpeta / QUIZ_MD).write_text(render.quiz_a_markdown(quiz, brief["curso"]), encoding="utf-8")

    titulo = re.search(r"^#\s+(.*)$", (carpeta / (DOCUMENTOS["guia_md"] + ".md")).read_text(encoding="utf-8"), re.M).group(1)
    videos = sorted(p.name for p in (carpeta / "videos-nuevos").glob("*.mp4"))
    (carpeta / "LEEME.txt").write_text(
        f"{brief['curso']} · {titulo}\n\n"
        f"Materiales de la unidad {brief['unidad']} generados con la API de Claude y revisables por personas.\n"
        "Este archivo es una colección de revisión, no un paquete SCORM; build_scorm.py lo convierte en uno.\n\n"
        "Contenido:\n"
        "- materiales/: guía del participante, hoja de práctica y cuaderno de prompts.\n"
        "- uso-interno/evaluacion/: clave de corrección y banco de preguntas. Incluyen respuestas; no distribuir a participantes.\n"
        f"- videos-nuevos/: {', '.join(videos) if videos else 'vacío; el video se produce por separado'}.\n"
        "- manifest.json: inventario y huellas SHA-256.\n\n"
        "Markdown es la fuente editable; HTML y PDF se regeneran con «generar_unidad.py empaquetar».\n",
        encoding="utf-8")

    entregables = sorted(p for d in CARPETAS_ENTREGA if (carpeta / d).exists()
                         for p in (carpeta / d).rglob("*") if p.is_file())
    respuesta = carpeta / "respuesta-api.json"
    generador = {k: v for k, v in json.loads(respuesta.read_text(encoding="utf-8")).items()
                 if k in ("modelo", "fecha", "esfuerzo")} if respuesta.exists() else {}
    manifiesto = {
        "purpose": "review-bundle",
        "courseId": brief["curso"].lower(),
        "unitId": brief["unidad"],
        "unitLabel": f"{brief['curso']} · {brief['etiqueta']}",
        "lmsImportableScorm": False,
        "generator": generador,
        "internalAnswerFiles": "uso-interno/evaluacion/",
        "sourceArtifacts": [{"entry": p.relative_to(carpeta).as_posix(), "bytes": p.stat().st_size,
                             "sha256": hashlib.sha256(p.read_bytes()).hexdigest()} for p in entregables],
    }
    (carpeta / "manifest.json").write_text(json.dumps(manifiesto, ensure_ascii=False, indent=2), encoding="utf-8")

    destino = carpeta / f"{brief['unidad']}-materiales.zip"
    with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED) as z:
        for rel in ["LEEME.txt", "manifest.json"] + [p.relative_to(carpeta).as_posix() for p in entregables]:
            z.write(carpeta / rel, rel)
    print(f"OK  {destino.relative_to(PROYECTO) if destino.is_relative_to(PROYECTO) else destino}")
    sugerencia = "" if videos else " --video ruta/al/video.mp4"
    print(f"Siguiente paso: python build_scorm.py --zip {destino.relative_to(PROYECTO).as_posix() if destino.is_relative_to(PROYECTO) else destino}{sugerencia}")
    return destino


# ---------- Línea de comandos ----------

def comando_generar(args):
    ruta_brief = Path(args.brief).resolve()
    brief = leer_brief(ruta_brief)
    carpeta = Path(args.salida).resolve() / brief["unidad"]
    if carpeta.exists() and not args.sobrescribir and not args.estimar:
        sys.exit(f"Ya existe {carpeta}. Use «empaquetar» para regenerar tras editar, o --sobrescribir para descartarla.")

    if args.desde_respuesta:
        respuesta = json.loads(Path(args.desde_respuesta).read_text(encoding="utf-8"))
        if "datos" not in respuesta:
            respuesta = {"datos": respuesta}
    else:
        if not args.ejemplo.is_file():
            sys.exit(f"No se encontró la unidad de referencia: {args.ejemplo} (indíquela con --ejemplo)")
        sistema, contenido = armar_solicitud(brief, ruta_brief.parent, args.ejemplo)
        if args.estimar:
            estimar(sistema, contenido, args.modelo)
            return
        respuesta = generar_con_api(sistema, contenido, args.modelo, args.esfuerzo, args.max_tokens)

    errores, avisos = validar(respuesta["datos"], brief)
    if carpeta.exists():
        shutil.rmtree(carpeta)
    carpeta.mkdir(parents=True)
    escribir_unidad(respuesta, brief, carpeta, errores, avisos)
    if respuesta.get("costo_usd") is not None:
        print(f"Costo aproximado: USD {respuesta['costo_usd']}")
    print(f"Unidad escrita en {carpeta}: {len(errores)} errores, {len(respuesta['datos']['advertencias'])} advertencias "
          f"del modelo, {len(avisos)} avisos. Detalle en REVISION.md.")
    if errores:
        sys.exit("Corrija los errores (Markdown o quiz-bank.json) y ejecute «empaquetar».")
    empaquetar(carpeta, args.sin_pdf)


def main():
    p = argparse.ArgumentParser(description="Genera unidades con la estructura de C01 usando la API de Claude.")
    sub = p.add_subparsers(dest="comando", required=True)

    g = sub.add_parser("generar", help="crea una unidad a partir de un brief JSON")
    g.add_argument("brief", help="ruta al brief JSON (ver generador/ejemplo-brief.json)")
    g.add_argument("--modelo", default="claude-opus-5-5", help="claude-opus-5-5 (por defecto) o claude-sonnet-5-5")
    g.add_argument("--esfuerzo", default="high", choices=["low", "medium", "high", "xhigh", "max"])
    g.add_argument("--max-tokens", type=int, default=64000)
    g.add_argument("--estimar", action="store_true", help="solo cuenta los tokens de entrada y estima el costo")
    g.add_argument("--desde-respuesta", help="reutiliza un respuesta-api.json guardado en vez de llamar a la API")
    g.add_argument("--ejemplo", type=Path, default=EJEMPLO_POR_DEFECTO, help="zip de la unidad de referencia")
    g.add_argument("--salida", default=SALIDA_POR_DEFECTO, help="carpeta donde se crean las unidades")
    g.add_argument("--sobrescribir", action="store_true", help="reemplaza una unidad existente (se pierden sus ediciones)")
    g.add_argument("--sin-pdf", action="store_true")
    g.set_defaults(funcion=comando_generar)

    e = sub.add_parser("empaquetar", help="regenera HTML, PDF, manifest y zip tras editar los Markdown")
    e.add_argument("carpeta", help="carpeta de la unidad (unidades/<unidad>)")
    e.add_argument("--sin-pdf", action="store_true")
    e.set_defaults(funcion=lambda a: empaquetar(a.carpeta, a.sin_pdf))

    args = p.parse_args()
    args.funcion(args)


if __name__ == "__main__":
    main()
