#!/usr/bin/env python3
"""Prueba automática de los paquetes de dist/ en el mini-LMS, con un navegador sin interfaz.

Para cada paquete: valida el manifiesto, lanza el SCO, avanza una sección, cierra y relanza (reanudación),
recorre todas las secciones, entrega la práctica, responde el quiz con las respuestas correctas y comprueba el
estado final, el puntaje y que no haya errores de la API SCORM. Al terminar borra los datos del intento.

Uso:
    python probar_paquetes.py                    # todos los paquetes de dist/packages.json
    python probar_paquetes.py c02-m01-k01        # solo algunos
    python probar_paquetes.py --capturas capturas/

Requisito (una vez): pip install playwright. Busca Edge o Chrome instalados; NAVEGADOR_PRUEBA permite indicar
la ruta de un Chromium. Termina con código 1 si algún paquete falla.
"""

import argparse
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parent


def puerto_libre():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def lanzar_navegador(p):
    ruta = os.environ.get("NAVEGADOR_PRUEBA")
    if ruta:
        return p.chromium.launch(executable_path=ruta, args=["--no-sandbox"])
    for canal in ("msedge", "chrome", None):
        try:
            return p.chromium.launch(channel=canal) if canal else p.chromium.launch(args=["--no-sandbox"])
        except Exception:
            continue
    sys.exit("No se encontró Edge, Chrome ni Chromium. Defina NAVEGADOR_PRUEBA con la ruta del navegador.")


def tabla_cmi(pg):
    datos = {}
    for fila in pg.inner_text("#tabla-cmi").splitlines():
        if "\t" in fila:
            k, v = fila.split("\t", 1)
            datos[k.strip()] = v.strip().strip('"')
    return datos


def sco(pg):
    pg.wait_for_timeout(900)
    return pg.query_selector("#sco").content_frame()


def visible(fr):
    return fr.evaluate("(document.querySelector('.seccion:not([hidden])') || {}).id || ''")


def probar(pg, pid):
    r = {"paquete": pid, "fallas": []}
    falla = r["fallas"].append
    pg.select_option("#paquete", pid)
    pg.wait_for_timeout(700)
    pg.click("#btn-reiniciar")
    pg.wait_for_timeout(300)
    errores_manifiesto = len(pg.query_selector_all("#verificaciones li.error"))
    if errores_manifiesto:
        falla(f"{errores_manifiesto} comprobaciones del manifiesto fallidas")

    # Primer lanzamiento y reanudación
    pg.click("#btn-lanzar")
    fr = sco(pg)
    if tabla_cmi(pg).get("lesson_status") != "incomplete":
        falla("lesson_status no pasa a incomplete al entrar")
    fr.click("#btn-siguiente")
    fr.wait_for_timeout(300)
    seccion2 = visible(fr)
    pg.click("#btn-cerrar")
    pg.wait_for_timeout(500)
    pg.click("#btn-lanzar")
    fr = sco(pg)
    cmi = tabla_cmi(pg)
    if cmi.get("entry") != "resume":
        falla(f"entry = {cmi.get('entry')!r} al relanzar (se esperaba resume)")
    if cmi.get("lesson_location") != seccion2:
        falla(f"lesson_location = {cmi.get('lesson_location')!r} (se esperaba {seccion2})")

    # Recorrido completo
    quiz = json.loads(fr.evaluate("document.getElementById('datos-quiz').textContent"))
    fr.evaluate("document.querySelector('#lista-pasos button').click()")
    fr.wait_for_timeout(200)
    for _ in range(fr.evaluate("document.querySelectorAll('.seccion').length")):
        actual = visible(fr)
        if actual == "sec-practica":
            for t in fr.query_selector_all("#sec-practica textarea"):
                t.fill("Respuesta de prueba automatizada.")
            fr.click("#btn-entregar")
            fr.wait_for_timeout(200)
        if actual == "sec-preguntas":
            grupos = fr.query_selector_all("fieldset.pregunta")
            for it, fs in zip(quiz["items"], grupos):
                fs.query_selector_all("input")[it["correct"]].check()
                fs.query_selector("button").click()
                fr.wait_for_timeout(100)
            if fr.inner_text("#preguntas").count("Correcto.") != len(quiz["items"]):
                falla("no todas las respuestas correctas muestran «Correcto.»")
        if fr.is_disabled("#btn-siguiente"):
            break
        fr.click("#btn-siguiente")
        fr.wait_for_timeout(250)
    pg.wait_for_timeout(500)
    cmi = tabla_cmi(pg)
    r.update(estado=cmi.get("lesson_status"), puntaje=cmi.get("score.raw"),
             suspend=(cmi.get("suspend_data") or "").replace(" caracteres", "").replace(" ", ""))
    if cmi.get("lesson_status") not in ("completed", "passed"):
        falla(f"estado final {cmi.get('lesson_status')!r}")
    if cmi.get("score.raw") != "100":
        falla(f"score.raw = {cmi.get('score.raw')!r} con todas las respuestas correctas")

    pg.click("#btn-cerrar")
    pg.wait_for_timeout(400)
    errores_api = len(pg.query_selector_all("#log li.fallo"))
    r["errores_api"] = errores_api
    if errores_api:
        falla(f"{errores_api} errores de la API SCORM")
    return r


