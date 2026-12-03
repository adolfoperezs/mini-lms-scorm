#!/usr/bin/env python3
"""Servidor local para el mini-LMS: sirve esta carpeta con soporte de rangos (necesario para adelantar el video).

Uso:
    python serve.py            # http://localhost:8000/test-lms/
    python serve.py --port 8080
    python serve.py --abrir    # además abre el navegador
"""

import argparse
import functools
import http.server
import os
import re
import webbrowser
from pathlib import Path

RAIZ = Path(__file__).resolve().parent


class Manejador(http.server.SimpleHTTPRequestHandler):
    # En Windows el registro puede asociar tipos MIME incorrectos; se fijan los que usa el paquete.
    extensions_map = {
        **http.server.SimpleHTTPRequestHandler.extensions_map,
        ".html": "text/html; charset=utf-8",
        ".js": "text/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".json": "application/json",
        ".xml": "application/xml",
        ".mp4": "video/mp4",
        ".vtt": "text/vtt; charset=utf-8",
        ".txt": "text/plain; charset=utf-8",
        ".pdf": "application/pdf",
        ".zip": "application/zip",
    }
    _pendiente = None

    def end_headers(self):
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self.send_response(302)
            self.send_header("Location", "/test-lms/")
            self.end_headers()
            return
        super().do_GET()

    def send_head(self):
        rango = self.headers.get("Range")
        ruta = self.translate_path(self.path)
        if not rango or os.path.isdir(ruta):
            return super().send_head()
        m = re.fullmatch(r"bytes=(\d*)-(\d*)", rango.strip())
        try:
            f = open(ruta, "rb")
        except OSError:
            self.send_error(404)
            return None
        tamano = os.fstat(f.fileno()).st_size
        if not m or m.groups() == ("", ""):
            f.close()
            return super().send_head()
        inicio, fin = m.groups()
        if inicio == "":
            inicio, fin = max(0, tamano - int(fin)), tamano - 1
        else:
            inicio, fin = int(inicio), min(int(fin) if fin else tamano - 1, tamano - 1)
        if inicio > fin:
            f.close()
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{tamano}")
            self.end_headers()
            return None
        self.send_response(206)
        self.send_header("Content-Type", self.guess_type(ruta))
        self.send_header("Content-Range", f"bytes {inicio}-{fin}/{tamano}")
        self.send_header("Content-Length", str(fin - inicio + 1))
        self.end_headers()
        f.seek(inicio)
        self._pendiente = fin - inicio + 1
        return f

    def copyfile(self, origen, destino):
        try:
            if self._pendiente is None:
                return super().copyfile(origen, destino)
            while self._pendiente > 0:
                bloque = origen.read(min(64 * 1024, self._pendiente))
                if not bloque:
                    break
                destino.write(bloque)
                self._pendiente -= len(bloque)
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            pass  # el navegador cancela peticiones de video al adelantar: no es un error
        finally:
            self._pendiente = None


def main():
    p = argparse.ArgumentParser(description="Sirve el mini-LMS y los paquetes SCORM en localhost.")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--abrir", action="store_true", help="abre el mini-LMS en el navegador predeterminado")
    args = p.parse_args()
    manejador = functools.partial(Manejador, directory=str(RAIZ))
    with http.server.ThreadingHTTPServer(("127.0.0.1", args.port), manejador) as servidor:
        url = f"http://localhost:{args.port}/test-lms/"
        print(f"Mini-LMS en {url}  (Ctrl+C para detener)", flush=True)
        if args.abrir:
            webbrowser.open(url)  # el puerto ya está escuchando, así que la página carga al primer intento
        try:
            servidor.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
