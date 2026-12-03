#!/usr/bin/env python3
"""Carga paquetes SCORM (.zip) en el mini-LMS: los extrae en dist/ y los registra en dist/packages.json.

Uso:
    python agregar_paquete.py ruta/curso-scorm12.zip [otro.zip ...]
    python agregar_paquete.py carpeta/con/paquetes/        # todos los .zip de la carpeta
    python agregar_paquete.py --quitar curso               # lo saca de la lista y borra sus archivos
    python agregar_paquete.py --listar
"""

import argparse
import json
import re
import shutil
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree

RAIZ = Path(__file__).resolve().parent
DIST = RAIZ / "dist"
INDICE = DIST / "packages.json"


def leer_indice():
    return json.loads(INDICE.read_text(encoding="utf-8")) if INDICE.exists() else []


def guardar_indice(paquetes):
    DIST.mkdir(exist_ok=True)
    INDICE.write_text(json.dumps(paquetes, ensure_ascii=False, indent=2), encoding="utf-8")


def datos_del_manifiesto(xml):
    """(título, versión SCORM) leídos del imsmanifest.xml; None si no se pueden leer."""
    try:
        raiz = ElementTree.fromstring(xml)
    except ElementTree.ParseError:
        return None, None
    titulo = version = None
    for el in raiz.iter():
        nombre = el.tag.rsplit("}", 1)[-1]
        if nombre == "title" and titulo is None and (el.text or "").strip():
            titulo = el.text.strip()  # el primero es el de la organización
        elif nombre == "schemaversion" and version is None:
            version = (el.text or "").strip()
    return titulo, version


def agregar(ruta_zip, paquetes):
    with zipfile.ZipFile(ruta_zip) as z:
        manifiestos = sorted((n for n in z.namelist() if n.rsplit("/", 1)[-1] == "imsmanifest.xml"), key=len)
        if not manifiestos:
            raise ValueError("no contiene imsmanifest.xml, así que no es un paquete SCORM")
        # Algunas herramientas meten todo el paquete dentro de una carpeta: se toma la del manifiesto.
        prefijo = manifiestos[0][: -len("imsmanifest.xml")]
        titulo, version = datos_del_manifiesto(z.read(manifiestos[0]))

        ident = re.sub(r"-scorm(12|2004)?$", "", ruta_zip.stem.lower())
        ident = re.sub(r"[^a-z0-9]+", "-", ident).strip("-") or "paquete"
        destino = DIST / ident
        if destino.exists():
            shutil.rmtree(destino)
        destino.mkdir(parents=True)
        for info in z.infolist():
            if info.is_dir() or not info.filename.startswith(prefijo):
                continue
            rel = Path(info.filename[len(prefijo):])
            if rel.is_absolute() or ".." in rel.parts:
                raise ValueError(f"contiene una ruta no permitida: {info.filename}")
            salida = destino / rel
            salida.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as origen, open(salida, "wb") as archivo:
                shutil.copyfileobj(origen, archivo)

    copia = DIST / ruta_zip.name
    if copia.resolve() != ruta_zip.resolve():
        shutil.copy2(ruta_zip, copia)  # para el enlace «Descargar .zip» del mini-LMS
    entrada = {
        "id": ident,
        "titulo": titulo or ident,
        "variante": None,
        "carpeta": ident,
        "zip": ruta_zip.name,
        "bytes": ruta_zip.stat().st_size,
        "notaAprobacion": None,
    }
    paquetes[:] = [p for p in paquetes if p["id"] != ident] + [entrada]
    aviso = "" if not version or version.startswith("1.2") else \
        f"  (aviso: declara SCORM {version}; el mini-LMS solo implementa SCORM 1.2)"
    print(f"OK  {ident}: {entrada['titulo']}{aviso}")


def quitar(ident, paquetes):
    paquete = next((p for p in paquetes if p["id"] == ident), None)
    if not paquete:
        sys.exit(f"No hay ningún paquete «{ident}». Vea la lista con --listar.")
    shutil.rmtree(DIST / paquete["carpeta"], ignore_errors=True)
    (DIST / paquete["zip"]).unlink(missing_ok=True)
    paquetes[:] = [p for p in paquetes if p["id"] != ident]
    print(f"Quitado: {ident}")


def main():
    p = argparse.ArgumentParser(description="Carga paquetes SCORM 1.2 (.zip) en el mini-LMS.")
    p.add_argument("rutas", nargs="*", type=Path, help="archivos .zip o carpetas que los contienen")
    p.add_argument("--quitar", metavar="ID", help="saca un paquete del mini-LMS y borra sus archivos de dist/")
    p.add_argument("--listar", action="store_true", help="muestra los paquetes cargados")
    args = p.parse_args()

    paquetes = leer_indice()
    if args.listar:
        for paq in paquetes:
            print(f"{paq['id']:<32}{paq['titulo']}")
        return
    if args.quitar:
        quitar(args.quitar, paquetes)
        guardar_indice(paquetes)
        return
    if not args.rutas:
        p.error("indique al menos un .zip o una carpeta")

    zips = []
    for ruta in args.rutas:
        if ruta.is_dir():
            zips += sorted(ruta.glob("*.zip"))
        elif ruta.is_file():
            zips.append(ruta)
        else:
            sys.exit(f"No se encontró: {ruta}")
    fallos = 0
    for ruta_zip in zips:
        try:
            agregar(ruta_zip.resolve(), paquetes)
        except (ValueError, zipfile.BadZipFile) as e:
            fallos += 1
            print(f"ERROR  {ruta_zip.name}: {e}")
    guardar_indice(paquetes)
    print(f"Paquetes en el mini-LMS: {len(paquetes)}. Inícielo con: python serve.py --abrir")
    sys.exit(1 if fallos else 0)


if __name__ == "__main__":
    main()