def main():
    ap = argparse.ArgumentParser(description="Prueba automática de los paquetes SCORM en el mini-LMS.")
    ap.add_argument("paquetes", nargs="*", help="ids de dist/packages.json (por defecto, todos)")
    ap.add_argument("--capturas", type=Path, help="carpeta donde guardar una captura por paquete")
    args = ap.parse_args()
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        sys.exit("Falta Playwright: pip install playwright")

    disponibles = [p["id"] for p in json.loads((RAIZ / "dist" / "packages.json").read_text(encoding="utf-8"))]
    ids = args.paquetes or disponibles
    desconocidos = sorted(set(ids) - set(disponibles))
    if desconocidos:
        sys.exit(f"No están en dist/packages.json: {', '.join(desconocidos)}")

    puerto = puerto_libre()
    servidor = subprocess.Popen([sys.executable, str(RAIZ / "serve.py"), "--port", str(puerto)],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    resultados, errores_pagina = [], []
    try:
        url = f"http://127.0.0.1:{puerto}/test-lms/"
        for _ in range(40):
            try:
                urllib.request.urlopen(url, timeout=1)
                break
            except OSError:
                time.sleep(0.25)
        with sync_playwright() as p:
            nav = lanzar_navegador(p)
            pg = nav.new_page(viewport={"width": 1400, "height": 1000})
            pg.on("pageerror", lambda e: errores_pagina.append(str(e)))
            pg.goto(url)
            pg.wait_for_timeout(800)
            for pid in ids:
                try:
                    r = probar(pg, pid)
                except Exception as e:
                    r = {"paquete": pid, "fallas": [f"la prueba se interrumpió: {e}"]}
                if args.capturas:
                    args.capturas.mkdir(parents=True, exist_ok=True)
                    pg.screenshot(path=str(args.capturas / f"{pid}.png"))
                pg.click("#btn-reiniciar")
                resultados.append(r)
            nav.close()
    finally:
        servidor.terminate()

    print(f"{'Paquete':<26}{'Estado':<12}{'Puntaje':<9}{'suspend_data':<20}Resultado")
    for r in resultados:
        print(f"{r['paquete']:<26}{r.get('estado') or '-':<12}{r.get('puntaje') or '-':<9}"
              f"{r.get('suspend') or '-':<20}{'OK' if not r['fallas'] else 'FALLA'}")
        for f in r["fallas"]:
            print(f"    - {f}")
    if errores_pagina:
        print("Errores de JavaScript:", *errores_pagina, sep="\n    - ")
    sys.exit(1 if errores_pagina or any(r["fallas"] for r in resultados) else 0)


if __name__ == "__main__":
    main()
