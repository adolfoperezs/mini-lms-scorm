# Unidades SCORM 1.2: generador, empaquetado y mini-LMS de prueba

Cuatro herramientas que se usan en este orden:

1. **`generador/generar_unidad.py`**: crea con la API de Claude los materiales de una unidad nueva (guía, práctica, cuaderno de prompts, clave de corrección y preguntas), con la misma estructura que C01.
2. **`build_scorm.py`**: convierte un zip de materiales (el de C01 o uno generado) en paquetes SCORM 1.2, uno por video.
3. **`serve.py` + `test-lms/`**: un mini-LMS local para probar los paquetes.
4. **`probar_paquetes.py`**: prueba automática de los paquetes en el mini-LMS, sin intervención.

Requisito: Python 3.10 o superior. El empaquetado y el mini-LMS no necesitan dependencias; el generador necesita el SDK de Anthropic.

## 1. Generar una unidad nueva

Preparación (una sola vez):

```
python -m venv .venv
.venv\Scripts\pip install -r generador\requirements.txt
set ANTHROPIC_API_KEY=sk-ant-...
```

Los comandos de esta guía se ejecutan desde la raíz del repositorio.

Copie `generador/ejemplo-brief.json` y complételo:

| Campo | Obligatorio | Uso |
|---|---|---|
| `curso`, `unidad` | Sí | Ej.: `C01`, `c01-m01-k02` (minúsculas, números y guiones) |
| `tema`, `resultado_aprendizaje` | Sí | Qué se enseña y qué podrá hacer el participante al terminar |
| `publico`, `duracion_minutos`, `preguntas` | No | Por defecto: adultos sin formación técnica, 20 minutos, 5 preguntas |
| `contexto` | No | Indicaciones libres: enfoque, caso, qué evitar |
| `fuentes` | No | Archivos `.pdf`, `.md` o `.txt` (rutas relativas al brief) que el modelo debe usar |
| `referencias` | No | `{titulo, url, nota}`; son las únicas URL que el modelo puede citar |
| `nota_aprobacion` | No | 0-100; sin valor, la unidad es formativa |

Luego:

```
.venv\Scripts\python generador\generar_unidad.py generar mi-brief.json --estimar
.venv\Scripts\python generador\generar_unidad.py generar mi-brief.json
```

- `--estimar` solo cuenta los tokens de entrada y muestra el costo esperado; no genera nada.
- Por defecto se usa `claude-opus-5-5` con esfuerzo `high`. Para gastar menos: `--modelo claude-sonnet-5-5` o `--esfuerzo medium`.
- La generación tarda varios minutos y deja todo en `unidades/<unidad>/`: los Markdown editables, `quiz-bank.json`, HTML y PDF, `respuesta-api.json` (respuesta completa, tokens y costo) y **`REVISION.md`**, con las advertencias del modelo y los avisos de la validación automática.
- El generador no sobrescribe una unidad existente, para no perder ediciones. Use `--sobrescribir` solo si quiere descartarla.

**Revise antes de publicar.** El modelo trabaja con la unidad C01 como referencia y tiene instrucciones de no inventar datos ni referencias. Aun así, el contenido requiere revisión humana: `REVISION.md` lista lo que hay que verificar.

Después de editar los `.md` o `quiz-bank.json`, regenere HTML, PDF, manifest y zip:

```
python generador\generar_unidad.py empaquetar unidades\c01-m01-k02
```

Los PDF se imprimen con Edge o Chrome en modo headless. Si no se encuentra ninguno, se omiten (`--sin-pdf` los omite a propósito, y `NAVEGADOR_PDF` permite indicar la ruta del navegador). Para reutilizar una respuesta ya pagada sin volver a llamar a la API, use `generar mi-brief.json --desde-respuesta unidades\<unidad>\respuesta-api.json --sobrescribir`.

**Costo de referencia** con los precios de octubre de 2026 (por millón de tokens: Opus 5.5 USD 4 de entrada y 20 de salida; Sonnet 5.5 USD 2 y 10): unos 9 mil tokens de entrada (más lo que pesen los documentos fuente) y entre 15 y 35 mil de salida por unidad, es decir, USD 0.35 a 0.75 con Opus y aproximadamente la mitad con Sonnet. La salida, que incluye el razonamiento del modelo, es casi todo el costo. El costo real de cada unidad queda en `REVISION.md`.

## 2. Empaquetar como SCORM

```
python build_scorm.py                                                             # C01 (zip de revisión original)
python build_scorm.py --zip unidades\c01-m01-k02\c01-m01-k02-materiales.zip --video ruta\video.mp4
```

Genera en `dist/` un `.zip` SCORM por video (los de `videos-nuevos/` del zip y los indicados con `--video`, que se puede repetir), más una carpeta extraída que usa el mini-LMS. Sin ningún video, el paquete se genera sin la sección de video.

Opciones:

- `--variantes tavus`: empaqueta solo esos videos.
- `--nota-aprobacion 80`: añade `masteryscore` y hace que la unidad termine en `passed` o `failed`. Por defecto se usa el `passMark` del banco de preguntas; si es `null`, la unidad es formativa y termina en `completed`.

Antes de empaquetar, el script comprueba las huellas SHA-256 del `manifest.json` de origen.

**Subtítulos:** si junto a un video hay un `.srt` con el mismo nombre (en `videos-nuevos/` del zip o junto al archivo indicado con `--video`), el paquete incluye una pista de subtítulos activable con el botón CC (convertida a WebVTT, apagada por defecto) y un enlace para descargar la transcripción en `.txt`. El nombre `presentador.mp4` se rotula «Presentador»; `tavus-…` y `heygen-…`, con el nombre del proveedor.

El armado se hace en la carpeta temporal del sistema y la carpeta extraída se sobrescribe, así que `build_scorm.py` no necesita permiso para borrar archivos dentro del proyecto (útil en carpetas sincronizadas o protegidas). Si un archivo de una versión anterior ya no está en el zip y no se puede borrar, el script lo avisa.

## 3. Probar en local

```
python serve.py
```

Abra http://localhost:8000/test-lms/ y siga estos pasos:

1. Elija el paquete. El mini-LMS valida el `imsmanifest.xml` y comprueba que existan todos los archivos declarados.
2. Pulse **Lanzar**. El mini-LMS expone `window.API` (SCORM 1.2) y registra cada llamada con sus errores. La verificación del manifiesto y la consola de llamadas están ocultas por defecto: se muestran con los botones **Manifiesto** y **Llamadas API**, que indican con un número rojo las comprobaciones fallidas o los errores sin revisar. **Datos CMI** muestra u oculta el estado guardado; si se ocultan el manifiesto y los datos CMI, el curso ocupa todo el ancho. El navegador recuerda estas preferencias.
3. Para probar la reanudación, pulse **Cerrar SCO** y luego **Lanzar** otra vez. `entry` debe pasar a `resume` y el avance debe conservarse.
4. **Borrar datos del intento** reinicia el intento desde cero.

Los datos se guardan en `localStorage` del navegador, que hace las veces de la base de datos del LMS.

## 4. Prueba automática

```
pip install playwright
python probar_paquetes.py                    # todos los paquetes de dist/
python probar_paquetes.py c02-m01-k01 --capturas capturas/
```

Levanta el mini-LMS en un puerto libre y, con un navegador sin interfaz (Edge o Chrome instalados, o el Chromium que indique `NAVEGADOR_PRUEBA`), hace por cada paquete lo mismo que la prueba manual: valida el manifiesto, lanza, avanza una sección, cierra y relanza (debe quedar `entry = resume` y la ubicación guardada), recorre todo, entrega la práctica y responde el quiz con las respuestas correctas. Exige estado `completed` o `passed`, puntaje 100 y ningún error de la API SCORM ni de JavaScript. Imprime una tabla y termina con código 1 si algún paquete falla. Al final borra los datos de cada intento.

## Qué registra el SCO

| Elemento | Uso |
|---|---|
| `cmi.core.lesson_status` | `incomplete` al entrar; `completed` (o `passed`/`failed`) al visitar todas las secciones y responder todas las preguntas |
| `cmi.core.score.raw` | Porcentaje de aciertos de las preguntas formativas (cuenta la primera respuesta) |
| `cmi.core.lesson_location` | Última sección vista |
| `cmi.suspend_data` | Secciones vistas, textos de práctica, casillas y respuestas (máx. 4096 caracteres) |
| `cmi.interactions.n` | Cada pregunta (`choice`) y cada campo de la práctica al pulsar «Registrar entrega» (`fill-in`, hasta 255 caracteres) |
| `cmi.core.session_time` / `cmi.core.exit` | Al salir: `suspend` si la unidad quedó incompleta, vacío si está completa |

## Limitaciones conocidas

- La clave de corrección (`uso-interno/`) no se incluye en el paquete SCORM. Las respuestas correctas del quiz sí van dentro, porque la corrección ocurre en el navegador.
- El generador no escribe el guion del video ni subtítulos: el video se produce por separado.
- El manifiesto SCORM no incluye los XSD de ADL. Moodle y SCORM Cloud lo aceptan, pero algunos LMS antiguos los exigen.
- El mini-LMS sirve para depurar, pero no certifica conformidad. Antes de publicar, pruebe el paquete en SCORM Cloud o en el LMS de destino.
